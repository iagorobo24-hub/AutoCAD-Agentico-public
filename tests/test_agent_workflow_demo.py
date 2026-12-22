import hashlib,json,os,subprocess,sys
from pathlib import Path

def test_agent_demo_runs_every_public_command(tmp_path):
    root=Path(__file__).resolve().parents[1]
    env=os.environ.copy()
    env["PYTHONPATH"]=str(root/"src")+os.pathsep+env.get("PYTHONPATH","")
    dest=tmp_path/"agent"
    result=subprocess.run([sys.executable,str(root/"examples/agent_workflow_demo.py"),str(dest)],
                          capture_output=True,text=True,env=env)
    assert result.returncode==0,result.stdout+result.stderr
    review=json.loads((dest/"review-summary.json").read_text())
    assert review["source_unchanged"] is True
    assert review["operations"]==4
    assert review["source_sha256"]==hashlib.sha256((dest/"source.dxf").read_bytes()).hexdigest()
    assert review["candidate_sha256"]==hashlib.sha256((dest/"candidate.dxf").read_bytes()).hexdigest()
    assert review["source_sha256"]!=review["candidate_sha256"]
    for name in ("validation.json","receipt.json","independent-verification.json"):
        assert (dest/name).is_file()
    before={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in dest.iterdir()}
    again=subprocess.run([sys.executable,str(root/"examples/agent_workflow_demo.py"),str(dest)],
                         capture_output=True,text=True,env=env)
    assert again.returncode!=0
    assert before=={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in dest.iterdir()}
