"""Independent numeric oracles for rotated block footprint and insertion offset."""

from dataclasses import dataclass

import pytest

from autocad_agentico.services.placement import Rect, footprint_rect, insertion_for


@dataclass(frozen=True)
class _Asset:
    width_mm: float = 20
    height_mm: float = 30
    ins_dx_mm: float = 4
    ins_dy_mm: float = 2


@pytest.mark.parametrize(("angle", "expected_insert"), [
    (0, (104.0, 102.0)),
    (90, (128.0, 104.0)),
    (180, (116.0, 128.0)),
    (270, (102.0, 116.0)),
])
def test_rotated_footprint_manual_oracle(angle, expected_insert):
    # Hand-calculated from a 20x30 rectangle whose local origin is offset (4, 2).
    # Deliberately does not call solve(), a CAD backend or an alternative implementation.
    target = (100.0, 100.0)
    actual_insert = insertion_for(target, angle, _Asset())
    assert actual_insert == pytest.approx(expected_insert, abs=1e-9)
    rect = footprint_rect(actual_insert, angle, _Asset())
    expected_size = (20, 30) if angle in (0, 180) else (30, 20)
    assert rect == Rect(100.0, 100.0, 100.0 + expected_size[0], 100.0 + expected_size[1])
