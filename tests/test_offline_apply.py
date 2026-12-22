import pytest

ezdxf = pytest.importorskip("ezdxf")

from autocad_agentico.adapters.offline import OfflineAdapter
from autocad_agentico.contracts import (
    AddDimension,
    AddPolyline,
    AddText,
    CadError,
    CadErrorCode,
    CreateLayer,
    DeleteEntity,
    InsertBlock,
    Plan,
    PlanStatus,
)
from autocad_agentico.hashing import sha256_file
from autocad_agentico.services.verify import verify_plan, verify_result


def make_base(path, units=4):
    drawing = ezdxf.new("R2018", setup=True)
    drawing.header["$INSUNITS"] = units
    drawing.layers.add("PLACA", color=7)
    block = drawing.blocks.new("BLQ_A")
    block.add_line((0, 0), (20, 0))
    block.add_attdef("REF", (2, 3), dxfattribs={"height": 2.5})
    drawing.modelspace().add_lwpolyline([(0, 0), (100, 0), (100, 60), (0, 60)], close=True, dxfattribs={"layer": "PLACA"})
    drawing.saveas(path)
    return path


@pytest.fixture
def env(tmp_path):
    base = make_base(tmp_path / "base.dxf")
    adapter = OfflineAdapter()
    doc = adapter.open_document(base)
    return adapter, doc, tmp_path


def plan_for(doc, *ops, units="mm", request_id="req-1"):
    return Plan(request_id, "run-1", str(doc.path), doc.sha256, units, tuple(ops), frozenset({"BLQ_A"}))


C01 = (
    CreateLayer("COMPONENTES", 5),
    CreateLayer("COTAS", 3),
    AddPolyline("COMPONENTES", ((10, 10), (90, 10)), closed=False),  # carril
    AddPolyline("COMPONENTES", ((10, 40), (90, 40), (90, 45), (10, 45)), closed=True),  # canaleta
    InsertBlock("COMPONENTES", "BLQ_A", (20, 20), attributes=(("REF", "Q1"),)),
    InsertBlock("COMPONENTES", "BLQ_A", (40, 20), rotation_deg=90, attributes=(("REF", "Q2"),)),
    InsertBlock("COMPONENTES", "BLQ_A", (60, 20), attributes=(("REF", "Q3"),)),
    AddText("COMPONENTES", (5, 52), 3.5, "Cuadro C01"),
    AddDimension("COTAS", (10, 10), (90, 10), 8),
    AddDimension("COTAS", (100, 0), (100, 60), 12, "vertical"),
)


def test_c01_geometria_relecta_coincide_con_el_encargo(env):
    adapter, doc, tmp = env
    result = adapter.apply_plan(doc, plan_for(doc, *C01), tmp / "out.dxf")
    assert result.status is PlanStatus.OK and not result.verified  # aún sin relectura
    result = verify_result(adapter, doc, plan_for(doc, *C01), result, tolerance_mm=1e-6)
    assert result.verified, [c for c in result.checks if not c.passed]

    # expectativas escritas a mano (no derivadas del algoritmo)
    after = adapter.inspect_document(adapter.open_document(tmp / "out.dxf"))
    inserts = [e for e in after.entities if e["type"] == "INSERT"]
    assert sorted(e["attribs"]["REF"] for e in inserts) == ["Q1", "Q2", "Q3"]
    q2 = next(e for e in inserts if e["attribs"]["REF"] == "Q2")
    assert q2["insert"] == [40.0, 20.0] and q2["rotation"] == pytest.approx(90.0)
    dims = sorted(e["measurement"] for e in after.entities if e["type"] == "DIMENSION")
    assert dims == [pytest.approx(60.0), pytest.approx(80.0)]
    assert after.layers["COMPONENTES"] == 5
    assert len(after.entities) == 1 + 2 + 3 + 1 + 2  # placa + 2 polilíneas + 3 bloques + texto + 2 cotas


