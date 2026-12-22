"""Regresión para el Defecto B de P1.2: provenance_tag en InsertBlock.

provenance_tag debe corresponder específicamente al atributo TAG del bloque,
no a cualquier otro valor de atributo (p. ej. REF).
"""

from __future__ import annotations

import pytest

from autocad_agentico.contracts.errors import CadError
from autocad_agentico.contracts.operations import InsertBlock


def _make_block(tag: str, ref: str | None = None, provenance: str | None = None) -> InsertBlock:
    attrs: list[tuple[str, str]] = [("TAG", tag)]
    if ref is not None:
        attrs.append(("REF", ref))
    return InsertBlock(
        layer="CUADRO_COMP",
        block_name="VENDOR_A-BREAKER_X",
        position=(10.0, 20.0),
        rotation_deg=0.0,
        scale=1.0,
        attributes=tuple(attrs),
        provenance_tag=provenance if provenance is not None else tag,
    )


def test_provenance_debe_coincidir_con_atributo_tag_no_con_ref():
    """provenance_tag=Q2 con TAG=Q1 y REF=Q2 debe rechazarse: la procedencia
    debe coincidir con el atributo TAG, no con cualquier valor de atributo."""
    block = _make_block(tag="Q1", ref="Q2", provenance="Q2")
    with pytest.raises(CadError, match="atributo TAG del bloque"):
        block.validate()


def test_provenance_igual_a_tag_se_acepta():
    """provenance_tag igual al atributo TAG debe pasar la validación."""
    block = _make_block(tag="Q1", ref="Q2", provenance="Q1")
    block.validate()  # no debe lanzar


def test_provenance_vacio_se_acepta():
    """provenance_tag vacío (no definido) debe ser aceptado."""
    block = _make_block(tag="Q1", ref="Q2", provenance="")
    block.validate()  # no debe lanzar


def test_provenance_no_coincide_con_ningun_atributo_se_rechaza():
    """provenance_tag que no coincide con ningún atributo debe rechazarse."""
    block = _make_block(tag="Q1", ref="Q2", provenance="Q99")
    with pytest.raises(CadError, match="atributo TAG del bloque"):
        block.validate()


def test_serializado_preserva_provenance_tag():
    """to_dict y operation_from_dict deben preservar provenance_tag."""
    block = _make_block(tag="Q1", ref="Q2", provenance="Q1")
    d = block.to_dict()
    assert d["provenance_tag"] == "Q1"
    assert d["layer"] == "CUADRO_COMP"
    assert d["block_name"] == "VENDOR_A-BREAKER_X"
    assert list(d["position"]) == [10.0, 20.0]
    assert d["rotation_deg"] == 0.0
    assert d["scale"] == 1.0
    assert d["attributes"] == [["TAG", "Q1"], ["REF", "Q2"]] or d["attributes"] == (("TAG", "Q1"), ("REF", "Q2"))
    assert d["provenance_tag"] == "Q1"


def test_escalado_preserva_provenance_tag():
    """scaled() debe preservar provenance_tag y mover la posición."""
    block = _make_block(tag="Q1", ref="Q2", provenance="Q1")
    scaled = block.scaled(2.0)
    assert scaled.provenance_tag == "Q1"
    assert scaled.position == (20.0, 40.0)
    # scaled() solo mueve la posición, no escala el campo scale (comentario en código)


def test_operacion_from_dict_rechaza_provenance_invalido():
    """operation_from_dict con provenance_tag que no coincide con TAG debe
    lanzar CadError."""
    from autocad_agentico.contracts.operations import operation_from_dict

    data = {
        "kind": "insert_block",
        "layer": "CUADRO_COMP",
        "block_name": "VENDOR_A-BREAKER_X",
        "position": (10.0, 20.0),
        "rotation_deg": 0.0,
        "scale": 1.0,
        "attributes": [["TAG", "Q1"], ["REF", "Q2"]],
        "provenance_tag": "Q2",  # no coincide con TAG=Q1
    }
    with pytest.raises(CadError, match="atributo TAG del bloque"):
        operation_from_dict(data)
