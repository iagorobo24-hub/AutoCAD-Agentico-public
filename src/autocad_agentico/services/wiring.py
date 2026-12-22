"""E-03/E-04 (cálculo con parámetros EXPLÍCITOS): bornas necesarias y ocupación de canaleta.

No hay valores por defecto de ingeniería: la familia de bornas por sección y el factor de llenado máximo los aporta el
perfil/técnico (o la ficha del fabricante). Sin ellos el resultado es `pendiente_datos`, nunca un número inventado.
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from autocad_agentico.contracts.connections import ElectricalSpec


@dataclass
class TerminalPlan:
    by_reference: Counter = field(default_factory=Counter)  # referencia de borna -> unidades
    missing: list[str] = field(default_factory=list)  # conexiones sin datos o sin familia
    end_stops: int = 0

    def complete(self) -> bool:
        return not self.missing


def plan_terminals(spec: ElectricalSpec, family_by_section: dict[float, str], *, strips: dict[str, list[str]], stops_per_strip: int | None, pe_reference: str | None = None) -> TerminalPlan:
    """`strips`: nombre de regleta -> ids de conexión que terminan en ella (1 borna por conexión y extremo en regleta).

    `stops_per_strip`: topes por regleta (dato del técnico/fabricante; None = no definido → se informa como faltante).
    """
    plan = TerminalPlan()
    by_id = {c.connection_id: c for c in spec.connections}
    if stops_per_strip is not None and (
        isinstance(stops_per_strip, bool) or not isinstance(stops_per_strip, int)
        or stops_per_strip < 0
    ):
        plan.missing.append("topes por regleta: cantidad inválida")
        return plan
    for strip, ids in strips.items():
        seen: set[str] = set()
        for cid in ids:
            if cid in seen:
                plan.missing.append(f"{strip}: conexión duplicada {cid}")
                continue
            seen.add(cid)
            conn = by_id.get(cid)
            if conn is None:
                plan.missing.append(f"{strip}: conexión desconocida {cid}")
                continue
            if conn.section_mm2 is None:
                plan.missing.append(f"{cid}: sin sección")
                continue
            ref = family_by_section.get(conn.section_mm2)
            if ref is None:
                plan.missing.append(f"{cid}: sin familia de borna para {conn.section_mm2} mm²")
                continue
            if (conn.function or "").upper() == "PE":
                if pe_reference is None:
                    plan.missing.append(f"{cid}: borna PE sin referencia definida")
                    continue
                ref = pe_reference
            plan.by_reference[ref] += 1
        if stops_per_strip is None:
            plan.missing.append(f"{strip}: topes por regleta no definidos")
        else:
            plan.end_stops += stops_per_strip
    return plan


def channel_fill(
    outer_diameters_mm: list[float | None],
    inner_width_mm: float,
    inner_height_mm: float,
    max_fill: float | None,
    *,
    channel_id: str | int | None = None,
) -> dict[str, Any]:
    """Ocupación = Σ(π·d²/4) / (ancho·alto interiores). `max_fill` (0-1) lo fija el técnico; sin él no se concluye.

    `channel_id` permite casar cada resultado con el tramo declarado del encargo; sin él, CAN-01
    no puede afirmar que están todos los tramos.
    """
    def tagged(result: dict[str, Any]) -> dict[str, Any]:
        return {**result, "channel_id": channel_id} if channel_id is not None else result
    if any(d is None for d in outer_diameters_mm):
        return tagged({"status": "pendiente_datos", "detail": "hay conductores sin diámetro exterior"})
    if any(
        isinstance(d, bool) or not isinstance(d, (int, float))
        or not math.isfinite(d) or d <= 0
        for d in outer_diameters_mm
    ):
        return tagged({"status": "pendiente_datos", "detail": "diámetro exterior no válido"})
    if any(
        isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v <= 0
        for v in (inner_width_mm, inner_height_mm)
    ):
        return tagged({"status": "pendiente_datos", "detail": "dimensiones interiores de canaleta inválidas"})
    if max_fill is not None and (
        isinstance(max_fill, bool) or not isinstance(max_fill, (int, float))
        or not math.isfinite(max_fill) or not 0 < max_fill <= 1
    ):
        return tagged({"status": "pendiente_datos", "detail": "factor de llenado máximo inválido (0, 1]"})
    used = sum(math.pi * d * d / 4 for d in outer_diameters_mm)  # type: ignore[operator]
    fill = used / (inner_width_mm * inner_height_mm)
    result: dict[str, Any] = {"fill": round(fill, 4), "conductors": len(outer_diameters_mm), "used_mm2": round(used, 2)}
    if max_fill is None:
        return tagged({**result, "status": "pendiente_datos", "detail": "factor de llenado máximo no definido"})
    return tagged({**result, "status": "cumple" if fill <= max_fill else "incumple", "max_fill": max_fill})
