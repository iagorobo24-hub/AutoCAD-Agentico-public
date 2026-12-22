"""Encargo normalizado de un cuadro (a user-supplied profile.md) y su validación (F4-01/PM-10).

El validador no decide ni completa nada: devuelve incidencias y la lista de materiales
con TODAS las líneas y cantidades del encargo. Una incidencia bloqueante impide pasar a
colocación; nunca se elimina un componente ni se inventa una referencia o una medida.

Contrato:
- 1.0: placa, componentes, extremos, conexiones y recursos.
- 1.1: añade puerta, taladros, carriles, canaletas, ambiente, normas, grupos y vistas.
La versión 1.0 se conserva para las entradas históricas y se migra de forma explícita con
`migrate_order`/`migrate_order_dict`; nunca se interpretan campos 1.1 como si fueran 1.0.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Any, Protocol

from autocad_agentico.contracts.errors import CadError, CadErrorCode
from autocad_agentico.contracts.units import factor_to_mm

CURRENT_CONTRACT_VERSION = "1.1"
SUPPORTED_CONTRACT_VERSIONS = ("1.0", "1.1")
V11_FIELDS = (
    "door_width",
    "door_height",
    "rails",
    "canaletas",
    "puerta_taladros",
    "ambiente",
    "normas",
    "grupos",
    "vistas",
)
COMPONENT_TYPES = (
    "diferencial",
    "fuente",
    "contactor",
    "rele",
    "magnetotermico",
    "regleta",
    "canaleta",
    "variador",
    "otro",
)
VIEW_KINDS = ("conjunto", "placa", "puerta", "bornas", "esquema")

_TAG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_\-.]{0,31}$")
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}$")
_SHA_RE = re.compile(r"^[a-f0-9]{64}$")
_IP_RE = re.compile(r"^IP[0-6][0-9K]$")
_IK_RE = re.compile(r"^IK(?:0[0-9]|10)$")
_ATTR_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_.\-]{0,31}$")


class IssueCode(str, Enum):
    MISSING_FIELD = "MISSING_FIELD"
    UNSUPPORTED_CONTRACT_VERSION = "UNSUPPORTED_CONTRACT_VERSION"
    INVALID_UNITS = "INVALID_UNITS"
    INVALID_DIMENSIONS = "INVALID_DIMENSIONS"
    INVALID_TAG = "INVALID_TAG"
    DUPLICATE_TAG = "DUPLICATE_TAG"
    UNKNOWN_REFERENCE = "UNKNOWN_REFERENCE"
    MANUFACTURER_MISMATCH = "MANUFACTURER_MISMATCH"
    BLOCK_NOT_APPROVED = "BLOCK_NOT_APPROVED"
    MISSING_DIMENSIONS = "MISSING_DIMENSIONS"
    COMPONENT_TOO_LARGE = "COMPONENT_TOO_LARGE"
    AREA_EXCEEDED = "AREA_EXCEEDED"
    DUPLICATE_TERMINAL = "DUPLICATE_TERMINAL"
    UNKNOWN_TERMINAL = "UNKNOWN_TERMINAL"
    DUPLICATE_CONNECTION = "DUPLICATE_CONNECTION"
    INVALID_CONNECTION = "INVALID_CONNECTION"
    DUPLICATE_RESOURCE = "DUPLICATE_RESOURCE"
    INVALID_RESOURCE = "INVALID_RESOURCE"
    INVALID_COMPONENT_TYPE = "INVALID_COMPONENT_TYPE"
    INVALID_ATTRIBUTE = "INVALID_ATTRIBUTE"
    INVALID_MOUNTING = "INVALID_MOUNTING"
    DUPLICATE_RAIL = "DUPLICATE_RAIL"
    DUPLICATE_CHANNEL = "DUPLICATE_CHANNEL"
    DUPLICATE_DOOR_HOLE = "DUPLICATE_DOOR_HOLE"
    INVALID_ENVIRONMENT = "INVALID_ENVIRONMENT"
    DUPLICATE_STANDARD = "DUPLICATE_STANDARD"
    DUPLICATE_GROUP = "DUPLICATE_GROUP"
    UNKNOWN_GROUP_TAG = "UNKNOWN_GROUP_TAG"
    INVALID_VIEW = "INVALID_VIEW"


@dataclass(frozen=True)
class Component:
    """Una línea del encargo: referencia exacta y una etiqueta única por unidad física.

    `quantity` no se almacena: las etiquetas son la fuente de la cantidad. En JSON se admite
    `quantity` solo para comprobar que coincide con ellas. `attributes` son datos declarados
    (potencia, tensión, descripción...); no se deduce ninguno del catálogo ni del nombre.
    """

    manufacturer: str
    reference: str
    tags: tuple[str, ...]
    component_type: str = "otro"
    attributes: dict[str, Any] = field(default_factory=dict)

    @property
    def quantity(self) -> int:
        return len(self.tags)


@dataclass(frozen=True)
class Terminal:
    """Extremo físico de un componente: su TAG y la designación de borne/pin."""

    terminal_id: str
    component_tag: str
    designation: str = ""


@dataclass(frozen=True)
class Connection:
    """Conexión declarada entre dos extremos; nunca se deduce del dibujo."""

    connection_id: str
    from_terminal: str
    to_terminal: str
    potential: str = ""
    conductor_mm2: float | None = None


@dataclass(frozen=True)
class Resource:
    """Recurso externo referenciado por el encargo (perfil, plantilla, catálogo)."""

    resource_id: str
    kind: str
    reference: str
    sha256: str | None = None


@dataclass(frozen=True)
class Rail:
    """Franja de montaje declarada, en mm y con origen en la placa útil."""

    rail_id: str
    y_mm: float
    x_start_mm: float
    x_end_mm: float
    band_height_mm: float


@dataclass(frozen=True)
class Channel:
    """Tramo de canaleta declarado; `longitud_mm` debe coincidir con su extensión."""

    tramo: int
    orientation: str
    length_mm: float
    width_mm: float
    x0: float
    y0: float
    x1: float
    y1: float


@dataclass(frozen=True)
class DoorHole:
    """Taladro de puerta declarado; sin diámetro o posición no se supone nada."""

    label: str
    description: str
    diameter_mm: float
    x_mm: float
    y_mm: float


@dataclass(frozen=True)
class Environment:
    """Condiciones ambientales declaradas. Vacío no equivale a IP0/IK0 ni a 0 °C."""

    ip: str = ""
    ik: str = ""
    temperature_max_c: float | None = None


@dataclass(frozen=True)
class Group:
    """Agrupación funcional explícita de etiquetas ya declaradas."""

    group_id: str
    name: str
    tags: tuple[str, ...]


@dataclass(frozen=True)
class OrderSpec:
    project_id: str
    revision: str
    profile_version: str
    enclosure_reference: str
    units: str  # unidades de la placa útil; la geometría interna se normaliza a mm
    plate_width: float
    plate_height: float
    components: tuple[Component, ...] = ()
    contract_version: str = "1.0"
    terminals: tuple[Terminal, ...] = ()
    connections: tuple[Connection, ...] = ()
    resources: tuple[Resource, ...] = ()
    door_width: float | None = None
    door_height: float | None = None
    rails: tuple[Rail, ...] = ()
    channels: tuple[Channel, ...] = ()
    door_holes: tuple[DoorHole, ...] = ()
    environment: Environment | None = None
    standards: tuple[str, ...] = ()
    groups: tuple[Group, ...] = ()
    views: tuple[str, ...] = ()


@dataclass(frozen=True)
class MigrationReport:
    from_version: str
    to_version: str
    added_defaults: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "from_version": self.from_version,
            "to_version": self.to_version,
            "added_defaults": list(self.added_defaults),
        }


@dataclass(frozen=True)
class MigratedOrder:
    order: OrderSpec
    report: MigrationReport


def _bad(message: str) -> CadError:
    return CadError(CadErrorCode.VALIDATION_FAILED, message)


def _text(data: dict, key: str, *, required: bool = True) -> str:
    value = data.get(key)
    if value is None and not required:
        return ""
    if not isinstance(value, str):
        raise _bad(f"{key} debe ser texto")
    return value


def _safe_isfinite(value: object) -> bool:
    """True si `value` es un número finito (int/float, no booleano), sin OverflowError
    en enteros arbitrariamente grandes."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _number(data: dict, key: str) -> float:
    value = data.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _bad(f"{key} debe ser un número finito")
    try:
        f = float(value)
    except OverflowError:
        raise _bad(f"{key} debe ser un número finito")
    if not math.isfinite(f):
        raise _bad(f"{key} debe ser un número finito")
    # Preservar int cuando el valor JSON es un entero, para que la
    # serialización JSON sea estable en viajes de ida y vuelta.
    if isinstance(value, int) and f == value:
        return value
    return f


