import math

from autocad_agentico.contracts.connections import spec_from_dict
from autocad_agentico.services.wiring import channel_fill, plan_terminals

SPEC = spec_from_dict({"connections": [
    {"connection_id": "C1", "from_tag": "Q1", "to_tag": "X1", "section_mm2": 2.5},
    {"connection_id": "C2", "from_tag": "Q1", "to_tag": "X1", "section_mm2": 2.5},
    {"connection_id": "C3", "from_tag": "K1", "to_tag": "X1", "section_mm2": 6},
    {"connection_id": "C4", "from_tag": "PE", "to_tag": "X1", "section_mm2": 6, "function": "PE"},
    {"connection_id": "C5", "from_tag": "A", "to_tag": "X1"},
]})
FAMILY = {2.5: "WDU2.5", 6.0: "WDU6"}


def test_bornas_por_familia_pe_y_topes_con_faltantes_explicitos():
    plan = plan_terminals(SPEC, FAMILY, strips={"X1": ["C1", "C2", "C3", "C4"]}, stops_per_strip=2, pe_reference="WPE6")
    assert dict(plan.by_reference) == {"WDU2.5": 2, "WDU6": 1, "WPE6": 1} and plan.end_stops == 2 and plan.complete()
    partial = plan_terminals(SPEC, FAMILY, strips={"X1": ["C5", "C9"]}, stops_per_strip=None)
    assert not partial.complete() and any("sin sección" in m for m in partial.missing) and any("desconocida" in m for m in partial.missing)
    assert any("topes" in m for m in partial.missing)
    assert not plan_terminals(SPEC, {}, strips={"X1": ["C1"]}, stops_per_strip=2).complete()  # sin familia: no se inventa
    assert not plan_terminals(SPEC, FAMILY, strips={"X1": ["C4"]}, stops_per_strip=2).complete()  # PE sin referencia


def test_ocupacion_de_canaleta_exige_factor_y_diametros():
    ds = [5.0] * 10
    r = channel_fill(ds, 40, 60, 0.5)
    assert math.isclose(r["fill"], 10 * math.pi * 25 / 4 / 2400, rel_tol=1e-3) and r["status"] == "cumple"
    assert channel_fill(ds, 40, 60, 0.05)["status"] == "incumple"
    assert channel_fill(ds, 40, 60, None)["status"] == "pendiente_datos"
    assert channel_fill([5.0, None], 40, 60, 0.5)["status"] == "pendiente_datos"
    assert channel_fill(ds, 0, 60, 0.5)["status"] == "pendiente_datos"
