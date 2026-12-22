"""Pruebas para las operaciones CopyBlock y RotateBlock (Fase D, OC-V2-14).

Verifican:
- Definición y validación de las operaciones.
- Construcción desde JSON (operation_from_dict).
- Aplicación en adaptador offline: CopyBlock crea nueva entidad INSERT,
  RotateBlock modifica rotación de INSERT existente.
- Verificación en verify_plan: entidad nueva para CopyBlock,
  rotación modificada para RotateBlock, preservación de entidades ajenas.
"""
from __future__ import annotations

import hashlib
import math
from pathlib import Path

import ezdxf
import pytest

from autocad_agentico.adapters.offline import OfflineAdapter
from autocad_agentico.contracts.errors import CadError, CadErrorCode
from autocad_agentico.contracts.operations import (
    AddText,
    CopyBlock,
    ModifyLine,
    ModifyLwPolyline,
    ModifyMText,
    ModifyText,
    Plan,
    RotateBlock,
    UpdateBlockAttributes,
    operation_from_dict,
)
from autocad_agentico.services.verify import verify_plan

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _crear_dxf_con_bloque(ruta: Path, nombre_bloque: str = "TEST_BLOCK") -> str:
    """Crea un DXF con un bloque insertado y devuelve el handle real del INSERT."""
    doc = ezdxf.new("R2018")
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    blk = doc.blocks.new(nombre_bloque)
    blk.add_circle((0, 0), 5)
    ref = msp.add_blockref(nombre_bloque, (10, 20), dxfattribs={"layer": "0"})
    doc.saveas(ruta)
    return str(ref.dxf.handle).upper()


def _leer_inserts(ruta: Path):
    doc = ezdxf.readfile(str(ruta))
    return [e for e in doc.modelspace() if e.dxftype() == "INSERT"]


# ---------------------------------------------------------------------------
# Validación de operaciones
# ---------------------------------------------------------------------------


def test_copyblock_validacion():
    op = CopyBlock(handle="1A2B", layer="0", block_name="TEST_BLOCK", source=(10, 20), target=(30, 40))
    op.validate()
    assert op.kind == "copy_block"
    assert op.handle == "1A2B"


def test_copyblock_source_igual_a_target_rechazado():
    with pytest.raises(CadError) as exc:
        CopyBlock(handle="1A2B", block_name="TEST_BLOCK", source=(10, 20), target=(10, 20)).validate()
    assert exc.value.code == CadErrorCode.VALIDATION_FAILED


def test_rotateblock_validacion():
    op = RotateBlock(handle="1A2B", block_name="TEST_BLOCK", angle_deg=45.0)
    op.validate()
    assert op.kind == "rotate_block"


def test_rotateblock_angulo_no_finito_rechazado():
    with pytest.raises(CadError):
        RotateBlock(handle="1A2B", block_name="TEST_BLOCK", angle_deg=math.inf).validate()


def test_operacion_from_dict_copyblock():
    op = operation_from_dict({
        "kind": "copy_block",
        "handle": "1A2B",
        "block_name": "TEST_BLOCK",
        "source": [10, 20],
        "target": [30, 40],
    })
    assert isinstance(op, CopyBlock)
    assert op.source == (10.0, 20.0)
    assert op.target == (30.0, 40.0)


def test_operacion_from_dict_rotateblock():
    op = operation_from_dict({
        "kind": "rotate_block",
        "handle": "1A2B",
        "block_name": "TEST_BLOCK",
        "angle_deg": 90.0,
    })
    assert isinstance(op, RotateBlock)
    assert op.angle_deg == 90.0


# ---------------------------------------------------------------------------
# Aplicación en adaptador offline
# ---------------------------------------------------------------------------


