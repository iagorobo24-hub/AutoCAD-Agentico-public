"""Regresión para el Defecto A de P1.2: _match() de verify.py.

La falta de datos obligatorios en una entidad DXF (rotation, scale)
debe impedir una coincidencia verificada con una operación de plan.
No se aceptan valores por defecto que oculten entidades incompletas.
"""

from __future__ import annotations

from autocad_agentico.contracts.operations import AddDimension, InsertBlock
from autocad_agentico.services.verify import _match


def _make_insert(tag: str = "Q1") -> InsertBlock:
    return InsertBlock(
        layer="CUADRO_COMP",
        block_name="VENDOR_A-BREAKER_X",
        position=(10.0, 20.0),
        rotation_deg=0.0,
        scale=1.0,
        attributes=(("TAG", tag),),
        provenance_tag=tag,
    )


def _entity_without_rotation(tag: str = "Q1") -> dict:
    return {
        "type": "INSERT",
        "handle": "A1",
        "layer": "CUADRO_COMP",
        "name": "VENDOR_A-BREAKER_X",
        "insert": (10.0, 20.0),
        "scale": 1.0,
        # Falta "rotation" deliberadamente
        "attribs": {"TAG": tag},
    }


def _entity_without_scale(tag: str = "Q1") -> dict:
    return {
        "type": "INSERT",
        "handle": "A1",
        "layer": "CUADRO_COMP",
        "name": "VENDOR_A-BREAKER_X",
        "insert": (10.0, 20.0),
        "rotation": 0.0,
        # Falta "scale" deliberadamente
        "attribs": {"TAG": tag},
    }


def _entity_with_nonfinite_rotation(tag: str = "Q1") -> dict:
    return {
        "type": "INSERT",
        "handle": "A1",
        "layer": "CUADRO_COMP",
        "name": "VENDOR_A-BREAKER_X",
        "insert": (10.0, 20.0),
        "rotation": float("nan"),
        "scale": 1.0,
        "attribs": {"TAG": tag},
    }


def _entity_with_nonfinite_scale(tag: str = "Q1") -> dict:
    return {
        "type": "INSERT",
        "handle": "A1",
        "layer": "CUADRO_COMP",
        "name": "VENDOR_A-BREAKER_X",
        "insert": (10.0, 20.0),
        "rotation": 0.0,
        "scale": float("inf"),
        "attribs": {"TAG": tag},
    }


def test_insert_sin_rotation_no_coincide_con_operacion_rotacion_cero():
    """Una entidad DXF sin campo rotation no debe coincidir aunque la
    operación tenga rotación 0. La falta del dato impide la coincidencia."""
    op = _make_insert()
    entity = _entity_without_rotation()
    assert _match(op, entity, 1e-6) is False


def test_insert_sin_scale_no_coincide_con_operacion_escala_uno():
    """Una entidad DXF sin campo scale no debe coincidir aunque la
    operación tenga escala 1. La falta del dato impide la coincidencia."""
    op = _make_insert()
    entity = _entity_without_scale()
    assert _match(op, entity, 1e-6) is False


def test_insert_con_rotation_no_finito_no_coincide():
    """Una entidad con rotation NaN no debe coincidir con operación
    de rotación finita."""
    op = _make_insert()
    entity = _entity_with_nonfinite_rotation()
    assert _match(op, entity, 1e-6) is False


def test_insert_con_scale_no_finito_no_coincide():
    """Una entidad con scale infinito no debe coincidir con operación
    de escala finita."""
    op = _make_insert()
    entity = _entity_with_nonfinite_scale()
    assert _match(op, entity, 1e-6) is False


def test_insert_con_rotation_y_scale_completos_coincide():
    """Una entidad completa con rotation y scale debe coincidir."""
    op = _make_insert()
    entity = {
        "type": "INSERT",
        "handle": "A1",
        "layer": "CUADRO_COMP",
        "name": "VENDOR_A-BREAKER_X",
        "insert": (10.0, 20.0),
        "rotation": 0.0,
        "scale": 1.0,
        "attribs": {"TAG": "Q1"},
    }
    assert _match(op, entity, 1e-6) is True


def test_insert_con_rotacion_no_cero_no_coincide_con_operacion_cero():
    """Una entidad con rotation 45 no debe coincidir con operación de rotación 0."""
    op = _make_insert()
    entity = {
        "type": "INSERT",
        "handle": "A1",
        "layer": "CUADRO_COMP",
        "name": "VENDOR_A-BREAKER_X",
        "insert": (10.0, 20.0),
        "rotation": 45.0,
        "scale": 1.0,
        "attribs": {"TAG": "Q1"},
    }
    assert _match(op, entity, 1e-6) is False


def test_dimension_sin_p1_no_coincide():
    """Una DIMENSION sin campo p1 no debe coincidir."""
    op = AddDimension(
        layer="CUADRO_COTAS",
        p1=(0.0, 0.0),
        p2=(100.0, 0.0),
        offset=10.0,
        orientation="horizontal",
        text_height=2.5,
    )
    entity = {
        "type": "DIMENSION",
        "layer": "CUADRO_COTAS",
        "measurement": 100.0,
        # Falta "p1"
        "p2": (100.0, 0.0),
        "dimline": (50.0, 0.0, 50.0, -10.0),
    }
    assert _match(op, entity, 1e-6) is False
