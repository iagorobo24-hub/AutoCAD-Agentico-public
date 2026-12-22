"""Unidades: toda geometría interna se normaliza a milímetros (INSUNITS=4)."""

from __future__ import annotations

import math

from autocad_agentico.contracts.errors import CadError, CadErrorCode

# Milímetros por unidad. Solo unidades declaradas: lo demás se rechaza.
_TO_MM = {"mm": 1.0, "cm": 10.0, "m": 1000.0, "in": 25.4}

# Valor de INSUNITS de AutoCAD por unidad (4 = milímetros).
INSUNITS = {"mm": 4, "cm": 5, "m": 6, "in": 1}

INTERNAL_UNITS = "mm"


def finite_number(value: object) -> bool:
    """Número finito representable sin OverflowError por enteros JSON enormes."""
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value)
    except (OverflowError, ValueError):
        return False


def factor_to_mm(units: str) -> float:
    try:
        return _TO_MM[units]
    except KeyError:
        raise CadError(CadErrorCode.INVALID_UNITS, f"unidades no soportadas: {units!r}") from None


def check_document_units(insunits: int | None) -> None:
    """El documento debe estar en mm; sin unidades utilizables no se opera."""
    if insunits != INSUNITS[INTERNAL_UNITS]:
        raise CadError(
            CadErrorCode.INVALID_UNITS,
            f"el documento tiene INSUNITS={insunits!r}; se exige {INSUNITS[INTERNAL_UNITS]} (mm)",
        )
