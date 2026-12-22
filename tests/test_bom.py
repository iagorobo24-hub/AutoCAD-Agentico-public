from dataclasses import dataclass
from typing import ClassVar

import pytest

from autocad_agentico.contracts.order import Component, OrderSpec
from autocad_agentico.services.bom import assert_no_economic_data, bom_csv, build_bom, cloud_view


@dataclass
class Asset:
    title: str = "Magnetotérmico"


ORDER = OrderSpec("P", "A", "0.1", "ARM", "mm", 300.0, 300.0, (Component("VENDOR_A", "BREAKER_X", ("Q1", "Q2")), Component("VENDOR_B", "CONTACTOR_Z", ("K1",))))


class Info:
    entities: ClassVar[list] = [{"type": "INSERT", "attribs": {"ASSET_ID": "VENDOR_A/BREAKER_X"}}] * 2 + [{"type": "INSERT", "attribs": {"ASSET_ID": "VENDOR_B/CONTACTOR_Z"}}]


def test_bom_coincide_con_dibujo_y_marca_pendientes():
    bom = build_bom(ORDER, lambda m, r: Asset(), Info())
    assert bom["coincide_con_cad"] and not bom["completa"] and "bornas_y_accesorios" in bom["pendientes"]
    assert [l["cantidad"] for l in bom["lines"]] == [2, 1]
    assert bom_csv(bom).splitlines()[1] == "1;VENDOR_A;BREAKER_X;Magnetotérmico;2;Q1,Q2;montado_en_cad"


def test_diferencia_con_el_dibujo_y_referencia_sin_catalogo():
    class Short:
        entities: ClassVar[list] = [{"type": "INSERT", "attribs": {"ASSET_ID": "VENDOR_A/BREAKER_X"}}]

    bom = build_bom(ORDER, lambda m, r: None if r == "CONTACTOR_Z" else Asset(), Short())
    assert not bom["coincide_con_cad"]
    assert any("encargo 2, dibujo 1" in p for p in bom["problems"]) and any("sin entrada" in p for p in bom["problems"])


def test_precio_completo_o_faltante_y_nunca_sale_en_la_vista_cloud():
    full = {"price": 12.5, "unit": "ud", "currency": "EUR", "tariff": "T-2026", "tariff_date": "2026-09-01"}
    lookup = lambda m, r: full if r == "BREAKER_X" else {"price": 3.0}
    bom = build_bom(ORDER, lambda m, r: Asset(), price_lookup=lookup)
    assert bom["lines"][0]["precio"]["estado"] == "ok"
    assert bom["lines"][1]["precio"]["estado"] == "faltante" and "currency" in bom["lines"][1]["precio"]["faltan"]
    view = cloud_view(bom)
    assert_no_economic_data(view)
    assert "12.5" not in str(view) and "precio" not in str(view)
    with pytest.raises(ValueError):
        assert_no_economic_data(bom)