def _aplicar_plan_offline(doc_path: Path, sha_antes: str, ops, tmp_path: Path, request_id: str):
    adapter = OfflineAdapter()
    doc_ref = adapter.open_document(doc_path, read_only=True)
    assert doc_ref.sha256 == sha_antes
    salida = tmp_path / f"salida_{request_id}.dxf"
    plan = Plan(
        request_id=request_id,
        run_id=f"run-{request_id}",
        document_id=str(doc_path),
        expected_revision=sha_antes,
        units="mm",
        ops=ops,
        approved_blocks=frozenset(op.block_name for op in ops if isinstance(op, (CopyBlock, RotateBlock))),
    )
    resultado = adapter.apply_plan(doc_ref, plan, salida)
    return resultado, salida


def test_offline_apply_copyblock_crea_nueva_entidad(tmp_path: Path):
    """CopyBlock crea una nueva entidad INSERT en el DXF de salida."""
    doc_path = tmp_path / "base.dxf"
    handle = _crear_dxf_con_bloque(doc_path, "TEST_BLOCK")
    sha_antes = _sha256_file(doc_path)

    resultado, salida = _aplicar_plan_offline(
        doc_path, sha_antes,
        (CopyBlock(handle=handle, layer="0", block_name="TEST_BLOCK", source=(10, 20), target=(30, 40)),),
        tmp_path, "copy",
    )
    assert resultado.status.name == "OK"
    assert salida.exists()

    inserts = _leer_inserts(salida)
    assert len(inserts) == 2  # original + copia
    copia = [e for e in inserts if (float(e.dxf.insert.x), float(e.dxf.insert.y)) == (30.0, 40.0)]
    assert len(copia) == 1
    assert copia[0].dxf.name == "TEST_BLOCK"
    assert float(copia[0].dxf.rotation) == 0.0
    assert float(copia[0].dxf.xscale) == 1.0


def test_offline_apply_rotateblock_modifica_rotacion(tmp_path: Path):
    """RotateBlock modifica la rotación de un INSERT existente."""
    doc_path = tmp_path / "base.dxf"
    handle = _crear_dxf_con_bloque(doc_path, "TEST_BLOCK")
    sha_antes = _sha256_file(doc_path)

    resultado, salida = _aplicar_plan_offline(
        doc_path, sha_antes,
        (RotateBlock(handle=handle, block_name="TEST_BLOCK", angle_deg=90.0),),
        tmp_path, "rotate",
    )
    assert resultado.status.name == "OK"
    assert salida.exists()

    inserts = _leer_inserts(salida)
    assert len(inserts) == 1  # misma cantidad, solo modificado
    insert = inserts[0]
    assert insert.dxf.handle.upper() == handle
    assert float(insert.dxf.rotation) == 90.0


def test_offline_apply_copyblock_no_modifica_original(tmp_path: Path):
    """El DXF original no se modifica tras aplicar CopyBlock."""
    doc_path = tmp_path / "base.dxf"
    handle = _crear_dxf_con_bloque(doc_path, "TEST_BLOCK")
    sha_original = _sha256_file(doc_path)

    adapter = OfflineAdapter()
    doc_ref = adapter.open_document(doc_path, read_only=True)
    salida = tmp_path / "salida_original.dxf"

    plan = Plan(
        request_id="req-copy2",
        run_id="run-copy2",
        document_id=str(doc_path),
        expected_revision=sha_original,
        units="mm",
        ops=(CopyBlock(handle=handle, layer="0", block_name="TEST_BLOCK", source=(10, 20), target=(30, 40)),),
        approved_blocks=frozenset({"TEST_BLOCK"}),
    )
    adapter.apply_plan(doc_ref, plan, salida)

    sha_despues = _sha256_file(doc_path)
    assert sha_original == sha_despues, "El DXF original fue modificado"


# ---------------------------------------------------------------------------
# Verificación en verify_plan
# ---------------------------------------------------------------------------


