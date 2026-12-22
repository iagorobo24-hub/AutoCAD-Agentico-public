"""Public CLI/API end-to-end tests, synthetic CAD only."""
import json
import os
from pathlib import Path
import subprocess
import sys

import ezdxf
import pytest

from autocad_agentico.contracts import AddText, AddPolyline, CreateLayer, Plan
from autocad_agentico.hashing import sha256_file
from autocad_agentico.workflow import inspect_dxf, validate_dxf_plan, apply_dxf_plan, verify_dxf_plan


@pytest.fixture
def work(tmp_path):
    source=tmp_path/"base.dxf"; plan=tmp_path/"plan.json"; out=tmp_path/"result.dxf"; receipt=tmp_path/"receipt.json"
    drawing=ezdxf.new("R2018",setup=True); drawing.header["$INSUNITS"]=4
    drawing.modelspace().add_line((0,0),(40,0)); drawing.saveas(source)
    body=Plan("req-1","run-1",source.name,sha256_file(source),"mm",(
        CreateLayer("DEMO",5), AddPolyline("DEMO",((10,20),(70,20))), AddText("DEMO",(10,30),2.5,"TEST")
    )).to_dict()
    plan.write_text(json.dumps(body),encoding="utf8")
    return source,plan,out,receipt,body


def test_full_workflow_and_independent_geometry(work):
    source,plan,out,receipt,_=work; base=source.read_bytes()
    i=inspect_dxf(source,include_entities=True)
    assert i["ok"] and i["entity_count"]==1 and i["entities"][0]["type"]=="LINE"
    assert "entities" not in inspect_dxf(source)
    assert validate_dxf_plan(source,plan)["status"]=="validated"
    assert not out.exists() and not receipt.exists()
    a=apply_dxf_plan(source,plan,out,receipt)
    assert a["ok"],a
    assert a["verified"] and a["human_review_required"] and not a["electrical_acceptance"]
    assert a["source_sha256"]==sha256_file(source) and a["output_sha256"]==sha256_file(out)
    assert json.loads(receipt.read_text(encoding="utf8"))==a
    assert source.read_bytes()==base
    msp=ezdxf.readfile(out).modelspace()
    assert len(msp)==3 and [e.dxf.text for e in msp.query("TEXT")]==["TEST"]
    assert [(float(x),float(y)) for x,y in list(msp.query("LWPOLYLINE"))[0].get_points("xy")]==[(10,20),(70,20)]
    v=verify_dxf_plan(source,plan,out)
    assert v["ok"] and v["checks"] and all(c["passed"] for c in v["checks"])
    assert v["output_sha256"]==sha256_file(out)


@pytest.mark.parametrize("mode",["output","receipt","source"])
def test_no_overwrites(work,mode):
    source,plan,out,receipt,_=work; sentinel=b"keep me"; base=source.read_bytes()
    if mode=="output": out.write_bytes(sentinel)
    elif mode=="receipt": receipt.write_bytes(sentinel)
    else: out=source
    a=apply_dxf_plan(source,plan,out,receipt)
    assert not a["ok"] and a["error"]["code"]=="OUTPUT_EXISTS"
    assert source.read_bytes()==base
    if mode=="output": assert out.read_bytes()==sentinel and not receipt.exists()
    elif mode=="receipt": assert receipt.read_bytes()==sentinel and not out.exists()
    else: assert not receipt.exists()


@pytest.mark.parametrize("mode",["duplicate","nan","infinity","overflow","unknown_key","wrong_type","bad_hash","wrong_document","bad_operation","wrong_layer"])
def test_invalid_plan_leaves_no_outputs(work,mode):
    source,plan,out,receipt,body=work; base=source.read_bytes()
    if mode=="duplicate": raw=json.dumps(body).replace('{"request_id":','{"request_id":"duplicate","request_id":',1)
    elif mode=="nan": raw=json.dumps(body).replace('5,','NaN,',1).replace('5}', 'NaN}',1)
    elif mode=="infinity": raw=json.dumps(body).replace('5,','Infinity,',1).replace('5}', 'Infinity}',1)
    elif mode=="overflow": raw=json.dumps(body).replace('5,','1e309,',1).replace('5}', '1e309}',1)
    else:
        if mode=="unknown_key": body["another_path"]="outside.dxf"
        elif mode=="wrong_type": body["ops"][0]["color"]=True
        elif mode=="bad_hash": body["expected_revision"]="0"*64
        elif mode=="wrong_document": body["document_id"]="other.dxf"
        elif mode=="bad_operation": body["ops"][0]["kind"]="execute_shell"
        elif mode=="wrong_layer": body["ops"][1]["layer"]="ABSENT"
        raw=json.dumps(body)
    plan.write_text(raw,encoding="utf8")
    v=validate_dxf_plan(source,plan); a=apply_dxf_plan(source,plan,out,receipt)
    assert not v["ok"] and not a["ok"],(mode,v,a,raw)
    assert not out.exists() and not receipt.exists() and source.read_bytes()==base


def test_verify_detects_tamper(work):
    source,plan,out,receipt,_=work
    assert apply_dxf_plan(source,plan,out,receipt)["ok"]
    doc=ezdxf.readfile(out); list(doc.modelspace().query("TEXT"))[0].dxf.text="TAMPER"; doc.saveas(out)
    result=verify_dxf_plan(source,plan,out)
    assert not result["ok"] and not result["verified"] and result["error"]["code"]=="READBACK_FAILED"


