import ezdxf
import pytest
from ezdxf import bbox

from autocad_agentico.contracts.errors import CadError
from autocad_agentico.services import canaleta
from autocad_agentico.services.canaleta import ChannelAsset

ASSET = ChannelAsset("CAD_X_CAN_top_A", 40.0, 100.0)


def sample_doc():
    """Muestra SINTETICA de 40x100 (solo para probar el alargado; la geometria real es de terceros y no se versiona)."""
    doc = ezdxf.new("R2018", setup=False)
    block = doc.blocks.new(ASSET.block_name)
    block.add_line((0, 0), (0, 100))
    block.add_line((40, 0), (40, 100))
    block.add_line((0, 0), (40, 0))  # testero inicial
    block.add_line((0, 100), (40, 100))  # testero final
    block.add_circle((20, 25), 3)  # «ranura» entera
    block.add_circle((20, 78), 3)
    return doc


def test_cada_tramo_es_una_sola_insercion_horizontal_o_vertical():
    name, point, rot, length = canaleta.placement((40, 107, 460, 147), ASSET)
    assert name == "CAD_X_CAN_top_A_L4200" and point == (460, 107) and rot == 90.0 and length == 420
    name, point, rot, length = canaleta.placement((0, 40, 40, 410), ASSET)
    assert name.endswith("_L3700") and point == (0, 40) and rot == 0.0 and length == 370


def test_ancho_distinto_al_de_la_canaleta_homologada_se_rechaza_sin_adaptar():
    with pytest.raises(CadError, match="ancho"):
        canaleta.placement((0, 0, 400, 60), ASSET)
    with pytest.raises(CadError):
        canaleta.placement((0, 0, 0, 40), ASSET)


def test_bloque_alargado_repite_la_muestra_sin_costuras_y_recorta_el_resto():
    doc = sample_doc()
    name = canaleta.add_length_block(doc, ASSET, 250.0)
    block = doc.blocks.get(name)
    box = bbox.extents(block)
    assert round(box.size.y, 6) == 250.0 and round(box.size.x, 6) == 40.0
    kinds = [e.dxftype() for e in block]
    assert kinds.count("CIRCLE") == 5  # 2 muestras completas x 2 ranuras + la de y=25 del resto; la de y=78 cruza el corte y se omite
    horizontales = sorted(round(e.dxf.start.y, 6) for e in block if e.dxftype() == "LINE" and e.dxf.start.y == e.dxf.end.y)
    assert horizontales == [0.0, 250.0]  # solo testeros en los extremos: sin costuras en y=100 ni y=200
    assert canaleta.add_length_block(doc, ASSET, 250.0) == name  # idempotente


def test_longitud_multiplo_de_la_muestra_no_deja_resto_ni_costura():
    doc = sample_doc()
    block = doc.blocks.get(canaleta.add_length_block(doc, ASSET, 200.0))
    horizontales = sorted(round(e.dxf.start.y, 6) for e in block if e.dxftype() == "LINE" and e.dxf.start.y == e.dxf.end.y)
    assert horizontales == [0.0, 200.0] and bbox.extents(block).size.y == 200.0


def test_barras_comerciales_por_longitud_total():
    assert canaleta.sticks(2580, ASSET) == 2 and canaleta.sticks(2000, ASSET) == 1 and canaleta.sticks(2001, ASSET) == 2