def test_verify_plan_copyblock_entidad_nueva(tmp_path: Path):
    """verify_plan detecta que CopyBlock crea una entidad INSERT nueva."""
    doc_path = tmp_path / "base.dxf"
    handle = _crear_dxf_con_bloque(doc_path, "TEST_BLOCK")
    sha_antes = _sha256_file(doc_path)

    adapter = OfflineAdapter()
    doc_ref = adapter.open_document(doc_path, read_only=True)
    info_antes = adapter.inspect_document(doc_ref)

    salida = tmp_path / "salida_v.dxf"
    plan = Plan(
        request_id="req-v",
        run_id="run-v",
        document_id=str(doc_path),
        expected_revision=sha_antes,
        units="mm",
        ops=(CopyBlock(handle=handle, layer="0", block_name="TEST_BLOCK", source=(10, 20), target=(30, 40)),),
        approved_blocks=frozenset({"TEST_BLOCK"}),
    )
    adapter.apply_plan(doc_ref, plan, salida)
    info_despues = adapter.inspect_document(adapter.open_document(salida, read_only=True))

    checks = verify_plan(plan, info_antes, info_despues, tolerance_mm=0.001, base_hash_now=sha_antes)
    nombres_check = [c.name for c in checks]
    assert any("copy_block" in n for n in nombres_check), f"No hay check de copy_block: {nombres_check}"
    assert all(c.passed for c in checks), f"Checks fallaron: {[c for c in checks if not c.passed]}"


def test_verify_plan_rotateblock_entidad_modificada(tmp_path: Path):
    """verify_plan detecta que RotateBlock modifica la rotación del INSERT."""
    doc_path = tmp_path / "base.dxf"
    handle = _crear_dxf_con_bloque(doc_path, "TEST_BLOCK")
    sha_antes = _sha256_file(doc_path)

    adapter = OfflineAdapter()
    doc_ref = adapter.open_document(doc_path, read_only=True)
    info_antes = adapter.inspect_document(doc_ref)

    salida = tmp_path / "salida_v2.dxf"
    plan = Plan(
        request_id="req-v2",
        run_id="run-v2",
        document_id=str(doc_path),
        expected_revision=sha_antes,
        units="mm",
        ops=(RotateBlock(handle=handle, block_name="TEST_BLOCK", angle_deg=90.0),),
        approved_blocks=frozenset({"TEST_BLOCK"}),
    )
    adapter.apply_plan(doc_ref, plan, salida)
    info_despues = adapter.inspect_document(adapter.open_document(salida, read_only=True))

    checks = verify_plan(plan, info_antes, info_despues, tolerance_mm=0.001, base_hash_now=sha_antes)
    nombres_check = [c.name for c in checks]
    # RotateBlock se agrupa en ediciones_incrementales_correctas
    assert any("ediciones_incrementales_correctas" == n for n in nombres_check), f"No hay check de ediciones incrementales: {nombres_check}"
    assert all(c.passed for c in checks), f"Checks fallaron: {[c for c in checks if not c.passed]}"


def test_verify_plan_entidades_ajenas_intactas(tmp_path: Path):
    """verify_plan verifica que entidades ajenas no se modifican."""
    doc_path = tmp_path / "base.dxf"
    doc = ezdxf.new("R2018")
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    msp.add_line((0, 0), (100, 0), dxfattribs={"layer": "0"})
    msp.add_circle((50, 50), 10, dxfattribs={"layer": "0"})
    doc.saveas(doc_path)

    adapter = OfflineAdapter()
    doc_ref = adapter.open_document(doc_path, read_only=True)
    sha_antes = _sha256_file(doc_path)
    info_antes = adapter.inspect_document(doc_ref)

    # Agregar un texto nuevo: no modifica entidades existentes
    salida = tmp_path / "salida_v4.dxf"
    plan = Plan(
        request_id="req-v4",
        run_id="run-v4",
        document_id=str(doc_path),
        expected_revision=sha_antes,
        units="mm",
        ops=(
            AddText(layer="0", position=(200, 200), height=2.5, text="TEXTO_PRUEBA"),
        ),
        approved_blocks=frozenset(),
    )
    resultado = adapter.apply_plan(doc_ref, plan, salida)
    assert resultado.status.name == "OK"
    info_despues = adapter.inspect_document(adapter.open_document(salida, read_only=True))

    checks = verify_plan(plan, info_antes, info_despues, tolerance_mm=0.001, base_hash_now=sha_antes)
    assert any(c.name == "entidades_ajenas_intactas" and c.passed for c in checks)
    assert all(c.passed for c in checks), f"Checks fallaron: {[c for c in checks if not c.passed]}"


