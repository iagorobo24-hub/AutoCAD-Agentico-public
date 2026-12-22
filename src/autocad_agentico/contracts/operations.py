"""Operaciones tipadas y plan (ADR-003). El modelo nunca ejecuta código.

Un plan es datos validados: cada operación tiene un tipo cerrado y
parámetros acotados. Textos, atributos y nombres se tratan como datos;
los nombres de capa/bloque y los textos se restringen para que no
puedan alterar el script generado por un backend.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass, field, replace
from typing import Any, ClassVar

from autocad_agentico.contracts.errors import CadError, CadErrorCode
from autocad_agentico.contracts.units import INTERNAL_UNITS, factor_to_mm

MAX_OPS = 2000
MAX_TEXT = 500
PDF_DEVICES = frozenset({"DWG To PDF.pc3", "AutoCAD PDF (General Documentation).pc3"})
PDF_STYLES = frozenset({"monochrome.ctb", "Grayscale.ctb"})
PDF_SCALES = frozenset({"1:1", "1:2"})
PDF_FULL_BLEED_MEDIA = frozenset({"ISO_full_bleed_A3_(420.00_x_297.00_MM)", "ISO_full_bleed_A4_(297.00_x_210.00_MM)"})
_NAME_RE = re.compile(r"^[A-Za-z0-9_\-]{1,64}$")
_BLOCK_RE = re.compile(r"^[A-Za-z0-9_\-]{1,255}$")  # nombres canónicos CAD_... (vault/naming.py)
_HANDLE_RE = re.compile(r"^[0-9A-Fa-f]{1,16}$")
_SHA_RE = re.compile(r"^[0-9a-f]{64}$")
_UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")

Point = tuple[float, float]


def _fail(message: str) -> CadError:
    return CadError(CadErrorCode.VALIDATION_FAILED, message)


def _safe_isfinite(value: object) -> bool:
    """True si `value` es un número finito (int/float, no booleano), sin OverflowError."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _check_name(kind: str, value: str) -> None:
    if not isinstance(value, str) or not _NAME_RE.match(value):
        raise _fail(f"{kind} inválido {value!r}: solo letras, dígitos, '_' y '-' (máx. 64)")


def _check_block_name(value: str) -> None:
    if not isinstance(value, str) or not _BLOCK_RE.match(value):
        raise _fail(f"bloque inválido {value!r}: solo letras, dígitos, '_' y '-' (máx. 255)")


def _check_point(name: str, point: Any) -> Point:
    if isinstance(point, str) or not isinstance(point, (list, tuple)):
        raise _fail(f"{name} debe ser un par (x, y) numérico")
    try:
        x, y = point
        if isinstance(x, bool) or isinstance(y, bool):
            raise _fail(f"{name} debe ser un par (x, y) numérico")
        x, y = float(x), float(y)
    except (TypeError, ValueError, OverflowError):
        raise _fail(f"{name} debe ser un par (x, y) numérico") from None
    if not (_safe_isfinite(x) and _safe_isfinite(y)):
        raise _fail(f"{name} contiene valores no finitos")
    return (x, y)


def _check_text(name: str, value: str) -> str:
    if not isinstance(value, str) or not value:
        raise _fail(f"{name} debe ser texto no vacío")
    if len(value) > MAX_TEXT:
        raise _fail(f"{name} excede {MAX_TEXT} caracteres")
    if any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise _fail(f"{name} contiene caracteres de control")
    return value


def _valid_uuid(value):
    return isinstance(value, str) and value == value.lower() and bool(_UUID_RE.fullmatch(value))


def _check_identity(uid, role, logical):
    if not uid:
        if role or logical:
            raise _fail("identidad grafica obligatoria")
        return
    if not _valid_uuid(uid) or not isinstance(role, str) or not role or len(role.encode("utf-8")) > 255:
        raise _fail("identidad grafica invalida")
    _check_text("rol", role)
    if any(not _valid_uuid(v) for v in logical) or len({uid, *logical}) != 1 + len(logical):
        raise _fail("identidad logica invalida")


def _jsonable(value: Any) -> Any:
    if isinstance(value, tuple):
        return [_jsonable(v) for v in value]
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    return value


