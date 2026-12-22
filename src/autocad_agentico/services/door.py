"""Bloques propios de taladro de puerta (círculo y cruz de centro), definidos en el dibujo base. Geometría propia, sin terceros."""

from __future__ import annotations

from typing import Any

from autocad_agentico.contracts.door import DoorSpec, hole_block_name


def add_hole_blocks(doc: Any, spec: DoorSpec) -> list[str]:
    names = []
    for diameter in sorted({e.diameter_mm for e in spec.elements}):
        name = hole_block_name(diameter)
        if name in doc.blocks:
            continue
        block = doc.blocks.new(name)
        r = diameter / 2
        attribs = {"layer": "0", "color": 0}
        block.add_circle((0, 0), r, dxfattribs=attribs)
        block.add_line((-r - 4, 0), (r + 4, 0), dxfattribs=attribs)
        block.add_line((0, -r - 4), (0, r + 4), dxfattribs=attribs)
        names.append(name)
    return names
