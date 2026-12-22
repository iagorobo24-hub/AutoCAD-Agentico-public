"""Parameterized neutral templates and schematic dossier integration tests."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import ezdxf
import pytest

from autocad_agentico.contracts import Plan
from autocad_agentico.templates import (
    BLOCKS, ChannelSpec, SchematicSpec, SheetSpec, SymbolPlacement,
    a4_frame_ops, build_schematic_plan, create_symbol_library,
    run_schematic_demo, schematic_placements, validate_symbol_layout,
)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_spec(count):
    return SchematicSpec(
        sheet=SheetSpec(project="EXAMPLE ONLY", drawing="DRAW-007", revision="01"),
        channels=tuple(ChannelSpec(f"S{i}", f"H{i}", f"X{i}-1", f"X{i}-2", f"CHANNEL {i}")
                       for i in range(1, count+1)),
    )


@pytest.mark.parametrize("count", (1, 2, 3))
def test_demo_geometry_and_readback(tmp_path, count):
    directory = tmp_path / "demo"
    spec = make_spec(count)
    data = run_schematic_demo(directory, spec)
    assert data == json.loads((directory / "verification.json").read_text())
    assert data["synthetic"] is True
    assert data["electrical_validation"] is False
    assert data["channels"] == count and data["blocks"] == count*4
    assert data["page_mm"] == [297, 210]
    assert data["geometry_bounds_mm"] == [10, 10, 287, 200]
    assert data["cad_audit_errors"] == data["cad_audit_fixes"] == 0
    assert data["checks"] and all(c["passed"] for c in data["checks"])
    source = directory / "schematic-base.dxf"
    target = directory / "schematic-result.dxf"
    assert data["source_sha256"] == digest(source)
    assert data["result_sha256"] == digest(target)
    assert data["plan_sha256"] == digest(directory / "schematic-plan.json")
    assert len(ezdxf.readfile(source).modelspace()) == 0
    plan_data = json.loads((directory / "schematic-plan.json").read_text())
    plan = Plan.from_dict(plan_data)
    plan.validate()
    assert plan.expected_revision == digest(source)
    assert len(plan.ops) == data["operations"]
    assert plan.to_dict() == plan_data
    result = ezdxf.readfile(target)
    assert result.header["$INSUNITS"] == 4
    texts = {e.dxf.text for e in result.modelspace().query("TEXT")}
    assert {"EXAMPLE ONLY", "DRAW-007", "NOT FOR CONSTRUCTION", "SYNTHETIC SCHEMATIC"} <= texts
    inserts = result.modelspace().query("INSERT")
    places = schematic_placements(spec)
    assert {e.get_attrib_text("TAG"): (e.dxf.name, tuple(e.dxf.insert)[:2]) for e in inserts} == {
        p.tag: (BLOCKS[p.symbol][0], p.center) for p in places
    }
    # Independently check the exact five branch segments touch all four intended symbol ports.
    wire_segments = {tuple(tuple(v) for v in e.get_points("xy"))
                     for e in result.modelspace().query('LWPOLYLINE[layer=="DEMO_WIRE"]')
                     if len(e) == 2 and not e.closed}
    for i, row_y in enumerate((150, 110, 70)[:count]):
        row = places[i*4:i*4+4]
        expected = [((25, row_y), row[0].ports[0]),
                    *((a.ports[1], b.ports[0]) for a, b in zip(row, row[1:])),
                    (row[-1].ports[1], (272, row_y))]
        assert set(expected) <= wire_segments
    assert len(wire_segments) == count*5+2


def test_output_directory_collision_preserves_all_existing_files(tmp_path):
    path = tmp_path / "reserved"
    path.mkdir()
    sentinel = path / "existing.txt"
    sentinel.write_bytes(b"do not replace")
    with pytest.raises(FileExistsError):
        run_schematic_demo(path)
    assert list(path.iterdir()) == [sentinel]
    assert sentinel.read_bytes() == b"do not replace"


def test_symbol_base_exclusive_creation_and_plan_no_changes(tmp_path):
    base = tmp_path / "fixture.dxf"
    create_symbol_library(base)
    before = digest(base)
    plan = build_schematic_plan(base)
    assert before == digest(base) == plan.expected_revision
    with pytest.raises(FileExistsError):
        create_symbol_library(base)
    assert digest(base) == before
    doc = ezdxf.readfile(base)
    doc.modelspace().add_line((0, 0), (1, 1))
    doc.saveas(base)
    with pytest.raises(ValueError, match="empty mm"):
        build_schematic_plan(base)


@pytest.mark.parametrize("kwargs", [
    {"project": "LINE\nBREAK"}, {"title": "X"*49}, {"drawing": "C:\\unsafe"},
    {"revision": ""}, {"sheet": "X"*12},
])
def test_bad_sheet_parameters_rejected(kwargs):
    with pytest.raises(ValueError):
        SheetSpec(**kwargs)


def test_a4_frame_body_neutral():
    ops = a4_frame_ops(SheetSpec())
    for op in ops:
        op.validate()
    assert any(getattr(op, "text", "") == "NOT FOR CONSTRUCTION" for op in ops)


@pytest.mark.parametrize("count", (0, 4))
def test_invalid_channel_count(count):
    with pytest.raises(ValueError):
        make_spec(count)


def test_invalid_tags_and_duplicates():
    with pytest.raises(ValueError):
        ChannelSpec("s1", "H1", "X1-1", "X1-2", "demo")
    with pytest.raises(ValueError):
        ChannelSpec("S1", "S1", "X1-1", "X1-2", "demo")
    ch = ChannelSpec("S1", "H1", "X1-1", "X1-2", "demo")
    with pytest.raises(ValueError, match="Duplicate tags"):
        SchematicSpec(channels=(ch, ch))
    with pytest.raises(ValueError):
        ChannelSpec("S1", "H1", "X1-1", "X1-2", "X"*25)


def test_symbol_positions_and_collision_rejected():
    with pytest.raises(ValueError):
        SymbolPlacement("missing", "X1", (30, 70))
    with pytest.raises(ValueError):
        SymbolPlacement("terminal", "X1", (float("nan"), 70))
    p = SymbolPlacement("terminal", "X1", (40, 100))
    overlapping = SymbolPlacement("contact", "S1", (45, 100))
    with pytest.raises(ValueError, match="Overlapping"):
        validate_symbol_layout((p, overlapping))
    with pytest.raises(ValueError, match="Duplicate"):
        validate_symbol_layout((p, SymbolPlacement("terminal", "X1", (100, 100))))
    with pytest.raises(ValueError, match="outside"):
        validate_symbol_layout((SymbolPlacement("indicator", "H1", (280, 100)),))


def test_demo_cli_entry(tmp_path):
    # Test the actual example entry point, not just imported functions.
    root = Path(__file__).resolve().parents[1]
    command = [sys.executable, str(root / "examples/schematic_demo.py"),
               str(tmp_path / "demo-cli"), "--channels", "1", "--project", "FICTIONAL"]
    # subprocess sys.path has scripts directory, so explicitly supply owned package source
    # when testing a checkout without installed package.
    import os
    env = dict(os.environ, PYTHONPATH=str(root / "src"))
    result = subprocess.run(command, env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert "Independent readback checks" in result.stdout
    report = json.loads((tmp_path / "demo-cli/verification.json").read_text())
    assert report["blocks"] == 4 and report["electrical_validation"] is False



@pytest.mark.parametrize("kind", ("xref", "image", "underlay", "external-font"))
def test_external_resources_rejected_before_resource_probe(tmp_path, kind, monkeypatch):
    base = tmp_path / "source.dxf"
    create_symbol_library(base)
    drawing = ezdxf.readfile(base)
    if kind == "xref":
        drawing.add_xref_def("external-document.dwg", "LINKED")
    elif kind == "image":
        drawing.add_image_def("external-image.png", (100, 100))
    elif kind == "underlay":
        drawing.add_underlay_def("external-reference.pdf", fmt="pdf")
    else:
        drawing.styles.get("Standard").dxf.font = "nested/font.ttf"
    drawing.saveas(base)
    # The builder must not use the adapter's resource resolution on arbitrary input.
    def forbidden(*args, **kwargs):
        raise AssertionError("Resource inspection must not be called")
    monkeypatch.setattr("autocad_agentico.adapters.offline.OfflineAdapter.inspect_document", forbidden)
    with pytest.raises(ValueError, match="External"):
        build_schematic_plan(base)


def test_parent_traversal_and_link_rejected(tmp_path):
    with pytest.raises(ValueError, match="local path"):
        create_symbol_library(tmp_path / ".." / "escape.dxf")
    base = tmp_path / "source.dxf"
    create_symbol_library(base)
    link = tmp_path / "linked.dxf"
    try:
        link.symlink_to(base)
    except (OSError, NotImplementedError):
        # Windows user accounts can lack symlink privilege; ensure nonlocal syntax
        # rejection even on these test machines.
        with pytest.raises(ValueError, match="local path"):
            create_symbol_library(Path("//server/share/source.dxf"))
    else:
        with pytest.raises(ValueError, match="links"):
            build_schematic_plan(link)


def test_plan_schema(tmp_path):
    from jsonschema import Draft202012Validator
    base = tmp_path / "source.dxf"
    create_symbol_library(base)
    plan = build_schematic_plan(base)
    schema = Path(__file__).resolve().parents[1] / "schemas" / "plan.schema.json"
    Draft202012Validator(json.loads(schema.read_text(encoding="utf-8-sig"))).validate(plan.to_dict())
