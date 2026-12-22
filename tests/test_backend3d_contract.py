import pytest

from autocad_agentico.contracts.backend3d import (
    BackendRunResult,
    BoundingBox3D,
    GeometryQuality,
    NormalizedObject,
    NormalizedResult,
    StepEvidence,
    normalized_result_from_dict,
)
from autocad_agentico.contracts.errors import CadError
from autocad_agentico.contracts.panel_model import Frame3D, Vec3


def frame(x=0.0, y=0.0, z=0.0):
    return Frame3D(
        Vec3(x, y, z),
        Vec3(1.0, 0.0, 0.0),
        Vec3(0.0, 1.0, 0.0),
        Vec3(0.0, 0.0, 1.0),
    )


def obj(object_id="Q1"):
    return NormalizedObject(
        object_id=object_id,
        kind="component",
        parent_id="rail-1",
        manufacturer="ACME",
        reference="BREAKER-1",
        frame=frame(100.0, 200.0, 0.0),
        bbox=BoundingBox3D(Vec3(100.0, 200.0, 0.0), Vec3(118.0, 290.0, 70.0)),
        relationships=("mounted_on:rail-1", "surface:plate-1"),
        geometry_quality=GeometryQuality.VENDOR_EXACT,
    )


def result():
    return NormalizedResult(
        schema_version="1",
        backend="smoke",
        objects=(obj(),),
        step=StepEvidence(present=True, importable=True, solid_count=1, path="model.step"),
    )


def test_normalized_result_roundtrip():
    expected = result()
    expected.validate()

    restored = normalized_result_from_dict(expected.to_dict())

    assert restored == expected
    assert restored.step.valid
    assert restored.to_dict() == expected.to_dict()

    run = BackendRunResult(
        backend="freecad-direct",
        version="1.0.2",
        commit="runner-abc123",
        configuration=(("mode", "headless"),),
        normalized_result=expected,
        native_model_path="panel.FCStd",
        step_path="panel.step",
        render_paths=("front.png",),
        logs=("ok",),
        elapsed_s=1.25,
        checks=("shape-valid",),
    )
    assert run.commit == "runner-abc123"
    assert run.normalized_result.backend == "smoke"
    assert run.elapsed_s == 1.25


def test_bbox_invalida_se_rechaza():
    bad = BoundingBox3D(Vec3(10.0, 0.0, 0.0), Vec3(5.0, 1.0, 1.0))
    with pytest.raises(CadError, match="bounding box"):
        bad.validate()


def test_step_no_se_considera_valido_solo_por_existir():
    assert not StepEvidence(True, False, 1, "a.step").valid
    assert not StepEvidence(True, True, 0, "a.step").valid
    assert not StepEvidence(False, True, 1, None).valid
    assert StepEvidence(True, True, 2, "a.step").valid

    with pytest.raises(CadError, match="solid_count"):
        StepEvidence(True, True, -1, "a.step").validate()


def test_objetos_normalizados_exigen_ids_unicos():
    duplicate = NormalizedResult(
        schema_version="1",
        backend="smoke",
        objects=(obj("Q1"), obj("Q1")),
        step=StepEvidence(False, False, 0, None),
    )
    with pytest.raises(CadError, match="ID repetido"):
        duplicate.validate()


def test_deserializacion_rechaza_campos_desconocidos_y_tipos_incorrectos():
    data = result().to_dict()
    data["engine_specific"] = {"should": "not leak"}
    with pytest.raises(CadError, match="campos no permitidos"):
        normalized_result_from_dict(data)

    data = result().to_dict()
    data["backend"] = 123
    with pytest.raises(CadError, match="backend debe ser texto"):
        normalized_result_from_dict(data)


def test_bbox_normalizada_es_obligatoria():
    broken = NormalizedObject(
        object_id="Q1",
        kind="component",
        parent_id="rail-1",
        manufacturer="ACME",
        reference="Q",
        frame=frame(),
        bbox=None,
        relationships=("mounted_on:rail-1",),
        geometry_quality=GeometryQuality.BBOX_PLACEHOLDER,
    )
    result_without_bbox = NormalizedResult(
        "1",
        "smoke",
        (broken,),
        StepEvidence(False, False, 0, None),
    )

    with pytest.raises(CadError, match="bbox"):
        result_without_bbox.validate()