def _canonical(value: Any) -> Any:
    """Números enteros y reales equivalentes (0 y 0.0) dan la misma huella."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        try:
            return float(value)
        except OverflowError:
            raise _fail("número demasiado grande para representar")
    if isinstance(value, (list, tuple)):
        return [_canonical(v) for v in value]
    if isinstance(value, dict):
        return {k: _canonical(v) for k, v in value.items()}
    return value


@dataclass(frozen=True)
class Operation:
    kind: ClassVar[str] = ""
    # Capacidades que exige el backend (nombres de CadCapabilities).
    requires: ClassVar[tuple[str, ...]] = ("edit_copy",)

    def validate(self) -> None:  # pragma: no cover - abstracto
        raise NotImplementedError

    def scaled(self, factor: float) -> Operation:
        """Devuelve la operación con la geometría multiplicada por `factor`."""
        return self

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {"kind": self.kind}
        for key, value in self.__dict__.items():
            if self.kind == "add_text" and key in {"graphic_uuid", "role", "style", "rotation_deg", "alignment"} and value in ("", 0.0, "LEFT"):
                continue
            if self.kind in {"insert_block", "insert_drawing_block"} and key == "attribute_uuids" and not value:
                continue
            if self.kind == "delete_entity" and key != "handle" and not value:
                continue
            if self.kind == "set_viewport_frame" and ((key == "viewport_handle" and value == "") or (key == "locked" and value is None)):
                continue
            if self.kind == "set_page_setup" and key == "plot_offset" and value is None:
                continue
            data[key] = _jsonable(value)
        return data


@dataclass(frozen=True)
class CreateLayer(Operation):
    kind: ClassVar[str] = "create_layer"
    name: str = ""
    color: int = 7

    def validate(self) -> None:
        _check_name("nombre de capa", self.name)
        if not isinstance(self.color, int) or isinstance(self.color, bool) or not 1 <= self.color <= 255:
            raise _fail("color de capa debe ser un entero 1..255")


@dataclass(frozen=True)
class AddPolyline(Operation):
    kind: ClassVar[str] = "add_polyline"
    layer: str = ""
    points: tuple[Point, ...] = ()
    closed: bool = False

    def validate(self) -> None:
        _check_name("capa", self.layer)
        if len(self.points) < 2:
            raise _fail("una polilínea necesita al menos 2 puntos")
        if self.closed and len(self.points) < 3:
            raise _fail("una polilínea cerrada necesita al menos 3 puntos")
        for point in self.points:
            _check_point("punto", point)

    def scaled(self, factor: float) -> AddPolyline:
        try:
            return AddPolyline(self.layer, tuple((x * factor, y * factor) for x, y in self.points), self.closed)
        except OverflowError:
            raise _fail("normalización a mm produce geometría no finita")


@dataclass(frozen=True)
class AddText(Operation):
    kind: ClassVar[str] = "add_text"
    layer: str = ""
    position: Point = (0.0, 0.0)
    height: float = 2.5
    text: str = ""
    graphic_uuid: str = ""
    role: str = ""
    style: str = ""
    rotation_deg: float = 0.0
    alignment: str = "LEFT"

    def validate(self) -> None:
        _check_identity(self.graphic_uuid, self.role, ())
        if self.style:
            _check_name("estilo", self.style)
        if self.alignment not in {"LEFT", "MIDDLE_LEFT"} or not _safe_isfinite(self.rotation_deg):
            raise _fail("alineacion/rotacion TEXT no soportada")
        if (self.style or self.rotation_deg or self.alignment != "LEFT") and not self.graphic_uuid:
            raise _fail("geometria TEXT extendida exige identidad")
        _check_name("capa", self.layer)
        _check_point("posición", self.position)
        if not _safe_isfinite(self.height) or self.height <= 0:
            raise _fail("la altura de texto debe ser positiva")
        _check_text("texto", self.text)

    def scaled(self, factor: float) -> AddText:
        x, y = self.position
        try:
            return replace(self, position=(x * factor, y * factor), height=self.height * factor)
        except OverflowError:
            raise _fail("normalización a mm produce geometría no finita")


@dataclass(frozen=True)
class InsertBlock(Operation):
    kind: ClassVar[str] = "insert_block"
    requires: ClassVar[tuple[str, ...]] = ("edit_copy", "blocks")
    layer: str = ""
    block_name: str = ""
    position: Point = (0.0, 0.0)
    rotation_deg: float = 0.0
    scale: float = 1.0
    attributes: tuple[tuple[str, str], ...] = ()  # (etiqueta, valor): los valores son datos
    provenance_tag: str = ""  # TAG al que pertenece esta inserción; debe coincidir con el atributo TAG
    graphic_uuid: str = ""  # UUID de identidad gráfica de la entidad creada
    role: str = ""  # rol de la entidad (p.ej. "insert:ESQ_SIMBOLO")
    logical_uuids: tuple[str, ...] = ()  # UUIDs lógicos asociados a esta entidad

    attribute_uuids: tuple[tuple[str, str], ...] = ()

    def validate(self) -> None:
        _check_identity(self.graphic_uuid, self.role, self.logical_uuids)
        if self.attribute_uuids or self.graphic_uuid:
            if not self.graphic_uuid or self.provenance_tag:
                raise _fail("identidad de alta incompatible")
            if len(dict(self.attribute_uuids)) != len(self.attribute_uuids) or set(dict(self.attribute_uuids)) != set(dict(self.attributes)):
                raise _fail("identidad requerida por cada atributo")
            ids = (self.graphic_uuid, *self.logical_uuids, *(u for _, u in self.attribute_uuids))
            if len(set(ids)) != len(ids) or any(not _valid_uuid(u) for u in ids):
                raise _fail("UUID duplicado o invalido")
        _check_name("capa", self.layer)
        _check_block_name(self.block_name)
        _check_point("posición", self.position)
        if not _safe_isfinite(self.rotation_deg):
            raise _fail("rotación no finita")
        if not _safe_isfinite(self.scale) or self.scale <= 0:
            raise _fail("la escala debe ser positiva")
        if self.graphic_uuid and not _UUID_RE.fullmatch(self.graphic_uuid):
            raise _fail("graphic_uuid debe ser un UUID válido")
        if self.role and not _check_text("rol", self.role):
            raise _fail("rol no válido")
        for luuid in self.logical_uuids:
            if not _UUID_RE.fullmatch(luuid):
                raise _fail(f"UUID lógico no válido: {luuid}")
        atributos: dict[str, str] = {}
        for tag, value in self.attributes:
            _check_name("etiqueta de atributo", tag)
            if value != "":
                _check_text(f"valor del atributo {tag}", value)
            if tag in atributos:
                raise _fail(f"etiqueta de atributo repetida: {tag}")
            atributos[tag] = value
        if self.provenance_tag:
            _check_name("procedencia XDATA", self.provenance_tag)
            if atributos.get("TAG") != self.provenance_tag:
                raise _fail(
                    "procedencia XDATA: el TAG de origen no coincide con el atributo TAG del bloque"
                )

    def scaled(self, factor: float) -> InsertBlock:
        # Los bloques aprobados están definidos en mm: solo se mueve la posición.
        x, y = self.position
        try:
            return replace(self, position=(x * factor, y * factor))
        except OverflowError:
            raise _fail("normalización a mm produce geometría no finita")


@dataclass(frozen=True)
class AddDimension(Operation):
    kind: ClassVar[str] = "add_dimension"
    requires: ClassVar[tuple[str, ...]] = ("edit_copy", "dimensions")
    layer: str = ""
    p1: Point = (0.0, 0.0)
    p2: Point = (0.0, 0.0)
    offset: float = 10.0  # distancia de la línea de cota respecto a p1
    orientation: str = "horizontal"
    text_height: float = 2.5  # altura del texto de cota; flechas y extensiones se derivan de ella

    @property
    def arrow_size(self) -> float:
        return self.text_height

    @property
    def extension_gap(self) -> float:
        return self.text_height * 0.5

    def validate(self) -> None:
        _check_name("capa", self.layer)
        _check_point("p1", self.p1)
        _check_point("p2", self.p2)
        if self.orientation not in {"horizontal", "vertical"}:
            raise _fail("orientación de cota: 'horizontal' o 'vertical'")
        if not _safe_isfinite(self.offset):
            raise _fail("offset de cota no finito")
        if not (_safe_isfinite(self.text_height) and 0.5 <= self.text_height <= 100):
            raise _fail("la altura del texto de cota debe estar entre 0.5 y 100")
        if self.expected_measurement <= 0:
            raise _fail("la cota tiene longitud cero en su orientación")

    def scaled(self, factor: float) -> AddDimension:
        try:
            return AddDimension(
                self.layer,
                (self.p1[0] * factor, self.p1[1] * factor),
                (self.p2[0] * factor, self.p2[1] * factor),
                self.offset * factor,
                self.orientation,
                self.text_height * factor,
            )
        except OverflowError:
            raise _fail("normalización a mm produce geometría no finita")

    @property
    def expected_measurement(self) -> float:
        if self.orientation == "horizontal":
            return abs(self.p2[0] - self.p1[0])
        return abs(self.p2[1] - self.p1[1])


@dataclass(frozen=True)
class MoveBlock(Operation):
    """Mueve el INSERT existente conservando su handle y atributos."""

    kind: ClassVar[str] = "move_block"
    requires: ClassVar[tuple[str, ...]] = ("edit_copy", "blocks")
    handle: str = ""
    block_name: str = ""
    source: Point = (0.0, 0.0)
    target: Point = (0.0, 0.0)

    def validate(self) -> None:
        if not isinstance(self.handle, str) or not _HANDLE_RE.fullmatch(self.handle):
            raise _fail("handle inválido en movimiento")
        _check_block_name(self.block_name)
        _check_point("origen", self.source)
        _check_point("destino", self.target)
        if self.source == self.target:
            raise _fail("movimiento sin desplazamiento")

    def scaled(self, factor: float) -> MoveBlock:
        try:
            return MoveBlock(
                self.handle, self.block_name,
                (self.source[0] * factor, self.source[1] * factor),
                (self.target[0] * factor, self.target[1] * factor),
            )
        except OverflowError:
            raise _fail("normalización a mm produce geometría no finita")


@dataclass(frozen=True)
class CopyBlock(Operation):
    """Copia un INSERT existente preservando su handle original y creando uno nuevo."""

    kind: ClassVar[str] = "copy_block"
    requires: ClassVar[tuple[str, ...]] = ("edit_copy", "blocks")
    handle: str = ""
    block_name: str = ""
    layer: str = ""
    source: Point = (0.0, 0.0)
    target: Point = (0.0, 0.0)

    def validate(self) -> None:
        if not isinstance(self.handle, str) or not _HANDLE_RE.fullmatch(self.handle):
            raise _fail("handle inválido en copia")
        _check_block_name(self.block_name)
        if self.layer:
            _check_name("capa", self.layer)
        _check_point("origen", self.source)
        _check_point("destino", self.target)
        if self.source == self.target:
            raise _fail("copia sin desplazamiento")

    def scaled(self, factor: float) -> CopyBlock:
        try:
            return CopyBlock(
                self.handle, self.block_name, self.layer,
                (self.source[0] * factor, self.source[1] * factor),
                (self.target[0] * factor, self.target[1] * factor),
            )
        except OverflowError:
            raise _fail("normalización a mm produce geometría no finita")


@dataclass(frozen=True)
class RotateBlock(Operation):
    """Rota un INSERT existente alrededor de su punto de inserción."""

    kind: ClassVar[str] = "rotate_block"
    requires: ClassVar[tuple[str, ...]] = ("edit_copy", "blocks")
    handle: str = ""
    block_name: str = ""
    angle_deg: float = 0.0

    def validate(self) -> None:
        if not isinstance(self.handle, str) or not _HANDLE_RE.fullmatch(self.handle):
            raise _fail("handle inválido en rotación")
        _check_block_name(self.block_name)
        if not _safe_isfinite(self.angle_deg):
            raise _fail("ángulo de rotación no finito")


@dataclass(frozen=True)
class ModifyText(Operation):
    """Modifica un entidad TEXT existente sin recrearla.

    Precondiciones de identidad: handle, revisión esperada y geometría
    actual deben coincidir con el documento base.
    """

    kind: ClassVar[str] = "modify_text"
    requires: ClassVar[tuple[str, ...]] = ("edit_copy", "texts")
    handle: str = ""
    text: str = ""
    height: float | None = None
    position: Point | None = None
    rotation_deg: float | None = None
    layer: str = ""

    def validate(self) -> None:
        _check_text("texto", self.text)
        if self.layer:
            _check_name("capa", self.layer)
        if not isinstance(self.handle, str) or not _HANDLE_RE.fullmatch(self.handle):
            raise _fail("handle inválido en modificación de texto")
        if not self.text:
            raise _fail("texto obligatorio en modificación de texto")
        if len(self.text) > MAX_TEXT:
            raise _fail("texto excede 500 caracteres")
        if any(ord(c) < 32 or ord(c) == 127 for c in self.text):
            raise _fail("texto contiene caracteres de control")
        if self.height is not None and (
            not _safe_isfinite(self.height) or self.height <= 0
        ):
            raise _fail("altura de texto debe ser positiva")
        if self.position is not None:
            _check_point("posición", self.position)
        if self.rotation_deg is not None and not _safe_isfinite(self.rotation_deg):
            raise _fail("rotación de texto no finita")


    def scaled(self, factor: float) -> ModifyText:
        return replace(self, height=self.height * factor if self.height is not None else None, position=tuple(v * factor for v in self.position) if self.position is not None else None)

@dataclass(frozen=True)
class ModifyMText(Operation):
    """Modifica una entidad MTEXT existente sin recrearla."""

    kind: ClassVar[str] = "modify_mtext"
    requires: ClassVar[tuple[str, ...]] = ("edit_copy", "texts")
    handle: str = ""
    text: str = ""
    height: float | None = None
    layer: str = ""

    def validate(self) -> None:
        _check_text("texto", self.text)
        if len(self.text.encode("utf-8")) > 250:
            raise _fail("MTEXT largo fuera del alcance verificado")
        if self.layer:
            _check_name("capa", self.layer)
        if not isinstance(self.handle, str) or not _HANDLE_RE.fullmatch(self.handle):
            raise _fail("handle inválido en modificación de MTEXT")
        if not self.text:
            raise _fail("texto obligatorio en modificación de MTEXT")
        if len(self.text) > MAX_TEXT:
            raise _fail("texto de MTEXT excede 500 caracteres")
        if any(ord(c) < 32 or ord(c) == 127 for c in self.text):
            raise _fail("texto de MTEXT contiene caracteres de control")
        if self.height is not None and (
            not _safe_isfinite(self.height) or self.height <= 0
        ):
            raise _fail("altura de MTEXT debe ser positiva")


    def scaled(self, factor: float) -> ModifyMText:
        return replace(self, height=self.height * factor if self.height is not None else None)

@dataclass(frozen=True)
class ModifyLine(Operation):
    """Modifica una entidad LINE existente cambiando sus extremos.

    Precondiciones de identidad: handle y geometría actual deben coincidir.
    """

    kind: ClassVar[str] = "modify_line"
    requires: ClassVar[tuple[str, ...]] = ("edit_copy", "lines")
    handle: str = ""
    layer: str = ""
    start: Point | None = None
    end: Point | None = None

    def validate(self) -> None:
        if self.layer:
            _check_name("capa", self.layer)
        if not isinstance(self.handle, str) or not _HANDLE_RE.fullmatch(self.handle):
            raise _fail("handle inválido en modificación de línea")
        if self.start is None and self.end is None:
            raise _fail("al menos un extremo debe cambiarse")
        if self.start is not None:
            _check_point("inicio", self.start)
        if self.end is not None:
            _check_point("fin", self.end)


    def scaled(self, factor: float) -> ModifyLine:
        return replace(self, start=tuple(v * factor for v in self.start) if self.start is not None else None, end=tuple(v * factor for v in self.end) if self.end is not None else None)

@dataclass(frozen=True)
class ModifyLwPolyline(Operation):
    """Modifica una entidad LWPOLYLINE existente cambiando sus vértices."""

    kind: ClassVar[str] = "modify_lwpolyline"
    requires: ClassVar[tuple[str, ...]] = ("edit_copy", "polylines")
    handle: str = ""
    layer: str = ""
    points: tuple[Point, ...] = ()
    closed: bool | None = None

    def validate(self) -> None:
        if self.layer:
            _check_name("capa", self.layer)
        if not isinstance(self.handle, str) or not _HANDLE_RE.fullmatch(self.handle):
            raise _fail("handle inválido en modificación de polilínea")
        if not self.points and self.closed is None:
            raise _fail("al menos un vértice o el estado cerrado debe cambiarse")
        if self.points:
            if len(self.points) < 2:
                raise _fail("una polilínea necesita al menos 2 puntos")
            for point in self.points:
                _check_point("vértice", point)


    def scaled(self, factor: float) -> ModifyLwPolyline:
        return replace(self, points=tuple((x * factor, y * factor) for x, y in self.points))

@dataclass(frozen=True)
class UpdateBlockAttributes(Operation):
    """Actualiza etiquetas existentes sin recrear el INSERT."""

    kind: ClassVar[str] = "update_block_attributes"
    requires: ClassVar[tuple[str, ...]] = ("edit_copy", "blocks")
    handle: str = ""
    block_name: str = ""
    expected: tuple[tuple[str, str], ...] = ()
    changes: tuple[tuple[str, str], ...] = ()

    def validate(self) -> None:
        if not isinstance(self.handle, str) or not _HANDLE_RE.fullmatch(self.handle):
            raise _fail("handle inválido en atributos")
        _check_block_name(self.block_name)
        if not self.expected or not self.changes:
            raise _fail("atributos esperados y cambios obligatorios")
        for title, entries in (("expected", self.expected), ("changes", self.changes)):
            seen: set[str] = set()
            for tag, value in entries:
                _check_name("etiqueta de atributo", tag)
                # Los valores de atributo pueden estar vacíos (legítimos en
                # atributos de tipo FAB, TAG, TEXTO, XREF, PIN1, PIN2, REF, etc.).
                # No se relaja la validación de etiquetas: longitud, caracteres
                # de control y unicidad se exigen igual que antes.
                if not isinstance(value, str):
                    raise _fail(f"{title}:{tag} debe ser texto")
                if len(value) > MAX_TEXT:
                    raise _fail(f"{title}:{tag} excede {MAX_TEXT} caracteres")
                if any(ord(c) < 32 or ord(c) == 127 for c in value):
                    raise _fail(f"{title}:{tag} contiene caracteres de control")
                if tag in seen:
                    raise _fail(f"etiqueta repetida en {title}: {tag}")
                seen.add(tag)
        originals = dict(self.expected)
        if set(dict(self.changes)) - set(originals):
            raise _fail("no se pueden inventar atributos no existentes")
        if all(originals[k] == v for k, v in self.changes):
            raise _fail("atributos sin cambios efectivos")


@dataclass(frozen=True)
class DeleteEntity(Operation):
    kind: ClassVar[str] = "delete_entity"
    handle: str = ""
    graphic_uuid: str = ""
    role: str = ""
    logical_uuids: tuple[str, ...] = ()
    attribute_uuids: tuple[tuple[str, str], ...] = ()

    def validate(self) -> None:
        _check_identity(self.graphic_uuid, self.role, self.logical_uuids)
        ids = (self.graphic_uuid, *self.logical_uuids, *(u for _, u in self.attribute_uuids))
        if self.attribute_uuids and (not self.graphic_uuid or len(dict(self.attribute_uuids)) != len(self.attribute_uuids) or len(ids) != len(set(ids)) or not all(_valid_uuid(u) for u in ids)):
            raise _fail("identidad retirada invalida")
        if not isinstance(self.handle, str) or not _HANDLE_RE.match(self.handle):
            raise _fail(f"handle inválido: {self.handle!r}")


@dataclass(frozen=True)
class InsertDrawingBlock(InsertBlock):
    """Inserción interna por digest; la ruta se resuelve fuera de los argumentos del agente."""

    kind: ClassVar[str] = "insert_drawing_block"
    requires: ClassVar[tuple[str, ...]] = ("edit_copy", "blocks", "import_blocks")
    definition_sha256: str = ""

    def validate(self) -> None:
        super().validate()
        if self.graphic_uuid:
            raise _fail("alta marcada de definicion externa no soportada")
        if not isinstance(self.definition_sha256, str) or not _SHA_RE.fullmatch(self.definition_sha256):
            raise _fail("digest de definición inválido")
        if isinstance(self.scale, bool) or self.scale != 1.0 or self.attributes:
            raise _fail("definición normalizada exige escala 1 y no admite atributos en esta versión")

    def scaled(self, factor: float) -> InsertDrawingBlock:
        from dataclasses import replace

        try:
            return replace(self, position=(self.position[0] * factor, self.position[1] * factor))
        except OverflowError:
            raise _fail("normalización a mm produce geometría no finita")


@dataclass(frozen=True)
class SetViewportFrame(Operation):
    """Fija el marco y la vista de un VIEWPORT de un layout.

    - `center`, `width` y `height` son el MARCO en espacio papel.
    - `view_center` y `view_height` son la VISTA en espacio modelo.
    - id es legado; Core Console identifica por viewport_handle, no por ID de activacion.

    La geometría NO se escala con `scaled()`: mezcla espacio papel y espacio
    modelo, y multiplicar solo una de las dos partes no significaría nada.
    """

    kind: ClassVar[str] = "set_viewport_frame"
    requires: ClassVar[tuple[str, ...]] = ("edit_copy", "layout_frames")
    layout: str = ""
    id: int = 1
    view_center: Point = (0.0, 0.0)
    view_height: float = 1.0
    width: float = 1.0
    height: float = 1.0
    center: Point = (0.0, 0.0)

    viewport_handle: str = ""
    locked: bool | None = None

    def validate(self) -> None:
        # El nombre de layout de AutoCAD admite espacios ("PLANTA GENERAL"): no
        # se puede usar `_check_name`. Se valida como texto: no vacío, sin
        # caracteres de control y acotado.
        _check_text("layout", self.layout)
        if self.viewport_handle and (not isinstance(self.viewport_handle, str) or not _HANDLE_RE.fullmatch(self.viewport_handle)):
            raise _fail("viewport_handle invalido")
        if self.locked is not None and type(self.locked) is not bool:
            raise _fail("locked debe ser booleano o null")

        if isinstance(self.id, bool) or not isinstance(self.id, int):
            raise _fail("el id de viewport debe ser un entero")
        if self.id < 1:
            raise _fail("el id de viewport debe ser >= 1")
        _check_point("view_center", self.view_center)
        _check_point("center", self.center)
        if not _safe_isfinite(self.view_height) or self.view_height <= 0:
            raise _fail("view_height debe ser positivo")
        if not _safe_isfinite(self.width) or self.width <= 0:
            raise _fail("width debe ser positivo")
        if not _safe_isfinite(self.height) or self.height <= 0:
            raise _fail("height debe ser positivo")


@dataclass(frozen=True)
class SetPageSetup(Operation):
    """Fija la configuración de página de un layout.

    Los campos opcionales valen `None` = "no tocar". Un valor presente tiene
    que ser una cadena no vacía: un dispositivo o un papel en blanco no es un
    dato, es un error de dedo que produciría una hoja vacía.
    """

    kind: ClassVar[str] = "set_page_setup"
    requires: ClassVar[tuple[str, ...]] = ("edit_copy", "page_setup")
    layout: str = ""
    dispositivo: str | None = None
    papel: str | None = None
    escala: str | None = None
    plot_rotation: int | None = None
    estilo: str | None = None
    plot_offset: Point | None = None  # physical paper millimetres

    def validate(self) -> None:
        _check_text("layout", self.layout)
        if self.plot_offset is not None:
            _check_point("plot_offset", self.plot_offset)
        for nombre, valor in (
            ("dispositivo", self.dispositivo),
            ("papel", self.papel),
            ("escala", self.escala),
            ("estilo", self.estilo),
        ):
            if valor is None:
                continue
            if not isinstance(valor, str) or not valor.strip():
                raise _fail(f"{nombre} no puede ser una cadena vacía")
            if len(valor) > MAX_TEXT:
                raise _fail(f"{nombre} excede {MAX_TEXT} caracteres")
            if any(ord(c) < 32 or ord(c) == 127 for c in valor):
                raise _fail(f"{nombre} contiene caracteres de control")
        if self.plot_rotation is not None:
            if isinstance(self.plot_rotation, bool) or not isinstance(self.plot_rotation, int):
                raise _fail("plot_rotation debe ser un entero")
            if self.plot_rotation not in (0, 90, 180, 270):
                raise _fail("plot_rotation debe ser 0, 90, 180 o 270")


def _xdata_sequence(value):
    """Strict ordered DXF pairs: absence is None, not an empty app record."""
    if value is None:
        return None
    if not isinstance(value, (list, tuple)) or not value or len(value) > 256:
        raise _fail("XDATA requiere una secuencia no vacia de hasta 256 pares o null")
    result = []
    for pair in value:
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise _fail("par XDATA invalido")
        code, data = pair
        if type(code) is not int:
            raise _fail("codigo XDATA debe ser entero")
        if code in (1000, 1003, 1005):
            if not isinstance(data, str) or len(data.encode("utf-8")) > 255 or any(ord(c) < 32 or ord(c) == 127 for c in data):
                raise _fail("texto XDATA invalido")
            if code == 1005 and not _HANDLE_RE.fullmatch(data):
                raise _fail("handle XDATA invalido")
        elif code in (1040, 1041, 1042):
            if not _safe_isfinite(data):
                raise _fail("real XDATA no finito")
            data = float(data)
        elif code in (1070, 1071):
            limit = 32768 if code == 1070 else 2147483648
            if type(data) is not int or not -limit <= data < limit:
                raise _fail("entero XDATA fuera de rango")
        elif code in (1010, 1011, 1012, 1013):
            if not isinstance(data, (list, tuple)) or len(data) != 3 or not all(_safe_isfinite(v) for v in data):
                raise _fail("vector XDATA invalido")
            data = tuple(float(v) for v in data)
        else:
            raise _fail("codigo XDATA no soportado por este contrato")
        result.append((code, data))
    return tuple(result)


@dataclass(frozen=True)
class UpdateXData(Operation):
    """CAS of one APPID; ordered typed tags, including repeated group codes.

    None means absence/removal. Old add/remove-by-code payloads are rejected.
    Persistent graphic and manufacturer provenance marks cannot be reassigned.
    """

    kind: ClassVar[str] = "update_xdata"
    requires: ClassVar[tuple[str, ...]] = ("edit_copy", "xdata")
    handle: str = ""
    appid: str = ""
    expected_xdata: tuple[tuple[int, Any], ...] | None = None
    target_xdata: tuple[tuple[int, Any], ...] | None = None

    def validate(self) -> None:
        if not isinstance(self.handle, str) or not _HANDLE_RE.fullmatch(self.handle):
            raise _fail("handle invalido en XDATA")
        _check_name("APPID", self.appid)
        if self.appid != self.appid.upper() or len(self.appid) > 31:
            raise _fail("APPID debe ser canonico y de hasta 31 caracteres")
        if self.appid in {"AGCAD_ESQ_GRAPH", "AGCAD_CAD"}:
            raise _fail("identidad grafica/procedencia no reasignable")
        expected, target = _xdata_sequence(self.expected_xdata), _xdata_sequence(self.target_xdata)
        if expected == target:
            raise _fail("XDATA sin cambio efectivo")
        if self.appid == "AGCAD_PANEL_ID":
            # V1 supports issuance only; retirement/rebinding requires a new
            # domain transaction, never a generic XDATA overwrite.
            from autocad_agentico.contracts.panel_identity import validate_stamp

            if expected is not None or target is None:
                raise _fail("identidad fisica no reasignable")
            validate_stamp(target)
        if self.appid == "AGCAD_ESQ_ID":
            for tags in (expected, target):
                if tags and (any(code != 1000 or not _UUID_RE.fullmatch(v) or v != v.lower()
                                 for code, v in tags) or len(set(tags)) != len(tags)):
                    raise _fail("identidad logica invalida")


OPERATION_TYPES: dict[str, type[Operation]] = {
    cls.kind: cls for cls in (
        CreateLayer, AddPolyline, AddText, InsertBlock, InsertDrawingBlock, AddDimension,
        MoveBlock, CopyBlock, RotateBlock, ModifyText, ModifyMText, ModifyLine,
        ModifyLwPolyline, UpdateBlockAttributes, UpdateXData, DeleteEntity,
        SetViewportFrame, SetPageSetup,
    )
}


def operation_from_dict(data: dict[str, Any]) -> Operation:
    """Construye una operación desde JSON; rechaza tipos y campos desconocidos."""
    if not isinstance(data, dict) or "kind" not in data:
        raise _fail("operación sin 'kind'")
    kind = data["kind"]
    if not isinstance(kind, str):
        raise _fail(f"tipo de operación no permitido: {kind!r}")
    cls = OPERATION_TYPES.get(kind)
    if cls is None:
        raise _fail(f"tipo de operación no permitido: {kind!r}")
    fields = {k: v for k, v in data.items() if k != "kind"}
    unknown = set(fields) - set(cls.__dataclass_fields__)
    if unknown:
        raise _fail(f"campos no permitidos en {cls.kind}: {sorted(unknown)}")
    if "points" in fields:
        try:
            fields["points"] = tuple(_check_point("punto", p) for p in fields["points"])
        except TypeError:
            raise _fail("points debe ser una lista de pares [x, y]") from None
    for key in ("position", "p1", "p2", "source", "target", "view_center", "center", "start", "end", "plot_offset"):
        if key in fields:
            if fields[key] is None:
                continue
            try:
                fields[key] = _check_point(key, fields[key])
            except TypeError:
                raise _fail(f"{key} debe ser un par (x, y) numérico") from None
    for attr_field in ("attributes", "expected", "changes", "attribute_uuids"):
        if attr_field in fields:
            try:
                pares = []
                for par in fields[attr_field]:
                    if not isinstance(par, (list, tuple)) or len(par) != 2:
                        raise _fail(f"{attr_field} debe ser una lista de pares [etiqueta, valor]")
                    t, v = par
                    if not isinstance(t, str) or not isinstance(v, str):
                        raise _fail(f"{attr_field} debe contener pares de textos [etiqueta, valor]")
                    pares.append((t, v))
                fields[attr_field] = tuple(pares)
            except CadError:
                raise
            except (TypeError, ValueError):
                raise _fail(f"{attr_field} debe ser una lista de pares [etiqueta, valor]") from None
    if cls is UpdateXData:
        if not {"expected_xdata", "target_xdata"} <= fields.keys():
            raise _fail("XDATA requiere estado anterior y final explicitos")
        for key in ("expected_xdata", "target_xdata"):
            fields[key] = _xdata_sequence(fields[key])
    if "logical_uuids" in fields:
        try:
            fields["logical_uuids"] = tuple(str(u) for u in fields["logical_uuids"])
        except TypeError:
            raise _fail("logical_uuids debe ser una lista de UUIDs") from None
    try:
        op = cls(**fields)
    except TypeError as exc:
        raise _fail(f"parámetros inválidos en {cls.kind}: {exc}") from None
    op.validate()
    return op


@dataclass(frozen=True)
class Plan:
    """Plan estructurado: identifica documento, revisión esperada y operaciones."""

    request_id: str
    run_id: str
    document_id: str  # ruta normalizada del documento base
    expected_revision: str  # SHA-256 del documento base al planificar
    units: str
    ops: tuple[Operation, ...]
    approved_blocks: frozenset[str] = field(default_factory=frozenset)

    def validate(self) -> None:
        _check_name("request_id", self.request_id)
        _check_name("run_id", self.run_id)
        if not isinstance(self.document_id, str) or not self.document_id:
            raise _fail("document_id obligatorio")
        if not isinstance(self.expected_revision, str) or not _SHA_RE.match(self.expected_revision or ""):
            raise _fail("expected_revision debe ser un SHA-256 hexadecimal en minúsculas")
        factor_to_mm(self.units)  # INVALID_UNITS si no es soportada
        if not self.ops:
            raise _fail("el plan no tiene operaciones")
        if len(self.ops) > MAX_OPS:
            raise _fail(f"el plan excede {MAX_OPS} operaciones")
        for op in self.ops:
            if not isinstance(op, Operation):
                raise _fail("el plan contiene algo que no es una operación tipada")
            op.validate()

    def normalized(self) -> Plan:
        """Copia con la geometría en mm (unidades internas)."""
        factor = factor_to_mm(self.units)
        result = Plan(
            self.request_id,
            self.run_id,
            self.document_id,
            self.expected_revision,
            INTERNAL_UNITS,
            tuple(op.scaled(factor) for op in self.ops),
            self.approved_blocks,
        )
        result.validate()
        return result

    def required_capabilities(self) -> set[str]:
        needed: set[str] = set()
        for op in self.ops:
            if isinstance(op, SetViewportFrame) and op.viewport_handle:
                needed.update(("edit_copy", "layout_rectangular_frame"))
            elif (isinstance(op, SetPageSetup) and op.papel in PDF_FULL_BLEED_MEDIA
                  and all(v is None for v in (op.dispositivo, op.estilo, op.escala, op.plot_offset))):
                needed.update(("edit_copy", "layout_pdf_media"))
            elif (isinstance(op, SetPageSetup) and op.plot_rotation is not None
                  and all(v is None for v in (op.dispositivo, op.papel, op.estilo, op.escala, op.plot_offset))):
                needed.update(("edit_copy", "layout_page_rotation"))
            elif isinstance(op, SetPageSetup) and op.plot_offset is not None or (isinstance(op, SetPageSetup) and op.papel is None
                  and op.plot_rotation in (None, 0)
                  and (op.dispositivo is None or op.dispositivo in PDF_DEVICES)
                  and (op.estilo is None or op.estilo in PDF_STYLES)
                  and (op.escala is None or op.escala in PDF_SCALES)
                  and any(v is not None for v in (op.dispositivo, op.estilo, op.escala))):
                needed.update(("edit_copy", "layout_pdf_setup"))
            else:
                needed.update(op.requires)
            if getattr(op, "graphic_uuid", ""):
                needed.add("xdata")
        return needed

    def to_dict(self) -> dict[str, Any]:
        return {
            "request_id": self.request_id,
            "run_id": self.run_id,
            "document_id": self.document_id,
            "expected_revision": self.expected_revision,
            "units": self.units,
            "approved_blocks": sorted(self.approved_blocks),
            "ops": [op.to_dict() for op in self.ops],
        }

    def fingerprint(self) -> str:
        """Huella estable del contenido (idempotencia); no depende de request_id ni run_id."""
        body = self.to_dict()
        body.pop("request_id")
        body.pop("run_id")
        return hashlib.sha256(json.dumps(_canonical(body), sort_keys=True).encode()).hexdigest()

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Plan:
        required = {"request_id", "run_id", "document_id", "expected_revision", "units", "ops"}
        try:
            if not isinstance(data, dict):
                raise _fail("el plan debe ser un objeto JSON")
            missing = required - set(data)
            if missing:
                raise _fail(f"faltan campos del plan: {sorted(missing)}")
            unknown = set(data) - required - {"approved_blocks"}
            if unknown:
                raise _fail(f"campos no permitidos en el plan: {sorted(unknown)}")
            approved = data.get("approved_blocks", ())
            if not isinstance(approved, (list, tuple, set, frozenset)):
                raise _fail("approved_blocks debe ser una lista")
            if not all(isinstance(a, str) for a in approved):
                raise _fail("approved_blocks debe contener solo textos")
            plan = cls(
                request_id=data["request_id"],
                run_id=data["run_id"],
                document_id=data["document_id"],
                expected_revision=data["expected_revision"],
                units=data["units"],
                ops=tuple(operation_from_dict(o) for o in data["ops"]),
                approved_blocks=frozenset(approved),
            )
            plan.validate()
        except (TypeError, ValueError, OverflowError) as exc:
            raise _fail(f"campos del plan mal tipados: {exc}") from None
        return plan


def validate_plan(plan: Plan, capabilities: Any, *, existing_layers: set[str] | None = None) -> None:
    """Rechaza el plan si falta una capacidad, un bloque no está aprobado o una capa no existe."""
    plan.validate()
    missing = [c for c in sorted(plan.required_capabilities()) if not getattr(capabilities, c, False)]
    if missing:
        raise CadError(CadErrorCode.CAPABILITY_UNSUPPORTED, f"el backend no declara: {', '.join(missing)}")
    layers = set(existing_layers or ()) | {"0"}
    for op in plan.ops:
        if isinstance(op, CreateLayer):
            layers.add(op.name)
        layer = getattr(op, "layer", None)
        if layer and layer not in layers:
            raise _fail(f"la capa {layer!r} no existe ni se crea antes en el plan")
        if isinstance(op, (InsertBlock, MoveBlock, CopyBlock, RotateBlock, UpdateBlockAttributes)) and op.block_name not in plan.approved_blocks:
            raise CadError(CadErrorCode.BLOCK_NOT_APPROVED, f"bloque no aprobado: {op.block_name!r}")
