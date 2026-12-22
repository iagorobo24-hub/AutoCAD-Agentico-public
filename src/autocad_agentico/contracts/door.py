"""Elementos de puerta (pulsadores, pilotos, selectores...) con su posición para fabricación.

Las posiciones son DATOS del encargo (las fija la persona o el esquema), nunca valores por defecto. Cada elemento va con su
diámetro de taladro; el centro se mide desde la esquina inferior izquierda de la puerta, vista frontal exterior.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from autocad_agentico.contracts.errors import CadError, CadErrorCode


def _fail(message: str) -> CadError:
    return CadError(CadErrorCode.VALIDATION_FAILED, message)


@dataclass(frozen=True)
class DoorElement:
    tag: str
    description: str
    diameter_mm: float  # diámetro del taladro
    x_mm: float  # centro, desde el borde izquierdo de la puerta
    y_mm: float  # centro, desde el borde inferior de la puerta


@dataclass(frozen=True)
class DoorSpec:
    width_mm: float
    height_mm: float
    elements: tuple[DoorElement, ...]
    margin_mm: float = 0.0  # distancia mínima del borde del taladro al canto de la puerta

    def validate(self) -> None:
        for value in (self.width_mm, self.height_mm):
            if not math.isfinite(value) or value <= 0:
                raise _fail("la puerta necesita ancho y alto positivos")
        tags = [e.tag for e in self.elements]
        if len(set(tags)) != len(tags):
            raise _fail("etiquetas de puerta repetidas")
        for e in self.elements:
            if not e.tag or not all(math.isfinite(v) for v in (e.diameter_mm, e.x_mm, e.y_mm)) or e.diameter_mm <= 0:
                raise _fail(f"elemento de puerta {e.tag!r} inválido")
            r = e.diameter_mm / 2 + self.margin_mm
            if e.x_mm - r < 0 or e.x_mm + r > self.width_mm or e.y_mm - r < 0 or e.y_mm + r > self.height_mm:
                raise _fail(f"el elemento {e.tag} queda fuera de la puerta o más cerca del canto que {self.margin_mm:g} mm")
        for i, a in enumerate(self.elements):
            for b in self.elements[i + 1 :]:
                if math.hypot(a.x_mm - b.x_mm, a.y_mm - b.y_mm) < (a.diameter_mm + b.diameter_mm) / 2:
                    raise _fail(f"los taladros de {a.tag} y {b.tag} se solapan")


def door_from_dict(raw: dict[str, Any]) -> DoorSpec:
    elements = tuple(
        DoorElement(str(e["tag"]), str(e.get("description", "")), float(e["diameter_mm"]), float(e["x_mm"]), float(e["y_mm"])) for e in raw.get("elements", [])
    )
    spec = DoorSpec(float(raw["width_mm"]), float(raw["height_mm"]), elements, float(raw.get("margin_mm", 0.0)))
    spec.validate()
    return spec


def hole_block_name(diameter_mm: float) -> str:
    return f"CAD_PROPIO_PUERTA_D{round(diameter_mm * 10)}"
