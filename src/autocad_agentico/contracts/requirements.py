"""Requisitos de un encargo de cuadro (fases F0/F4 del plan).

Estructura mínima, orientada a ser traducida a JSON Schema en F2-01.
El agente nunca inventa valores: lo que no esté en el encargo o en el
perfil de estándares se rechaza o se pregunta al operador.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class RequirementStatus(str, Enum):
    """Ciclo del encargo según ADR-004."""

    RECEIVED = "recibido"
    VALIDATED = "validado"
    PROPOSED = "propuesto"
    EXECUTING = "ejecutando"
    SAVED = "guardado"
    REOPENED = "reabierto"
    VERIFIED = "verificado"
    READY_FOR_REVIEW = "listo_para_revision"
    ACCEPTED = "aceptado"
    REJECTED = "rechazado"


@dataclass(frozen=True)
class LaneSpec:
    """Un carril del cuadro: familia, cantidad y restricciones."""

    family: str
    quantity: int
    module_width_mm: float | None = None
    notes: str | None = None

    def __post_init__(self) -> None:
        if self.quantity < 0:
            raise ValueError("quantity no puede ser negativa")


@dataclass(frozen=True)
class MountingSpec:
    """Reglas de montaje: separaciones mínimas y tolerancias."""

    min_clearance_mm: float | None = None
    tolerances_mm: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class FrameRequirements:
    """Encargo de un cuadro: identificación, unidades y componentes."""

    order_id: str
    profile: str
    units: str  # p. ej. "mm"; la validación de unidades es explícita
    plate_width_mm: float
    plate_height_mm: float
    lanes: list[LaneSpec] = field(default_factory=list)
    mounting: MountingSpec = field(default_factory=MountingSpec)
    status: RequirementStatus = RequirementStatus.RECEIVED

    def __post_init__(self) -> None:
        if not self.order_id:
            raise ValueError("order_id obligatorio")
        if not self.profile:
            raise ValueError("profile obligatorio (perfil de estándares)")
        if self.units not in {"mm", "cm", "m", "in"}:
            raise ValueError(f"units no soportadas: {self.units!r}")
        if self.plate_width_mm <= 0 or self.plate_height_mm <= 0:
            raise ValueError("dimensiones de placa deben ser positivas")
