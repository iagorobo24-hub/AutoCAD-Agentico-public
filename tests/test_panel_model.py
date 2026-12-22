import pytest

from autocad_agentico.contracts.errors import CadError
from autocad_agentico.contracts.panel_model import (
    ComponentOccurrence,
    DoorCutout,
    EnclosureSection,
    EvidenceState,
    ExclusionZone,
    Frame3D,
    MountingSurface,
    PanelProject,
    Rail,
    Relationship,
    SourceEvidence,
    Vec3,
    WireDuct,
    panel_project_from_dict,
)


def frame(x=0.0, y=0.0, z=0.0):
    return Frame3D(
        origin=Vec3(x, y, z),
        x_axis=Vec3(1.0, 0.0, 0.0),
        y_axis=Vec3(0.0, 1.0, 0.0),
        z_axis=Vec3(0.0, 0.0, 1.0),
    )


def sample_project():
    return PanelProject(
        project_id="SMOKE-SYNTH",
        revision="A",
        sources=(SourceEvidence("src-1", "fixture", "synthetic.json", "a" * 64, EvidenceState.CONFIRMED),),
        enclosures=(
            EnclosureSection("cab-1", "CAB-SYNTH", 800.0, 600.0, None, frame()),
        ),
        surfaces=(
            MountingSurface("plate-1", "mounting_plate", "cab-1", 760.0, 560.0, frame(20.0, 20.0, 0.0), None),
            MountingSurface("door-1", "door", "cab-1", 800.0, 600.0, frame(0.0, 0.0, 300.0), None),
        ),
        rails=(Rail("rail-1", "plate-1", 700.0, frame(30.0, 200.0, 0.0), "DIN35"),),
        ducts=(WireDuct("duct-1", "plate-1", 40.0, 700.0, frame(30.0, 260.0, 0.0), None, "DUCT-SYNTH"),),
        exclusions=(
            ExclusionZone("keepout-1", "plate-1", 300.0, 300.0, 350.0, 350.0, EvidenceState.CONFIRMED),
        ),
        components=(
            ComponentOccurrence(
                tag="Q1",
                manufacturer="ACME",
                reference="BREAKER-1",
                surface_id="plate-1",
                frame=frame(100.0, 200.0, 0.0),
                mounting_kind="rail",
                mounted_on_id="rail-1",
                category="protection",
                group="power",
                asset_representation_id=None,
                evidence_state=EvidenceState.INFERRED,
            ),
        ),
        door_cutouts=(
            DoorCutout("S1", "door-1", Vec3(200.0, 400.0, 0.0), 22.5, "START", EvidenceState.CONFIRMED),
        ),
        relationships=(
            Relationship("mounted_on", "Q1", "rail-1", EvidenceState.INFERRED, "src-1"),
            Relationship("belongs_to_group", "Q1", "power", EvidenceState.INFERRED, "src-1"),
            Relationship("located_on", "S1", "door-1", EvidenceState.CONFIRMED, "src-1"),
        ),
        functional_groups=("power",),
    )


def test_panel_project_roundtrip_preserva_semantica():
    project = sample_project()
    project.validate()

    data = project.to_dict()
    restored = panel_project_from_dict(data)

    assert restored == project
    assert restored.units == "mm"
    assert restored.enclosures[0].depth_mm is None
    assert restored.components[0].asset_representation_id is None
    assert restored.exclusions[0].zone_id == "keepout-1"
    assert data == restored.to_dict()


def test_frame_invalido_se_rechaza():
    invalid = Frame3D(
        origin=Vec3(0.0, 0.0, 0.0),
        x_axis=Vec3(1.0, 0.0, 0.0),
        y_axis=Vec3(1.0, 0.0, 0.0),
        z_axis=Vec3(0.0, 0.0, 1.0),
    )
    with pytest.raises(CadError, match="frame"):
        invalid.validate()

    left_handed = Frame3D(
        origin=Vec3(0.0, 0.0, 0.0),
        x_axis=Vec3(1.0, 0.0, 0.0),
        y_axis=Vec3(0.0, 1.0, 0.0),
        z_axis=Vec3(0.0, 0.0, -1.0),
    )
    with pytest.raises(CadError, match="dextr"):
        left_handed.validate()