def test_absolute_source_metadata_allowed(work):
    source,plan,_,_,body=work; body["document_id"]=str(source.absolute()); plan.write_text(json.dumps(body),encoding="utf8")
    assert validate_dxf_plan(source,plan)["ok"]


def test_no_dwg_or_aliased_verify(work):
    source,plan,out,receipt,_=work
    assert not inspect_dxf(source.with_suffix(".dwg"))["ok"]
    assert not apply_dxf_plan(source,plan,out.with_suffix(".dwg"),receipt)["ok"]
    assert not verify_dxf_plan(source,plan,source)["ok"]


def test_hardlink_rejected(work):
    source,plan,out,receipt,_=work; alias=source.parent/"alias.dxf"
    try: os.link(source,alias)
    except OSError as exc: pytest.skip(f"Hardlinks unavailable: {type(exc).__name__}")
    assert not inspect_dxf(alias)["ok"]
    assert not apply_dxf_plan(source,plan,out,receipt)["ok"]
    assert not out.exists()


def test_symlinks_rejected(work):
    source,plan,out,receipt,_=work; alias=source.parent/"linked.dxf"
    try: alias.symlink_to(source)
    except OSError as exc: pytest.skip(f"Symlink creation unavailable: {type(exc).__name__}")
    assert not inspect_dxf(alias)["ok"]
    assert not apply_dxf_plan(source,plan,alias,receipt)["ok"]
    assert alias.is_symlink() and alias.resolve()==source.resolve()


def test_xref_without_external_probe(work):
    source,plan,out,receipt,body=work
    doc=ezdxf.readfile(source); doc.add_xref_def("never-read.dxf","EXT"); doc.saveas(source)
    body["expected_revision"]=sha256_file(source); plan.write_text(json.dumps(body),encoding="utf8")
    assert inspect_dxf(source)["error"]["code"]=="EXTERNAL_REFERENCE"
    assert apply_dxf_plan(source,plan,out,receipt)["error"]["code"]=="EXTERNAL_REFERENCE"
    assert not out.exists()


def test_cli_json_and_exit_codes(work):
    source,plan,out,receipt,_=work
    def cli(*args):
        proc=subprocess.run([sys.executable,"-m","autocad_agentico",*map(str,args)],capture_output=True,text=True,check=False)
        return proc.returncode,json.loads(proc.stdout)
    assert cli("inspect",source,"--entities")[0]==0
    assert cli("validate",source,plan)[0]==0
    assert cli("apply",source,plan,out,"--receipt",receipt)[0]==0
    assert cli("verify",source,plan,out)[0]==0
    code,r=cli("apply",source,plan,out,"--receipt",receipt)
    assert code==2 and r["error"]["code"]=="OUTPUT_EXISTS"
    assert cli("inspect",source.with_suffix(".dwg"))[0]==2
    assert cli("apply",source,plan)[0]==2
    doc=ezdxf.readfile(out); doc.modelspace().delete_entity(list(doc.modelspace().query("TEXT"))[0]); doc.saveas(out)
    code,r=cli("verify",source,plan,out)
    assert code==1 and r["error"]["code"]=="READBACK_FAILED"



def test_receipt_collision_at_commit_rolls_back_only_own_output(work,monkeypatch):
    source,plan,out,receipt,_=work; base=source.read_bytes(); real_link=os.link
    def race(a,b,*args,**kwargs):
        if Path(b)==receipt:
            receipt.write_bytes(b"competing writer")
        return real_link(a,b,*args,**kwargs)
    monkeypatch.setattr(os,"link",race)
    a=apply_dxf_plan(source,plan,out,receipt)
    assert not a["ok"] and a["error"]["code"]=="OUTPUT_EXISTS"
    assert not out.exists() and receipt.read_bytes()==b"competing writer"
    assert source.read_bytes()==base


def test_source_change_after_snapshot_prevents_commit(work,monkeypatch):
    source,plan,out,receipt,_=work
    from autocad_agentico.adapters.offline import OfflineAdapter
    real_apply=OfflineAdapter.apply_plan
    def concurrent_change(self,*args,**kwargs):
        result=real_apply(self,*args,**kwargs)
        with source.open("ab") as f: f.write(b"external writer")
        return result
    monkeypatch.setattr(OfflineAdapter,"apply_plan",concurrent_change)
    a=apply_dxf_plan(source,plan,out,receipt)
    assert not a["ok"] and a["error"]["code"]=="DOCUMENT_CHANGED"
    assert source.read_bytes().endswith(b"external writer") and not out.exists() and not receipt.exists()


def test_schema_matches_packaged_copy():
    from importlib.resources import files
    from jsonschema import Draft202012Validator
    packaged=files("autocad_agentico").joinpath("plan.schema.json").read_bytes()
    root=Path(__file__).resolve().parents[1]/"schemas/plan.schema.json"
    assert packaged==root.read_bytes()
    Draft202012Validator.check_schema(json.loads(packaged))


def test_invalid_dxf_rejected(work):
    source,plan,out,receipt,body=work; source.write_bytes(b"not a cad file")
    body["expected_revision"]=sha256_file(source); plan.write_text(json.dumps(body),encoding="utf8")
    assert inspect_dxf(source)["error"]["code"]=="INVALID_DXF"
    assert not apply_dxf_plan(source,plan,out,receipt)["ok"]
    assert not out.exists() and not receipt.exists()
