"""Parameterized fictional mounting-plate example from a bounded JSON order.

This is not an electrical design, product selection, or construction drawing.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import math
from types import SimpleNamespace
import re

import ezdxf
from autocad_agentico.adapters.offline import OfflineAdapter
from autocad_agentico.contracts import AddPolyline, AddText, AddDimension, CreateLayer, InsertBlock, Plan
from autocad_agentico.contracts.order import order_from_dict, validate_order
from autocad_agentico.services.placement import profile_from_dict, validate_profile, solve, check_layout, rail_axis_y
from autocad_agentico.services.verify import verify_result
from autocad_agentico.services.bom import build_bom, bom_csv
from autocad_agentico.templates import _local_path
from panel_demo import CAT, block_for, rectop, line, txt

GROUPS = {"power", "control", "terminal"}
LAYERS = {"PLATE": 8, "DIN": 9, "DUCT": 8, "KEEP_OUT": 8, "POWER": 30,
          "CONTROL": 4, "TERMINAL": 3, "LABEL": 7, "DIM": 9}
IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,31}\Z")
MAX_ORDER_BYTES = 64 * 1024


def _pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def _bad_constant(value):
    raise ValueError(f"Nonfinite JSON value: {value}")


def _mapping(data, keys, label):
    if not isinstance(data, dict) or set(data) != set(keys):
        raise ValueError(f"{label} requires exactly {', '.join(sorted(keys))}")


def _identifier(value, label, maxlen=32):
    if not isinstance(value, str) or len(value) > maxlen or not IDENTIFIER.fullmatch(value):
        raise ValueError(f"Invalid {label}")
    return value


def _num(value, label, minimum, maximum):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label} is not a number")
    try:
        if not math.isfinite(value) or not minimum <= value <= maximum:
            raise ValueError(f"{label} outside {minimum}..{maximum}")
    except OverflowError as exc:
        raise ValueError(f"{label} too large") from exc
    return value


def _list(data, label, minimum, maximum):
    if not isinstance(data, list) or not minimum <= len(data) <= maximum:
        raise ValueError(f"{label} requires {minimum}..{maximum} elements")
    return data


def _catalog(manufacturer, reference):
    asset = CAT.get(reference) if manufacturer == "DEMO_VENDOR" else None
    if asset is None:
        return None
    return SimpleNamespace(**asdict(asset), manufacturer="DEMO_VENDOR", auto_insert=True)


def _read_order(path: Path):
    path = _local_path(path, suffix=".json")
    if path.stat().st_size > MAX_ORDER_BYTES:
        raise ValueError("JSON request too large")
    raw = path.read_bytes()
    if len(raw) > MAX_ORDER_BYTES:
        raise ValueError("JSON request too large")
    data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_pairs, parse_constant=_bad_constant)
    _mapping(data, {"synthetic", "order", "mounting"}, "request")
    if data["synthetic"] is not True:
        raise ValueError("This example accepts explicitly synthetic orders only")
    order_data = data["order"]
    _mapping(order_data, {"project_id", "revision", "profile_version", "enclosure_reference",
                          "units", "plate_width", "plate_height", "components"}, "order")
    for key in ("project_id", "revision", "profile_version", "enclosure_reference"):
        _identifier(order_data[key], key)
    if order_data["units"] != "mm":
        raise ValueError("Example order must explicitly use mm")
    for key in ("plate_width", "plate_height"):
        _num(order_data[key], key, 100, 2000)
    groups = {}
    refs = set()
    components = []
    for item in _list(order_data["components"], "components", 1, len(CAT)):
        _mapping(item, {"manufacturer", "reference", "tags", "group"}, "component")
        ref = item["reference"]
        if (item["manufacturer"] != "DEMO_VENDOR" or not isinstance(ref, str)
                or ref not in CAT or ref in refs):
            raise ValueError("Use each fictional catalogue reference at most once")
        refs.add(ref)
        group = item["group"]
        if not isinstance(group, str) or group not in GROUPS:
            raise ValueError("Choose an explicit power, control or terminal group")
        for tag in _list(item["tags"], "component tags", 1, 100):
            _identifier(tag, "component tag", maxlen=8)
            if tag.upper() != tag or tag in groups:
                raise ValueError("Duplicate or non-uppercase tag")
            width = CAT[ref].width_mm
            text_height = 6 if width > 20 else 4
            if len(tag)*text_height > width-4:
                raise ValueError("Tag does not fit its fictional block footprint")
            groups[tag] = group
        components.append({key: value for key, value in item.items() if key != "group"})
    if len(groups) > 100:
        raise ValueError("At most 100 synthetic device tags")
    order = order_from_dict({**order_data, "components": components})
    checked = validate_order(order, _catalog)
    if not checked.ok:
        raise ValueError("Order validation rejected: " + "; ".join(i.code.value for i in checked.blocking))

    profile = data["mounting"]
    _mapping(profile, {"version", "margin_mm", "gap_x_mm", "gap_y_mm", "rails", "channels",
                       "exclusions", "group_order", "group_rails", "center_on_rail",
                       "allow_rotation", "group_gap_mm"}, "mounting")
    _identifier(profile["version"], "mounting version")
    if profile["version"] != order.profile_version:
        raise ValueError("Order and mounting profile versions differ")
    for key in ("margin_mm", "gap_x_mm", "gap_y_mm", "group_gap_mm"):
        _num(profile[key], key, 0, 100)
    for key in ("center_on_rail", "allow_rotation"):
        if type(profile[key]) is not bool:
            raise ValueError(f"{key} must be Boolean")
    rail_ids = set()
    rail_bands = []
    for rail in _list(profile["rails"], "rails", 1, 12):
        _mapping(rail, {"rail_id", "y_mm", "x_start_mm", "x_end_mm", "band_height_mm"}, "rail")
        rid = _identifier(rail["rail_id"], "rail id")
        if rid in rail_ids:
            raise ValueError("Duplicate rail id")
        rail_ids.add(rid)
        for key in ("y_mm", "x_start_mm", "x_end_mm"):
            _num(rail[key], key, 0, 2000)
        _num(rail["band_height_mm"], "rail band", 35, 2000)
        rail_bands.append((rail["x_start_mm"], rail["y_mm"], rail["x_end_mm"], rail["y_mm"]+rail["band_height_mm"]))
    for key in ("channels", "exclusions"):
        for rect in _list(profile[key], key, 0, 20):
            _mapping(rect, {"x0", "y0", "x1", "y1"}, key)
            for x in ("x0", "x1"):
                _num(rect[x], x, 0, order.plate_width)
            for y in ("y0", "y1"):
                _num(rect[y], y, 0, order.plate_height)
            if rect["x0"] >= rect["x1"] or rect["y0"] >= rect["y1"]:
                raise ValueError(f"{key} must have positive area")
    group_order = _list(profile["group_order"], "group order", 1, 3)
    if (not all(isinstance(g, str) for g in group_order)
            or len(group_order) != len(set(group_order))
            or set(group_order) != set(groups.values())):
        raise ValueError("group_order must name each used group exactly once")
    mapping = profile["group_rails"]
    if (not isinstance(mapping, dict) or not set(mapping) <= set(group_order)
            or not all(isinstance(r, str) and r in rail_ids for r in mapping.values())):
        raise ValueError("Group/rail preferences must reference declared groups and rails")
    channel_bands = [tuple(c[k] for k in ("x0", "y0", "x1", "y1")) for c in profile["channels"]]
    all_bands = rail_bands + channel_bands
    for i, (x0, y0, x1, y1) in enumerate(all_bands):
        if any(min(x1, b) > max(x0, a) and min(y1, d) > max(y0, c)
               for a, c, b, d in all_bands[:i]):
            raise ValueError("Declared rail bands/channel zones overlap")
    mounting = profile_from_dict(profile)
    validate_profile(mounting, order.plate_width, order.plate_height)
    return order, mounting, groups, hashlib.sha256(raw).hexdigest()


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write(path, obj):
    with path.open("x", encoding="utf-8") as file:
        json.dump(obj, file, indent=2, ensure_ascii=True)
        file.write("\n")


def run(order_path: Path, output: Path):
    order, mounting, groups, order_sha = _read_order(order_path)
    layout = solve(order, _catalog, mounting, groups=groups)
    issues = check_layout(order, layout, _catalog, mounting)
    if not layout.complete or issues:
        reasons = [f"{u.tag}: {u.reason.value}" for u in layout.unplaced]
        reasons.extend(f"{i.code}: {i.subject}" for i in issues)
        raise ValueError("Incomplete or invalid placement: " + "; ".join(reasons))
    output = _local_path(output, new=True, directory=True)
    output.mkdir()
    doc = ezdxf.new("R2018", setup=True)
    doc.header["$INSUNITS"] = 4
    for ref, asset in CAT.items():
        block_for(doc, ref, asset)
    base = output / "00-base.dxf"
    with base.open("x", encoding="utf-8", newline="\n") as stream:
        doc.write(stream)
    ops = [CreateLayer(k, v) for k, v in LAYERS.items()]
    w, h = order.plate_width, order.plate_height
    ops.append(rectop("PLATE", 0, 0, w, h))
    for rail in mounting.rails:
        y = rail_axis_y(rail)
        ops.extend((rectop("DIN", rail.x_start_mm, y-17.5, rail.x_end_mm-rail.x_start_mm, 35),
                    line("DIN", (rail.x_start_mm, y), (rail.x_end_mm, y))))
    for zone in mounting.channels:
        ops.append(rectop("DUCT", zone.x0, zone.y0, zone.width, zone.height))
    for zone in mounting.exclusions:
        ops.append(rectop("KEEP_OUT", zone.x0, zone.y0, zone.width, zone.height))
    for p in layout.placements:
        ops.append(InsertBlock(groups[p.tag].upper(), "DEMO_"+p.reference, p.position, p.rotation_deg,
                               attributes=(("ASSET_ID", "DEMO_VENDOR/"+p.reference), ("TAG", p.tag)),
                               provenance_tag=p.tag))
    # Place drawing labels outside the mounting area so they cannot collide with equipment.
    ops.extend((txt("LABEL", 0, h+12, 8, order.project_id+" | SYNTHETIC MOUNTING PLATE"),
                txt("LABEL", 0, -55, 6, "NOT FOR CONSTRUCTION / HUMAN REVIEW REQUIRED"),
                AddDimension("DIM", (0, 0), (w, 0), -25, "horizontal", 7),
                AddDimension("DIM", (0, 0), (0, h), -25, "vertical", 7)))
    adapter = OfflineAdapter()
    ref = adapter.open_document(base.resolve())
    plan = Plan("panel-order-demo", "panel-order-run", str(ref.path), ref.sha256, "mm", tuple(ops),
                frozenset("DEMO_"+reference for reference in CAT))
    _write(output / "panel-plan.json", plan.to_dict())
    parsed = Plan.from_dict(json.loads((output / "panel-plan.json").read_text(encoding="utf-8")))
    target = output / "panel-result.dxf"
    checked = verify_result(adapter, ref, parsed, adapter.apply_plan(ref, parsed, target), tolerance_mm=1e-6)
    if not checked.verified or _sha(base) != plan.expected_revision:
        raise RuntimeError("Independent readback rejected")
    info = adapter.inspect_document(adapter.open_document(target))
    bom = build_bom(order, _catalog, info)
    drawing = ezdxf.readfile(target)
    audit = drawing.audit()
    drawn = tuple(drawing.modelspace().query("INSERT"))
    expected_tags = set(groups)
    if (not bom["coincide_con_cad"] or audit.errors or audit.fixes
            or len(drawn) != len(expected_tags) or {i.get_attrib_text("TAG") for i in drawn} != expected_tags):
        raise RuntimeError("Result inventory or DXF audit failed")
    if _sha(order_path) != order_sha:
        raise RuntimeError("Order JSON changed during execution")
    with (output / "bom.csv").open("x", encoding="utf-8") as file:
        file.write(bom_csv(bom))
    _write(output / "placement.json", {"placements": [asdict(p) for p in layout.placements]})
    receipt = {"synthetic": True, "electrical_validation": False,
               "status": "GEOMETRY VERIFIED; HUMAN REVIEW REQUIRED; NOT FOR CONSTRUCTION",
               "order_sha256": order_sha, "source_sha256": _sha(base), "result_sha256": _sha(target),
               "plan_sha256": _sha(output / "panel-plan.json"), "source_unchanged": True,
               "plate_mm": [w, h], "components": len(drawn), "tags": sorted(expected_tags),
               "layout_conflicts": len(issues), "bom_matches_blocks": bom["coincide_con_cad"],
               "pending_bom_sections": bom["pendientes"], "cad_audit_errors": len(audit.errors),
               "cad_audit_fixes": len(audit.fixes), "operations": len(plan.ops),
               "checks": [{"name": c.name, "passed": c.passed} for c in checked.checks]}
    _write(output / "verification.json", receipt)
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("order", type=Path, help="synthetic order JSON")
    parser.add_argument("output", type=Path, help="a new output directory")
    args = parser.parse_args()
    receipt = run(args.order, args.output)
    print(json.dumps({k: v for k, v in receipt.items() if k != "checks"}, indent=2))
    print("Independent readback checks:", len(receipt["checks"]))


if __name__ == "__main__":
    main()