# ---------------------------------------------------------------------------
# Helpers para entidades no-bloque
# ---------------------------------------------------------------------------


def _crear_dxf_con_entidades_varias(ruta: Path) -> dict[str, str]:
    """Crea un DXF con TEXT, MTEXT, LINE y LWPOLYLINE; devuelve sus handles."""
    doc = ezdxf.new("R2018")
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    text = msp.add_text("TEXTO_ORIGINAL", height=2.5, dxfattribs={"layer": "0"})
    text.set_placement((10, 20))
    mtext = msp.add_mtext("MTEXTO_ORIGINAL", dxfattribs={"layer": "0"})
    mtext.set_location((50, 60))
    line = msp.add_line((0, 0), (100, 0), dxfattribs={"layer": "0"})
    lw = msp.add_lwpolyline([(0, 0), (10, 0), (10, 10)], close=False, dxfattribs={"layer": "0"})
    doc.saveas(ruta)
    return {
        "text": str(text.dxf.handle).upper(),
        "mtext": str(mtext.dxf.handle).upper(),
        "line": str(line.dxf.handle).upper(),
        "lwpolyline": str(lw.dxf.handle).upper(),
    }


# ---------------------------------------------------------------------------
# UpdateBlockAttributes con valor vacío
# ---------------------------------------------------------------------------


def test_update_block_attributes_valor_vacio():
    """UpdateBlockAttributes admite cadena vacía como valor esperado de atributo."""
    op = UpdateBlockAttributes(
        handle="33",
        block_name="TEST_BLOCK",
        expected=[("FAB", ""), ("TAG", "A1")],
        changes=[("TAG", "B2")],
    )
    op.validate()
    assert list(op.expected) == [("FAB", ""), ("TAG", "A1")]
    assert list(op.changes) == [("TAG", "B2")]


def test_update_block_attributes_rechaza_valor_no_string():
    """UpdateBlockAttributes rechaza valor no-string en expected/changes."""
    with pytest.raises(CadError) as exc:
        UpdateBlockAttributes(
            handle="33", block_name="TEST_BLOCK",
            expected=[("FAB", 123)], changes=[("TAG", "B2")],
        ).validate()
    assert exc.value.code == CadErrorCode.VALIDATION_FAILED


def test_update_block_attributes_rechaza_atributo_inexistente_en_cambios():
    """No se pueden inventar atributos en changes que no existan en expected."""
    with pytest.raises(CadError) as exc:
        UpdateBlockAttributes(
            handle="33", block_name="TEST_BLOCK",
            expected=[("TAG", "A1")], changes=[("NOEXISTE", "valor")],
        ).validate()
    assert exc.value.code == CadErrorCode.VALIDATION_FAILED


def test_operacion_from_dict_update_block_attributes_vacio():
    """UpdateBlockAttributes desde JSON con valor vacío."""
    op = operation_from_dict({
        "kind": "update_block_attributes",
        "handle": "33",
        "block_name": "TEST_BLOCK",
        "expected": [["FAB", ""], ["TAG", "A1"]],
        "changes": [["TAG", "B2"]],
    })
    assert isinstance(op, UpdateBlockAttributes)
    assert op.expected == (("FAB", ""), ("TAG", "A1"))
    assert op.changes == (("TAG", "B2"),)


# ---------------------------------------------------------------------------
# ModifyText / ModifyMText / ModifyLine / ModifyLwPolyline - validación
# ---------------------------------------------------------------------------


def test_modifytext_validacion():
    op = ModifyText(handle="33", text="NUEVO", height=3.5, position=(10, 20), rotation_deg=45.0)
    op.validate()
    assert op.kind == "modify_text"


