"""Regression checks for audit findings: inputs and absolute CAD tolerances."""

import pytest

from autocad_agentico.contracts.errors import CadError
from autocad_agentico.services.placement import profile_from_dict
from autocad_agentico.services.verify import _close
from autocad_agentico.services.wiring import channel_fill


@pytest.mark.parametrize("diameter", [-2.0, 0.0, float("nan"), float("inf"), True])
def test_channel_fill_rejects_invalid_diameter(diameter):
    assert channel_fill([diameter], 40, 60, 0.4)["status"] == "pendiente_datos"


@pytest.mark.parametrize("max_fill", [-0.2, 0.0, 1.1, float("nan"), float("inf"), True])
def test_channel_fill_rejects_invalid_limit(max_fill):
    assert channel_fill([5], 40, 60, max_fill)["status"] == "pendiente_datos"


@pytest.mark.parametrize("dimension", [-1, 0, float("nan"), float("inf")])
def test_channel_fill_rejects_invalid_channel_dimensions(dimension):
    assert channel_fill([5], dimension, 60, 0.4)["status"] == "pendiente_datos"


@pytest.mark.parametrize("value", ["false", 1, [], None])
@pytest.mark.parametrize("field", ["allow_rotation", "center_on_rail"])
def test_profile_rejects_nonboolean_flags(field, value):
    raw = {"version": "audit", "margin_mm": 10, "gap_x_mm": 5,
           "gap_y_mm": 5, "rails": [], field: value}
    with pytest.raises(CadError):
        profile_from_dict(raw)


def test_verification_uses_absolute_tolerance_only():
    assert _close(10_000_000.0, 10_000_000.0000005, 0.000001)
    assert not _close(10_000_000.0, 10_000_000.01, 0.000001)


@pytest.mark.parametrize("stops", [-1, 1.5, True])
def test_terminal_plan_rejects_invalid_stop_count(stops):
    from autocad_agentico.contracts.connections import spec_from_dict
    from autocad_agentico.services.wiring import plan_terminals

    spec = spec_from_dict({"connections": [{"connection_id": "C1", "from_tag": "Q1",
                                            "to_tag": "X1", "section_mm2": 2.5}]})
    plan = plan_terminals(spec, {2.5: "WDU2.5"}, strips={"X1": ["C1"]}, stops_per_strip=stops)
    assert not plan.complete()


def test_terminal_plan_rejects_duplicate_connection_without_double_count():
    from autocad_agentico.contracts.connections import spec_from_dict
    from autocad_agentico.services.wiring import plan_terminals

    spec = spec_from_dict({"connections": [{"connection_id": "C1", "from_tag": "Q1",
                                            "to_tag": "X1", "section_mm2": 2.5}]})
    plan = plan_terminals(spec, {2.5: "WDU2.5"}, strips={"X1": ["C1", "C1"]}, stops_per_strip=2)
    assert not plan.complete()
    assert plan.by_reference["WDU2.5"] == 1
