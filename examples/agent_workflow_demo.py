"""End-to-end agent workflow: source document -> plan -> verified copy.
All geometry and identifiers are synthetic; no electrical construction approval.
"""
from pathlib import Path
import hashlib
import json
import subprocess
import sys
import ezdxf

def write_json(path, data):
    with path.open("x", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def cli(*args):
    run=subprocess.run([sys.executable,"-m","autocad_agentico",*map(str,args)],
                       capture_output=True,text=True,encoding="utf-8",check=False)
    try:
        data=json.loads(run.stdout)
    except ValueError as exc:
        raise RuntimeError(f"CLI did not return JSON: {run.stderr}") from exc
    if run.returncode or not data.get("ok"):
        raise RuntimeError(f"CLI rejected {args[0]}: {data}")
    return data

def main():
    out=Path(sys.argv[1] if len(sys.argv)>1 else "agent-demo").resolve()
    out.mkdir(parents=True,exist_ok=True)
    if any(out.iterdir()):
        raise SystemExit("Use a new empty directory.")
    source=out/"source.dxf";plan_path=out/"plan.json"
    target=out/"candidate.dxf";receipt=out/"receipt.json"
    doc=ezdxf.new("R2018",setup=True);doc.header["$INSUNITS"]=4
    m=doc.modelspace()
    m.add_lwpolyline([(10,10),(250,10),(250,160),(10,160)],close=True)
    m.add_text("SYNTHETIC EXISTING PANEL",dxfattribs={"insert":(18,145),"height":4})
    doc.saveas(source)
    original_hash=sha(source)
    inspection=cli("inspect",source,"--entities")
    write_json(out/"inspection.json",inspection)
    plan={"request_id":"DEMO-ANNOTATION","run_id":"DEMO-REV-01","document_id":source.name,
          "expected_revision":original_hash,"units":"mm","approved_blocks":[],
          "ops":[
              {"kind":"create_layer","name":"REVIEW","color":1},
              {"kind":"add_polyline","layer":"REVIEW","points":[[45,38],[215,38],[215,118],[45,118]],"closed":True},
              {"kind":"add_text","layer":"REVIEW","position":[52,108],"height":4,"text":"REVIEW ENVELOPE / CONCEPT ONLY"},
              {"kind":"add_text","layer":"REVIEW","position":[52,26],"height":3,"text":"HUMAN GEOMETRIC REVIEW REQUIRED"}
          ]}
    write_json(plan_path,plan)
    validation=cli("validate",source,plan_path)
    write_json(out/"validation.json",validation)
    applied=cli("apply",source,plan_path,target,"--receipt",receipt)
    verified=cli("verify",source,plan_path,target)
    write_json(out/"independent-verification.json",verified)
    assert source.is_file() and target.is_file() and receipt.is_file()
    assert original_hash==sha(source) and sha(target)!=original_hash
    actual=ezdxf.readfile(target)
    assert not actual.audit().errors
    assert len(actual.modelspace().query('LWPOLYLINE'))==2
    assert len(actual.modelspace().query('TEXT'))==3
    summary={"status":"GEOMETRY VERIFIED; HUMAN REVIEW REQUIRED; NOT FOR CONSTRUCTION",
             "source_sha256":original_hash,"candidate_sha256":sha(target),
             "source_unchanged":True,"operations":len(plan["ops"]),
             "validation":validation.get("status"),"application":applied.get("status"),
             "verification":verified.get("status"),"outputs":[p.name for p in sorted(out.iterdir())]}
    write_json(out/"review-summary.json",summary)
    print(json.dumps(summary,indent=2))
if __name__=="__main__":main()
