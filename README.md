# AutoCAD Agentico

[![Offline CI](https://github.com/iagorobo24-hub/AutoCAD-Agentico-public/actions/workflows/ci.yml/badge.svg)](https://github.com/iagorobo24-hub/AutoCAD-Agentico-public/actions/workflows/ci.yml) [![License: MIT](https://img.shields.io/badge/license-MIT-red.svg)](LICENSE) [![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-black.svg)](pyproject.toml)

### Agent-assisted DXF workflows for electrical engineering

**Typed CAD plans. Local execution. Independent verification.**

A local Python library, CLI and optional MCP server for bounded DXF editing, built for agent-assisted workflows without a live CAD session. Synthetic geometry only in the included demonstration.

**ES:** Biblioteca Python para editar DXF mediante operaciones tipadas, sobre copias y con una comprobación independiente del resultado. Sin iniciar AutoCAD.

**Engineering prototype:** intended for transparent, reviewable CAD workflows, not for unreviewed deployment or construction.

## Quick start in about five minutes

You need Git and Python 3.10 or later. No AutoCAD license, AI account or API key is needed. The first dependency download requires internet. Use a new directory and a virtual environment.

**Windows (PowerShell)**

```powershell
git clone https://github.com/iagorobo24-hub/AutoCAD-Agentico-public.git
cd AutoCAD-Agentico-public
python -m venv .venv
.venv/Scripts/python.exe -m pip install .
.venv/Scripts/python.exe examples/agent_workflow_demo.py agent-demo
```

**Linux / macOS (shell)**

```sh
git clone https://github.com/iagorobo24-hub/AutoCAD-Agentico-public.git
cd AutoCAD-Agentico-public
python3 -m venv .venv
.venv/bin/python -m pip install .
.venv/bin/python examples/agent_workflow_demo.py agent-demo
```

The expected summary includes `source_unchanged: true`, `operations: 4`, `validation: validated`, and `application` / `verification: verified`. Open `agent-demo/candidate.dxf` in a DXF-compatible viewer and compare it with `source.dxf`. Keep `plan.json`, `receipt.json`, `independent-verification.json` and `review-summary.json` with the candidate. A passing result means **geometric verification, not electrical or construction approval**.

If you repeat the demo, choose a fresh output directory (such as `agent-demo-02`). If Python is not found, install Python 3.10+ and use its actual interpreter path. See the [complete workflow](docs/agent-workflow.md) and [support guide](SUPPORT.md) for path, unit, hash and overwrite diagnostics.

**Optional: connect a local MCP client** after the CLI demo succeeds. Install the extra using the same interpreter, e.g. `.venv/Scripts/python.exe -m pip install ".[mcp]"` on Windows or `.venv/bin/python -m pip install ".[mcp]"` on Linux/macOS. Then run `examples/mcp_smoke.py agent-demo` with that interpreter for a read-only stdio smoke test. Use `--exercise-write` only to test writing another new synthetic candidate. See the [MCP guide](docs/mcp.md) for host setup and security boundaries.

## See the workflow

![Static CAD preview of the synthetic mounting plate, DIN rails, component tags, cable ducts and dimensions](docs/assets/panel-demo-poster.png)

<details>
<summary>Watch the eight-stage animated walkthrough (GIF, 6 MB; optional motion)</summary>

![Eight-stage red, black and white CAD walkthrough: animated component placement, close-ups, dimensioned mounting plate, BOM and native DWG readback](docs/assets/panel-demo.gif)

</details>

**26/26 components placed · 571 typed CAD operations · 586 readback checks · 0 layout violations**

The animation uses the actual, code-generated stage drawings: a moving CAD camera, progressive block placement, a checked material schedule, dimensions and a separate native DWG readback. The eight-stage walkthrough is a visualization of the mounting-plate design and geometric verification workflow, not an electrically validated schematic or a recording of the AutoCAD interface.

[Static preview (no animation)](docs/assets/panel-demo-poster.png) | [Run the panel example](#reproduce-the-panel-demo) | [Minimal DXF preview (static)](docs/assets/demo-poster.png) | [Minimal DXF animation](docs/assets/demo.gif)

## Why this project?

Electrical CAD revisions are repetitive but consequential: placing components, generating material schedules, tracing geometry errors and checking that an edit did not silently alter the source. Agent-assisted workflows need a deterministic execution boundary and independent readback, not just a successful save. This project exposes a typed, local DXF core so that generated operations can be checked and reproduced before a qualified engineer approves the result.

## Work with your local AI agent

1. Inspect a source DXF copy and record its hash, units, layers and entity handles.
2. Ask the agent to produce a structured, schema-validated JSON plan for the requested edits.
3. Apply the plan to a new candidate DXF; never overwrite the source.
4. Independently reopen and verify the result, then package the plan and receipt for human review.

| Workflow | Interface / resource |
| --- | --- |
| Start-to-finish CAD revision | [Agent workflow guide](docs/agent-workflow.md) |
| Ask Codex / Claude / OpenCode | [Portable skill](skills/autocad-agentico/SKILL.md) and [request template](examples/agent-request.md) |
| Reuse generic electrical schematic templates | [Templates and synthetic schematic](docs/templates.md) |
| Connect through local MCP | [MCP configuration and constraints](docs/mcp.md) |

## Run the agent workflow demo

After installing the package, run:

    python examples/agent_workflow_demo.py agent-demo

This creates a fictional existing DXF, inspection JSON, a typed plan, a validation result, a separate candidate DXF and an independent verification receipt. Source hash remains unchanged. Repeat the workflow with a new output name using the virtual-environment interpreter above (the examples below use `python` as shorthand):

    python -m autocad_agentico inspect agent-demo/source.dxf --entities
    python -m autocad_agentico validate agent-demo/source.dxf agent-demo/plan.json
    python -m autocad_agentico apply agent-demo/source.dxf agent-demo/plan.json agent-demo/candidate-02.dxf --receipt agent-demo/receipt-02.json
    python -m autocad_agentico verify agent-demo/source.dxf agent-demo/plan.json agent-demo/candidate-02.dxf

The CLI emits structured JSON. A successful response represents geometric readback only; actual construction clearance requires qualified human review. See the [full agent workflow](docs/agent-workflow.md).

## Reuse the schematic template

    python examples/schematic_demo.py schematic-output --channels 3

Illustrative channels, generic component symbols, terminal labels, a neutral A4 frame and a plan/receipt generated from fictional data. This is a geometric demonstration, not a design for installation. See [templates](docs/templates.md).

**Native CAD observation:** the three-channel synthetic schematic was saved as DWG 2018 and reopened in AutoCAD 2021 Core Console. The reopened drawing contained 12 block inserts and reported 0 audit errors; both console processes exited successfully. This was an external compatibility check on a copy, not a feature of this offline package or approval of the installation.

![Actual synthetic A4 schematic rendered from the generated DXF, three conceptual channels and editable symbol tags](docs/assets/schematic-demo.png)

## Parameterize a mounting plate from JSON

Copy [the fictional panel order](examples/panel-order.example.json), change its declared component tags, enclosure dimensions, rail positions, channels and groups, and run:

    python examples/panel_order_demo.py examples/panel-order.example.json panel-order-output

This uses the deterministic placement solver and bounded fictional footprints to produce a separate DXF, typed plan, placement data, BOM and verification report. Unknown references or incomplete placement reject the request; it is not manufacturer selection or electrical design approval. The included JSON is a reusable demonstration input, not a real catalogue.

## Reproduce the panel demo

```powershell
.venv\Scripts\python examples/panel_demo.py panel-output
```

The example generates four DXFs, an inventory and placement JSON, a material schedule CSV, and a verification receipt. It places fictional protection devices, a power supply, PLC and I/O modules, relays and terminal blocks on three DIN rails, with separated duct keep-outs. Every stage uses typed operations on a separate DXF and independently checks the result; no source drawing is overwritten. Dashed centerlines are routing-space indicators, not electrical wire assignments. The bill of materials is checked against inserted blocks; accessory and consumable quantities remain explicitly pending.

Optional: reproduce the cinematic animation and static poster from the generated stage drawings (without native AutoCAD; the final native-check stage is omitted when its local verification receipt is absent):

```powershell
.venv\Scripts\python -m pip install -e ".[visuals]"
.venv\Scripts\python examples/render_panel_cinematic.py panel-output docs/assets
```

For the original step-by-step visualization and vector PDF, run the earlier renderer into a separate directory: `python examples/render_panel_walkthrough.py panel-output panel-output/visuals`.

**Separate native compatibility check.** The same synthetic `03-panel.dxf` was opened in AutoCAD 2021 Core Console, audited without repair (0 errors), and saved as a DWG. Reopening that synthetic DWG reported 26 model-space block inserts, 2 dimensions and 0 audit errors. This is a local native compatibility observation, not a feature of the included offline package. AutoCAD, native automation scripts and generated DWG binaries are not distributed here.
 
## Scope

- Typed operation plans, constrained inputs, immutable-source hashes and explicit capability errors.
- Offline DXF geometry and annotation operations; independent reopening and readback verification.
- Generic engineering data contracts and layout/placement utilities. Geometry verification is not electrical design approval.
- A deliberately fictional example profile, a neutral [A4 title-block template](standards/plantillas/cajetin/cajetin_estandar_A4.json), and geometry generated entirely from code.

## Capabilities

| Capability | Status |
| --- | --- |
| Read and inspect DXF | Available offline |
| Apply typed edits to a separate DXF | Available offline |
| Independently verify supported operations | Available offline |
| Native DWG write / AutoCAD live control | Not included |
| Local CLI (inspection, validation, apply, verify) | Available offline |
| Optional MCP server over stdio | Available with the MCP extra; workspace constrained |
| Reusable generic A4 / schematic template | Available with synthetic demo |
| JSON-driven mounting plate placement | Available with fictional catalogue and verified BOM |
| External production integrations | Not included |
| Electrical design approval | Requires qualified human review |

## Limitations

This is an isolated, reviewed subset, not a feature-complete export of another application. It has no native DWG writer, live AutoCAD driver, hosted service, manufacturer assets, customer models, private catalogues or production deployment. The optional MCP server is a local stdio interface, not a system-level sandbox or authority to publish. It does not certify CAD compatibility, safety, electrical compliance, or readiness for construction. Native CAD validation requires separate human review. Keep source drawings immutable; prepare the original, plan, resulting drawing, and verification checks for the reviewer before approving a revision.

## Architecture

```mermaid
flowchart TD
  I[Local agent: CLI or stdio MCP] --> A[Typed plan]
  T[Generic templates] --> A
  A --> B[Contract and source hash validation]
  B --> C[Offline DXF adapter]
  C --> D[Separate output drawing]
  D --> E[Independent readback]
  E --> F[Verified geometry or explicit rejection]
  F --> H[Human review packet]
```

The validation stage rejects unsupported or invalid operations. The source remains separate from the output, which is independently reopened and checked.

`contracts/` defines domain objects, operation boundaries and units; `adapters/` separates CAD capabilities from execution; `services/` contains independent verification and general engineering utilities. The actual generated DXF is reopened for verification rather than treating a successful write as a successful review.

## Verification

The synthetic demonstration was executed successfully on Python 3.12 with ezdxf 1.4.5. The v0.1.0 baseline ran **418 tests successfully** locally and on the Windows/Linux CI matrix. The v0.2 candidate passed **504 tests locally**, including the official SDK stdio round trip and template/JSON order regressions. See the current CI badge for the version-specific hosted status. The package was also built and installed into an isolated temporary target without downloading dependencies; the synthetic demonstration passed again. The reported counts are measured local results; the workflow badge above shows the separate hosted CI status. Test assertions validate rejection paths, typed operations and geometric readback. A passing offline suite does not establish native DWG fidelity; the demo is not an electrical construction drawing.

## Community and support

- [Contribution guide](CONTRIBUTING.md) and [community expectations](CODE_OF_CONDUCT.md).
- [Open a synthetic bug report or feature proposal](https://github.com/iagorobo24-hub/AutoCAD-Agentico-public/issues/new/choose).
- [Support and troubleshooting](SUPPORT.md) and [private security reporting](SECURITY.md).

## License

MIT. See [LICENSE](LICENSE). External dependencies retain their own licenses; no third-party source or CAD binaries are vendored. See [THIRD_PARTY.md](THIRD_PARTY.md). AutoCAD is a separate product; this independent project is not affiliated with Autodesk.
