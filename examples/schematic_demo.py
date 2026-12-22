"""Generate and independently verify a fictional one-sheet schematic."""
import argparse
import json
from pathlib import Path
from autocad_agentico.templates import ChannelSpec, SchematicSpec, SheetSpec, run_schematic_demo


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new directory (parent must exist)")
    parser.add_argument("--pdf", action="store_true", help="optional A4 vector review (visuals extra)")
    parser.add_argument("--channels", type=int, choices=(1, 2, 3), default=2)
    parser.add_argument("--project", default="DEMO PROJECT")
    parser.add_argument("--drawing", default="DXF-001")
    parser.add_argument("--revision", default="00")
    args = parser.parse_args()
    channels = tuple(
        ChannelSpec(f"S{i}", f"H{i}", f"X{i}-1", f"X{i}-2", f"DEMO CHANNEL {chr(64+i)}")
        for i in range(1, args.channels+1)
    )
    spec = SchematicSpec(
        sheet=SheetSpec(project=args.project, drawing=args.drawing, revision=args.revision),
        channels=channels,
    )
    report = run_schematic_demo(args.output, spec, pdf=args.pdf)
    print(json.dumps({key: value for key, value in report.items() if key != "checks"}, indent=2))
    print("Independent readback checks:", len(report["checks"]))


if __name__ == "__main__":
    main()
