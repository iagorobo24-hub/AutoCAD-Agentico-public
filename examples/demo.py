"""Create a synthetic layout, apply a typed plan, and verify independent readback."""
from pathlib import Path
import sys
import ezdxf
from autocad_agentico.adapters.offline import OfflineAdapter
from autocad_agentico.contracts import AddPolyline, AddText, CreateLayer, Plan
from autocad_agentico.services.verify import verify_result


def main():
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "output")
    out.mkdir(parents=True, exist_ok=True)
    source = out / "synthetic-base.dxf"
    target = out / "synthetic-result.dxf"
    if source.exists() or target.exists():
        raise SystemExit("Use a new empty output directory.")
    drawing = ezdxf.new("R2018", setup=True)
    drawing.header["$INSUNITS"] = 4
    drawing.modelspace().add_lwpolyline([(10, 10), (200, 10), (200, 130), (10,130)], close=True)
    drawing.saveas(source)
    adapter = OfflineAdapter()
    doc = adapter.open_document(source)
    plan = Plan("demo-request", "demo-run", str(doc.path), doc.sha256, "mm", (
        CreateLayer("DEMO", 5),
        AddPolyline("DEMO", ((20, 20), (120, 20), (120, 70))),
        AddText("DEMO", (20, 85), 3.5, "SYNTHETIC EXAMPLE - NOT FOR CONSTRUCTION"),
    ), frozenset())
    result = adapter.apply_plan(doc, plan, target)
    checked = verify_result(adapter, doc, plan, result, tolerance_mm=1e-6)
    if not checked.verified:
        raise SystemExit(f"Verification rejected: {checked.checks}")
    print(f"DXF independently verified: {target}")

if __name__ == "__main__":
    main()