def _optional_number(data: dict, key: str) -> float | None:
    value = data.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _bad(f"{key} debe ser un número finito o null")
    try:
        f = float(value)
    except OverflowError:
        raise _bad(f"{key} debe ser un número finito")
    if not math.isfinite(f):
        raise _bad(f"{key} debe ser un número finito")
    if isinstance(value, int) and f == value:
        return value
    return f


def _scalar(value: Any, where: str) -> Any:
    if value is None or isinstance(value, (str, bool, int, float)):
        if isinstance(value, float) and not math.isfinite(value):
            raise _bad(f"{where} debe ser un número finito")
        if isinstance(value, str) and (len(value) > 200 or any(c < " " and c not in "\t" for c in value)):
            raise _bad(f"{where} contiene texto inválido")
        return value
    raise _bad(f"{where} debe ser texto, número, booleano o null")


def _attributes(data: Any, where: str) -> dict[str, Any]:
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise _bad(f"{where}.attributes debe ser un objeto")
    if len(data) > 20:
        raise _bad(f"{where}.attributes excede 20 campos")
    out: dict[str, Any] = {}
    for key, value in data.items():
        if not isinstance(key, str) or not _ATTR_RE.match(key):
            raise _bad(f"{where}.attributes tiene un nombre inválido: {key!r}")
        out[key] = _scalar(value, f"{where}.attributes.{key}")
    return out


