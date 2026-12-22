# Neutral templates and schematic walkthrough

The offline core now includes a **parameterized A4 landscape frame**, a small independently generated generic block library, and a complete fictional schematic example. This is a geometric and documentation workflow, not an electrically validated design or a substitute for electrical engineering.

## Run the example

From the repository root, after installing the package:

```bash
python examples/schematic_demo.py schematic-output --channels 3
```

The example requires a **new output directory** with an existing parent. Existing output directories are rejected, including empty ones, to avoid accidental overwrite. Choose 1–3 conceptual channels; change the neutral title-block values with `--project`, `--drawing`, and `--revision`. Select a fictional project when sharing results. To render a vector A4 review PDF, install the optional visuals dependencies and pass `--pdf`:

```bash
python -m pip install -e ".[visuals]"
python examples/schematic_demo.py schematic-output-pdf --channels 3 --pdf
```

The PDF is rendered from the actual DXF geometry using ezdxf/PyMuPDF. It is not a native AutoCAD plot, and cannot establish native rendering or plotting equivalence.

## Artifacts

| File | Purpose |
| --- | --- |
| `schematic-base.dxf` | Immutable fictional source with three generic symbol definitions and an empty model. |
| `schematic-plan.json` | Typed plan compatible with the repository plan contract, bound to the exact source SHA-256. |
| `schematic-result.dxf` | Separate output with A4 frame, editable tags, rails and conceptual channel geometry. |
| `verification.json` | Independent readback, file hashes, A4 bounds, exact device tags, DXF audit, and explicit limitations. |
| `schematic-review.pdf` | Optional derived vector review, not a native plot. |

For a 3-channel example the expected result is 12 block inserts: three normally-open contact symbols, three indicator symbols and six terminal symbols. All are synthetic examples. Explicit line endpoints meet the intended symbol ports in drawing space; no field wires, PLC addresses, protective devices, interlocks, equipment pinouts or current ratings are inferred. No electrical compliance or safety validation is performed.

The saved plan contains a local source path in its `document_id` and is bound by the source hash. It is an artifact for local execution, not a portable unmodified plan for another machine, and should not be published with private paths or drawings.

## Reusable building blocks

```python
from pathlib import Path
from autocad_agentico.templates import (
    ChannelSpec, SheetSpec, SchematicSpec, run_schematic_demo
)

spec = SchematicSpec(
    sheet=SheetSpec(project="FICTIONAL DEMO", drawing="EX-003", revision="02"),
    channels=(
        ChannelSpec("S11", "H11", "X1-1", "X1-2", "ILLUSTRATIVE CHANNEL"),
    ),
)
run_schematic_demo(Path("new-schematic-output"), spec)
```

- `SheetSpec` accepts bounded, printable neutral ASCII field values. `a4_frame_ops(spec)` returns typed frame and title-block operations using the same neutral A4 field geometry as the JSON reference profile.
- `create_symbol_library(path)` generates a new DXF with native block definitions, rejecting existing files. Symbols are simplified generic examples, not manufacturer CAD or normative symbols.
- `SymbolPlacement`, `validate_symbol_layout`, and `symbol_ops` provide typed symbol placement, bounded A4 body reservations, duplicate tag rejection, overlap checks and editable `TAG` attributes.
- `build_schematic_plan(source, spec)` requires the generated empty millimetre base with the exact three block names and no reserved layer collisions. It does not import arbitrary blocks or mutate an existing project drawing.
- `run_schematic_demo(output_dir, spec, pdf=False)` executes plan generation, serialization, application to a new file, independent verification, source hash check, actual DXF audit, A4 bounding box and tag checks.

## Interpretation and boundaries

The example uses a one-sheet conceptual nominal 24 Vdc control diagram with generic contact/indicator symbols and terminal markers. It intentionally makes no claim that its topology, dimensions or symbols meet a particular standard or are suitable for wiring. There are no external sheet references to invent. Actual customer drawings, instrument ratings, terminals, protection, safety logic and field wiring must be validated independently by a qualified engineer. This example does not produce a construction release, native DWG or certified electrical schematic.

Review source hashes, planned operations and the generated drawings before any real-world acceptance. If any verification fails, the output directory may contain partial evidence only; do not treat it as approved, and choose a new directory for the next run.



## Parameterized physical mounting order

The original cinematic panel demo remains unchanged. A second example accepts a bounded JSON order, keeping the catalogue of eight fictional device blocks fixed and reusable while allowing the caller to choose component quantities/tags, plate dimensions, rail bands, duct keep-outs, gaps and group preferences:

```bash
python examples/panel_order_demo.py examples/panel-order.example.json panel-order-output
```

Copy the example JSON into a new local file before changing it. The request must explicitly set `synthetic: true`, use millimetres and select only the built-in fictional `DEMO_VENDOR` references. Device tags must be unique and fit their symbol labels; the declared rail/channel geometry, order and mounting parameters are checked before any drawing is created. The deterministic solver refuses incomplete placements rather than shrinking gaps, dropping components or inventing dimensions. Group preferences are preferences, not guaranteed exclusive assignments.

The new output directory receives an empty block library (`00-base.dxf`), hash-bound typed plan, separate `panel-result.dxf`, placement JSON, BOM CSV and verification JSON. For the unmodified example, 26 inserted devices and 51 typed operations pass 56 independent readback checks. The BOM is an inventory cross-check; accessory and consumable quantities remain pending, not zero. No construction/thermal/safety/clearance or product-fit approval is implied.
