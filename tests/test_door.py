import pytest

from autocad_agentico.contracts.door import door_from_dict, hole_block_name
from autocad_agentico.contracts.errors import CadError


def spec(**over):
    raw = {"width_mm": 700, "height_mm": 700, "margin_mm": 20, "elements": [
        {"tag": "S1", "description": "MARCHA", "diameter_mm": 22.5, "x_mm": 200, "y_mm": 440},
        {"tag": "S2", "description": "PARO", "diameter_mm": 22.5, "x_mm": 350, "y_mm": 440},
    ]}
    raw.update(over)
    return door_from_dict(raw)


def test_puerta_valida_y_nombre_de_bloque_por_diametro():
    assert len(spec().elements) == 2 and hole_block_name(22.5) == "CAD_PROPIO_PUERTA_D225"


def test_puerta_rechaza_fuera_de_canto_solape_y_etiquetas_repetidas():
    bad = {"tag": "S9", "description": "", "diameter_mm": 22.5, "x_mm": 25, "y_mm": 300}
    with pytest.raises(CadError, match="canto"):
        spec(elements=[bad])
    with pytest.raises(CadError, match="solapan"):
        spec(elements=[{"tag": "A", "diameter_mm": 22.5, "x_mm": 200, "y_mm": 300}, {"tag": "B", "diameter_mm": 22.5, "x_mm": 210, "y_mm": 300}])
    with pytest.raises(CadError, match="repetidas"):
        spec(elements=[{"tag": "A", "diameter_mm": 22.5, "x_mm": 200, "y_mm": 300}, {"tag": "A", "diameter_mm": 22.5, "x_mm": 300, "y_mm": 300}])