def component_from_dict(data: object) -> Component:
    if not isinstance(data, dict):
        raise _bad("cada componente debe ser un objeto")
    unknown = set(data) - {"manufacturer", "reference", "tags", "quantity", "type", "attributes"}
    if unknown:
        raise _bad(f"campos no permitidos en el componente: {sorted(unknown)}")
    tags = data.get("tags")
    if not isinstance(tags, (list, tuple)) or not all(isinstance(t, str) for t in tags):
        raise _bad("tags debe ser una lista de textos")
    quantity = data.get("quantity")
    if quantity is not None and (
        isinstance(quantity, bool) or not isinstance(quantity, int) or quantity != len(tags)
    ):
        raise _bad("quantity debe ser un entero igual al número de etiquetas")
    kind = _text(data, "type", required=False) or "otro"
    if kind not in COMPONENT_TYPES:
        raise _bad(f"tipo de componente no admitido: {kind!r}")
    return Component(
        _text(data, "manufacturer"),
        _text(data, "reference"),
        tuple(tags),
        kind,
        _attributes(data.get("attributes"), "componente"),
    )


def _object(data: object, where: str, fields: set[str], required: set[str]) -> dict:
    if not isinstance(data, dict):
        raise _bad(f"{where} debe ser un objeto")
    unknown = set(data) - fields
    missing = required - set(data)
    if unknown:
        raise _bad(f"campos no permitidos en {where}: {sorted(unknown)}")
    if missing:
        raise _bad(f"faltan campos de {where}: {sorted(missing)}")
    return data


def terminal_from_dict(data: object) -> Terminal:
    item = _object(data, "extremos_terminales", {"id", "tag", "borne"}, {"id", "tag"})
    return Terminal(_text(item, "id"), _text(item, "tag"), _text(item, "borne", required=False))


def connection_from_dict(data: object) -> Connection:
    item = _object(data, "conexiones", {"id", "desde", "hasta", "potencial", "seccion_mm2"},
                   {"id", "desde", "hasta"})
    section = item.get("seccion_mm2")
    if section is not None:
        if isinstance(section, bool) or not isinstance(section, (int, float)):
            raise _bad("seccion_mm2 debe ser un número o null")
        try:
            section_f = float(section)
        except OverflowError:
            raise _bad("seccion_mm2 debe ser un número finito")
        if not math.isfinite(section_f):
            raise _bad("seccion_mm2 debe ser un número finito")
        section = section_f
    return Connection(
        _text(item, "id"), _text(item, "desde"), _text(item, "hasta"),
        _text(item, "potencial", required=False), section,
    )


def resource_from_dict(data: object) -> Resource:
    item = _object(data, "recursos", {"id", "tipo", "referencia", "sha256"}, {"id", "tipo", "referencia"})
    sha = item.get("sha256")
    if sha is not None and not isinstance(sha, str):
        raise _bad("sha256 del recurso debe ser texto o null")
    return Resource(_text(item, "id"), _text(item, "tipo"), _text(item, "referencia"), sha)


def rail_from_dict(data: object) -> Rail:
    item = _object(
        data, "carriles",
        {"rail_id", "y_mm", "x_start_mm", "x_end_mm", "band_height_mm"},
        {"rail_id", "y_mm", "x_start_mm", "x_end_mm", "band_height_mm"},
    )
    return Rail(
        _text(item, "rail_id"), _number(item, "y_mm"), _number(item, "x_start_mm"),
        _number(item, "x_end_mm"), _number(item, "band_height_mm"),
    )


def channel_from_dict(data: object) -> Channel:
    item = _object(
        data, "canaletas",
        {"tramo", "orientacion", "longitud_mm", "ancho_mm", "x0", "y0", "x1", "y1"},
        {"tramo", "orientacion", "longitud_mm", "ancho_mm", "x0", "y0", "x1", "y1"},
    )
    tramo = item.get("tramo")
    if isinstance(tramo, bool) or not isinstance(tramo, int) or tramo < 1:
        raise _bad("tramo de canaleta debe ser un entero positivo")
    orientation = _text(item, "orientacion")
    if orientation not in ("horizontal", "vertical"):
        raise _bad("orientacion de canaleta debe ser horizontal o vertical")
    return Channel(
        tramo, orientation, _number(item, "longitud_mm"), _number(item, "ancho_mm"),
        _number(item, "x0"), _number(item, "y0"), _number(item, "x1"), _number(item, "y1"),
    )


def door_hole_from_dict(data: object) -> DoorHole:
    item = _object(
        data, "puerta_taladros",
        {"etiqueta", "descripcion", "diametro_mm", "x_mm", "y_mm"},
        {"etiqueta", "descripcion", "diametro_mm", "x_mm", "y_mm"},
    )
    return DoorHole(
        _text(item, "etiqueta"), _text(item, "descripcion"), _number(item, "diametro_mm"),
        _number(item, "x_mm"), _number(item, "y_mm"),
    )


def environment_from_dict(data: object) -> Environment:
    item = _object(data, "ambiente", {"IP", "IK", "temperatura_max_C"}, set())
    return Environment(
        _text(item, "IP", required=False),
        _text(item, "IK", required=False),
        _optional_number(item, "temperatura_max_C"),
    )


def group_from_dict(data: object) -> Group:
    item = _object(data, "grupos", {"id", "nombre", "tags"}, {"id", "nombre", "tags"})
    tags = item.get("tags")
    if not isinstance(tags, (list, tuple)) or not all(isinstance(t, str) for t in tags):
        raise _bad("tags del grupo debe ser una lista de textos")
    return Group(_text(item, "id"), _text(item, "nombre"), tuple(tags))


def _list(data: dict, key: str) -> list:
    value = data.get(key, [])
    if not isinstance(value, (list, tuple)):
        raise _bad(f"{key} debe ser una lista")
    return list(value)