def test_modifytext_texto_vacio_rechazado():
    with pytest.raises(CadError):
        ModifyText(handle="33", text="").validate()


def test_modifymtext_validacion():
    op = ModifyMText(handle="33", text="NUEVO MTEXTO", height=3.5)
    op.validate()
    assert op.kind == "modify_mtext"


def test_modifyline_validacion():
    op = ModifyLine(handle="33", start=(0, 0), end=(100, 100))
    op.validate()
    assert op.kind == "modify_line"


def test_modifyline_sin_cambios_rechazado():
    with pytest.raises(CadError):
        ModifyLine(handle="33").validate()


def test_modifylwpolyline_validacion():
    op = ModifyLwPolyline(handle="33", points=[(0, 0), (10, 10)], closed=True)
    op.validate()
    assert op.kind == "modify_lwpolyline"


def test_modifylwpolyline_sin_cambios_rechazado():
    with pytest.raises(CadError):
        ModifyLwPolyline(handle="33").validate()


def test_operacion_from_dict_modifytext():
    op = operation_from_dict({
        "kind": "modify_text",
        "handle": "33",
        "text": "CAMBIADO",
        "height": 4.0,
        "position": [200, 300],
        "rotation_deg": 90.0,
    })
    assert isinstance(op, ModifyText)
    assert op.text == "CAMBIADO"
    assert op.height == 4.0
    assert op.position == (200.0, 300.0)
    assert op.rotation_deg == 90.0


def test_operacion_from_dict_modifyline_con_none():
    op = operation_from_dict({
        "kind": "modify_line",
        "handle": "33",
        "start": None,
        "end": [300, 400],
    })
    assert isinstance(op, ModifyLine)
    assert op.start is None
    assert op.end == (300.0, 400.0)


# ---------------------------------------------------------------------------
# Aplicación en adaptador offline
# ---------------------------------------------------------------------------


def _aplicar_plan_offline(doc_path: Path, sha_antes: str, ops, tmp_path: Path, request_id: str):
    adapter = OfflineAdapter()
    doc_ref = adapter.open_document(doc_path, read_only=True)
    assert doc_ref.sha256 == sha_antes
    salida = tmp_path / f"salida_{request_id}.dxf"
    plan = Plan(
        request_id=request_id,
        run_id=f"run-{request_id}",
        document_id=str(doc_path),
        expected_revision=sha_antes,
        units="mm",
        ops=ops,
        approved_blocks=frozenset(op.block_name for op in ops if isinstance(op, (CopyBlock, RotateBlock))),
    )
    resultado = adapter.apply_plan(doc_ref, plan, salida)
    return resultado, salida


def test_offline_apply_modify_text(tmp_path: Path):
    """ModifyText modifica el texto de una entidad TEXT existente."""
    doc_path = tmp_path / "base.dxf"
    handles = _crear_dxf_con_entidades_varias(doc_path)
    sha_antes = _sha256_file(doc_path)

    resultado, salida = _aplicar_plan_offline(
        doc_path, sha_antes,
        (ModifyText(handle=handles["text"], text="TEXTO_MODIFICADO", height=5.0),),
        tmp_path, "modifytext",
    )
    assert resultado.status.name == "OK"
    assert salida.exists()

    doc = ezdxf.readfile(str(salida))
    for e in doc.modelspace():
        if e.dxftype() == "TEXT" and str(e.dxf.handle).upper() == handles["text"]:
            assert e.dxf.text == "TEXTO_MODIFICADO"
            assert float(e.dxf.height) == 5.0
            break
    else:
        assert False, "No se encontró la entidad TEXT modificada"


