"""CAB-01: verificación parcial de entradas de cables sobre una cara declarada.

Todas las dimensiones están en mm y proceden de datos explícitos. La cara de entrada
NO es la placa de montaje. Geometría y prensaestopas comprobados no acreditan
radios de curvatura, grado IP final, acceso interior ni aptitud de fabricación.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from autocad_agentico.contracts.errors import CadError, CadErrorCode


def _bad(message: str) -> CadError:
    return CadError(CadErrorCode.VALIDATION_FAILED, message)


def _obj(value: object, fields: set[str], name: str) -> dict:
    if not isinstance(value, dict):
        raise _bad(f"{name} debe ser un objeto")
    extra = set(value) - fields
    if extra:
        raise _bad(f"{name}: campos no permitidos: {sorted(extra)}")
    return value


def _str(data: dict, field: str) -> str:
    value = data.get(field)
    if not isinstance(value, str) or not value.strip():
        raise _bad(f"{field} necesita un texto no vacío")
    return value.strip()


def _mm(data: dict, field: str, *, positive: bool = True) -> float:
    value = data.get(field)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise _bad(f"{field}: se necesita un número finito en mm")
    if (positive and value <= 0) or (not positive and value < 0):
        raise _bad(f"{field}: dimensión {'positiva' if positive else 'no negativa'} requerida")
    return float(value)


SURFACES = frozenset({"inferior", "superior", "lateral_izquierda",
                      "lateral_derecha", "puerta", "placa_pasacables"})


@dataclass(frozen=True)
class Gland:
    manufacturer: str
    reference: str
    mounting_hole_mm: float
    cable_min_mm: float
    cable_max_mm: float
    source: str
    revision: str


@dataclass(frozen=True)
class CableEntry:
    entry_id: str
    x_mm: float
    y_mm: float
    drilled_hole_mm: float
    cable_diameter_mm: float
    connection_ids: tuple[str, ...]
    gland: Gland


@dataclass(frozen=True)
class CableEntryPlan:
    surface: str
    width_mm: float
    height_mm: float
    min_edge_clearance_mm: float
    min_hole_gap_mm: float
    hole_tolerance_mm: float
    entries: tuple[CableEntry, ...]
    source: str
    revision: str
    route_link_scope: tuple[str, ...] = ()
    route_links: tuple[dict[str, Any], ...] = ()


def cable_entry_plan_from_dict(value: object) -> CableEntryPlan:
    data = _obj(value, {"surface", "width_mm", "height_mm", "min_edge_clearance_mm",
                        "min_hole_gap_mm", "hole_tolerance_mm", "entries",
                        "source", "revision", "route_link_scope", "route_links"}, "plano de entradas")
    surface = _str(data, "surface")
    if surface not in SURFACES:
        raise _bad(f"cara de entrada desconocida: {surface!r}")
    raw_entries = data.get("entries")
    if not isinstance(raw_entries, list) or not raw_entries:
        raise _bad("entries debe ser una lista no vacía")
    if len(raw_entries) > 100:
        raise _bad("demasiadas entradas de cable (máximo 100)")
    parsed: list[CableEntry] = []
    identifiers: set[str] = set()
    for item in raw_entries:
        entry = _obj(item, {"id", "x_mm", "y_mm", "drilled_hole_mm",
                            "cable_diameter_mm", "connection_ids", "gland"}, "entrada")
        eid = _str(entry, "id")
        if eid in identifiers:
            raise _bad(f"entrada de cable duplicada: {eid}")
        identifiers.add(eid)
        raw_connections = entry.get("connection_ids")
        if not isinstance(raw_connections, list) or not raw_connections or len(raw_connections) > 200:
            raise _bad(f"{eid}: connection_ids debe ser una lista no vacía")
        connections = tuple(_str({"connection_id": x}, "connection_id") for x in raw_connections)
        if len(set(connections)) != len(connections):
            raise _bad(f"{eid}: conexión declarada más de una vez")
        raw_gland = _obj(entry.get("gland"),
                         {"manufacturer", "reference", "mounting_hole_mm", "cable_min_mm",
                          "cable_max_mm", "source", "revision"}, "prensaestopas")
        gland = Gland(
            _str(raw_gland, "manufacturer"), _str(raw_gland, "reference"),
            _mm(raw_gland, "mounting_hole_mm"), _mm(raw_gland, "cable_min_mm"),
            _mm(raw_gland, "cable_max_mm"), _str(raw_gland, "source"),
            _str(raw_gland, "revision"),
        )
        if gland.cable_min_mm > gland.cable_max_mm:
            raise _bad(f"{eid}: rango de apriete invertido")
        parsed.append(CableEntry(
            eid, _mm(entry, "x_mm", positive=False), _mm(entry, "y_mm", positive=False),
            _mm(entry, "drilled_hole_mm"), _mm(entry, "cable_diameter_mm"),
            connections, gland,
        ))
    raw_scope = data.get("route_link_scope")
    raw_links = data.get("route_links")
    has_scope = "route_link_scope" in data
    if has_scope != ("route_links" in data):
        raise _bad("route_link_scope y route_links deben declararse juntos")
    scope: tuple[str, ...] = ()
    links: tuple[dict[str, Any], ...] = ()
    if has_scope:
        if not isinstance(raw_scope, list) or not raw_scope or len(raw_scope) > 200:
            raise _bad("route_link_scope: lista explícita no vacía (máximo 200)")
        scope = tuple(_str({"connection_id": item}, "connection_id") for item in raw_scope)
        if len(set(scope)) != len(scope):
            raise _bad("route_link_scope contiene conexiones duplicadas")
        if not isinstance(raw_links, list) or len(raw_links) > len(scope):
            raise _bad("route_links: lista de vínculos no válida")
        parsed_links: list[dict[str, Any]] = []
        linked_ids: set[str] = set()
        for raw in raw_links:
            item = _obj(raw, {"entry_id", "connection_id", "channel_id", "end",
                              "source", "revision"}, "vínculo entrada-canaleta")
            entry_id = _str(item, "entry_id")
            connection_id = _str(item, "connection_id")
            channel_id = item.get("channel_id")
            end = _str(item, "end")
            if (isinstance(channel_id, bool) or not isinstance(channel_id, int)
                    or channel_id <= 0):
                raise _bad("channel_id: identificador de canaleta entero positivo")
            if end not in {"first", "last"}:
                raise _bad("end: first o last, según dirección de ruta declarada")
            if connection_id not in scope or connection_id in linked_ids:
                raise _bad("vínculo fuera de ámbito o conexión duplicada")
            linked_ids.add(connection_id)
            parsed_links.append({
                "entry_id": entry_id, "connection_id": connection_id,
                "channel_id": channel_id, "end": end,
                "source": _str(item, "source"), "revision": _str(item, "revision"),
            })
        links = tuple(parsed_links)
    return CableEntryPlan(
        surface, _mm(data, "width_mm"), _mm(data, "height_mm"),
        _mm(data, "min_edge_clearance_mm", positive=False),
        _mm(data, "min_hole_gap_mm", positive=False),
        _mm(data, "hole_tolerance_mm", positive=False),
        tuple(parsed), _str(data, "source"), _str(data, "revision"),
        scope, links,
    )


def check_cable_entries(order: Any, plan: CableEntryPlan) -> dict[str, Any]:
    """Contrasta referencias declaradas, taladros y compatibilidad de prensaestopas.

    No se presupone que todas las conexiones atraviesen el armario: muchas son
    cableado interno. La asignación de IDs debe venir del técnico.
    """
    issues: list[str] = []
    known_connections = {c.connection_id for c in order.connections}
    seen_connections: dict[str, str] = {}
    for entry in plan.entries:
        r = entry.drilled_hole_mm / 2
        if (entry.x_mm - r < plan.min_edge_clearance_mm
                or entry.y_mm - r < plan.min_edge_clearance_mm
                or plan.width_mm - entry.x_mm - r < plan.min_edge_clearance_mm
                or plan.height_mm - entry.y_mm - r < plan.min_edge_clearance_mm):
            issues.append(f"{entry.entry_id}: taladro invade borde o resguardo declarado")
        if abs(entry.drilled_hole_mm - entry.gland.mounting_hole_mm) > plan.hole_tolerance_mm:
            issues.append(f"{entry.entry_id}: taladro no coincide con diámetro de montaje del prensaestopas")
        if not entry.gland.cable_min_mm <= entry.cable_diameter_mm <= entry.gland.cable_max_mm:
            issues.append(f"{entry.entry_id}: diámetro de cable fuera del rango de apriete")
        for cid in entry.connection_ids:
            if cid not in known_connections:
                issues.append(f"{entry.entry_id}: conexión inexistente: {cid}")
            previous = seen_connections.setdefault(cid, entry.entry_id)
            if previous != entry.entry_id:
                issues.append(f"conexión {cid}: asignada a {previous} y {entry.entry_id}")
    for index, left in enumerate(plan.entries):
        for right in plan.entries[index + 1:]:
            distance = math.hypot(left.x_mm - right.x_mm, left.y_mm - right.y_mm)
            needed = (left.drilled_hole_mm + right.drilled_hole_mm) / 2 + plan.min_hole_gap_mm
            if distance < needed:
                issues.append(f"entradas {left.entry_id} y {right.entry_id}: taladros solapados o sin separación")
    return {
        "issues": issues,
        "entries": len(plan.entries),
        "connections_assigned": len(seen_connections),
        "surface": plan.surface,
        "width_mm": plan.width_mm,
        "height_mm": plan.height_mm,
        "source": plan.source,
        "revision": plan.revision,
        "unchecked": ["radios de curvatura", "acceso interior", "grado IP conjunto",
                      "refuerzo y cinemática de puerta", "fijación y montaje real"],
    }


__all__ = ["CableEntry", "CableEntryPlan", "Gland", "cable_entry_plan_from_dict",
           "check_cable_entries"]