def test_ids_tags_y_parents_invalidos_se_rechazan():
    base = sample_project()
    duplicate_tag = ComponentOccurrence(
        tag="Q1",
        manufacturer="ACME",
        reference="BREAKER-2",
        surface_id="plate-1",
        frame=frame(150.0, 200.0),
        mounting_kind="rail",
        mounted_on_id="rail-1",
    )
    with pytest.raises(CadError, match="TAG repetido"):
        PanelProject(**{**base.__dict__, "components": (*base.components, duplicate_tag)}).validate()

    orphan_surface = MountingSurface("orphan", "mounting_plate", "no-cab", 100.0, 100.0, frame())
    with pytest.raises(CadError, match="enclosure inexistente"):
        PanelProject(**{**base.__dict__, "surfaces": (*base.surfaces, orphan_surface)}).validate()

    broken_relation = Relationship("mounted_on", "Q1", "missing-rail")
    with pytest.raises(CadError, match="endpoint inexistente"):
        PanelProject(**{**base.__dict__, "relationships": (*base.relationships, broken_relation)}).validate()


def test_exclusion_y_cutout_deben_quedar_en_superficie():
    base = sample_project()
    outside = ExclusionZone("bad-zone", "plate-1", 700.0, 10.0, 800.0, 30.0)
    with pytest.raises(CadError, match="exclusión.*fuera"):
        PanelProject(**{**base.__dict__, "exclusions": (*base.exclusions, outside)}).validate()

    cutout = DoorCutout("S2", "door-1", Vec3(900.0, 100.0, 0.0), 22.5)
    with pytest.raises(CadError, match="cutout.*fuera"):
        PanelProject(**{**base.__dict__, "door_cutouts": (*base.door_cutouts, cutout)}).validate()


def test_deserializacion_rechaza_campos_desconocidos_y_tipos_incorrectos():
    data = sample_project().to_dict()
    data["unexpected"] = True
    with pytest.raises(CadError, match="campos no permitidos"):
        panel_project_from_dict(data)

    data = sample_project().to_dict()
    data["project_id"] = 123
    with pytest.raises(CadError, match="project_id debe ser texto"):
        panel_project_from_dict(data)

    data = sample_project().to_dict()
    data["enclosures"][0]["width_mm"] = True
    with pytest.raises(CadError, match="width_mm debe ser un número"):
        panel_project_from_dict(data)


def test_enclosure_dimensions_desconocidas_son_validas():
    unknown = EnclosureSection("cab-unknown", "CAB-REF", None, None, None, frame())
    panel = PanelProject(
        project_id="P-UNKNOWN",
        revision="A",
        enclosures=(unknown,),
    )
    panel.validate()
    assert panel.enclosures[0].width_mm is None
    assert panel.enclosures[0].height_mm is None


def test_surface_frame_desconocido_es_valido_y_roundtrip():
    panel = PanelProject(
        project_id="P-FRAME-UNKNOWN",
        revision="A",
        enclosures=(EnclosureSection("cab", "CAB", None, None, None, frame()),),
        surfaces=(MountingSurface("door", "door", "cab", 600.0, 500.0, None, None),),
    )

    panel.validate()
    restored = panel_project_from_dict(panel.to_dict())

    assert restored.surfaces[0].frame is None


def test_componente_no_puede_montarse_en_carril_de_otra_superficie():
    panel = PanelProject(
        project_id="P-MOUNTING",
        revision="A",
        enclosures=(EnclosureSection("cab", "CAB", None, None, None, frame()),),
        surfaces=(
            MountingSurface("plate-a", "mounting_plate", "cab", 300.0, 300.0, frame(), None),
            MountingSurface("plate-b", "mounting_plate", "cab", 300.0, 300.0, frame(), None),
        ),
        rails=(Rail("rail-b", "plate-b", 250.0, frame(), "DIN35"),),
        components=(
            ComponentOccurrence("Q1", "ACME", "Q", "plate-a", frame(), "rail", "rail-b"),
        ),
    )

    with pytest.raises(CadError, match="misma superficie"):
        panel.validate()