def test_offline_apply_modify_mtext(tmp_path: Path):
    """ModifyMText modifica el texto de una entidad MTEXT existente."""
    doc_path = tmp_path / "base.dxf"
    handles = _crear_dxf_con_entidades_varias(doc_path)
    sha_antes = _sha256_file(doc_path)

    resultado, salida = _aplicar_plan_offline(
        doc_path, sha_antes,
        (ModifyMText(handle=handles["mtext"], text="MTEXTO_MODIFICADO"),),
        tmp_path, "modifymtext",
    )
    assert resultado.status.name == "OK"

    doc = ezdxf.readfile(str(salida))
    for e in doc.modelspace():
        if e.dxftype() == "MTEXT" and str(e.dxf.handle).upper() == handles["mtext"]:
            assert e.text == "MTEXTO_MODIFICADO"
            break
    else:
        assert False, "No se encontró la entidad MTEXT modificada"


def test_offline_apply_modify_line(tmp_path: Path):
    """ModifyLine modifica los extremos de una entidad LINE existente."""
    doc_path = tmp_path / "base.dxf"
    handles = _crear_dxf_con_entidades_varias(doc_path)
    sha_antes = _sha256_file(doc_path)

    resultado, salida = _aplicar_plan_offline(
        doc_path, sha_antes,
        (ModifyLine(handle=handles["line"], start=(10, 10), end=(200, 200)),),
        tmp_path, "modifyline",
    )
    assert resultado.status.name == "OK"

    doc = ezdxf.readfile(str(salida))
    for e in doc.modelspace():
        if e.dxftype() == "LINE" and str(e.dxf.handle).upper() == handles["line"]:
            assert (e.dxf.start.x, e.dxf.start.y) == (10.0, 10.0)
            assert (e.dxf.end.x, e.dxf.end.y) == (200.0, 200.0)
            break
    else:
        assert False, "No se encontró la entidad LINE modificada"


def test_offline_apply_modify_lwpolyline(tmp_path: Path):
    """ModifyLwPolyline modifica los vértices de una LWPOLYLINE existente."""
    doc_path = tmp_path / "base.dxf"
    handles = _crear_dxf_con_entidades_varias(doc_path)
    sha_antes = _sha256_file(doc_path)

    resultado, salida = _aplicar_plan_offline(
        doc_path, sha_antes,
        (ModifyLwPolyline(handle=handles["lwpolyline"], points=[(0, 0), (5, 5), (10, 0)], closed=True),),
        tmp_path, "modifylwpolyline",
    )
    assert resultado.status.name == "OK"

    doc = ezdxf.readfile(str(salida))
    for e in doc.modelspace():
        if e.dxftype() == "LWPOLYLINE" and str(e.dxf.handle).upper() == handles["lwpolyline"]:
            pts = [tuple(p[:2]) for p in e.get_points("xy")]
            assert (0.0, 0.0) in pts
            assert (5.0, 5.0) in pts
            assert (10.0, 0.0) in pts
            assert e.closed is True
            break
    else:
        assert False, "No se encontró la entidad LWPOLYLINE modificada"


def test_offline_apply_modificacion_no_modifica_original(tmp_path: Path):
    """El DXF original no se modifica tras aplicar una modificación."""
    doc_path = tmp_path / "base.dxf"
    handles = _crear_dxf_con_entidades_varias(doc_path)
    sha_original = _sha256_file(doc_path)

    adapter = OfflineAdapter()
    doc_ref = adapter.open_document(doc_path, read_only=True)
    salida = tmp_path / "salida_original.dxf"

    plan = Plan(
        request_id="req-orig",
        run_id="run-orig",
        document_id=str(doc_path),
        expected_revision=sha_original,
        units="mm",
        ops=(ModifyText(handle=handles["text"], text="CAMBIADO"),),
        approved_blocks=frozenset(),
    )
    adapter.apply_plan(doc_ref, plan, salida)

    sha_despues = _sha256_file(doc_path)
    assert sha_original == sha_despues, "El DXF original fue modificado"


# ---------------------------------------------------------------------------
# verify_plan para operaciones de modificación
# ---------------------------------------------------------------------------


