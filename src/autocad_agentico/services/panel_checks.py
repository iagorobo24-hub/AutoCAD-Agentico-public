"""PM-11: datos explícitos y mediciones para envolvente, montaje y reserva.

No hay valores de empresa por defecto. La envolvente y el criterio de reserva llegan del
operador/técnico con fuente y revisión; si faltan, la regla queda `pendiente_datos`. Las
mediciones son geométricas y reproducibles: no certifican térmica, accesibilidad ni
fabricación.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from autocad_agentico.contracts.errors import CadError, CadErrorCode
from autocad_agentico.contracts.order import OrderSpec
from autocad_agentico.contracts.units import factor_to_mm
from autocad_agentico.services.placement import Layout, MountingProfile, Rect, footprint_rect

ACCESS_PURPOSES = frozenset({"herramienta", "cableado", "apertura", "extraccion", "mantenimiento"})
THERMAL_METHODS = frozenset({"suma_con_simultaneidad"})
THERMAL_VENTILATION = frozenset({"natural", "forced", "unknown"})


def _fail(message: str) -> CadError:
    return CadError(CadErrorCode.VALIDATION_FAILED, message)


def _object(data: object, where: str, fields: set[str]) -> dict:
    if not isinstance(data, dict):
        raise _fail(f"{where} debe ser un objeto")
    unknown = set(data) - fields
    if unknown:
        raise _fail(f"campos no permitidos en {where}: {sorted(unknown)}")
    return data


def _text(data: dict, key: str, *, required: bool = True) -> str:
    value = data.get(key)
    if value is None and not required:
        return ""
    if not isinstance(value, str) or (required and not value.strip()):
        raise _fail(f"'{key}' debe ser texto no vacío")
    return value


def _num(data: dict, key: str, *, positive: bool = True) -> float:
    value = data.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise _fail(f"{key} debe ser un número finito")
    if (positive and value <= 0) or (not positive and value < 0):
        raise _fail(f"{key} debe ser {'positivo' if positive else 'no negativo'}")
    return float(value)


def _optional_num(data: dict, key: str, *, positive: bool = True) -> float | None:
    value = data.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise _fail(f"{key} debe ser un número finito o null")
    if positive and value <= 0:
        raise _fail(f"{key} debe ser positivo")
    return float(value)


def _finite(data: dict, key: str) -> float:
    value = data.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise _fail(f"{key} debe ser un número finito")
    return float(value)


@dataclass(frozen=True)
class EnclosureSpec:
    """Datos de la envolvente exacta, con procedencia y revisión."""

    reference: str
    plate_width_mm: float
    plate_height_mm: float
    depth_mm: float
    door_width_mm: float | None = None
    door_height_mm: float | None = None
    ip: str | None = None
    source: str = ""
    revision: str = ""


@dataclass(frozen=True)
class ReserveSpec:
    """Criterio de reserva declarado; al menos un límite y su procedencia."""

    min_free_ratio: float | None
    min_free_area_mm2: float | None
    source: str
    revision: str


@dataclass(frozen=True)
class VfdSpec:
    """Ficha verificable del variador: separaciones, ambiente, profundidad y procedencia."""

    manufacturer: str
    reference: str
    clearance_left_mm: float
    clearance_right_mm: float
    clearance_top_mm: float
    clearance_bottom_mm: float
    max_ambient_c: float
    depth_mm: float
    source: str
    revision: str


@dataclass(frozen=True)
class DissipationEntry:
    """Disipación declarada para un TAG concreto; no se deduce del tipo de componente."""

    tag: str
    dissipation_w: float


@dataclass(frozen=True)
class ThermalSpec:
    """Cálculo térmico explícito: entradas, simultaneidad, límite, ambiente, método y evidencia."""

    dissipations: tuple[DissipationEntry, ...]
    simultaneity_factor: float
    max_total_dissipation_w: float
    ambient_temperature_c: float
    ventilation_method: str
    method: str
    evidence: str
    source: str
    revision: str


def enclosure_from_dict(data: object) -> EnclosureSpec:
    item = _object(
        data, "envolvente",
        {"reference", "plate_width_mm", "plate_height_mm", "depth_mm",
         "door_width_mm", "door_height_mm", "ip", "source", "revision"},
    )
    spec = EnclosureSpec(
        _text(item, "reference"), _num(item, "plate_width_mm"), _num(item, "plate_height_mm"),
        _num(item, "depth_mm"), _optional_num(item, "door_width_mm"),
        _optional_num(item, "door_height_mm"), _text(item, "ip", required=False) or None,
        _text(item, "source"), _text(item, "revision"),
    )
    if (spec.door_width_mm is None) != (spec.door_height_mm is None):
        raise _fail("la envolvente necesita ancho y alto de puerta, o ninguno")
    if spec.ip is not None and not __import__("re").fullmatch(r"IP[0-6][0-9K]", spec.ip):
        raise _fail(f"grado IP inválido: {spec.ip!r}")
    return spec


def vfd_from_dict(data: object) -> VfdSpec:
    item = _object(
        data, "ficha de variador",
        {"manufacturer", "reference", "clearance_left_mm", "clearance_right_mm",
         "clearance_top_mm", "clearance_bottom_mm", "max_ambient_c", "depth_mm",
         "source", "revision"},
    )
    return VfdSpec(
        _text(item, "manufacturer"), _text(item, "reference"),
        _num(item, "clearance_left_mm", positive=False),
        _num(item, "clearance_right_mm", positive=False),
        _num(item, "clearance_top_mm", positive=False),
        _num(item, "clearance_bottom_mm", positive=False),
        _finite(item, "max_ambient_c"), _num(item, "depth_mm"),
        _text(item, "source"), _text(item, "revision"),
    )


def thermal_from_dict(data: object) -> ThermalSpec:
    item = _object(
        data, "ficha térmica",
        {"dissipations", "simultaneity_factor", "max_total_dissipation_w",
         "ambient_temperature_c", "ventilation_method", "method", "evidence",
         "source", "revision"},
    )
    raw_entries = item.get("dissipations")
    if not isinstance(raw_entries, list):
        raise _fail("dissipations debe ser una lista")
    entries: list[DissipationEntry] = []
    tags: set[str] = set()
    for raw in raw_entries:
        entry = _object(raw, "disipación", {"tag", "dissipation_w"})
        tag = _text(entry, "tag")
        if tag in tags:
            raise _fail(f"TAG de disipación repetido: {tag!r}")
        tags.add(tag)
        entries.append(DissipationEntry(tag, _num(entry, "dissipation_w")))
    if not entries:
        raise _fail("la ficha térmica necesita al menos una disipación")
    factor = _num(item, "simultaneity_factor", positive=False)
    if factor > 1:
        raise _fail("simultaneity_factor debe estar entre 0 y 1")
    ventilation = _text(item, "ventilation_method")
    if ventilation not in THERMAL_VENTILATION:
        raise _fail(f"ventilación no reconocida: {ventilation!r}")
    method = _text(item, "method")
    if method not in THERMAL_METHODS:
        raise _fail(f"método térmico no soportado: {method!r}")
    return ThermalSpec(
        tuple(entries), factor, _num(item, "max_total_dissipation_w"),
        _finite(item, "ambient_temperature_c"), ventilation, method,
        _text(item, "evidence"), _text(item, "source"), _text(item, "revision"),
    )


def thermal_total_w(spec: ThermalSpec) -> float:
    """Solo el método soportado: Σ(disipación) × factor de simultaneidad."""
    return sum(entry.dissipation_w for entry in spec.dissipations) * spec.simultaneity_factor


def reserve_from_dict(data: object) -> ReserveSpec:
    item = _object(data, "reserva", {"min_free_ratio", "min_free_area_mm2", "source", "revision"})
    ratio = _optional_num(item, "min_free_ratio", positive=False)
    area = _optional_num(item, "min_free_area_mm2", positive=False)
    if ratio is None and area is None:
        raise _fail("el criterio de reserva necesita min_free_ratio o min_free_area_mm2")
    if ratio is not None and not 0 <= ratio <= 1:
        raise _fail("min_free_ratio debe estar entre 0 y 1")
    if area is not None and area < 0:
        raise _fail("min_free_area_mm2 no puede ser negativo")
    return ReserveSpec(ratio, area, _text(item, "source"), _text(item, "revision"))


def _string_list(value: object, where: str) -> tuple[str, ...]:
    if not isinstance(value, list):
        raise _fail(f"{where} debe ser una lista")
    out: list[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise _fail(f"{where} contiene un valor vacío o no textual")
        if item in out:
            raise _fail(f"{where} contiene un valor repetido: {item!r}")
        out.append(item)
    return tuple(out)


@dataclass(frozen=True)
class AccessZone:
    """Zona libre documentada para herramienta, cableado, apertura, extracción o mantenimiento."""

    zone_id: str
    purpose: str
    x0: float
    y0: float
    x1: float
    y1: float

    def rect(self) -> Rect:
        return Rect(self.x0, self.y0, self.x1, self.y1)


@dataclass(frozen=True)
class AccessSpec:
    """Perfil de acceso explícito: zonas requeridas y secuencia de mantenimiento."""

    required_purposes: tuple[str, ...]
    zones: tuple[AccessZone, ...]
    maintenance_order: tuple[str, ...]
    source: str
    revision: str


def access_from_dict(data: object) -> AccessSpec:
    item = _object(
        data, "acceso",
        {"required_purposes", "zones", "maintenance_order", "source", "revision"},
    )
    purposes = _string_list(item.get("required_purposes"), "required_purposes")
    if not purposes:
        raise _fail("required_purposes necesita al menos una función de acceso")
    unknown = [p for p in purposes if p not in ACCESS_PURPOSES]
    if unknown:
        raise _fail(f"funciones de acceso no reconocidas: {unknown}")
    raw_zones = item.get("zones")
    if not isinstance(raw_zones, list):
        raise _fail("zones debe ser una lista")
    zones: list[AccessZone] = []
    ids: set[str] = set()
    for raw in raw_zones:
        zone = _object(raw, "zona de acceso", {"id", "purpose", "x0", "y0", "x1", "y1"})
        zone_id = _text(zone, "id")
        if zone_id in ids:
            raise _fail(f"identificador de zona repetido: {zone_id!r}")
        ids.add(zone_id)
        purpose = _text(zone, "purpose")
        if purpose not in ACCESS_PURPOSES:
            raise _fail(f"función de zona no reconocida: {purpose!r}")
        x0, y0 = _num(zone, "x0", positive=False), _num(zone, "y0", positive=False)
        x1, y1 = _num(zone, "x1", positive=False), _num(zone, "y1", positive=False)
        if x1 <= x0 or y1 <= y0:
            raise _fail(f"zona {zone_id!r} sin área positiva")
        zones.append(AccessZone(zone_id, purpose, x0, y0, x1, y1))
    sequence = _string_list(item.get("maintenance_order"), "maintenance_order")
    return AccessSpec(purposes, tuple(zones), sequence, _text(item, "source"), _text(item, "revision"))


def missing_access_purposes(spec: AccessSpec) -> tuple[str, ...]:
    present = {z.purpose for z in spec.zones}
    return tuple(p for p in spec.required_purposes if p not in present)


def _overlaps(a: Rect, b: Rect, tolerance_mm: float) -> bool:
    return a.x0 < b.x1 - tolerance_mm and b.x0 < a.x1 - tolerance_mm and a.y0 < b.y1 - tolerance_mm and b.y0 < a.y1 - tolerance_mm


def access_issues(
    order: OrderSpec,
    layout: Layout,
    spec: AccessSpec,
    resolve,
    *,
    profile: MountingProfile | None = None,
    tolerance_mm: float = 1e-6,
) -> tuple[str, ...]:
    """Comprueba zonas documentadas contra placa, equipos y canaletas declaradas."""
    factor = factor_to_mm(order.units)
    plate = Rect(0.0, 0.0, order.plate_width * factor, order.plate_height * factor)
    out: list[str] = []
    zones = [(z, z.rect()) for z in spec.zones]
    for zone, rect in zones:
        if (
            rect.x0 < plate.x0 - tolerance_mm
            or rect.y0 < plate.y0 - tolerance_mm
            or rect.x1 > plate.x1 + tolerance_mm
            or rect.y1 > plate.y1 + tolerance_mm
        ):
            out.append(f"zona de acceso {zone.zone_id!r} fuera de la placa útil")
    for placement in layout.placements:
        asset = resolve(placement.manufacturer, placement.reference)
        if asset is None or not getattr(asset, "width_mm", None) or not getattr(asset, "height_mm", None):
            continue
        try:
            footprint = footprint_rect(placement.position, placement.rotation_deg, asset)
        except (CadError, AttributeError):
            continue
        for zone, rect in zones:
            if _overlaps(footprint, rect, tolerance_mm):
                out.append(f"zona de acceso {zone.zone_id!r} bloqueada por {placement.tag}")
    obstacles: list[tuple[str, Rect]] = [
        (f"tramo de canaleta {channel.tramo}", Rect(channel.x0, channel.y0, channel.x1, channel.y1))
        for channel in order.channels
    ]
    if profile is not None:
        obstacles.extend(("canaleta del perfil", rect) for rect in profile.channels)
    for label, obstacle in obstacles:
        for zone, rect in zones:
            if _overlaps(obstacle, rect, tolerance_mm):
                out.append(f"zona de acceso {zone.zone_id!r} bloqueada por {label}")
    return tuple(out)


def enclosure_mismatches(order: OrderSpec, spec: EnclosureSpec, *, tolerance_mm: float = 1e-6) -> tuple[str, ...]:
    """Compara la ficha declarada con el encargo; no rellena ninguna diferencia."""
    out: list[str] = []
    if spec.reference.casefold() != order.enclosure_reference.casefold():
        out.append(f"referencia de envolvente {spec.reference!r} != {order.enclosure_reference!r}")
    factor = factor_to_mm(order.units)
    width, height = order.plate_width * factor, order.plate_height * factor
    if abs(spec.plate_width_mm - width) > tolerance_mm or abs(spec.plate_height_mm - height) > tolerance_mm:
        out.append(
            f"placa de la envolvente {spec.plate_width_mm:g}×{spec.plate_height_mm:g} mm "
            f"!= encargo {width:g}×{height:g} mm"
        )
    if order.door_width is not None or order.door_height is not None:
        if spec.door_width_mm is None or spec.door_height_mm is None:
            out.append("el encargo declara puerta y la ficha de envolvente no")
        elif (
            abs(spec.door_width_mm - order.door_width) > tolerance_mm
            or abs(spec.door_height_mm - order.door_height) > tolerance_mm
        ):
            out.append("las dimensiones de puerta no coinciden con el encargo")
    if order.environment is not None and order.environment.ip:
        if spec.ip is None:
            out.append("el encargo exige IP y la ficha de envolvente no lo declara")
        elif spec.ip.casefold() != order.environment.ip.casefold():
            out.append(f"IP de envolvente {spec.ip!r} != encargo {order.environment.ip!r}")
    return tuple(out)


def rail_mismatches(order: OrderSpec, profile: MountingProfile, *, tolerance_mm: float = 1e-6) -> tuple[str, ...]:
    """Exige que los carriles declarados en el encargo sean exactamente los del perfil."""
    if not order.rails:
        return ("el encargo 1.1 no declara carriles; no se puede comprobar el montaje",)
    by_order = {r.rail_id: r for r in order.rails}
    by_profile = {r.rail_id: r for r in profile.rails}
    out: list[str] = []
    for rid in sorted(set(by_order) - set(by_profile)):
        out.append(f"carril {rid!r} del encargo no existe en el perfil")
    for rid in sorted(set(by_profile) - set(by_order)):
        out.append(f"carril {rid!r} del perfil no está declarado en el encargo")
    for rid in sorted(set(by_order) & set(by_profile)):
        a, b = by_order[rid], by_profile[rid]
        values = (
            ("y_mm", a.y_mm, b.y_mm),
            ("x_start_mm", a.x_start_mm, b.x_start_mm),
            ("x_end_mm", a.x_end_mm, b.x_end_mm),
            ("band_height_mm", a.band_height_mm, b.band_height_mm),
        )
        for name, va, vb in values:
            if abs(va - vb) > tolerance_mm:
                out.append(f"carril {rid!r}: {name} {va:g} != perfil {vb:g}")
    return tuple(out)


def vfd_issues(
    order: OrderSpec,
    layout: Layout,
    specs: tuple[VfdSpec, ...],
    resolve,
    *,
    profile: MountingProfile | None = None,
    tolerance_mm: float = 1e-6,
) -> tuple[str, ...]:
    """Comprueba que cada variador tenga su zona de refrigeración libre y dentro de placa."""
    factor = factor_to_mm(order.units)
    plate = Rect(0.0, 0.0, order.plate_width * factor, order.plate_height * factor)
    specs_by_key = {(s.manufacturer.casefold(), s.reference.casefold()): s for s in specs}
    vfd_tags = {
        tag
        for comp in order.components
        if getattr(comp, "component_type", None) == "variador"
        or getattr(resolve(comp.manufacturer, comp.reference), "category", None) == "variador"
        for tag in comp.tags
    }
    obstacles: list[tuple[str, Rect]] = [
        (f"tramo de canaleta {channel.tramo}", Rect(channel.x0, channel.y0, channel.x1, channel.y1))
        for channel in order.channels
    ]
    if profile is not None:
        obstacles.extend(("canaleta del perfil", rect) for rect in profile.channels)
    out: list[str] = []
    for placement in layout.placements:
        if placement.tag not in vfd_tags:
            continue
        key = (placement.manufacturer.casefold(), placement.reference.casefold())
        spec = specs_by_key.get(key)
        if spec is None:
            continue
        asset = resolve(placement.manufacturer, placement.reference)
        if asset is None or not getattr(asset, "width_mm", None) or not getattr(asset, "height_mm", None):
            continue
        try:
            rect = footprint_rect(placement.position, placement.rotation_deg, asset)
        except (CadError, AttributeError):
            continue
        cooling = Rect(
            rect.x0 - spec.clearance_left_mm,
            rect.y0 - spec.clearance_bottom_mm,
            rect.x1 + spec.clearance_right_mm,
            rect.y1 + spec.clearance_top_mm,
        )
        if (
            cooling.x0 < plate.x0 - tolerance_mm
            or cooling.y0 < plate.y0 - tolerance_mm
            or cooling.x1 > plate.x1 + tolerance_mm
            or cooling.y1 > plate.y1 + tolerance_mm
        ):
            out.append(f"variador {placement.tag}: la zona de refrigeración sale de la placa útil")
        for other in layout.placements:
            if other.tag == placement.tag:
                continue
            other_asset = resolve(other.manufacturer, other.reference)
            if other_asset is None or not getattr(other_asset, "width_mm", None) or not getattr(other_asset, "height_mm", None):
                continue
            try:
                other_rect = footprint_rect(other.position, other.rotation_deg, other_asset)
            except (CadError, AttributeError):
                continue
            if _overlaps(cooling, other_rect, tolerance_mm):
                out.append(f"variador {placement.tag}: la separación de refrigeración invade {other.tag}")
        for label, obstacle in obstacles:
            if _overlaps(cooling, obstacle, tolerance_mm):
                out.append(f"variador {placement.tag}: la separación de refrigeración invade {label}")
    return tuple(out)


def measured_reserve(
    order: OrderSpec, layout: Layout, resolve, *, tolerance_mm: float = 1e-6
) -> dict[str, Any]:
    """Área de placa, huellas y canaletas, y reserva libre resultante.

    La reserva es geométrica: no descuenta pasillos de acceso, radios de cable ni
    profundidad. Esos controles siguen separados y sin comprobar.
    """
    factor = factor_to_mm(order.units)
    plate_w, plate_h = order.plate_width * factor, order.plate_height * factor
    plate_area = plate_w * plate_h
    occupied = 0.0
    missing: list[str] = []
    for placement in layout.placements:
        asset = resolve(placement.manufacturer, placement.reference)
        if asset is None or not getattr(asset, "width_mm", None) or not getattr(asset, "height_mm", None):
            missing.append(placement.tag)
            continue
        try:
            rect = footprint_rect(placement.position, placement.rotation_deg, asset)
        except (CadError, AttributeError):
            missing.append(placement.tag)
            continue
        occupied += max(0.0, rect.width) * max(0.0, rect.height)
    channel_area = sum(abs(c.x1 - c.x0) * abs(c.y1 - c.y0) for c in order.channels)
    free = plate_area - occupied - channel_area
    return {
        "plate_area_mm2": round(plate_area, 2),
        "occupied_area_mm2": round(occupied, 2),
        "channel_area_mm2": round(channel_area, 2),
        "free_area_mm2": round(free, 2),
        "free_ratio": round(free / plate_area, 4) if plate_area else 0.0,
        "placements": len(layout.placements),
        "missing": missing,
    }


__all__ = [
    "ACCESS_PURPOSES",
    "THERMAL_METHODS",
    "THERMAL_VENTILATION",
    "AccessSpec",
    "AccessZone",
    "DissipationEntry",
    "EnclosureSpec",
    "ReserveSpec",
    "ThermalSpec",
    "VfdSpec",
    "access_from_dict",
    "access_issues",
    "enclosure_from_dict",
    "enclosure_mismatches",
    "measured_reserve",
    "missing_access_purposes",
    "rail_mismatches",
    "reserve_from_dict",
    "thermal_from_dict",
    "thermal_total_w",
    "vfd_from_dict",
    "vfd_issues",
]