def _str_list(data: dict, key: str) -> tuple[str, ...]:
    values = _list(data, key)
    if not all(isinstance(value, str) for value in values):
        raise _bad(f"{key} debe ser una lista de textos")
    return tuple(values)


def order_from_dict(data: object) -> OrderSpec:
    """Construye el encargo desde JSON: tipos estrictos y campos cerrados.

    Sin `contract_version` se conserva la lectura histórica 1.0 si solo hay campos 1.0; si
    aparecen campos 1.1 se interpreta 1.1. Una entrada que declara 1.0 no puede contener
    campos 1.1. La migración de un 1.0 ya construido es explícita con `migrate_order`.
    La semántica la valida `validate_order`.
    """
    if not isinstance(data, dict):
        raise _bad("el encargo debe ser un objeto")
    declared = data.get("contract_version")
    if declared is None:
        version = "1.1" if any(key in data for key in V11_FIELDS) else "1.0"
    elif not isinstance(declared, str):
        raise _bad("contract_version debe ser texto")
    else:
        version = declared
    if version not in SUPPORTED_CONTRACT_VERSIONS:
        raise _bad(f"versión de contrato no soportada: {version!r}")
    if version == "1.0":
        extended = sorted(set(data) & set(V11_FIELDS))
        if extended:
            raise _bad(f"los campos {extended} requieren contract_version 1.1")
    base_fields = {
        "project_id", "revision", "profile_version", "enclosure_reference", "units",
        "plate_width", "plate_height", "components", "contract_version",
        "extremos_terminales", "conexiones", "recursos",
    }
    fields = base_fields | (set(V11_FIELDS) if version == "1.1" else set())
    unknown = set(data) - fields
    missing = {f for f in base_fields - {"contract_version", "extremos_terminales", "conexiones", "recursos"}
               if f not in data}
    if unknown:
        raise _bad(f"campos no permitidos en el encargo: {sorted(unknown)}")
    if missing:
        raise _bad(f"faltan campos del encargo: {sorted(missing)}")
    components = _list(data, "components")
    order = OrderSpec(
        project_id=_text(data, "project_id"),
        revision=_text(data, "revision"),
        profile_version=_text(data, "profile_version"),
        enclosure_reference=_text(data, "enclosure_reference"),
        units=_text(data, "units"),
        plate_width=_number(data, "plate_width"),
        plate_height=_number(data, "plate_height"),
        components=tuple(component_from_dict(c) for c in components),
        contract_version=version,
        terminals=tuple(terminal_from_dict(t) for t in _list(data, "extremos_terminales")),
        connections=tuple(connection_from_dict(c) for c in _list(data, "conexiones")),
        resources=tuple(resource_from_dict(r) for r in _list(data, "recursos")),
    )
    if version == "1.1":
        order = replace(
            order,
            door_width=_optional_number(data, "door_width"),
            door_height=_optional_number(data, "door_height"),
            rails=tuple(rail_from_dict(r) for r in _list(data, "rails")),
            channels=tuple(channel_from_dict(c) for c in _list(data, "canaletas")),
            door_holes=tuple(door_hole_from_dict(h) for h in _list(data, "puerta_taladros")),
            environment=environment_from_dict(data["ambiente"]) if "ambiente" in data else None,
            standards=_str_list(data, "normas"),
            groups=tuple(group_from_dict(g) for g in _list(data, "grupos")),
            views=_str_list(data, "vistas"),
        )
    return order


def migrate_order(order: OrderSpec) -> MigratedOrder:
    """Migra un encargo 1.0 al contrato 1.1 sin completar valores de ingeniería.

    Los campos opcionales quedan vacíos o nulos, que es distinto de inventar 0, IP0 o una
    puerta. El informe enumera exactamente qué quedó sin declarar.
    """
    if order.contract_version not in SUPPORTED_CONTRACT_VERSIONS:
        raise _bad(f"versión de contrato no soportada: {order.contract_version!r}")
    if order.contract_version == "1.1":
        return MigratedOrder(order, MigrationReport("1.1", "1.1"))
    missing = tuple(
        name for name, value in (
            ("door_width", order.door_width),
            ("door_height", order.door_height),
            ("rails", order.rails),
            ("canaletas", order.channels),
            ("puerta_taladros", order.door_holes),
            ("ambiente", order.environment),
            ("normas", order.standards),
            ("grupos", order.groups),
            ("vistas", order.views),
        ) if value in (None, ())
    )
    migrated = replace(order, contract_version="1.1")
    return MigratedOrder(migrated, MigrationReport("1.0", "1.1", missing))


def migrate_order_dict(data: object) -> MigratedOrder:
    """Migra desde JSON conservando el informe de campos no declarados."""
    order = order_from_dict(data)
    if order.contract_version == "1.1":
        return MigratedOrder(order, MigrationReport("1.1", "1.1"))
    if not isinstance(data, dict):  # pragma: no cover - order_from_dict ya lo rechaza
        raise _bad("el encargo debe ser un objeto")
    missing = tuple(name for name in V11_FIELDS if name not in data)
    return MigratedOrder(replace(order, contract_version="1.1"), MigrationReport("1.0", "1.1", missing))


