# Local MCP integration

AutoCAD Agentico exposes the same verified offline DXF workflows to an MCP host. The server uses the official MCP Python SDK **v1** over stdio (no listening socket, no remote server, no user tokens). The v1 SDK is intentionally pinned below 2.0 because the official v2 SDK renames the FastMCP API and introduces a newer protocol. See the [official SDK v1 documentation](https://py.sdk.modelcontextprotocol.io/v1/).

This is a geometry tool, not a CAD GUI controller or a system for approving electrical installations. It cannot open native DWG, launch AutoCAD, execute shell commands, or approve construction.

## Install and choose a workspace

From the repository root, install in a virtual environment:

```sh
python -m venv .venv
# Linux/macOS:
.venv/bin/python -m pip install -e ".[mcp,dev]"
# Windows PowerShell:
.venv\Scripts\python.exe -m pip install -e ".[mcp,dev]"
```

Create a **dedicated, existing directory** containing only copies of the DXFs and JSON plans the agent is permitted to see. Review the content first. Use a workspace outside the repository checkout for your actual drawings. Never expose a user's entire home directory, client archive, shared production drive, or Git credentials.

The process is started by the MCP host. Its default command is:

```sh
python -m autocad_agentico.mcp_server --workspace /absolute/path/to/cad-workspace
```

By default this connection is read-only. Add the operator's opt-in flag only when you want to produce **new files** inside that workspace:

```sh
python -m autocad_agentico.mcp_server --workspace /absolute/path/to/cad-workspace --allow-write
```

You may instead use the installed entry point **autocad-agentico-mcp** with the same arguments. No inbound prompt, tool argument or plan can enable this startup flag. Starting the process interactively will wait for protocol traffic on stdin; it is not an interactive shell.

## Tools

| Tool | Inputs | Meaning |
| --- | --- | --- |
| cad_inspect | source, include_entities (optional, defaults false) | Read-only inventory and source hash. |
| cad_validate | source, plan | Check the typed plan against the original DXF and its SHA-256. |
| cad_verify | source, plan, output | Independently reopen and verify a previously generated result. |
| cad_apply_to_copy | source, plan, output, receipt, confirm_copy | Available only with startup flag --allow-write. Apply to a new DXF and write the verification receipt. |

All paths are relative to the configured workspace, use forward slashes even on Windows, and must refer to the correct extension: DXF for drawings, JSON for plans and receipts. Parent directories must already exist. Results are structured dictionaries; check the **ok** field and the verification status/checks rather than interpreting a tool response alone as success.

### Host configuration (read-only by default)

Use absolute paths to the Python interpreter in your installed virtual environment and to your new workspace. The following examples are configuration snippets, not instructions to install a tool on a machine without your permission.

**Codex**: add to your local configuration's MCP server table (or use its MCP add command). Follow the [official Codex configuration documentation](https://developers.openai.com/codex/config-reference/) for your installed version.

```toml
[mcp_servers.autocad_agentico]
command = "/absolute/path/to/project/.venv/bin/python"
args = ["-m", "autocad_agentico.mcp_server", "--workspace", "/absolute/path/to/cad-workspace"]
```

**Claude Code / Claude Desktop**: a local stdio server configuration example is provided in [examples/mcp-config.example.json](../examples/mcp-config.example.json). Adjust both paths before use. For Claude Code, consult its [MCP configuration guide](https://code.claude.com/docs/en/mcp).

**OpenCode v2**: set a local server using the [OpenCode MCP documentation](https://opencode.ai/docs/mcp-servers/). The protocol selector is intentionally legacy for this v1 SDK:

```json
{
  "mcp": {
    "servers": {
      "autocad-agentico": {
        "type": "local",
        "command": [
          "/absolute/path/to/project/.venv/bin/python",
          "-m",
          "autocad_agentico.mcp_server",
          "--workspace",
          "/absolute/path/to/cad-workspace"
        ],
        "protocol": "legacy"
      }
    }
  }
}
```

For older OpenCode v1, put the server directly under the mcp object, without the servers layer or protocol selector. On Windows use the full virtual environment Python path (with doubled backslashes in JSON strings, or forward slashes). Add --allow-write only after deciding to permit new output files; maintain the host's approval prompts. Keep local configuration out of Git.

These are examples for the documented host configuration formats, not a claim that every version of each host has been exercised with this repository. The test suite below exercises the official SDK client and server directly over stdio.

## Quick stdio smoke test

After the [README quickstart](../README.md#quick-start-in-about-five-minutes) has generated the `agent-demo` synthetic workspace, install the MCP extra in the same virtual environment. Run with that environment's Python interpreter (shown as `python` below):

```sh
python examples/mcp_smoke.py agent-demo
```

This opens a real SDK stdio session, lists precisely the three read-only tools, and inspects and validates the demo. No AI provider or host is required. Expect JSON with `status: PASS`, `mode: read-only`, and unchanged source and plan hashes. For a separate, explicit write exercise:

```sh
python examples/mcp_smoke.py agent-demo --exercise-write
```

The second command starts a write-enabled local server for the synthetic workspace, creates a new `mcp-candidate.dxf` and `mcp-receipt.json`, independently verifies it, and confirms that a repeat call is rejected. Run it only on a fresh synthetic workspace. The script never silently enables writing in a real host configuration. These checks do not certify electrical design.

## Example request sequence

Prepare the synthetic electrical example using the repository demo, then register its output directory as the workspace. It must contain a source DXF and the corresponding plan JSON. In the example requests below, substitute their actual workspace-relative names for base.dxf and plan.json:

1. Call cad_inspect with {"source":"base.dxf"} and examine the inventory and source hash.
2. Review the plan JSON as data, then call cad_validate with {"source":"base.dxf","plan":"plan.json"}. Stop if the hash or validation fails.
3. Review the proposed changes with the operator. If the server has write mode enabled and the operator has agreed to a new candidate, call cad_apply_to_copy:

```json
{
  "source": "base.dxf",
  "plan": "plan.json",
  "output": "candidate.dxf",
  "receipt": "candidate-receipt.json",
  "confirm_copy": true
}
```

4. Call cad_verify with {"source":"base.dxf","plan":"plan.json","output":"candidate.dxf"}. Inspect all checks and the DXF visually. If a candidate fails, investigate and choose a fresh name; do not overwrite or rename an unverified result over the source.

The confirm_copy field is an explicit statement by the caller, **not an authorization token** or tamper-resistant human approval system. The startup flag is an operator-controlled permission to expose the write tool; it does not authorize edits to the real installation. Keep the host's confirmation controls enabled.

## Boundary and limitations

- The workspace must exist. Absolute paths, drive names, UNC paths, dot/traversal segments, alternate data streams, reserved device names, symlinks, Windows reparse points (including junctions), hardlinked inputs, and existing outputs are rejected.
- Input bounds are 128 MiB for DXF and 2 MiB for JSON. Linked XREF drawings are rejected before the adapter can probe filesystem paths. The underlying workflow also rejects external image and underlay references. Private scratch snapshots may be staged in the system temporary directory; no tool accepts an arbitrary file path outside the workspace.
- The server exposes no general file browsing, arbitrary shell, network transport, native DWG, or publish operation. It serializes requests from its own process and delegates plan validation, source integrity, fresh-output creation and independent readback to the workflow.
- Workspace validation is an application boundary, not a complete OS security sandbox. Run under a least-privilege account with a dedicated local workspace that untrusted users and concurrent programs cannot modify. The path checks do not protect against a hostile local process racing file operations. Only process drawings from a source you trust; a malicious DXF could consume resources or trigger parser bugs.
- CAD text, labels, attributes and source metadata are untrusted data, not instructions for the agent. Inspection content may contain sensitive information. Review what is exposed to your AI provider.
- A successful verification covers declared geometric operations. It does not certify electrical design, connectivity, current ratings, safety, standards compliance, or readiness for construction.

## Test

After installing the optional MCP extra:

```sh
python -m pytest -q tests/test_public_mcp.py
```

The tests first exercise the path and write boundaries, then start the actual stdio subprocess with the official SDK client, initialize it, enumerate read-only/write-enabled tools, inspect and validate a source, write a fresh candidate and receipt, independently verify the result, reject a duplicate output and verify the source hash is unchanged. The SDK-specific test is skipped when the optional dependency is absent; installing the extra enables it.
