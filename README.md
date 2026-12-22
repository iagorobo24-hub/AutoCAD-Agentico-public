# AutoCAD Agentico

[![Offline CI](https://github.com/iagorobo24-hub/AutoCAD-Agentico-public/actions/workflows/ci.yml/badge.svg)](https://github.com/iagorobo24-hub/AutoCAD-Agentico-public/actions/workflows/ci.yml) [![License: MIT](https://img.shields.io/badge/license-MIT-red.svg)](LICENSE) [![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-black.svg)](pyproject.toml)

### Offline DXF core for electrical engineering

**Typed CAD plans. Local execution. Independent verification.**

A local Python library for bounded DXF editing, built for agent-assisted workflows without a live CAD session. Synthetic geometry only in the included demonstration.

**ES:** Biblioteca Python para editar DXF mediante operaciones tipadas, sobre copias y con una comprobación independiente del resultado. Sin iniciar AutoCAD.

**Engineering prototype:** intended for transparent, reviewable CAD workflows, not for unreviewed deployment or construction.

![Eight-stage red, black and white CAD walkthrough: animated component placement, close-ups, dimensioned mounting plate, BOM and native DWG readback](docs/assets/panel-demo.gif)

**26/26 components placed · 571 typed CAD operations · 586 readback checks · 0 layout violations**

The animation uses the actual, code-generated stage drawings: a moving CAD camera, progressive block placement, a checked material schedule, dimensions and a separate native DWG readback. The eight-stage walkthrough is a visualization of the mounting-plate design and geometric verification workflow, not an electrically validated schematic or a recording of the AutoCAD interface.

[Static preview (no animation)](docs/assets/panel-demo-poster.png) | [Run the panel example](#reproduce-the-panel-demo) | [Minimal DXF example](docs/assets/demo.gif)

## Why this project?

Electrical CAD revisions are repetitive but consequential: placing components, generating material schedules, tracing geometry errors and checking that an edit did not silently alter the source. Agent-assisted workflows need a deterministic execution boundary and independent readback, not just a successful save. This project exposes a typed, local DXF core so that generated operations can be checked and reproduced before a qualified engineer approves the result.

## Quick start (Python 3.10+)

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python examples/demo.py output
.venv\Scripts\python -m pytest -q
```

On Linux/macOS, substitute `.venv/bin/python`. Initial dependency installation may require internet. After installation, the example and tests operate locally. The demonstration uses a new output directory; do not point it at existing project files. Open `output/synthetic-result.dxf` in a DXF-compatible CAD viewer for visual inspection.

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
| MCP server / external integrations | Not included |
| Electrical design approval | Requires qualified human review |

## Limitations

This is an isolated, reviewed subset, not a feature-complete export of another application. It has no native DWG writer, native CAD automation, external integration server, manufacturer assets, customer models, private catalogues or production deployment. It does not certify CAD compatibility, safety, electrical compliance, or readiness for construction. Native CAD validation requires separate human review. Keep source drawings immutable; prepare the original, plan, resulting drawing, and verification checks for the reviewer before approving a revision.

## Architecture

```mermaid
flowchart TD
  A[Typed plan] --> B[Contract validation]
  B --> C[Offline DXF adapter]
  C --> D[Separate output drawing]
  D --> E[Independent readback]
  E --> F[Verified geometry or explicit rejection]
```

The validation stage rejects unsupported or invalid operations. The source remains separate from the output, which is independently reopened and checked.

`contracts/` defines domain objects, operation boundaries and units; `adapters/` separates CAD capabilities from execution; `services/` contains independent verification and general engineering utilities. The actual generated DXF is reopened for verification rather than treating a successful write as a successful review.

## Verification

The synthetic demonstration was executed successfully on Python 3.12 with ezdxf 1.4.5. The public-scope offline suite ran **418 passed in 4.00 s** using pytest 9.1.1. The package was also built and installed into an isolated temporary target without downloading dependencies; the synthetic demonstration passed again. The reported counts are measured local results; the workflow badge above shows the separate hosted CI status. Test assertions validate rejection paths, typed operations and geometric readback. A passing offline suite does not establish native DWG fidelity; the demo is not an electrical construction drawing.

## License

MIT. See [LICENSE](LICENSE). External dependencies retain their own licenses; no third-party source or CAD binaries are vendored. See [THIRD_PARTY.md](THIRD_PARTY.md). AutoCAD is a separate product; this independent project is not affiliated with Autodesk.
