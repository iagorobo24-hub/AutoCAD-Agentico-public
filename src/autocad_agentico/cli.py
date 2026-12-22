"""JSON command-line interface for the offline workflow."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
from .workflow import inspect_dxf, validate_dxf_plan, apply_dxf_plan, verify_dxf_plan


class JsonArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        print(json.dumps({"ok": False, "status": "rejected", "scope": "offline_dxf_geometry_only", "error": {"code": "INVALID_ARGUMENTS", "message": message}}, ensure_ascii=True))
        self.exit(2)


def main(argv=None):
    parser = JsonArgumentParser(description="Offline DXF workflow; does not approve electrical designs.")
    cmds = parser.add_subparsers(dest="command", required=True)
    inspect = cmds.add_parser("inspect", help="Inspect a local DXF")
    inspect.add_argument("source", type=Path)
    inspect.add_argument("--entities", action="store_true")
    for name in ("validate", "apply", "verify"):
        p = cmds.add_parser(name); p.add_argument("source",type=Path); p.add_argument("plan",type=Path)
        if name != "validate": p.add_argument("output",type=Path)
        if name == "apply": p.add_argument("--receipt",type=Path,required=True)
    args = parser.parse_args(argv)
    if args.command == "inspect": result = inspect_dxf(args.source,include_entities=args.entities)
    elif args.command == "validate": result = validate_dxf_plan(args.source,args.plan)
    elif args.command == "apply": result = apply_dxf_plan(args.source,args.plan,args.output,args.receipt)
    else: result = verify_dxf_plan(args.source,args.plan,args.output)
    print(json.dumps(result,allow_nan=False,ensure_ascii=True,sort_keys=True))
    return 0 if result["ok"] else (2 if result["status"] == "rejected" else 1)
