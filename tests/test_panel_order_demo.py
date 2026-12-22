"""Fictional JSON mounting order: parameter changes, rejection and readback."""
import csv
import hashlib
import importlib
import json
from pathlib import Path

import ezdxf
import pytest
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples/panel-order.example.json"


@pytest.fixture
def runner(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "examples"))
    return importlib.import_module("panel_order_demo")


def example():
    return json.loads(EXAMPLE.read_text(encoding="utf-8-sig"))


def write_order(tmp_path, data):
    path = tmp_path / "order.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_parameterized_mounting_order(runner, tmp_path):
    data = example()
    data["order"]["project_id"] = "CUSTOM-DEMO"
    data["order"]["components"][-1]["tags"] = ["X1", "X2", "X3", "X4"]
    path = write_order(tmp_path, data)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    result = runner.run(path, tmp_path / "output")
    assert result["components"] == 18 and result["layout_conflicts"] == 0
    assert result["source_unchanged"] is True and result["order_sha256"] == digest
    assert digest == hashlib.sha256(path.read_bytes()).hexdigest()
    assert result["bom_matches_blocks"] is True
    assert result["electrical_validation"] is False
    assert result["cad_audit_errors"] == result["cad_audit_fixes"] == 0
    assert all(c["passed"] for c in result["checks"])
    output = tmp_path / "output"
    base = output / "00-base.dxf"
    assert result["source_sha256"] == hashlib.sha256(base.read_bytes()).hexdigest()
    d = ezdxf.readfile(output / "panel-result.dxf")
    assert len(d.modelspace().query("INSERT")) == 18
    assert {e.get_attrib_text("TAG") for e in d.modelspace().query("INSERT")} == set(result["tags"])
    assert "CUSTOM-DEMO | SYNTHETIC MOUNTING PLATE" in {e.dxf.text for e in d.modelspace().query("TEXT")}
    with (output / "bom.csv").open(encoding="utf-8") as file:
        rows = list(csv.DictReader(file, delimiter=";"))
    assert sum(int(row["cantidad"]) for row in rows) == 18
    plan = json.loads((output / "panel-plan.json").read_text())
    schema = json.loads((ROOT / "schemas/plan.schema.json").read_text(encoding="utf-8-sig"))
    Draft202012Validator(schema).validate(plan)
    assert plan["expected_revision"] == result["source_sha256"]
    assert result == json.loads((output / "verification.json").read_text())


@pytest.mark.parametrize("kind", ("duplicate-tag", "unknown-reference", "out-of-plate-rail",
                                  "overlap", "invalid-type", "non-synthetic", "too-many-on-rail"))
def test_invalid_order_rejected_before_output(runner, tmp_path, kind):
    data = example()
    if kind == "duplicate-tag":
        data["order"]["components"][0]["tags"] = ["Q1"]
    elif kind == "unknown-reference":
        data["order"]["components"][0]["reference"] = "UNAPPROVED"
    elif kind == "out-of-plate-rail":
        data["mounting"]["rails"][0]["x_end_mm"] = 700
    elif kind == "overlap":
        data["mounting"]["channels"][0]["x1"] = 100
    elif kind == "invalid-type":
        data["mounting"]["gap_x_mm"] = True
    elif kind == "non-synthetic":
        data["synthetic"] = False
    else:
        data["order"]["components"][-1]["tags"] = [f"X{i}" for i in range(1, 100)]
    out = tmp_path / "output"
    with pytest.raises(Exception) as caught:  # core validators may emit CadError
        runner.run(write_order(tmp_path, data), out)
    assert type(caught.value).__name__ in {"ValueError", "CadError"}
    assert not out.exists()


def test_input_duplicate_keys_and_output_collision(runner, tmp_path):
    path = tmp_path / "duplicate.json"
    path.write_text('{"synthetic":true,"synthetic":false}', encoding="utf-8")
    with pytest.raises(ValueError, match="Duplicate JSON key"):
        runner.run(path, tmp_path / "out")
    out = tmp_path / "already-there"
    out.mkdir()
    sent = out / "keep.txt"
    sent.write_bytes(b"preserve")
    with pytest.raises(FileExistsError):
        runner.run(write_order(tmp_path, example()), out)
    assert sent.read_bytes() == b"preserve" and list(out.iterdir()) == [sent]
