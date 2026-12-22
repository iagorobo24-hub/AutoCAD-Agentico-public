"""MCP boundary regressions and a real SDK stdio round trip."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import stat
import sys
from types import SimpleNamespace

import ezdxf
import pytest

from autocad_agentico.mcp_server import (
    BoundaryError,
    Workspace,
    WorkspaceTools,
    _link_or_reparse,
    _MAX_PLAN_BYTES,
)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def case(tmp_path: Path) -> tuple[Path, Path, Path]:
    root = tmp_path / "workspace"
    root.mkdir()
    source = root / "base.dxf"
    doc = ezdxf.new("R2018", setup=True)
    doc.header["$INSUNITS"] = 4
    doc.modelspace().add_lwpolyline([(10, 10), (100, 10), (100, 50)])
    doc.saveas(source)
    plan = root / "plan.json"
    plan.write_text(
        json.dumps(
            {
                "request_id": "mcp-fixture",
                "run_id": "mcp-test",
                "document_id": source.name,
                "expected_revision": _sha(source),
                "units": "mm",
                "ops": [
                    {"kind": "create_layer", "name": "DEMO", "color": 5},
                    {
                        "kind": "add_text",
                        "layer": "DEMO",
                        "position": [20, 20],
                        "height": 3.5,
                        "text": "SYNTHETIC MCP TEST - NOT FOR CONSTRUCTION",
                    },
                ],
                "approved_blocks": [],
            }
        ),
        encoding="utf-8",
    )
    return root, source, plan


@pytest.mark.parametrize(
    "unsafe",
    [
        "../outside.dxf",
        "nested/../outside.dxf",
        "/outside.dxf",
        r"C:\outside.dxf",
        "C:outside.dxf",
        r"\\server\share\outside.dxf",
        "//server/share/outside.dxf",
        "base.dxf:stream",
        "base.dxf ",
        "nested./base.dxf",
        "nested//base.dxf",
        "./base.dxf",
        "NUL.dxf",
        "COM1.dxf",
        "LPT¹.dxf",
        "nested/PRN/base.dxf",
        "bad\u0000.dxf",
        "base.dwg",
        "",
    ],
)
def test_reject_unsafe_paths(case, unsafe):
    with pytest.raises(BoundaryError) as err:
        Workspace(case[0]).path(unsafe, ".dxf")
    assert err.value.code == "PATH_INVALID"


def test_workspace_paths(case):
    root, source, plan = case
    workspace = Workspace(root)
    assert workspace.path("base.dxf", ".dxf") == source
    assert workspace.path("plan.json", ".json") == plan
    assert workspace.path("new.dxf", ".dxf", new=True) == root / "new.dxf"
    with pytest.raises(BoundaryError) as err:
        workspace.path("base.dxf", ".dxf", new=True)
    assert err.value.code == "OUTPUT_EXISTS"
    with pytest.raises(BoundaryError):
        workspace.path("absent/new.dxf", ".dxf", new=True)


def test_hardlinked_file_rejected(case, tmp_path):
    root, source, _ = case
    outside = tmp_path / "outside.dxf"
    outside.write_bytes(source.read_bytes())
    alias = root / "alias.dxf"
    try:
        os.link(outside, alias)
    except OSError:
        pytest.skip("Filesystem does not support hard links")
    with pytest.raises(BoundaryError):
        Workspace(root).path("alias.dxf", ".dxf")


def test_symlink_or_junction_is_never_followed(case, tmp_path):
    root, source, _ = case
    outside = tmp_path / "external"
    outside.mkdir()
    (outside / "base.dxf").write_bytes(source.read_bytes())
    alias = root / "alias"
    try:
        alias.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("Symbolic link creation is not permitted on this host")
    workspace = Workspace(root)
    for name in ("alias/base.dxf", "alias/new.dxf"):
        with pytest.raises(BoundaryError):
            workspace.path(name, ".dxf", new=name.endswith("new.dxf"))


def test_reparse_attribute_and_symlink_detection():
    reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    assert _link_or_reparse(SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=reparse))
    assert _link_or_reparse(SimpleNamespace(st_mode=stat.S_IFLNK))
    assert not _link_or_reparse(SimpleNamespace(st_mode=stat.S_IFREG))


def test_external_xref_rejected_before_resource_probe(case):
    root, _, _ = case
    xref = root / "xref.dxf"
    doc = ezdxf.new("R2018")
    doc.add_xref_def(filename=r"\\external.invalid\share\private.dxf", name="EXTERNAL")
    doc.saveas(xref)
    with pytest.raises(BoundaryError) as err:
        Workspace(root).dxf("xref.dxf")
    assert err.value.code == "EXTERNAL_REFERENCE"


def test_oversize_plan_rejected(case):
    root, _, _ = case
    big = root / "oversize.json"
    with big.open("wb") as stream:
        stream.truncate(_MAX_PLAN_BYTES + 1)
    with pytest.raises(BoundaryError) as err:
        Workspace(root).path("oversize.json", ".json")
    assert err.value.code == "INPUT_TOO_LARGE"


def test_write_guard_before_file_access(case):
    root, _, _ = case
    args = ("base.dxf", "plan.json", "new.dxf", "receipt.json")
    assert WorkspaceTools(root).apply_to_copy(*args, confirm_copy=True)["error"]["code"] == "WRITE_DISABLED"
    assert WorkspaceTools(root, allow_write=True).apply_to_copy(*args)["error"]["code"] == "CONFIRM_COPY_REQUIRED"
    assert not (root / "new.dxf").exists()
    assert not (root / "receipt.json").exists()


def test_real_workflow_on_copy(case):
    root, source, plan = case
    tools = WorkspaceTools(root, allow_write=True)
    source_sha, plan_sha = _sha(source), _sha(plan)
    inspected = tools.inspect("base.dxf", include_entities=True)
    validated = tools.validate("base.dxf", "plan.json")
    assert inspected["ok"], inspected
    assert validated["ok"], validated
    args = ("base.dxf", "plan.json", "new.dxf", "receipt.json")
    applied = tools.apply_to_copy(*args, confirm_copy=True)
    assert applied["ok"], applied
    assert (root / "receipt.json").is_file()
    target = root / "new.dxf"
    target_sha = _sha(target)
    assert target_sha != source_sha
    assert _sha(source) == source_sha
    assert _sha(plan) == plan_sha
    assert tools.verify("base.dxf", "plan.json", "new.dxf")["ok"]
    rejected = tools.apply_to_copy(*args, confirm_copy=True)
    assert rejected["error"]["code"] == "OUTPUT_EXISTS"
    assert _sha(target) == target_sha


def test_mutated_source_and_copy_path_rejected(case):
    root, source, _ = case
    tools = WorkspaceTools(root, allow_write=True)
    doc = ezdxf.readfile(source)
    doc.modelspace().add_circle((20, 20), 2)
    doc.saveas(source)
    assert not tools.validate("base.dxf", "plan.json")["ok"]
    result = tools.apply_to_copy("base.dxf", "plan.json", "new.dxf", "receipt.json", True)
    assert not result["ok"], result
    assert not (root / "new.dxf").exists()
    assert tools.verify("base.dxf", "plan.json", "base.dxf")["error"]["code"] == "PATH_INVALID"


def _payload(result):
    assert not result.isError, result
    value = result.structuredContent
    if isinstance(value, dict):
        return value
    return json.loads(result.content[0].text)


def test_actual_sdk_stdio(case):
    pytest.importorskip("mcp.server.fastmcp")
    import anyio
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    root, source, _ = case
    source_sha = _sha(source)
    # A child process gets the package import root and the optional dependency
    # installation paths. Do not copy the full host environment.
    import_paths = os.pathsep.join(str(Path(p).resolve()) for p in sys.path if p)
    env = {"PYTHONPATH": import_paths, "PYTHONIOENCODING": "utf-8"}

    async def round_trip():
        args = ["-m", "autocad_agentico.mcp_server", "--workspace", str(root)]
        readonly = StdioServerParameters(command=sys.executable, args=args, env=env)
        with anyio.fail_after(45):
            async with stdio_client(readonly) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    listed = await session.list_tools()
                    assert {tool.name for tool in listed.tools} == {"cad_inspect", "cad_validate", "cad_verify"}
                    got = _payload(await session.call_tool("cad_inspect", {"source": "base.dxf"}))
                    assert got["ok"], got

        writable = StdioServerParameters(command=sys.executable, args=args + ["--allow-write"], env=env)
        with anyio.fail_after(45):
            async with stdio_client(writable) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    listed = await session.list_tools()
                    assert {t.name for t in listed.tools} == {
                        "cad_inspect", "cad_validate", "cad_verify", "cad_apply_to_copy"
                    }
                    blocked = _payload(await session.call_tool("cad_inspect", {"source": "../outside.dxf"}))
                    assert blocked["error"]["code"] == "PATH_INVALID"
                    validated = _payload(
                        await session.call_tool("cad_validate", {"source": "base.dxf", "plan": "plan.json"})
                    )
                    assert validated["ok"], validated
                    params = {
                        "source": "base.dxf",
                        "plan": "plan.json",
                        "output": "result.dxf",
                        "receipt": "receipt.json",
                    }
                    missing_confirm = _payload(await session.call_tool("cad_apply_to_copy", params))
                    assert missing_confirm["error"]["code"] == "CONFIRM_COPY_REQUIRED"
                    params["confirm_copy"] = True
                    applied = _payload(await session.call_tool("cad_apply_to_copy", params))
                    assert applied["ok"], applied
                    verified = _payload(
                        await session.call_tool(
                            "cad_verify", {"source": "base.dxf", "plan": "plan.json", "output": "result.dxf"}
                        )
                    )
                    assert verified["ok"], verified
                    duplicate = _payload(await session.call_tool("cad_apply_to_copy", params))
                    assert duplicate["error"]["code"] == "OUTPUT_EXISTS"

    anyio.run(round_trip)
    assert _sha(source) == source_sha
    assert (root / "result.dxf").is_file() and (root / "receipt.json").is_file()