def test_verify_plan_modify_text_entidad_modificada(tmp_path: Path):
    """verify_plan detecta que ModifyText modifica el texto de la entidad."""
    doc_path = tmp_path / "base.dxf"
    handles = _crear_dxf_con_entidades_varias(doc_path)
    sha_antes = _sha256_file(doc_path)

    adapter = OfflineAdapter()
    doc_ref = adapter.open_document(doc_path, read_only=True)
    info_antes = adapter.inspect_document(doc_ref)

    salida = tmp_path / "salida_v.dxf"
    plan = Plan(
        request_id="req-vt",
        run_id="run-vt",
        document_id=str(doc_path),
        expected_revision=sha_antes,
        units="mm",
        ops=(ModifyText(handle=handles["text"], text="TEXTO_NUEVO", height=5.0),),
        approved_blocks=frozenset(),
    )
    adapter.apply_plan(doc_ref, plan, salida)
    info_despues = adapter.inspect_document(adapter.open_document(salida, read_only=True))

    checks = verify_plan(plan, info_antes, info_despues, tolerance_mm=0.001, base_hash_now=sha_antes)
    nombres_check = [c.name for c in checks]
    assert any("ediciones_incrementales_correctas" == n for n in nombres_check), f"No hay check de ediciones incrementales: {nombres_check}"
    assert all(c.passed for c in checks), f"Checks fallaron: {[c for c in checks if not c.passed]}"


def test_verify_plan_modify_line_entidad_modificada(tmp_path: Path):
    """verify_plan detecta que ModifyLine modifica los extremos de la entidad."""
    doc_path = tmp_path / "base.dxf"
    handles = _crear_dxf_con_entidades_varias(doc_path)
    sha_antes = _sha256_file(doc_path)

    adapter = OfflineAdapter()
    doc_ref = adapter.open_document(doc_path, read_only=True)
    info_antes = adapter.inspect_document(doc_ref)

    salida = tmp_path / "salida_vl.dxf"
    plan = Plan(
        request_id="req-vl",
        run_id="run-vl",
        document_id=str(doc_path),
        expected_revision=sha_antes,
        units="mm",
        ops=(ModifyLine(handle=handles["line"], start=(10, 10), end=(200, 200)),),
        approved_blocks=frozenset(),
    )
    adapter.apply_plan(doc_ref, plan, salida)
    info_despues = adapter.inspect_document(adapter.open_document(salida, read_only=True))

    checks = verify_plan(plan, info_antes, info_despues, tolerance_mm=0.001, base_hash_now=sha_antes)
    nombres_check = [c.name for c in checks]
    assert any("ediciones_incrementales_correctas" == n for n in nombres_check), f"No hay check de ediciones incrementales: {nombres_check}"
    assert all(c.passed for c in checks), f"Checks fallaron: {[c for c in checks if not c.passed]}"


def test_verify_plan_entidades_ajenas_intactas_despues_de_modificacion(tmp_path: Path):
    """verify_plan verifica que entidades ajenas no se modifican tras una modificación."""
    doc_path = tmp_path / "base.dxf"
    handles = _crear_dxf_con_entidades_varias(doc_path)
    sha_antes = _sha256_file(doc_path)

    adapter = OfflineAdapter()
    doc_ref = adapter.open_document(doc_path, read_only=True)
    info_antes = adapter.inspect_document(doc_ref)

    salida = tmp_path / "salida_ajenas.dxf"
    # Modificar solo el TEXT, las demás entidades deben permanecer intactas
    plan = Plan(
        request_id="req-aj",
        run_id="run-aj",
        document_id=str(doc_path),
        expected_revision=sha_antes,
        units="mm",
        ops=(ModifyText(handle=handles["text"], text="SOLO_TEXTO"),),
        approved_blocks=frozenset(),
    )
    adapter.apply_plan(doc_ref, plan, salida)
    info_despues = adapter.inspect_document(adapter.open_document(salida, read_only=True))

    checks = verify_plan(plan, info_antes, info_despues, tolerance_mm=0.001, base_hash_now=sha_antes)
    assert any(c.name == "entidades_ajenas_intactas" and c.passed for c in checks)
    assert all(c.passed for c in checks), f"Checks fallaron: {[c for c in checks if not c.passed]}"
