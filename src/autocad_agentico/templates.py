"""Parameterized neutral A4 frames and conceptual schematic symbols.

All geometry is illustrative. Nothing in this module establishes electrical,
functional, standards, safety, site or construction acceptance.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import math
import os
import stat
from pathlib import Path
import re
from typing import Final

import ezdxf
from autocad_agentico.adapters.offline import OfflineAdapter
from autocad_agentico.contracts import AddPolyline, AddText, CreateLayer, InsertBlock, Operation, Plan
from autocad_agentico.services.verify import verify_result

PAGE_MM: Final = (297, 210)
NOTICE: Final = "NOT FOR CONSTRUCTION"
LAYERS: Final = {
    "DEMO_FRAME": 7,
    "DEMO_SYMBOL": 7,
    "DEMO_WIRE": 1,
    "DEMO_LABEL": 7,
    "DEMO_GUIDE": 8,
}
# Width of every symbol envelope includes its visible tag attribute.
BLOCKS: Final = {
    "contact": ("DEMO_NO_CONTACT", 12),
    "indicator": ("DEMO_INDICATOR", 12),
    "terminal": ("DEMO_TERMINAL", 6),
}
TAG_RE = re.compile(r"[A-Z][A-Z0-9_-]{0,7}\Z")
SAFE_TEXT = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._:/()+-]*\Z")



def _local_path(raw, *, suffix=None, new=False, directory=False) -> Path:
    """Reject remote/device/ambiguous paths, links and Windows junctions."""
    raw = Path(raw)
    if (".." in raw.parts or (raw.drive and not raw.is_absolute()) or
            str(raw).startswith(("\\\\", "//")) or raw.drive.startswith("\\\\")):
        raise ValueError("Use a local path without parent traversal")
    if suffix and raw.suffix.lower() != suffix:
        raise ValueError(f"Expected a {suffix} path")
    if any(":" in part or part.rstrip(" .") != part or Path(part).is_reserved()
           for part in raw.parts if part != raw.anchor):
        raise ValueError("Reserved or ambiguous path component")
    path = Path(os.path.abspath(raw))
    for component in (*reversed(path.parents), path):
        try:
            st = component.lstat()
        except FileNotFoundError:
            if new and component == path:
                continue
            raise ValueError("Input and output parent must exist") from None
        if stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & 0x400:
            raise ValueError("Symbolic links and reparse points are unsupported")
        if component == path and new:
            raise FileExistsError("Output already exists; choose a new path")
        if component != path or directory:
            if not stat.S_ISDIR(st.st_mode):
                raise ValueError("Path parent must be a directory")
        elif not stat.S_ISREG(st.st_mode):
            raise ValueError("Expected a regular file")
    return path


def _read_local_drawing(path: Path):
    # No OfflineAdapter resource inspection until external references have been
    # ruled out. ezdxf parses file contents but we do not resolve linked paths.
    drawing = ezdxf.readfile(path)
    for block in drawing.blocks:
        if getattr(block.block_record, "is_xref", False) or block.block.dxf.get("xref_path", ""):
            raise ValueError("External XREF references are unsupported")
    external_types = {"IMAGEDEF", "PDFDEFINITION", "DWFDEFINITION", "DGNDEFINITION",
                      "IMAGE", "PDFUNDERLAY", "DWFUNDERLAY", "DGNUNDERLAY"}
    if any(e.dxftype() in external_types for e in drawing.entitydb.values() if e.is_alive):
        raise ValueError("External image/underlay references are unsupported")
    for style in drawing.styles:
        for name in (style.dxf.font, style.dxf.bigfont):
            if name and ("/" in name or "\\" in name or ":" in name or name.startswith(".")):
                raise ValueError("External font paths are unsupported")
    return drawing


def _text(name: str, value: str, max_chars: int) -> None:
    # Conservative ASCII subset: no control chars, DXF escapes, or injected commands.
    if not isinstance(value, str) or not SAFE_TEXT.fullmatch(value) or len(value) > max_chars:
        raise ValueError(f"{name} must be 1..{max_chars} printable neutral ASCII characters")


def _tag(value: str) -> None:
    if not isinstance(value, str) or not TAG_RE.fullmatch(value):
        raise ValueError("A symbol tag must be 1..8 uppercase ASCII letters/digits/_/-; first letter required")


def _point(value: tuple[float, float]) -> tuple[float, float]:
    if not isinstance(value, (tuple, list)) or len(value) != 2 or any(
        isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) for x in value
    ):
        raise ValueError("Expected a finite numeric (x, y) pair")
    return (float(value[0]), float(value[1]))


@dataclass(frozen=True)
class SheetSpec:
    project: str = "DEMO PROJECT"
    drawing: str = "DXF-001"
    title: str = "SYNTHETIC SCHEMATIC"
    revision: str = "00"
    sheet: str = "1 / 1"

    def __post_init__(self) -> None:
        for name, length in (("project", 30), ("drawing", 16), ("title", 48), ("revision", 9), ("sheet", 11)):
            _text(name, getattr(self, name), length)


@dataclass(frozen=True)
class ChannelSpec:
    contact_tag: str
    indicator_tag: str
    terminal_in_tag: str
    terminal_out_tag: str
    label: str

    def __post_init__(self) -> None:
        for tag in self.tags:
            _tag(tag)
        if len(set(self.tags)) != len(self.tags):
            raise ValueError("A channel cannot reuse a symbol tag")
        _text("channel label", self.label, 24)

    @property
    def tags(self) -> tuple[str, ...]:
        return self.contact_tag, self.indicator_tag, self.terminal_in_tag, self.terminal_out_tag


@dataclass(frozen=True)
class SchematicSpec:
    sheet: SheetSpec = field(default_factory=SheetSpec)
    channels: tuple[ChannelSpec, ...] = field(default_factory=lambda: (
        ChannelSpec("S1", "H1", "X1-1", "X1-2", "DEMO CHANNEL A"),
        ChannelSpec("S2", "H2", "X2-1", "X2-2", "DEMO CHANNEL B"),
    ))

    def __post_init__(self) -> None:
        if not isinstance(self.sheet, SheetSpec):
            raise ValueError("sheet must be a SheetSpec")
        if not isinstance(self.channels, (tuple, list)) or not 1 <= len(self.channels) <= 3:
            raise ValueError("Choose 1..3 channels for this A4 example")
        if not all(isinstance(ch, ChannelSpec) for ch in self.channels):
            raise ValueError("Every channel must be a ChannelSpec")
        object.__setattr__(self, "channels", tuple(self.channels))
        tags = [tag for ch in self.channels for tag in ch.tags]
        if len(tags) != len(set(tags)):
            raise ValueError("Duplicate tags across channels")


@dataclass(frozen=True)
class SymbolPlacement:
    symbol: str
    tag: str
    center: tuple[float, float]

    def __post_init__(self) -> None:
        if not isinstance(self.symbol, str) or self.symbol not in BLOCKS:
            raise ValueError(f"Unknown symbol {self.symbol!r}")
        _tag(self.tag)
        object.__setattr__(self, "center", _point(self.center))

    @property
    def half_width(self) -> float:
        return BLOCKS[self.symbol][1]

    @property
    def ports(self) -> tuple[tuple[float, float], tuple[float, float]]:
        x, y = self.center
        return (x - self.half_width, y), (x + self.half_width, y)

    @property
    def envelope(self) -> tuple[float, float, float, float]:
        x, y = self.center
        # Reserve 12 mm horizontal for printed tag including terminal symbol.
        return (x - 12, y - 10, x + 12, y + 7)


def validate_symbol_layout(placements: tuple[SymbolPlacement, ...]) -> None:
    """Reject duplicate tags, body escapes and overlapping symbol/tag reservations."""
    tags = set()
    for i, current in enumerate(placements):
        if not isinstance(current, SymbolPlacement):
            raise ValueError("Only SymbolPlacement instances are allowed")
        if current.tag in tags:
            raise ValueError(f"Duplicate symbol tag {current.tag}")
        tags.add(current.tag)
        x0, y0, x1, y1 = current.envelope
        if not (12 <= x0 < x1 <= 285 and 47 <= y0 < y1 <= 168):
            raise ValueError(f"{current.tag}: symbol reservation is outside A4 body")
        for prior in placements[:i]:
            a0, b0, a1, b1 = prior.envelope
            if min(a1, x1) > max(a0, x0) and min(b1, y1) > max(b0, y0):
                raise ValueError(f"Overlapping symbol reservations: {current.tag}, {prior.tag}")


def _line(layer, *points):
    return AddPolyline(layer, tuple(points))


def _rectangle(layer, x, y, w, h):
    return AddPolyline(layer, ((x, y), (x+w, y), (x+w, y+h), (x, y+h)), True)


def a4_frame_ops(sheet: SheetSpec) -> tuple[Operation, ...]:
    """Reusable A4 landscape frame (mm); same field geometry as neutral JSON profile."""
    if not isinstance(sheet, SheetSpec):
        raise ValueError("sheet must be a SheetSpec")
    ops: list[Operation] = [CreateLayer(k, v) for k, v in LAYERS.items()]
    ops.append(_rectangle("DEMO_FRAME", 10, 10, 277, 190))
    fields = (
        ("PROJECT", sheet.project.upper(), 0, 20, 85, 10),
        ("DRAWING", sheet.drawing.upper(), 85, 20, 45, 10),
        ("TITLE", sheet.title.upper(), 0, 10, 130, 10),
        ("REVISION", sheet.revision.upper(), 0, 0, 30, 10),
        ("SHEET", sheet.sheet.upper(), 30, 0, 35, 10),
        ("STATUS", NOTICE, 65, 0, 65, 10),
    )
    for name, value, x, y, w, h in fields:
        x += 157
        y += 10
        ops.extend((
            _rectangle("DEMO_FRAME", x, y, w, h),
            AddText("DEMO_GUIDE", (x+2, y+7), 1.7, name),
            AddText("DEMO_LABEL", (x+2, y+2), 2.5, value),
        ))
    return tuple(ops)


def _add_block(doc, name: str):
    return doc.blocks.new(name, base_point=(0, 0))


def create_symbol_library(path: Path) -> Path:
    """Write a brand-neutral empty model with three native block definitions, no overwrite."""
    target = _local_path(path, new=True, suffix=".dxf")
    doc = ezdxf.new("R2018", setup=False)
    doc.header["$INSUNITS"] = 4
    # Standard TTF by basename only: local renderer chooses its available fallback.
    doc.styles.get("Standard").dxf.font = "Arial.ttf"
    attrib = {"layer": "0", "color": 0}
    def line(b, start, end):
        b.add_line(start, end, dxfattribs=attrib)
    def circle(b, center, radius):
        b.add_circle(center, radius, dxfattribs=attrib)
    b = _add_block(doc, BLOCKS["contact"][0])
    line(b, (-12, 0), (-4.2, 0))
    line(b, (4.2, 0), (12, 0))
    circle(b, (-3, 0), 1.2)
    circle(b, (3, 0), 1.2)
    line(b, (-3, 0), (3, 5))
    b = _add_block(doc, BLOCKS["indicator"][0])
    line(b, (-12, 0), (-5, 0))
    line(b, (5, 0), (12, 0))
    circle(b, (0, 0), 5)
    line(b, (-3.5, -3.5), (3.5, 3.5))
    line(b, (-3.5, 3.5), (3.5, -3.5))
    b = _add_block(doc, BLOCKS["terminal"][0])
    line(b, (-6, 0), (-2, 0))
    circle(b, (0, 0), 2)
    line(b, (2, 0), (6, 0))
    for name, _w in BLOCKS.values():
        doc.blocks.get(name).add_attdef(
            "TAG", insert=(-10, -8), height=2.3, dxfattribs=attrib
        )
    # Exclusive creation, including the case of an existing symlink.
    with target.open("x", encoding="utf-8", newline="\n") as stream:
        doc.write(stream)
    return target


def symbol_ops(placements: tuple[SymbolPlacement, ...]) -> tuple[InsertBlock, ...]:
    """Insert approved generic blocks with editable TAG attributes."""
    validate_symbol_layout(placements)
    return tuple(
        InsertBlock("DEMO_SYMBOL", BLOCKS[p.symbol][0], p.center,
                    attributes=(("TAG", p.tag),), provenance_tag=p.tag)
        for p in placements
    )


def schematic_placements(spec: SchematicSpec) -> tuple[SymbolPlacement, ...]:
    if not isinstance(spec, SchematicSpec):
        raise ValueError("Expected SchematicSpec")
    placements = []
    for channel, y in zip(spec.channels, (150, 110, 70)):
        placements.extend((
            SymbolPlacement("terminal", channel.terminal_in_tag, (39, y)),
            SymbolPlacement("contact", channel.contact_tag, (95, y)),
            SymbolPlacement("indicator", channel.indicator_tag, (194, y)),
            SymbolPlacement("terminal", channel.terminal_out_tag, (258, y)),
        ))
    validate_symbol_layout(tuple(placements))
    return tuple(placements)


def build_schematic_plan(source: Path, spec: SchematicSpec | None = None) -> Plan:
    """Construct a typed JSON-ready plan for the generated empty symbol library."""
    spec = spec if spec is not None else SchematicSpec()
    if not isinstance(spec, SchematicSpec):
        raise ValueError("Expected SchematicSpec")
    source_path = _local_path(source, suffix=".dxf")
    before = _sha(source_path)
    drawing = _read_local_drawing(source_path)
    expected_blocks = frozenset(name for name, _w in BLOCKS.values())
    if (drawing.header.get("$INSUNITS") != 4 or len(drawing.modelspace()) or
            {b.name for b in drawing.blocks if not b.name.startswith("*")} != expected_blocks):
        # A separate, generated base is deliberate: no accidental collision with existing schematics.
        raise ValueError("Use the empty mm symbol library created by create_symbol_library")
    colls = {layer.dxf.name.upper() for layer in drawing.layers}.intersection(LAYERS)
    if colls:
        raise ValueError(f"Reserved template layers already present: {sorted(colls)}")

    ops = list(a4_frame_ops(spec.sheet))
    ops.extend((
        AddText("DEMO_LABEL", (15, 190), 4, "24 Vdc CONCEPTUAL CONTROL | DEMO ONLY"),
        AddText("DEMO_GUIDE", (15, 182), 2.6, "GENERIC CONTACT / INDICATOR SYMBOLS - NO FIELD WIRING DATA"),
        _line("DEMO_FRAME", (10, 177), (287, 177)),
        AddText("DEMO_LABEL", (25, 170), 2.4, "L+ 24 Vdc (DEMO)"),
        AddText("DEMO_LABEL", (226, 170), 2.4, "0 V (DEMO)"),
        AddText("DEMO_LABEL", (15, 32), 3.0, "SYNTHETIC / NOT FOR CONSTRUCTION"),
        AddText("DEMO_GUIDE", (15, 24), 2.6, "No protection or safety design. No ratings."),
        AddText("DEMO_GUIDE", (15, 17), 2.6, "Human engineering review is required."),
    ))
    place = schematic_placements(spec)
    bottom = place[-1].center[1] - 12
    ops.extend((_line("DEMO_WIRE", (25, 166), (25, bottom)),
                _line("DEMO_WIRE", (272, 166), (272, bottom))))
    for i, channel in enumerate(spec.channels):
        row = place[4*i:4*i+4]
        y = row[0].center[1]
        # Explicit port-to-port line segments; no invented external references.
        ops.append(_line("DEMO_WIRE", (25, y), row[0].ports[0]))
        for prev, nxt in zip(row, row[1:]):
            ops.append(_line("DEMO_WIRE", prev.ports[1], nxt.ports[0]))
        ops.append(_line("DEMO_WIRE", row[-1].ports[1], (272, y)))
        # Junctions drawn as small closed diamond polylines. They
        # identify intended drawing intersections, not proof of electrical continuity.
        for x in (25, 272):
            ops.append(AddPolyline("DEMO_WIRE", ((x-1, y), (x, y+1), (x+1, y), (x, y-1)), True))
        ops.append(AddText("DEMO_LABEL", (116, y+10), 2.6, channel.label))
    ops.extend(symbol_ops(place))
    if _sha(source_path) != before:
        raise ValueError("Source changed during template inspection")
    plan = Plan("schematic-demo", "schematic-run", str(source_path), before, "mm", tuple(ops), expected_blocks)
    plan.validate()
    return plan


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_json(path: Path, data: dict) -> None:
    with path.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, indent=2, ensure_ascii=True)
        stream.write("\n")


def render_schematic_pdf(source: Path, output: Path) -> None:
    """Optional A4 vector review PDF using the visuals extra; not a native plot."""
    from ezdxf.addons.drawing import config, layout, pymupdf, Frontend, RenderContext
    from ezdxf.math import BoundingBox2d
    output = _local_path(output, new=True, suffix=".pdf")
    doc = _read_local_drawing(_local_path(source, suffix=".dxf"))
    backend = pymupdf.PyMuPdfBackend()
    Frontend(RenderContext(doc), backend, config=config.Configuration(
        background_policy=config.BackgroundPolicy.WHITE,
        color_policy=config.ColorPolicy.COLOR,
        min_lineweight=0.18, lineweight_scaling=1.15,
    )).draw_layout(doc.modelspace())
    page = layout.Page(297, 210, units=layout.Units.mm, margins=layout.Margins(0, 0, 0, 0))
    pdf = backend.get_pdf_bytes(page, render_box=BoundingBox2d([(0, 0), PAGE_MM]))
    with output.open("xb") as stream:
        stream.write(pdf)


def run_schematic_demo(output_dir: Path, spec: SchematicSpec | None = None, *, pdf: bool = False) -> dict:
    """Generate an independent audit dossier, rejecting any existing output directory."""
    spec = spec if spec is not None else SchematicSpec()
    if not isinstance(spec, SchematicSpec):
        raise ValueError("Expected SchematicSpec")
    out = _local_path(output_dir, new=True, directory=True)
    # Validate optional dependency before creating artifacts.
    if pdf:
        try:
            from ezdxf.addons.drawing import pymupdf  # noqa: F401
            import fitz  # noqa: F401
        except ImportError as exc:
            raise RuntimeError("Install the [visuals] extra to request PDF output") from exc
    out.mkdir(parents=False, exist_ok=False)
    base = create_symbol_library(out / "schematic-base.dxf")
    plan = build_schematic_plan(base, spec)
    plan_path = out / "schematic-plan.json"
    _write_json(plan_path, plan.to_dict())
    # Deserialize the saved plan, rather than silently using in-memory operations.
    parsed = Plan.from_dict(json.loads(plan_path.read_text(encoding="utf-8")))
    parsed.validate()
    adapter = OfflineAdapter()
    ref = adapter.open_document(base.resolve())
    target = out / "schematic-result.dxf"
    checked = verify_result(adapter, ref, parsed, adapter.apply_plan(ref, parsed, target), tolerance_mm=1e-6)
    if not checked.verified or _sha(base) != plan.expected_revision:
        raise RuntimeError("DXF verification failed; output is not approved")
    drawing = ezdxf.readfile(target)
    audit = drawing.audit()
    from ezdxf import bbox
    bounds = bbox.extents(drawing.modelspace())
    minx, miny = bounds.extmin.x, bounds.extmin.y
    maxx, maxy = bounds.extmax.x, bounds.extmax.y
    if audit.errors or audit.fixes or not (9.99 <= minx <= maxx <= 287.01 and 9.99 <= miny <= maxy <= 200.01):
        raise RuntimeError("DXF audit or A4 envelope failed")
    inserts = tuple(drawing.modelspace().query("INSERT"))
    expected_tags = {p.tag for p in schematic_placements(spec)}
    if len(inserts) != len(expected_tags) or {e.get_attrib_text("TAG") for e in inserts} != expected_tags:
        raise RuntimeError("Inserted tags do not match specification")
    if pdf:
        render_schematic_pdf(target, out / "schematic-review.pdf")
    report = {
        "synthetic": True,
        "status": "GEOMETRY VERIFIED; HUMAN REVIEW REQUIRED; NOT FOR CONSTRUCTION",
        "page_mm": list(PAGE_MM),
        "channels": len(spec.channels),
        "blocks": len(inserts),
        "tags": sorted(expected_tags),
        "operations": len(plan.ops),
        "source_sha256": _sha(base),
        "plan_sha256": _sha(plan_path),
        "result_sha256": _sha(target),
        "source_unchanged": True,
        "geometry_bounds_mm": [minx, miny, maxx, maxy],
        "cad_audit_errors": len(audit.errors),
        "cad_audit_fixes": len(audit.fixes),
        "checks": [{"name": c.name, "passed": c.passed} for c in checked.checks],
        "pdf_generated": pdf,
        "electrical_validation": False,
        "limitations": ["No equipment ratings, pinouts, protection, interlocks or field wiring are assigned.",
                        "Conceptual 24 Vdc drawing only; geometry/readback checks do not establish electrical safety."],
    }
    _write_json(out / "verification.json", report)
    return report