def test_base_intacta_y_salida_nueva(env):
    adapter, doc, tmp = env
    before = sha256_file(doc.path)
    adapter.apply_plan(doc, plan_for(doc, *C01), tmp / "out.dxf")
    assert sha256_file(doc.path) == before
    with pytest.raises(CadError) as exc:  # no se sobrescribe una salida existente ni el original
        adapter.apply_plan(doc, plan_for(doc, *C01), tmp / "out.dxf")
    assert exc.value.code is CadErrorCode.VALIDATION_FAILED
    with pytest.raises(CadError):
        adapter.apply_plan(doc, plan_for(doc, *C01), doc.path)


def test_unidades_del_encargo_se_normalizan(env):
    adapter, doc, tmp = env
    plan = plan_for(doc, AddPolyline("PLACA", ((1, 1), (5, 1))), AddText("PLACA", (1, 2), 0.25, "cm"), units="cm")
    result = verify_result(adapter, doc, plan, adapter.apply_plan(doc, plan, tmp / "cm.dxf"), tolerance_mm=1e-6)
    assert result.verified
    line = next(e for e in adapter.inspect_document(adapter.open_document(tmp / "cm.dxf")).entities if e["type"] == "LWPOLYLINE" and len(e["points"]) == 2)
    assert line["points"] == [[10.0, 10.0], [50.0, 10.0]]


def test_documento_cambiado_y_revision_distinta(env):
    adapter, doc, tmp = env
    stale = plan_for(doc, CreateLayer("A"))
    with open(doc.path, "ab") as handle:  # cambio externo tras abrir
        handle.write(b"\n")
    with pytest.raises(CadError) as exc:
        adapter.apply_plan(doc, stale, tmp / "x.dxf")
    assert exc.value.code is CadErrorCode.DOCUMENT_CHANGED
    fresh_doc = adapter.open_document(doc.path)
    with pytest.raises(CadError) as exc:  # plan hecho sobre otra revisión
        adapter.apply_plan(fresh_doc, stale, tmp / "y.dxf")
    assert exc.value.code is CadErrorCode.DOCUMENT_CHANGED


def test_unidades_del_documento_no_mm_se_rechazan(tmp_path):
    adapter = OfflineAdapter()
    doc = adapter.open_document(make_base(tmp_path / "in.dxf", units=1))
    with pytest.raises(CadError) as exc:
        adapter.apply_plan(doc, plan_for(doc, CreateLayer("A")), tmp_path / "o.dxf")
    assert exc.value.code is CadErrorCode.INVALID_UNITS


def test_rechazos_de_negocio(env):
    adapter, doc, tmp = env
    with pytest.raises(CadError) as exc:  # bloque no aprobado
        adapter.apply_plan(doc, Plan("r", "run", str(doc.path), doc.sha256, "mm", (InsertBlock("PLACA", "BLQ_A", (0, 0)),)), tmp / "a.dxf")
    assert exc.value.code is CadErrorCode.BLOCK_NOT_APPROVED
    with pytest.raises(CadError) as exc:  # bloque aprobado pero sin definición
        adapter.apply_plan(doc, Plan("r", "run", str(doc.path), doc.sha256, "mm", (InsertBlock("PLACA", "BLQ_Z", (0, 0)),), frozenset({"BLQ_Z"})), tmp / "b.dxf")
    assert exc.value.code is CadErrorCode.VALIDATION_FAILED
    with pytest.raises(CadError):  # atributo que el bloque no define
        adapter.apply_plan(doc, plan_for(doc, InsertBlock("PLACA", "BLQ_A", (0, 0), attributes=(("XX", "1"),))), tmp / "c.dxf")
    with pytest.raises(CadError):  # capa ya existente
        adapter.apply_plan(doc, plan_for(doc, CreateLayer("PLACA")), tmp / "d.dxf")
    assert not list(tmp.glob("[a-d].dxf"))  # un rechazo no deja salidas parciales


def test_borrado_de_entidad_identificada(env):
    adapter, doc, tmp = env
    placa = adapter.inspect_document(doc).entities[0]["handle"]
    plan = plan_for(doc, DeleteEntity(placa))
    result = verify_result(adapter, doc, plan, adapter.apply_plan(doc, plan, tmp / "del.dxf"), tolerance_mm=1e-6)
    assert result.verified
    assert adapter.inspect_document(adapter.open_document(tmp / "del.dxf")).entities == []
    with pytest.raises(CadError):
        adapter.apply_plan(doc, plan_for(doc, DeleteEntity("FFFF")), tmp / "del2.dxf")


