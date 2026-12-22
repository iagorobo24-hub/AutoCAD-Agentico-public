"""Pruebas con órdenes aleatorios (semilla fija): el colocador y el comprobador independiente deben concordar."""

import random
from dataclasses import dataclass

import pytest

from autocad_agentico.contracts.order import Component, OrderSpec
from autocad_agentico.services.placement import MountingProfile, RailSpec, check_layout, solve


@dataclass
class Asset:
    width_mm: float | None
    height_mm: float | None
    ins_dx_mm: float = 0.0
    ins_dy_mm: float = 0.0


def random_case(rng: random.Random):
    catalog = {
        f"REF{i}": Asset(rng.uniform(8, 120), rng.uniform(20, 140), rng.uniform(0, 6), rng.uniform(0, 6))
        for i in range(rng.randint(2, 6))
    }
    plate_w, plate_h = rng.uniform(150, 600), rng.uniform(150, 600)
    margin = rng.uniform(5, 15)
    n_rails = rng.randint(1, 3)
    slot = (plate_h - 2 * margin) / n_rails
    rails = tuple(
        RailSpec(f"R{k}", margin + k * slot, margin, plate_w - margin, slot * rng.uniform(0.5, 0.95)) for k in range(n_rails)
    )
    profile = MountingProfile("rnd", margin, rng.uniform(2, 8), rng.uniform(2, 8), rails, allow_rotation=rng.random() < 0.5)
    tags = iter(f"X{i}" for i in range(1000))
    refs = list(catalog)
    components = tuple(
        Component("FAB", rng.choice(refs), tuple(next(tags) for _ in range(rng.randint(1, 5)))) for _ in range(rng.randint(1, 4))
    )
    order = OrderSpec("P", "A", "0.1", "ARM", "mm", plate_w, plate_h, components)
    return order, profile, catalog


@pytest.mark.parametrize("seed", range(200))
def test_colocador_y_comprobador_concuerdan(seed):
    rng = random.Random(seed)
    order, profile, catalog = random_case(rng)
    resolve = lambda _m, ref: catalog.get(ref)
    layout = solve(order, resolve, profile)
    again = solve(order, resolve, profile)
    assert [(p.tag, p.position, p.rotation_deg, p.rail_id) for p in layout.placements] == [(p.tag, p.position, p.rotation_deg, p.rail_id) for p in again.placements]
    issues = check_layout(order, layout, resolve, profile)
    if layout.complete:
        assert issues == [], issues
    else:
        # lo colocado es válido; lo único que falla es lo declarado sin colocar, y cada pieza o está colocada o explicada
        assert {i.code for i in issues} == {"MISSING_COMPONENT"}
        assert {i.subject for i in issues} == {u.tag for u in layout.unplaced}
    wanted = {t for c in order.components for t in c.tags}
    assert wanted == {p.tag for p in layout.placements} | {u.tag for u in layout.unplaced}
