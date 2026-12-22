"""E-01: conexiones, cables y datos técnicos con fuente explícita.

Un dato ausente es `None` y se reporta como faltante; un cero declarado es un valor. No hay valores por defecto.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from autocad_agentico.contracts.errors import CadError, CadErrorCode

CONDUCTOR_TYPES = frozenset({"rigido", "flexible", "flexible_con_punteras", "desconocido"})
REQUIRED_FOR_TERMINALS = ("section_mm2", "conductor_type", "voltage_v", "current_a")


def _fail(message: str) -> CadError:
    return CadError(CadErrorCode.VALIDATION_FAILED, message)


def _num(raw: dict[str, Any], key: str, *, positive: bool = True, signed: bool = False) -> float | None:
    if key not in raw or raw[key] is None:
        return None
    value = raw[key]
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise _fail(f"conexión: {key} debe ser un número finito o faltar")
    if not signed and ((positive and value <= 0) or (not positive and value < 0)):
        raise _fail(f"conexión: {key} fuera de rango ({value})")
    return float(value)


@dataclass(frozen=True)
class Connection:
    connection_id: str
    from_tag: str
    to_tag: str
    function: str | None = None
    section_mm2: float | None = None
    conductor_type: str | None = None
    outer_diameter_mm: float | None = None
    voltage_v: float | None = None
    current_a: float | None = None
    circuit: str | None = None
    source: str = ""  # de dónde sale el dato (encargo, esquema, ficha, técnico)

    def missing(self) -> list[str]:
        return [k for k in REQUIRED_FOR_TERMINALS if getattr(self, k) is None]


@dataclass(frozen=True)
class CableEntry:
    entry_id: str
    cable_count: int | None
    outer_diameter_mm: float | None
    source: str = ""


@dataclass(frozen=True)
class Ambient:
    temperature_c: float | None = None
    altitude_m: float | None = None
    ip_required: str | None = None
    source: str = ""


@dataclass
class ElectricalSpec:
    connections: tuple[Connection, ...] = ()
    cable_entries: tuple[CableEntry, ...] = ()
    ambient: Ambient = field(default_factory=Ambient)

    def missing_report(self) -> dict[str, list[str]]:
        """Datos que faltan, por conexión: nunca se rellenan con ceros."""
        report = {c.connection_id: c.missing() for c in self.connections if c.missing()}
        report.update({f"entrada:{e.entry_id}": [k for k in ("cable_count", "outer_diameter_mm") if getattr(e, k) is None] for e in self.cable_entries if e.cable_count is None or e.outer_diameter_mm is None})
        if self.ambient.temperature_c is None:
            report["ambiente"] = ["temperature_c"]
        return report


def spec_from_dict(raw: dict[str, Any]) -> ElectricalSpec:
    if not isinstance(raw, dict):
        raise _fail("la especificación eléctrica debe ser un objeto")
    ids: set[str] = set()
    connections = []
    for item in raw.get("connections", []):
        cid = str(item.get("connection_id", ""))
        if not cid or cid in ids:
            raise _fail(f"identificador de conexión vacío o repetido: {cid!r}")
        ids.add(cid)
        if not item.get("from_tag") or not item.get("to_tag"):
            raise _fail(f"la conexión {cid} necesita origen y destino")
        ctype = item.get("conductor_type")
        if ctype is not None and ctype not in CONDUCTOR_TYPES:
            raise _fail(f"tipo de conductor no reconocido en {cid}: {ctype!r}")
        connections.append(
            Connection(
                cid, str(item["from_tag"]), str(item["to_tag"]), item.get("function"), _num(item, "section_mm2"), ctype,
                _num(item, "outer_diameter_mm"), _num(item, "voltage_v", positive=False), _num(item, "current_a", positive=False),
                item.get("circuit"), str(item.get("source", "")),
            )
        )
    entries = []
    for item in raw.get("cable_entries", []):
        count = item.get("cable_count")
        if count is not None and (isinstance(count, bool) or not isinstance(count, int) or count < 1):
            raise _fail("cable_count debe ser un entero positivo o faltar")
        entries.append(CableEntry(str(item.get("entry_id", "")), count, _num(item, "outer_diameter_mm"), str(item.get("source", ""))))
    amb = raw.get("ambient") or {}
    ambient = Ambient(_num(amb, "temperature_c", signed=True), _num(amb, "altitude_m", positive=False), amb.get("ip_required"), str(amb.get("source", "")))
    return ElectricalSpec(tuple(connections), tuple(entries), ambient)