def test_verificador_detecta_omision_duplicado_y_geometria_alterada(env):
    adapter, doc, tmp = env
    plan = plan_for(doc, AddPolyline("PLACA", ((0, 0), (10, 0))), AddText("PLACA", (1, 1), 2.5, "A"))
    out = tmp / "ok.dxf"
    adapter.apply_plan(doc, plan, out)
    before = adapter.inspect_document(doc)
    after = adapter.inspect_document(adapter.open_document(out))
    assert all(c.passed for c in verify_plan(plan, before, after, tolerance_mm=1e-6))

    # omisión: falta el texto
    missing = type(after)(after.insunits, after.layers, after.blocks, [e for e in after.entities if e["type"] != "TEXT"])
    assert not all(c.passed for c in verify_plan(plan, before, missing, tolerance_mm=1e-6))
    # duplicado: una entidad extra
    extra = type(after)(after.insunits, after.layers, after.blocks, after.entities + [dict(after.entities[-1], handle="FFF")])
    failed = [c.name for c in verify_plan(plan, before, extra, tolerance_mm=1e-6) if not c.passed]
    assert "recuento_entidades" in failed
    # geometría desplazada más que la tolerancia
    moved = [dict(e) for e in after.entities]
    for e in moved:
        if e["type"] == "TEXT":
            e["insert"] = [1.5, 1.0]
    bad = type(after)(after.insunits, after.layers, after.blocks, moved)
    assert not all(c.passed for c in verify_plan(plan, before, bad, tolerance_mm=0.1))
    assert all(c.passed for c in verify_plan(plan, before, bad, tolerance_mm=0.6))


def test_verify_result_degrada_a_failed_si_relectura_no_coincide(env, monkeypatch):
    adapter, doc, tmp = env
    plan = plan_for(doc, AddText("PLACA", (1, 1), 2.5, "A"))
    result = adapter.apply_plan(doc, plan, tmp / "v.dxf")
    other = plan_for(doc, AddText("PLACA", (1, 1), 2.5, "OTRO TEXTO"))
    result = verify_result(adapter, doc, other, result, tolerance_mm=1e-6)
    assert result.status is PlanStatus.FAILED and not result.verified

def test_cad201_detecta_cambio_ajeno_aunque_recuento_igual(env):
    """El verificador no debe aceptar una alteracion no pedida del plano."""
    from copy import deepcopy

    adapter, doc, tmp = env
    plan = plan_for(doc, AddText("PLACA", (5, 5), 2.5, "Nuevo"))
    adapter.apply_plan(doc, plan, tmp / "cad201.dxf")
    before = adapter.inspect_document(doc)
    after = adapter.inspect_document(adapter.open_document(tmp / "cad201.dxf"))
    assert all(c.passed for c in verify_plan(plan, before, after, tolerance_mm=1e-6))
    altered = deepcopy(after)
    original = next(e for e in altered.entities if e["handle"] == before.entities[0]["handle"])
    original["points"][0][0] += 15.0
    checks = verify_plan(plan, before, altered, tolerance_mm=1e-6)
    assert next(c for c in checks if c.name == "recuento_entidades").passed
    assert not next(c for c in checks if c.name == "entidades_ajenas_intactas").passed


def test_cad201_permite_reemplazo_puntual_sin_modificar_terceros(env):
    """La eliminacion explicita de una entidad no afecta a las otras."""
    adapter, doc, tmp = env
    base = adapter.inspect_document(doc)
    # La placa existente se puede borrar; los nuevos elementos son controlados.
    plan = plan_for(doc, DeleteEntity(base.entities[0]["handle"]), AddText("PLACA", (3, 4), 2.5, "Cambio"))
    result = verify_result(
        adapter, doc, plan, adapter.apply_plan(doc, plan, tmp / "cad201-replace.dxf"), tolerance_mm=1e-6
    )
    assert result.verified, [c for c in result.checks if not c.passed]
    assert next(c for c in result.checks if c.name == "entidades_ajenas_intactas").passed
