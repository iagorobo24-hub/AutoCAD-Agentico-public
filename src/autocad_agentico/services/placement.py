"""Colocación determinista de componentes sobre la placa (F4-02, a user-supplied profile.md).

Todo en mm, origen en la esquina inferior izquierda de la placa útil, rotaciones en grados
(0/90/180/270). El algoritmo vive fuera del LLM y NO inventa parámetros: carriles, zonas de
exclusión, márgenes y separaciones llegan en un `MountingProfile` explícito. Un componente que
no cabe se devuelve en `unplaced` con el motivo medido; nunca se omite ni se reduce una
separación por iniciativa propia.

`check_layout` es un comprobador INDEPENDIENTE: recalcula las huellas desde el punto de
inserción, la rotación y las medidas del catálogo (no reutiliza los rectángulos del solver) y
exige inventario exacto frente al encargo. Una distribución sin solapes no equivale a aptitud de
fabricación: las separaciones térmicas, profundidad y accesibilidad requieren revisión técnica.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from enum import Enum
from typing import Protocol

from autocad_agentico.contracts.errors import CadError, CadErrorCode
from autocad_agentico.contracts.order import OrderSpec
from autocad_agentico.contracts.units import factor_to_mm

ROTATIONS = (0, 90, 180, 270)


class Footprint(Protocol):
    width_mm: float | None
    height_mm: float | None
    ins_dx_mm: float | None
    ins_dy_mm: float | None


Resolver = Callable[[str, str], Footprint | None]


@dataclass(frozen=True)
class Rect:
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def width(self) -> float:
        return self.x1 - self.x0

    @property
    def height(self) -> float:
        return self.y1 - self.y0


@dataclass(frozen=True)
class RailSpec:
    """Franja de montaje: componentes apoyados en `y_mm`, entre `x_start_mm` y `x_end_mm`."""

    rail_id: str
    y_mm: float  # borde inferior de la franja donde se apoyan las huellas
    x_start_mm: float
    x_end_mm: float
    band_height_mm: float  # altura máxima de huella permitida en esta franja


@dataclass(frozen=True)
class MountingProfile:
    """Parámetros de montaje explícitos. Sin valores por defecto: no se inventan."""

    version: str
    margin_mm: float  # distancia mínima de cualquier huella al borde de la placa
    gap_x_mm: float  # separación horizontal mínima entre huellas
    gap_y_mm: float  # separación vertical mínima entre huellas
    rails: tuple[RailSpec, ...]
    exclusions: tuple[Rect, ...] = ()
    allow_rotation: bool = False  # solo 0/90 cuando se permite (no se gira por iniciativa propia)
    group_order: tuple[str, ...] = ()  # orden de grupos funcionales; los no listados van al final
    channels: tuple[Rect, ...] = ()  # canaletas horizontales/verticales: se dibujan y son zonas prohibidas para equipos
    group_rails: tuple[tuple[str, str], ...] = ()  # (grupo, carril) preferido; si no cabe, se usa otro
    center_on_rail: bool = False  # el centro de cada aparato queda en el eje del carril (centro de la franja); si no, apoyado en y_mm
    group_gap_mm: float = 0.0  # separación ADICIONAL entre grupos funcionales distintos (0 = pueden ir pegados)


def rail_y0(profile: MountingProfile, rail: RailSpec, height: float) -> float:
    """Borde inferior de una huella de `height` sobre el carril: centrada en el eje del carril o apoyada en y_mm."""
    return rail.y_mm + (rail.band_height_mm - height) / 2.0 if profile.center_on_rail else rail.y_mm


def rail_axis_y(rail: RailSpec) -> float:
    return rail.y_mm + rail.band_height_mm / 2.0


def _keepouts(profile: MountingProfile) -> tuple[Rect, ...]:
    return (*profile.exclusions, *profile.channels)


def _num(data: object, key: str) -> float:
    value = data.get(key) if isinstance(data, dict) else None  # type: ignore[union-attr]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _fail(f"perfil de montaje: {key} debe ser un número finito")
    try:
        f = float(value)
    except OverflowError:
        raise _fail(f"perfil de montaje: {key} debe ser un número finito")
    if not math.isfinite(f):
        raise _fail(f"perfil de montaje: {key} debe ser un número finito")
    return f


def profile_from_dict(data: object) -> MountingProfile:
    """Perfil desde JSON del operador (estricto: campos cerrados, sin valores por defecto numéricos)."""
    if not isinstance(data, dict):
        raise _fail("el perfil de montaje debe ser un objeto")
    allowed = {"version", "margin_mm", "gap_x_mm", "gap_y_mm", "rails", "exclusions", "channels", "allow_rotation", "group_order", "group_gap_mm", "group_rails", "center_on_rail"}
    required = {"version", "margin_mm", "gap_x_mm", "gap_y_mm", "rails"}
    if set(data) - allowed or required - set(data):
        raise _fail(f"campos del perfil inválidos: sobran {sorted(set(data) - allowed)}, faltan {sorted(required - set(data))}")
    try:
        rails = tuple(
            RailSpec(str(r["rail_id"]), _num(r, "y_mm"), _num(r, "x_start_mm"), _num(r, "x_end_mm"), _num(r, "band_height_mm"))
            for r in data["rails"]
        )
        exclusions = tuple(Rect(_num(e, "x0"), _num(e, "y0"), _num(e, "x1"), _num(e, "y1")) for e in data.get("exclusions", ()))
        channels = tuple(Rect(_num(e, "x0"), _num(e, "y0"), _num(e, "x1"), _num(e, "y1")) for e in data.get("channels", ()))
    except (KeyError, TypeError) as exc:
        raise _fail(f"perfil de montaje mal formado: {exc!r}") from None
    for key in ("allow_rotation", "center_on_rail"):
        if key in data and not isinstance(data[key], bool):
            raise _fail(f"perfil de montaje: {key} debe ser booleano")
    return MountingProfile(
        version=str(data["version"]),
        margin_mm=_num(data, "margin_mm"),
        gap_x_mm=_num(data, "gap_x_mm"),
        gap_y_mm=_num(data, "gap_y_mm"),
        rails=rails,
        exclusions=exclusions,
        channels=channels,
        allow_rotation=bool(data.get("allow_rotation", False)),
        group_order=tuple(str(g) for g in data.get("group_order", ())),
        group_gap_mm=_num(data, "group_gap_mm") if "group_gap_mm" in data else 0.0,
        group_rails=tuple((str(g), str(r)) for g, r in (data.get("group_rails") or {}).items()),
        center_on_rail=bool(data.get("center_on_rail", False)),
    )


@dataclass(frozen=True)
class Placement:
    tag: str
    manufacturer: str
    reference: str
    rail_id: str | None
    position: tuple[float, float]  # punto de inserción del bloque (mm)
    rotation_deg: int
    group: str | None = None


class UnplacedReason(str, Enum):
    NO_RAIL_FITS = "NO_RAIL_FITS"
    NO_FOOTPRINT = "NO_FOOTPRINT"
    NO_RAILS = "NO_RAILS"


@dataclass(frozen=True)
class Unplaced:
    tag: str
    manufacturer: str
    reference: str
    reason: UnplacedReason
    detail: str  # medidas concretas del conflicto


@dataclass
class Layout:
    placements: list[Placement] = field(default_factory=list)
    unplaced: list[Unplaced] = field(default_factory=list)

    @property
    def complete(self) -> bool:
        return not self.unplaced

    def by_tag(self) -> dict[str, Placement]:
        return {p.tag: p for p in self.placements}


@dataclass(frozen=True)
class LayoutIssue:
    code: str
    message: str
    subject: str | None = None


def _fail(message: str) -> CadError:
    return CadError(CadErrorCode.VALIDATION_FAILED, message)


def validate_profile(profile: MountingProfile, plate_w: float, plate_h: float) -> None:
    for name in ("margin_mm", "gap_x_mm", "gap_y_mm", "group_gap_mm"):
        value = getattr(profile, name)
        if not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
            raise _fail(f"perfil de montaje: {name} debe ser un número finito >= 0")
    ids = [r.rail_id for r in profile.rails]
    if len(set(ids)) != len(ids):
        raise _fail("perfil de montaje: identificadores de carril repetidos")
    for rail in profile.rails:
        values = (rail.y_mm, rail.x_start_mm, rail.x_end_mm, rail.band_height_mm)
        if not all(math.isfinite(v) for v in values) or rail.x_end_mm <= rail.x_start_mm or rail.band_height_mm <= 0:
            raise _fail(f"perfil de montaje: carril {rail.rail_id!r} con geometría inválida")
        if (
            rail.x_start_mm < profile.margin_mm
            or rail.x_end_mm > plate_w - profile.margin_mm
            or rail.y_mm < profile.margin_mm
            or rail.y_mm + rail.band_height_mm > plate_h - profile.margin_mm
        ):
            raise _fail(f"perfil de montaje: el carril {rail.rail_id!r} sale de la placa útil con su margen")
    for ex in _keepouts(profile):
        if ex.x1 <= ex.x0 or ex.y1 <= ex.y0:
            raise _fail("perfil de montaje: zona de exclusión o canaleta sin área")
    for ch in profile.channels:
        if ch.x0 < 0 or ch.y0 < 0 or ch.x1 > plate_w or ch.y1 > plate_h:
            raise _fail("perfil de montaje: canaleta fuera de la placa")


# -- geometría ------------------------------------------------------------------------


def footprint_rect(position: tuple[float, float], rotation_deg: int, asset: Footprint) -> Rect:
    """Rectángulo ocupado en el plano a partir del punto de inserción, derivado de las medidas."""
    if rotation_deg not in ROTATIONS:
        raise _fail(f"rotación no soportada: {rotation_deg}")
    w, h = float(asset.width_mm), float(asset.height_mm)  # type: ignore[arg-type]
    dx, dy = float(asset.ins_dx_mm or 0.0), float(asset.ins_dy_mm or 0.0)
    # esquinas del rectángulo en coordenadas locales del bloque (origen = punto de inserción)
    corners = [(-dx, -dy), (w - dx, -dy), (w - dx, h - dy), (-dx, h - dy)]
    rad = math.radians(rotation_deg)
    c, s = round(math.cos(rad), 12), round(math.sin(rad), 12)
    rotated = [(x * c - y * s, x * s + y * c) for x, y in corners]
    xs, ys = [p[0] for p in rotated], [p[1] for p in rotated]
    return Rect(position[0] + min(xs), position[1] + min(ys), position[0] + max(xs), position[1] + max(ys))


def insertion_for(target_ll: tuple[float, float], rotation_deg: int, asset: Footprint) -> tuple[float, float]:
    """Punto de inserción que deja la esquina inferior izquierda de la huella en `target_ll`."""
    probe = footprint_rect((0.0, 0.0), rotation_deg, asset)
    return (target_ll[0] - probe.x0, target_ll[1] - probe.y0)


def _group_extra(profile: MountingProfile, a: str | None, b: str | None) -> float:
    return profile.group_gap_mm if a and b and a != b else 0.0


def _separated(a: Rect, b: Rect, gap_x: float, gap_y: float, tol: float) -> bool:
    dx = max(a.x0 - b.x1, b.x0 - a.x1)
    dy = max(a.y0 - b.y1, b.y0 - a.y1)
    return dx >= gap_x - tol or dy >= gap_y - tol


def _overlaps(a: Rect, b: Rect, tol: float) -> bool:
    return a.x0 < b.x1 - tol and b.x0 < a.x1 - tol and a.y0 < b.y1 - tol and b.y0 < a.y1 - tol


# -- solver ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Unit:
    tag: str
    manufacturer: str
    reference: str
    asset: Footprint | None
    group: str | None


def _units(order: OrderSpec, resolve: Resolver, groups: Mapping[str, str], profile: MountingProfile) -> list[_Unit]:
    units: list[_Unit] = []
    for comp in order.components:
        asset = resolve(comp.manufacturer, comp.reference)
        for tag in comp.tags:
            units.append(_Unit(tag, comp.manufacturer, comp.reference, asset, groups.get(tag)))
    rank = {g: i for i, g in enumerate(profile.group_order)}
    # orden estable: grupos según el perfil; sin grupo al final; dentro del grupo, el del encargo
    indexed = list(enumerate(units))
    indexed.sort(key=lambda it: (rank.get(it[1].group, len(rank)) if it[1].group else len(rank) + 1, it[0]))
    return [u for _, u in indexed]


def _orientations(profile: MountingProfile) -> tuple[int, ...]:
    return (0, 90) if profile.allow_rotation else (0,)


def solve(
    order: OrderSpec,
    resolve: Resolver,
    profile: MountingProfile,
    *,
    groups: Mapping[str, str] | None = None,
    rail_order: tuple[str, ...] | None = None,
    prefer_rotation: bool = False,
    tolerance_mm: float = 1e-6,
) -> Layout:
    """Coloca por carriles de izquierda a derecha, primer ajuste, de forma determinista.

    `rail_order`, `prefer_rotation` y el orden de grupos permiten generar variantes (F4-03) sin
    cambiar el encargo ni las restricciones.
    """
    factor = factor_to_mm(order.units)
    plate_w, plate_h = order.plate_width * factor, order.plate_height * factor
    validate_profile(profile, plate_w, plate_h)
    layout = Layout()
    units = _units(order, resolve, groups or {}, profile)
    rails = list(profile.rails)
    if rail_order:
        known = {r.rail_id: r for r in rails}
        if set(rail_order) - set(known):
            raise _fail(f"rail_order contiene carriles desconocidos: {sorted(set(rail_order) - set(known))}")
        rails = [known[i] for i in rail_order] + [r for r in rails if r.rail_id not in rail_order]
    cursor = {r.rail_id: r.x_start_mm for r in rails}
    placed_rects: list[Rect] = []
    placed_groups: list[str | None] = []
    group_rail: dict[str, str] = {g: r for g, r in profile.group_rails if any(x.rail_id == r for x in rails)}
    orientations = (90, 0) if prefer_rotation and profile.allow_rotation else _orientations(profile)

    for unit in units:
        asset = unit.asset
        if not rails:
            layout.unplaced.append(Unplaced(unit.tag, unit.manufacturer, unit.reference, UnplacedReason.NO_RAILS, "el perfil no define carriles"))
            continue
        if asset is None or not asset.width_mm or not asset.height_mm:
            layout.unplaced.append(
                Unplaced(unit.tag, unit.manufacturer, unit.reference, UnplacedReason.NO_FOOTPRINT, "sin medidas de huella")
            )
            continue
        # los componentes de un grupo prefieren el carril donde ya hay miembros del grupo
        candidates = rails
        if unit.group and unit.group in group_rail:
            home = group_rail[unit.group]
            candidates = [r for r in rails if r.rail_id == home] + [r for r in rails if r.rail_id != home]
        placed = False
        details: list[str] = []
        for rail in candidates:
            for rotation in orientations:
                spot = _first_fit(rail, cursor[rail.rail_id], asset, rotation, profile, placed_rects, plate_w, plate_h, tolerance_mm, unit.group, placed_groups)
                if spot is None:
                    probe = footprint_rect((0.0, 0.0), rotation, asset)
                    details.append(f"{rail.rail_id}/{rotation}°: huella {probe.width:.1f}x{probe.height:.1f} mm")
                    continue
                position, rect = spot
                layout.placements.append(
                    Placement(unit.tag, unit.manufacturer, unit.reference, rail.rail_id, (position[0], position[1]), rotation, unit.group)
                )
                placed_rects.append(rect)
                placed_groups.append(unit.group)
                cursor[rail.rail_id] = rect.x1 + profile.gap_x_mm
                if unit.group:
                    group_rail.setdefault(unit.group, rail.rail_id)
                placed = True
                break
            if placed:
                break
        if not placed:
            layout.unplaced.append(
                Unplaced(
                    unit.tag,
                    unit.manufacturer,
                    unit.reference,
                    UnplacedReason.NO_RAIL_FITS,
                    "no cabe en ningún carril (largo restante, altura de franja, zonas de exclusión o separación): "
                    + "; ".join(details),
                )
            )
    return layout


def _first_fit(
    rail: RailSpec,
    start_x: float,
    asset: Footprint,
    rotation: int,
    profile: MountingProfile,
    placed: list[Rect],
    plate_w: float,
    plate_h: float,
    tol: float,
    group: str | None = None,
    placed_groups: list[str | None] | None = None,
) -> tuple[tuple[float, float], Rect] | None:
    probe = footprint_rect((0.0, 0.0), rotation, asset)
    width, height = probe.width, probe.height
    if height > rail.band_height_mm + tol:
        return None
    x = start_x
    for _ in range(len(_keepouts(profile)) + len(placed) + 2):  # cada empuje avanza más allá de un obstáculo
        y0 = rail_y0(profile, rail, height)
        rect = Rect(x, y0, x + width, y0 + height)
        if rect.x1 > rail.x_end_mm + tol:
            return None
        push = x
        for ex in _keepouts(profile):
            if _overlaps(rect, ex, tol):
                push = max(push, ex.x1)
        for index, other in enumerate(placed):
            extra = _group_extra(profile, group, placed_groups[index] if placed_groups else None)
            if not _separated(rect, other, profile.gap_x_mm + extra, profile.gap_y_mm + extra, tol):
                push = max(push, other.x1 + profile.gap_x_mm + extra)
        if push > x + tol:
            x = push
            continue
        return insertion_for((rect.x0, rect.y0), rotation, asset), rect
    return None


# -- comprobador independiente ----------------------------------------------------------


def check_layout(
    order: OrderSpec,
    layout: Layout,
    resolve: Resolver,
    profile: MountingProfile,
    *,
    tolerance_mm: float = 1e-6,
) -> list[LayoutIssue]:
    """Comprueba la distribución desde cero. Lista vacía = cumple las restricciones del perfil."""
    issues: list[LayoutIssue] = []
    add = issues.append
    factor = factor_to_mm(order.units)
    plate = Rect(0.0, 0.0, order.plate_width * factor, order.plate_height * factor)
    rails = {r.rail_id: r for r in profile.rails}
    tol = tolerance_mm

    # inventario exacto frente al encargo (ninguna omisión, duplicado ni referencia inventada)
    wanted = {tag: (c.manufacturer, c.reference) for c in order.components for tag in c.tags}
    got: dict[str, Placement] = {}
    for p in layout.placements:
        if p.tag in got:
            add(LayoutIssue("DUPLICATE_PLACEMENT", f"etiqueta colocada más de una vez: {p.tag}", p.tag))
        got[p.tag] = p
    for tag in sorted(set(wanted) - set(got)):
        add(LayoutIssue("MISSING_COMPONENT", f"componente del encargo sin colocar: {tag}", tag))
    for tag in sorted(set(got) - set(wanted)):
        add(LayoutIssue("UNEXPECTED_COMPONENT", f"componente que no está en el encargo: {tag}", tag))
    for tag, p in got.items():
        if tag in wanted and (p.manufacturer, p.reference) != wanted[tag]:
            add(LayoutIssue("REFERENCE_CHANGED", f"{tag} no coincide con la referencia del encargo", tag))

    usable = Rect(plate.x0 + profile.margin_mm, plate.y0 + profile.margin_mm, plate.x1 - profile.margin_mm, plate.y1 - profile.margin_mm)
    rects: dict[str, Rect] = {}
    for tag, p in got.items():
        if not isinstance(p.position, (list, tuple)) or len(p.position) != 2:
            add(LayoutIssue("INVALID_GEOMETRY", f"{tag}: posición inválida", tag))
            continue
        x, y = p.position
        if isinstance(x, bool) or isinstance(y, bool) or not isinstance(x, (int, float)) or not isinstance(y, (int, float)):
            add(LayoutIssue("INVALID_GEOMETRY", f"{tag}: posición no numérica", tag))
            continue
        try:
            xf, yf = float(x), float(y)
        except OverflowError:
            add(LayoutIssue("INVALID_GEOMETRY", f"{tag}: posición no representable", tag))
            continue
        if not math.isfinite(xf) or not math.isfinite(yf):
            add(LayoutIssue("INVALID_GEOMETRY", f"{tag}: posición no finita", tag))
            continue
        asset = resolve(p.manufacturer, p.reference)
        if asset is None:
            add(LayoutIssue("NO_FOOTPRINT", f"{tag}: sin huella en el catálogo", tag))
            continue
        w = getattr(asset, "width_mm", None)
        h = getattr(asset, "height_mm", None)
        dx = getattr(asset, "ins_dx_mm", None)
        dy = getattr(asset, "ins_dy_mm", None)
        for dim_name, dim_value in (("width_mm", w), ("height_mm", h), ("ins_dx_mm", dx), ("ins_dy_mm", dy)):
            if (not isinstance(dim_value, (int, float)) or isinstance(dim_value, bool)):
                add(LayoutIssue("INVALID_FOOTPRINT", f"{tag}: {dim_name} no numérico", tag))
                break
        else:
            try:
                wf, hf, dxf, dyf = float(w), float(h), float(dx or 0.0), float(dy or 0.0)
            except OverflowError:
                add(LayoutIssue("INVALID_FOOTPRINT", f"{tag}: dimensiones de huella no representables", tag))
                continue
            if not math.isfinite(wf) or not math.isfinite(hf) or wf <= 0 or hf <= 0:
                add(LayoutIssue("INVALID_FOOTPRINT", f"{tag}: dimensiones de huella inválidas", tag))
                continue
            if not math.isfinite(dxf) or not math.isfinite(dyf):
                add(LayoutIssue("INVALID_FOOTPRINT", f"{tag}: ins_dx/ins_dy no finitos", tag))
                continue
        try:
            rect = footprint_rect(p.position, p.rotation_deg, asset)
        except CadError as exc:
            add(LayoutIssue("INVALID_ROTATION", f"{tag}: {exc.message}", tag))
            continue
        rects[tag] = rect
        if rect.x0 < usable.x0 - tol or rect.y0 < usable.y0 - tol or rect.x1 > usable.x1 + tol or rect.y1 > usable.y1 + tol:
            add(LayoutIssue("OUTSIDE_PLATE", f"{tag} queda fuera de la placa útil (con margen {profile.margin_mm} mm)", tag))
        if p.rotation_deg not in _orientations(profile):
            add(LayoutIssue("ROTATION_NOT_ALLOWED", f"{tag} girado {p.rotation_deg}° y el perfil solo permite {_orientations(profile)}", tag))
        rail = rails.get(p.rail_id or "")
        if rail is None:
            add(LayoutIssue("UNKNOWN_RAIL", f"{tag} asignado al carril inexistente {p.rail_id!r}", tag))
        elif (
            abs(rect.y0 - rail_y0(profile, rail, rect.height)) > tol
            or rect.height > rail.band_height_mm + tol
            or rect.x0 < rail.x_start_mm - tol
            or rect.x1 > rail.x_end_mm + tol
        ):
            add(LayoutIssue("OUTSIDE_RAIL", f"{tag} no está apoyado dentro de la franja del carril {rail.rail_id}", tag))
        for ex in _keepouts(profile):
            if _overlaps(rect, ex, tol):
                add(LayoutIssue("IN_EXCLUSION_ZONE", f"{tag} invade una zona de exclusión o canaleta", tag))

    tags = sorted(rects)
    for i, a in enumerate(tags):
        for b in tags[i + 1 :]:
            if _overlaps(rects[a], rects[b], tol):
                add(LayoutIssue("OVERLAP", f"{a} y {b} se solapan", f"{a},{b}"))
            else:
                extra = _group_extra(profile, got[a].group, got[b].group)
                if not _separated(rects[a], rects[b], profile.gap_x_mm + extra, profile.gap_y_mm + extra, tol):
                    add(
                        LayoutIssue(
                            "GAP_VIOLATION",
                            f"{a} y {b} incumplen la separación mínima ({profile.gap_x_mm + extra}/{profile.gap_y_mm + extra} mm)",
                            f"{a},{b}",
                        )
                    )
    return issues


__all__ = [
    "Footprint",
    "Layout",
    "LayoutIssue",
    "MountingProfile",
    "Placement",
    "RailSpec",
    "Rect",
    "Unplaced",
    "UnplacedReason",
    "check_layout",
    "footprint_rect",
    "insertion_for",
    "profile_from_dict",
    "solve",
    "validate_profile",
]
