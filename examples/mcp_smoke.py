"""Exercise the local MCP stdio server on the fictional CLI demo workspace.

Read-only unless --exercise-write is explicitly supplied. No AI account required.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys

import anyio
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def payload(response):
    if response.isError:
        raise RuntimeError("MCP call failed")
    data = response.structuredContent
    return data if isinstance(data, dict) else json.loads(response.content[0].text)


def require_ok(response):
    data = payload(response)
    if not data.get("ok"):
        raise RuntimeError(f"Workflow rejected: {data.get('error', {}).get('code', 'unknown')}")
    return data


async def smoke(workspace, exercise_write):
    source = workspace / "source.dxf"
    plan = workspace / "plan.json"
    before = digest(source), digest(plan)
    params = ["-m", "autocad_agentico.mcp_server", "--workspace", str(workspace)]
    expected = {"cad_inspect", "cad_validate", "cad_verify"}
    summary = {"mode": "read-only", "tools": [], "source_unchanged": False, "plan_unchanged": False}
    with anyio.fail_after(45):
        async with stdio_client(StdioServerParameters(command=sys.executable,args=params)) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                listed = {tool.name for tool in (await session.list_tools()).tools}
                if listed != expected:
                    raise RuntimeError("Unexpected read-only MCP tool list")
                summary["tools"] = sorted(listed)
                inspection = require_ok(await session.call_tool("cad_inspect", {"source":"source.dxf"}))
                validation = require_ok(await session.call_tool("cad_validate", {"source":"source.dxf","plan":"plan.json"}))
                summary.update(inspection=inspection["status"], validation=validation["status"])
    if exercise_write:
        output = workspace / "mcp-candidate.dxf"
        receipt = workspace / "mcp-receipt.json"
        if output.exists() or receipt.exists():
            raise RuntimeError("MCP demo output already exists; choose a fresh CLI demo workspace")
        with anyio.fail_after(45):
            async with stdio_client(StdioServerParameters(command=sys.executable,args=params+["--allow-write"])) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    listed = {tool.name for tool in (await session.list_tools()).tools}
                    if listed != expected | {"cad_apply_to_copy"}:
                        raise RuntimeError("Unexpected write-enabled MCP tool list")
                    request = {"source":"source.dxf","plan":"plan.json","output":output.name,"receipt":receipt.name,"confirm_copy":True}
                    applied = require_ok(await session.call_tool("cad_apply_to_copy",request))
                    verified = require_ok(await session.call_tool("cad_verify", {"source":"source.dxf","plan":"plan.json","output":output.name}))
                    duplicate = payload(await session.call_tool("cad_apply_to_copy",request))
                    if duplicate.get("error",{}).get("code") != "OUTPUT_EXISTS":
                        raise RuntimeError("Duplicate-output protection failed")
                    if digest(output) != applied["output_sha256"] or digest(output) != verified["output_sha256"]:
                        raise RuntimeError("Output SHA-256 does not match readback")
                    summary.update(mode="write-exercise",tools=sorted(listed),application=applied["status"],verification=verified["status"],duplicate_rejected=True,checks=len(verified["checks"]))
    after = digest(source), digest(plan)
    summary.update(source_unchanged=after[0]==before[0],plan_unchanged=after[1]==before[1])
    if before != after:
        raise RuntimeError("Unexpected source or plan modification")
    summary.update(status="PASS", scope="offline_dxf_geometry_only", human_review_required=True)
    print(json.dumps(summary,indent=2))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace",type=Path,help="The synthetic agent_workflow_demo.py output directory")
    parser.add_argument("--exercise-write",action="store_true",help="Explicitly permit a new synthetic MCP candidate and receipt")
    args=parser.parse_args()
    workspace=args.workspace.resolve(strict=True)
    # The demo is intentionally limited to the expected fictional workspace.
    summary=json.loads((workspace/"review-summary.json").read_text(encoding="utf-8"))
    if not summary.get("source_unchanged") or summary.get("source_sha256") != digest(workspace/"source.dxf"):
        raise SystemExit("Prepare a fresh synthetic CLI demo before running MCP smoke")
    anyio.run(smoke,workspace,args.exercise_write)


if __name__ == "__main__":
    main()