def order_to_dict(order: OrderSpec) -> dict[str, Any]:
    """Serialización canónica; sirve para migrar, comparar y calcular la huella del encargo."""
    data: dict[str, Any] = {
        "project_id": order.project_id,
        "revision": order.revision,
        "profile_version": order.profile_version,
        "enclosure_reference": order.enclosure_reference,
        "units": order.units,
        "plate_width": order.plate_width,
        "plate_height": order.plate_height,
        "components": [
            {
                "manufacturer": c.manufacturer,
                "reference": c.reference,
                "tags": list(c.tags),
                **({"type": c.component_type} if c.component_type != "otro" else {}),
                **({"attributes": dict(sorted(c.attributes.items()))} if c.attributes else {}),
            }
            for c in order.components
        ],
        "contract_version": order.contract_version,
        "extremos_terminales": [
            {"id": t.terminal_id, "tag": t.component_tag, "borne": t.designation}
            for t in order.terminals
        ],
        "conexiones": [
            {
                "id": c.connection_id, "desde": c.from_terminal, "hasta": c.to_terminal,
                "potencial": c.potential,
                **({} if c.conductor_mm2 is None else {"seccion_mm2": c.conductor_mm2}),
            }
            for c in order.connections
        ],
        "recursos": [
            {
                "id": r.resource_id, "tipo": r.kind, "referencia": r.reference,
                **({} if r.sha256 is None else {"sha256": r.sha256}),
            }
            for r in order.resources
        ],
    }
    if order.contract_version == "1.1":
        data.update({
            "door_width": order.door_width,
            "door_height": order.door_height,
            "rails": [
                {
                    "rail_id": r.rail_id, "y_mm": r.y_mm, "x_start_mm": r.x_start_mm,
                    "x_end_mm": r.x_end_mm, "band_height_mm": r.band_height_mm,
                }
                for r in order.rails
            ],
            "canaletas": [
                {
                    "tramo": c.tramo, "orientacion": c.orientation, "longitud_mm": c.length_mm,
                    "ancho_mm": c.width_mm, "x0": c.x0, "y0": c.y0, "x1": c.x1, "y1": c.y1,
                }
                for c in order.channels
            ],
            "puerta_taladros": [
                {
                    "etiqueta": h.label, "descripcion": h.description,
                    "diametro_mm": h.diameter_mm, "x_mm": h.x_mm, "y_mm": h.y_mm,
                }
                for h in order.door_holes
            ],
            **({"ambiente": {
                "IP": order.environment.ip,
                "IK": order.environment.ik,
                "temperatura_max_C": order.environment.temperature_max_c,
            }} if order.environment is not None else {}),
            "normas": list(order.standards),
            "grupos": [
                {"id": g.group_id, "nombre": g.name, "tags": list(g.tags)}
                for g in order.groups
            ],
            "vistas": list(order.views),
        })
    return data


