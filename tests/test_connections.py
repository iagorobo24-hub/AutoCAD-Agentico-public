import pytest

from autocad_agentico.contracts.connections import spec_from_dict
from autocad_agentico.contracts.errors import CadError


def test_faltantes_se_distinguen_de_ceros():
    spec = spec_from_dict({
        "connections": [
            {"connection_id": "C1", "from_tag": "Q1", "to_tag": "K1", "section_mm2": 2.5, "conductor_type": "flexible", "voltage_v": 400, "current_a": 0, "source": "esquema"},
            {"connection_id": "C2", "from_tag": "K1", "to_tag": "M1"},
        ],
        "cable_entries": [{"entry_id": "E1", "cable_count": 2}],
        "ambient": {"temperature_c": -5, "source": "encargo"},
    })
    assert spec.connections[0].current_a == 0.0 and spec.connections[0].missing() == []  # cero declarado = valor
    report = spec.missing_report()
    assert report["C2"] == ["section_mm2", "conductor_type", "voltage_v", "current_a"]
    assert report["entrada:E1"] == ["outer_diameter_mm"] and "ambiente" not in report and spec.ambient.temperature_c == -5


@pytest.mark.parametrize(
    "bad",
    [
        {"connections": [{"connection_id": "C1", "from_tag": "A", "to_tag": "B"}, {"connection_id": "C1", "from_tag": "A", "to_tag": "B"}]},
        {"connections": [{"connection_id": "C1", "from_tag": "A", "to_tag": "B", "section_mm2": -1}]},
        {"connections": [{"connection_id": "C1", "from_tag": "A", "to_tag": "B", "section_mm2": float("nan")}]},
        {"connections": [{"connection_id": "C1", "from_tag": "A", "to_tag": "B", "conductor_type": "magico"}]},
        {"connections": [{"connection_id": "C1", "from_tag": "A"}]},
        {"cable_entries": [{"entry_id": "E", "cable_count": 0}]},
    ],
)
def test_entradas_invalidas(bad):
    with pytest.raises(CadError):
        spec_from_dict(bad)