def order_digest(order: OrderSpec) -> str:
    canonical = json.dumps(order_to_dict(order), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Issue:
    code: IssueCode
    message: str
    blocking: bool = True
    subject: str | None = None  # etiqueta o referencia afectada


@dataclass(frozen=True)
class BomLine:
    manufacturer: str
    reference: str
    quantity: int
    tags: tuple[str, ...]
    resolved: bool


@dataclass
class OrderReport:
    issues: list[Issue] = field(default_factory=list)
    bom: list[BomLine] = field(default_factory=list)

    @property
    def blocking(self) -> list[Issue]:
        return [i for i in self.issues if i.blocking]

    @property
    def ok(self) -> bool:
        """Listo para colocación: sin incidencias bloqueantes (no implica aptitud de fabricación)."""
        return not self.blocking

    def by_code(self, code: IssueCode) -> list[Issue]:
        return [i for i in self.issues if i.code is code]


class AssetInfo(Protocol):
    manufacturer: str | None
    auto_insert: bool
    width_mm: float | None
    height_mm: float | None


Resolver = Callable[[str, str], AssetInfo | None]


def _validate_extended(
    order: OrderSpec, plate: tuple[float, float] | None, tagged: set[str], add: Callable[[Issue], None]
) -> None:
    if order.door_width is None and order.door_height is None:
        door = None
    elif order.door_width is None or order.door_height is None:
        add(Issue(IssueCode.MISSING_FIELD, "la puerta necesita ancho y alto, no solo uno", subject="door"))
        door = None
    elif (not _safe_isfinite(order.door_width) or not _safe_isfinite(order.door_height)
            or order.door_width <= 0 or order.door_height <= 0):
        add(Issue(IssueCode.INVALID_DIMENSIONS, "la puerta debe tener dimensiones finitas y positivas", subject="door"))
        door = None
    else:
        door = (order.door_width, order.door_height)
        if plate is not None and (door[0] > plate[0] + 1e-9 or door[1] > plate[1] + 1e-9):
            add(Issue(IssueCode.INVALID_MOUNTING, "la puerta no cabe en la placa útil", subject="door"))

    rail_ids: set[str] = set()
    for rail in order.rails:
        sub = rail.rail_id or "carril"
        rail_vals = (rail.y_mm, rail.x_start_mm, rail.x_end_mm, rail.band_height_mm)
        if not all(_safe_isfinite(v) for v in rail_vals):
            add(Issue(IssueCode.INVALID_MOUNTING, f"carril {sub!r} con geometría no finita", subject=sub))
            continue
        if not _ID_RE.match(rail.rail_id or ""):
            add(Issue(IssueCode.INVALID_MOUNTING, f"id de carril inválido {rail.rail_id!r}", subject=sub))
        if rail.rail_id in rail_ids:
            add(Issue(IssueCode.DUPLICATE_RAIL, f"carril repetido {rail.rail_id!r}", subject=sub))
        rail_ids.add(rail.rail_id)
        if rail.band_height_mm <= 0:
            add(Issue(IssueCode.INVALID_MOUNTING, "la banda del carril debe ser positiva", subject=sub))
        if rail.x_start_mm >= rail.x_end_mm:
            add(Issue(IssueCode.INVALID_MOUNTING, "el carril debe empezar antes de terminar", subject=sub))
        if plate is not None and (
            rail.x_start_mm < 0 or rail.x_end_mm > plate[0] or rail.y_mm < 0 or rail.y_mm > plate[1]
        ):
            add(Issue(IssueCode.INVALID_MOUNTING, "el carril queda fuera de la placa útil", subject=sub))

    tramos: set[int] = set()
    for channel in order.channels:
        sub = f"canaleta {channel.tramo}"
        chan_vals = (channel.length_mm, channel.width_mm, channel.x0, channel.y0, channel.x1, channel.y1)
        if not all(_safe_isfinite(v) for v in chan_vals):
            add(Issue(IssueCode.INVALID_MOUNTING, f"canaleta {sub!r} con geometría no finita", subject=sub))
            continue
        if channel.tramo in tramos:
            add(Issue(IssueCode.DUPLICATE_CHANNEL, f"tramo de canaleta repetido {channel.tramo}", subject=sub))
        tramos.add(channel.tramo)
        if channel.width_mm <= 0 or channel.length_mm <= 0:
            add(Issue(IssueCode.INVALID_MOUNTING, "la canaleta debe tener longitud y ancho positivos", subject=sub))
        dx, dy = abs(channel.x1 - channel.x0), abs(channel.y1 - channel.y0)
        if not math.isclose(channel.length_mm, max(dx, dy), abs_tol=1e-6):
            add(Issue(IssueCode.INVALID_MOUNTING, "la longitud no coincide con las coordenadas", subject=sub))
        expected = "horizontal" if dx >= dy else "vertical"
        if channel.orientation != expected:
            add(Issue(IssueCode.INVALID_MOUNTING, f"la orientación declarada no coincide con {expected}", subject=sub))
        if plate is not None and (
            min(channel.x0, channel.x1) < 0 or max(channel.x0, channel.x1) > plate[0]
            or min(channel.y0, channel.y1) < 0 or max(channel.y0, channel.y1) > plate[1]
        ):
            add(Issue(IssueCode.INVALID_MOUNTING, "la canaleta queda fuera de la placa útil", subject=sub))

    hole_labels: set[str] = set()
    for hole in order.door_holes:
        sub = hole.label or "taladro"
        if not _TAG_RE.match(hole.label or ""):
            add(Issue(IssueCode.INVALID_MOUNTING, f"etiqueta de taladro inválida {hole.label!r}", subject=sub))
        if hole.label in hole_labels:
            add(Issue(IssueCode.DUPLICATE_DOOR_HOLE, f"taladro repetido {hole.label!r}", subject=sub))
        hole_labels.add(hole.label)
        if hole.diameter_mm <= 0:
            add(Issue(IssueCode.INVALID_MOUNTING, "el diámetro del taladro debe ser positivo", subject=sub))
        if door is None:
            add(Issue(IssueCode.MISSING_FIELD, "hay taladros de puerta sin dimensiones de puerta", subject=sub))
            continue
        r = hole.diameter_mm / 2.0
        if not (0 <= hole.x_mm - r and hole.x_mm + r <= door[0] and 0 <= hole.y_mm - r and hole.y_mm + r <= door[1]):
            add(Issue(IssueCode.INVALID_MOUNTING, "el taladro queda fuera de la puerta", subject=sub))

    env = order.environment
    if env is not None:
        if not env.ip and not env.ik and env.temperature_max_c is None:
            add(Issue(IssueCode.MISSING_FIELD, "ambiente declarado sin IP, IK ni temperatura", subject="ambiente"))
        if env.ip and not _IP_RE.match(env.ip):
            add(Issue(IssueCode.INVALID_ENVIRONMENT, f"grado IP inválido {env.ip!r}", subject="ambiente"))
        if env.ik and not _IK_RE.match(env.ik):
            add(Issue(IssueCode.INVALID_ENVIRONMENT, f"grado IK inválido {env.ik!r}", subject="ambiente"))
        if env.temperature_max_c is not None and not -60 <= env.temperature_max_c <= 200:
            add(Issue(IssueCode.INVALID_ENVIRONMENT, "temperatura máxima fuera del rango admitido", subject="ambiente"))

    standards: set[str] = set()
    for standard in order.standards:
        if not standard.strip() or len(standard) > 64 or any(c < " " for c in standard):
            add(Issue(IssueCode.INVALID_RESOURCE, f"norma inválida {standard!r}", subject="normas"))
        if standard in standards:
            add(Issue(IssueCode.DUPLICATE_STANDARD, f"norma repetida {standard!r}", subject="normas"))
        standards.add(standard)

    group_ids: set[str] = set()
    grouped: set[str] = set()
    for group in order.groups:
        sub = group.group_id or "grupo"
        if not _ID_RE.match(group.group_id or ""):
            add(Issue(IssueCode.INVALID_RESOURCE, f"id de grupo inválido {group.group_id!r}", subject=sub))
        if group.group_id in group_ids:
            add(Issue(IssueCode.DUPLICATE_GROUP, f"grupo repetido {group.group_id!r}", subject=sub))
        group_ids.add(group.group_id)
        if not group.name or not group.tags:
            add(Issue(IssueCode.MISSING_FIELD, "el grupo necesita nombre y etiquetas", subject=sub))
        for tag in group.tags:
            if tag not in tagged:
                add(Issue(IssueCode.UNKNOWN_GROUP_TAG, f"el grupo {group.group_id!r} cita el TAG inexistente {tag!r}", subject=tag))
            if tag in grouped:
                add(Issue(IssueCode.INVALID_RESOURCE, f"el TAG {tag!r} está en más de un grupo", subject=tag))
            grouped.add(tag)

    seen_views: set[str] = set()
    for view in order.views:
        if view not in VIEW_KINDS:
            add(Issue(IssueCode.INVALID_VIEW, f"vista no admitida {view!r}", subject="vistas"))
        if view in seen_views:
            add(Issue(IssueCode.INVALID_VIEW, f"vista repetida {view!r}", subject="vistas"))
        seen_views.add(view)


def validate_order(order: OrderSpec, resolve: Resolver) -> OrderReport:
    report = OrderReport()
    add = report.issues.append

    if order.contract_version not in SUPPORTED_CONTRACT_VERSIONS:
        add(Issue(IssueCode.UNSUPPORTED_CONTRACT_VERSION,
                  f"versión de contrato no soportada: {order.contract_version!r}", subject="contract_version"))
    for name in ("project_id", "revision", "profile_version", "enclosure_reference"):
        if not getattr(order, name):
            add(Issue(IssueCode.MISSING_FIELD, f"falta {name}", subject=name))
    plate_area: float | None = None
    plate: tuple[float, float] | None = None
    # La placa útil debe tener dimensiones finitas y positivas, incluso cuando
    # el encargo se construye directamente (sin pasar por order_from_dict).
    if not _safe_isfinite(order.plate_width) or not _safe_isfinite(order.plate_height):
        add(Issue(IssueCode.INVALID_DIMENSIONS, "la placa útil debe tener dimensiones finitas", subject="plate"))
    try:
        factor = factor_to_mm(order.units)
    except CadError:
        add(Issue(IssueCode.INVALID_UNITS, f"unidades no soportadas: {order.units!r}", subject="units"))
    else:
        if order.plate_width <= 0 or order.plate_height <= 0:
            add(Issue(IssueCode.INVALID_DIMENSIONS, "la placa útil debe tener dimensiones positivas", subject="plate"))
        else:
            try:
                width, height = order.plate_width * factor, order.plate_height * factor
            except OverflowError:
                add(Issue(IssueCode.INVALID_DIMENSIONS, "la placa útil produce dimensiones no finitas al normalizar", subject="plate"))
                width, height = None, None
            if width is None or not _safe_isfinite(width) or not _safe_isfinite(height):
                add(Issue(IssueCode.INVALID_DIMENSIONS, "la placa útil produce dimensiones no finitas al normalizar", subject="plate"))
            else:
                try:
                    plate_area = width * height
                except OverflowError:
                    plate_area = None
                if plate_area is not None and not _safe_isfinite(plate_area):
                    add(Issue(IssueCode.INVALID_DIMENSIONS, "la placa útil produce área no finita", subject="plate"))
                    plate_area = None
                elif plate_area is not None:
                    plate = (width, height)
    if not order.components:
        add(Issue(IssueCode.MISSING_FIELD, "el encargo no tiene componentes", subject="components"))

    seen: dict[str, str] = {}
    for comp in order.components:
        label = f"{comp.manufacturer}/{comp.reference}"
        if comp.component_type not in COMPONENT_TYPES:
            add(Issue(IssueCode.INVALID_COMPONENT_TYPE,
                      f"tipo de componente no admitido {comp.component_type!r}", subject=label))
        for key in comp.attributes:
            if not _ATTR_RE.match(key):
                add(Issue(IssueCode.INVALID_ATTRIBUTE, f"atributo inválido {key!r}", subject=label))

    terminal_ids: set[str] = set()
    for terminal in order.terminals:
        if not terminal.terminal_id or not terminal.component_tag:
            add(Issue(IssueCode.MISSING_FIELD, "extremo sin id o sin TAG de componente", subject=terminal.terminal_id or "terminal"))
        if terminal.terminal_id in terminal_ids:
            add(Issue(IssueCode.DUPLICATE_TERMINAL, f"extremo repetido {terminal.terminal_id!r}", subject=terminal.terminal_id))
        terminal_ids.add(terminal.terminal_id)
    connection_ids: set[str] = set()
    for connection in order.connections:
        if not connection.connection_id or not connection.from_terminal or not connection.to_terminal:
            add(Issue(IssueCode.MISSING_FIELD, "conexión sin id, origen o destino", subject=connection.connection_id or "conexion"))
        if connection.connection_id in connection_ids:
            add(Issue(IssueCode.DUPLICATE_CONNECTION, f"conexión repetida {connection.connection_id!r}", subject=connection.connection_id))
        connection_ids.add(connection.connection_id)
        if connection.from_terminal == connection.to_terminal and connection.from_terminal:
            add(Issue(IssueCode.INVALID_CONNECTION, "una conexión no puede unir un extremo consigo mismo", subject=connection.connection_id))
        if connection.conductor_mm2 is not None and (not _safe_isfinite(connection.conductor_mm2) or connection.conductor_mm2 <= 0):
            add(Issue(IssueCode.INVALID_CONNECTION, "la sección del conductor debe ser positiva", subject=connection.connection_id))
    resource_ids: set[str] = set()
    for resource in order.resources:
        if not resource.resource_id or not resource.kind or not resource.reference:
            add(Issue(IssueCode.MISSING_FIELD, "recurso sin id, tipo o referencia", subject=resource.resource_id or "recurso"))
        if resource.resource_id in resource_ids:
            add(Issue(IssueCode.DUPLICATE_RESOURCE, f"recurso repetido {resource.resource_id!r}", subject=resource.resource_id))
        resource_ids.add(resource.resource_id)
        if resource.sha256 is not None and not _SHA_RE.match(resource.sha256):
            add(Issue(IssueCode.INVALID_RESOURCE, "el hash del recurso no es SHA-256 en minúsculas", subject=resource.resource_id))
    total_area = 0.0
    area_complete = True
    for comp in order.components:
        label = f"{comp.manufacturer}/{comp.reference}"
        if not comp.manufacturer or not comp.reference:
            add(Issue(IssueCode.MISSING_FIELD, "componente sin fabricante o referencia", subject=label))
        if comp.quantity < 1:
            add(Issue(IssueCode.MISSING_FIELD, "componente sin etiquetas: cantidad 0", subject=label))
        for tag in comp.tags:
            if not _TAG_RE.match(tag or ""):
                add(Issue(IssueCode.INVALID_TAG, f"etiqueta inválida {tag!r}", subject=label))
            elif tag in seen:
                add(Issue(IssueCode.DUPLICATE_TAG, f"etiqueta repetida {tag!r} (ya usada por {seen[tag]})", subject=tag))
            else:
                seen[tag] = label

        info = resolve(comp.manufacturer, comp.reference) if comp.manufacturer and comp.reference else None
        resolved = info is not None
        if info is None:
            if comp.manufacturer and comp.reference:
                add(Issue(IssueCode.UNKNOWN_REFERENCE, "referencia inexistente en el catálogo local; pedir corrección", subject=label))
            area_complete = False
        else:
            if (info.manufacturer or "").casefold() != comp.manufacturer.casefold():
                add(Issue(IssueCode.MANUFACTURER_MISMATCH, f"el catálogo la asocia a {info.manufacturer!r}", subject=label))
            if not info.auto_insert:
                add(Issue(IssueCode.BLOCK_NOT_APPROVED, "bloque no homologado para inserción automática", subject=label))
            if (not _safe_isfinite(info.width_mm) or not _safe_isfinite(info.height_mm)
                    or info.width_mm <= 0 or info.height_mm <= 0):
                add(Issue(IssueCode.MISSING_DIMENSIONS, "faltan las medidas de la huella", subject=label))
                area_complete = False
            else:
                huella = info.width_mm * info.height_mm
                if not _safe_isfinite(huella):
                    add(Issue(IssueCode.INVALID_DIMENSIONS, "la huella del componente produce área no finita", subject=label))
                    area_complete = False
                else:
                    total_area += huella * max(comp.quantity, 0)
                    if not _safe_isfinite(total_area):
                        add(Issue(IssueCode.INVALID_DIMENSIONS, "la suma de huellas produce área no finita", subject=label))
                        area_complete = False
                    elif plate is not None and min(info.width_mm, info.height_mm) > min(plate) or (
                        plate is not None and max(info.width_mm, info.height_mm) > max(plate)
                    ):
                        add(Issue(IssueCode.COMPONENT_TOO_LARGE, "la huella no cabe en la placa útil ni girada", subject=label))
        report.bom.append(BomLine(comp.manufacturer, comp.reference, comp.quantity, comp.tags, resolved))

    for terminal in order.terminals:
        if terminal.component_tag and terminal.component_tag not in seen:
            add(Issue(IssueCode.UNKNOWN_TERMINAL,
                      f"el extremo {terminal.terminal_id!r} referencia el TAG inexistente {terminal.component_tag!r}",
                      subject=terminal.terminal_id))
    for connection in order.connections:
        for endpoint in (connection.from_terminal, connection.to_terminal):
            if endpoint and endpoint not in terminal_ids:
                add(Issue(IssueCode.UNKNOWN_TERMINAL,
                          f"la conexión {connection.connection_id!r} referencia el extremo inexistente {endpoint!r}",
                          subject=connection.connection_id))
    if plate_area is not None and area_complete and total_area > plate_area:
        add(
            Issue(
                IssueCode.AREA_EXCEEDED,
                f"la suma de huellas ({total_area:.0f} mm²) supera la placa útil ({plate_area:.0f} mm²); "
                "condición necesaria, no suficiente: no se omite ningún componente",
            )
        )
    if order.contract_version == "1.1":
        _validate_extended(order, plate, set(seen), add)
    return report


__all__ = [
    "CURRENT_CONTRACT_VERSION",
    "SUPPORTED_CONTRACT_VERSIONS",
    "Channel",
    "Component",
    "Connection",
    "DoorHole",
    "Environment",
    "Group",
    "Issue",
    "IssueCode",
    "MigratedOrder",
    "MigrationReport",
    "OrderReport",
    "OrderSpec",
    "Rail",
    "Resource",
    "Terminal",
    "component_from_dict",
    "connection_from_dict",
    "migrate_order",
    "migrate_order_dict",
    "order_digest",
    "order_from_dict",
    "order_to_dict",
    "validate_order",
]
