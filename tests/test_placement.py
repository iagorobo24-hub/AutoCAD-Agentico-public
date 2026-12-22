from dataclasses import dataclass

import pytest

from autocad_agentico.contracts.errors import CadError
from autocad_agentico.contracts.order import Component, OrderSpec
from autocad_agentico.services.placement import (
    Layout,
    MountingProfile,
    Placement,
    RailSpec,
    Rect,
    UnplacedReason,
    check_layout,
    footprint_rect,
    insertion_for,
    solve,
)


@dataclass
class Asset:
    width_mm: float | None = 18.0
    height_mm: float | None = 90.0
    ins_dx_mm: float = 0.0
    ins_dy_mm: float = 0.0


CATALOG = {
    "BREAKER_X": Asset(18, 90),
    "CONTACTOR_Y": Asset(45, 77, ins_dx_mm=5.0, ins_dy_mm=2.0),  # inserción desplazada de la esquina
    "ANCHO": Asset(200, 40),
    "SINMEDIDA": Asset(None, None),
}


def resolve(manufacturer, reference):
    return CATALOG.get(reference)


def order(*components, w=300.0, h=300.0, units="mm"):
    return OrderSpec("P-1", "A", "0.1", "ARM-1", units, w, h, tuple(components))


def profile(**kw):
    base = {
        "version": "test",
        "margin_mm": 10.0,
        "gap_x_mm": 5.0,
        "gap_y_mm": 5.0,
        "rails": (RailSpec("R1", 20.0, 10.0, 290.0, 100.0), RailSpec("R2", 140.0, 10.0, 290.0, 100.0)),
    }
    base.update(kw)
    return MountingProfile(**base)


def test_colocacion_basica_cumple_el_comprobador_independiente():
    o = order(Component("VENDOR_A", "BREAKER_X", ("Q1", "Q2", "Q3")), Component("VENDOR_B", "CONTACTOR_Y", ("K1",)))
    layout = solve(o, resolve, profile())
    assert layout.complete and len(layout.placements) == 4
    assert check_layout(o, layout, resolve, profile()) == []
    # expectativas a mano: Q1 en x=10 (inicio del carril), Q2 18+5 después
    by_tag = layout.by_tag()
    assert by_tag["Q1"].position == (10.0, 20.0)
    assert by_tag["Q2"].position == (33.0, 20.0)
    assert by_tag["Q3"].position == (56.0, 20.0)
    # K1: huella 45x77 con inserción desplazada (5,2): esquina inferior izquierda en x=79
    assert by_tag["K1"].position == (84.0, 22.0)


def test_es_determinista():
    o = order(Component("VENDOR_A", "BREAKER_X", ("Q1", "Q2")), Component("VENDOR_B", "CONTACTOR_Y", ("K1",)))
    assert solve(o, resolve, profile()) == solve(o, resolve, profile())


def test_pasa_al_segundo_carril_cuando_el_primero_se_llena():
    o = order(Component("VENDOR_A", "BREAKER_X", tuple(f"Q{i}" for i in range(1, 15))), w=300.0)
    layout = solve(o, resolve, profile())
    rails = {p.rail_id for p in layout.placements}
    assert layout.complete and rails == {"R1", "R2"}
    assert check_layout(o, layout, resolve, profile()) == []


def test_c04_imposible_no_omite_y_explica_con_medidas():
    o = order(Component("VENDOR_A", "BREAKER_X", ("Q1",)), Component("VENDOR_A", "ANCHO", ("A1", "A2", "A3", "A4", "A5", "A6")))
    layout = solve(o, resolve, profile())
    assert not layout.complete
    assert len(layout.placements) + len(layout.unplaced) == 7  # ningún componente desaparece
    assert all(u.reason is UnplacedReason.NO_RAIL_FITS and "R1" in u.detail for u in layout.unplaced)
    # el comprobador exige inventario completo: la distribución parcial no es válida
    codes = {i.code for i in check_layout(o, layout, resolve, profile())}
    assert "MISSING_COMPONENT" in codes


def test_sin_medidas_no_se_inventan():
    o = order(Component("VENDOR_A", "SINMEDIDA", ("X1",)))
    layout = solve(o, resolve, profile())
    assert layout.unplaced[0].reason is UnplacedReason.NO_FOOTPRINT and not layout.placements


def test_altura_de_franja_y_rotacion_solo_si_el_perfil_la_permite():
    o = order(Component("VENDOR_A", "ANCHO", ("A1",)))  # 200x40
    narrow = profile(rails=(RailSpec("R1", 20.0, 10.0, 100.0, 60.0),))  # largo 90 < 200
    assert not solve(o, resolve, narrow).complete  # girada seria 40x200: la franja es de 60 y no se gira
    tall = profile(rails=(RailSpec("R1", 20.0, 10.0, 100.0, 250.0),), allow_rotation=True)
    layout = solve(o, resolve, tall)
    assert layout.complete and layout.placements[0].rotation_deg == 90
    assert check_layout(o, layout, resolve, tall) == []
    forbidden = profile(rails=tall.rails, allow_rotation=False)
    assert {i.code for i in check_layout(o, layout, resolve, forbidden)} >= {"ROTATION_NOT_ALLOWED"}


def test_zona_de_exclusion_se_esquiva_y_el_comprobador_la_vigila():
    o = order(Component("VENDOR_A", "BREAKER_X", ("Q1", "Q2")))
    prof = profile(exclusions=(Rect(10.0, 0.0, 40.0, 300.0),))
    layout = solve(o, resolve, prof)
    assert layout.by_tag()["Q1"].position[0] >= 40.0
    assert check_layout(o, layout, resolve, prof) == []
    forced = Layout([Placement("Q1", "VENDOR_A", "BREAKER_X", "R1", (20.0, 20.0), 0), Placement("Q2", "VENDOR_A", "BREAKER_X", "R1", (100.0, 20.0), 0)])
    assert "IN_EXCLUSION_ZONE" in {i.code for i in check_layout(o, forced, resolve, prof)}


def test_comprobador_detecta_solape_separacion_borde_y_manipulacion():
    o = order(Component("VENDOR_A", "BREAKER_X", ("Q1", "Q2")))
    prof = profile()
    base = [Placement("Q1", "VENDOR_A", "BREAKER_X", "R1", (10.0, 20.0), 0), Placement("Q2", "VENDOR_A", "BREAKER_X", "R1", (50.0, 20.0), 0)]
    assert check_layout(o, Layout(base), resolve, prof) == []

    def codes(placements):
        return {i.code for i in check_layout(o, Layout(placements), resolve, prof)}

    assert "OVERLAP" in codes([base[0], Placement("Q2", "VENDOR_A", "BREAKER_X", "R1", (20.0, 20.0), 0)])
    assert "GAP_VIOLATION" in codes([base[0], Placement("Q2", "VENDOR_A", "BREAKER_X", "R1", (30.0, 20.0), 0)])  # 2 mm < 5 mm
    assert "OUTSIDE_PLATE" in codes([Placement("Q1", "VENDOR_A", "BREAKER_X", "R1", (5.0, 20.0), 0), base[1]])  # margen 10
    assert "OUTSIDE_RAIL" in codes([base[0], Placement("Q2", "VENDOR_A", "BREAKER_X", "R1", (50.0, 60.0), 0)])
    assert "UNKNOWN_RAIL" in codes([base[0], Placement("Q2", "VENDOR_A", "BREAKER_X", "R9", (50.0, 20.0), 0)])
    assert "DUPLICATE_PLACEMENT" in codes([*base, base[1]])
    assert "UNEXPECTED_COMPONENT" in codes([*base, Placement("Z9", "VENDOR_A", "BREAKER_X", "R1", (100.0, 20.0), 0)])
    assert "REFERENCE_CHANGED" in codes([base[0], Placement("Q2", "VENDOR_A", "CONTACTOR_Y", "R1", (50.0, 20.0), 0)])


def test_inventario_dicta_el_encargo_no_el_layout():
    o = order(Component("VENDOR_A", "BREAKER_X", ("Q1", "Q2", "Q3")))
    two = Layout([Placement("Q1", "VENDOR_A", "BREAKER_X", "R1", (10.0, 20.0), 0), Placement("Q2", "VENDOR_A", "BREAKER_X", "R1", (33.0, 20.0), 0)])
    issues = check_layout(o, two, resolve, profile())
    assert [i.code for i in issues] == ["MISSING_COMPONENT"] and issues[0].subject == "Q3"


def test_geometria_de_huella_y_rotacion_con_desplazamiento():
    asset = Asset(45, 77, ins_dx_mm=5.0, ins_dy_mm=2.0)
    rect = footprint_rect((100.0, 100.0), 0, asset)
    assert (rect.x0, rect.y0, rect.x1, rect.y1) == (95.0, 98.0, 140.0, 175.0)
    for rotation in (0, 90, 180, 270):
        pos = insertion_for((50.0, 60.0), rotation, asset)
        r = footprint_rect(pos, rotation, asset)
        assert (round(r.x0, 9), round(r.y0, 9)) == (50.0, 60.0)
    r90 = footprint_rect(insertion_for((0.0, 0.0), 90, asset), 90, asset)
    assert (round(r90.width, 9), round(r90.height, 9)) == (77.0, 45.0)


def test_unidades_de_la_placa_se_normalizan_y_perfil_invalido_se_rechaza():
    o = order(Component("VENDOR_A", "BREAKER_X", ("Q1",)), w=30.0, h=30.0, units="cm")  # 300x300 mm
    assert solve(o, resolve, profile()).complete
    with pytest.raises(CadError):
        solve(o, resolve, profile(rails=(RailSpec("R1", 0.0, 0.0, 100.0, 50.0),)))  # sale del margen
    with pytest.raises(CadError):
        solve(o, resolve, profile(gap_x_mm=-1.0))
    with pytest.raises(CadError):
        solve(o, resolve, profile(rails=(RailSpec("R1", 20.0, 10.0, 100.0, 50.0), RailSpec("R1", 90.0, 10.0, 100.0, 50.0))))


def test_grupos_funcionales_se_agrupan_en_el_mismo_carril():
    o = order(
        Component("VENDOR_A", "BREAKER_X", ("Q1", "Q2")),
        Component("VENDOR_B", "CONTACTOR_Y", ("K1", "K2")),
    )
    groups = {"Q1": "potencia", "K1": "potencia", "Q2": "mando", "K2": "mando"}
    prof = profile(group_order=("mando", "potencia"))
    layout = solve(o, resolve, prof, groups=groups)
    assert [p.tag for p in layout.placements][:2] in (["Q2", "K2"], ["K2", "Q2"])  # mando primero
    rail_of = {p.group: p.rail_id for p in layout.placements}
    assert all(p.rail_id == rail_of[p.group] for p in layout.placements)
    assert check_layout(o, layout, resolve, prof) == []


def test_separacion_adicional_entre_grupos_y_pegados_dentro_del_grupo():
    o = order(Component("VENDOR_A", "BREAKER_X", ("Q1", "Q2")), Component("VENDOR_B", "CONTACTOR_Y", ("K1",)))
    groups = {"Q1": "magnetotermicos", "Q2": "magnetotermicos", "K1": "contactores"}
    tight = profile(gap_x_mm=0.0, gap_y_mm=0.0, margin_mm=0.0)
    spaced = profile(gap_x_mm=0.0, gap_y_mm=0.0, margin_mm=0.0, group_gap_mm=8.0)
    base = solve(o, resolve, tight, groups=groups).by_tag()
    sep = solve(o, resolve, spaced, groups=groups)
    placed = sep.by_tag()
    assert sep.complete and check_layout(o, sep, resolve, spaced) == []
    assert placed["Q2"].position[0] - placed["Q1"].position[0] == 18.0  # mismo grupo: pegados
    assert abs(base["K1"].position[0] - base["Q2"].position[0] - 18.0) < 6  # sin separación extra, sin hueco
    assert placed["K1"].position[0] - base["K1"].position[0] >= 8.0 - 1e-9  # con perfil, el grupo distinto se aparta
    # el comprobador independiente detecta el incumplimiento si se aprieta el layout a mano
    squeezed = solve(o, resolve, tight, groups=groups)
    assert "GAP_VIOLATION" in {i.code for i in check_layout(o, squeezed, resolve, spaced)}


def test_canaletas_son_zonas_prohibidas_y_se_validan():
    o = order(Component("VENDOR_A", "BREAKER_X", ("Q1", "Q2", "Q3")))
    p = profile(channels=(Rect(30.0, 0.0, 60.0, 300.0),), margin_mm=0.0)  # canaleta vertical que atraviesa el carril
    layout = solve(o, resolve, p)
    xs = sorted(pl.position[0] for pl in layout.placements)
    assert layout.complete and all(not (x < 60.0 and x + 18.0 > 30.0) for x in xs) and check_layout(o, layout, resolve, p) == []
    with pytest.raises(CadError):
        solve(o, resolve, profile(channels=(Rect(0.0, 0.0, 400.0, 10.0),), margin_mm=0.0))  # fuera de la placa de 300
    from autocad_agentico.services.placement import profile_from_dict

    data = {"version": "v", "margin_mm": 0, "gap_x_mm": 0, "gap_y_mm": 0, "rails": [{"rail_id": "R", "y_mm": 20, "x_start_mm": 0, "x_end_mm": 290, "band_height_mm": 100}], "channels": [{"x0": 0, "y0": 150, "x1": 290, "y1": 160}]}
    assert profile_from_dict(data).channels == (Rect(0.0, 150.0, 290.0, 160.0),)


def test_centrado_en_el_eje_del_carril_alinea_el_centro_de_cada_aparato():
    from dataclasses import replace

    base = MountingProfile("t", 0.0, 0.0, 0.0, (RailSpec("R1", 100.0, 0.0, 400.0, 100.0),), center_on_rail=False)
    centered = replace(base, center_on_rail=True)
    order = OrderSpec("P", "A", "0", "E", "mm", 400.0, 300.0, (Component("VENDOR_A", "BREAKER_X", ("Q1",)), Component("VENDOR_A", "CONTACTOR_Y", ("K1",))))
    for profile, expect_center in ((base, None), (centered, 150.0)):
        layout = solve(order, resolve, profile)
        assert layout.complete and not check_layout(order, layout, resolve, profile)
        for p in layout.placements:
            rect = footprint_rect(p.position, p.rotation_deg, CATALOG[p.reference])
            assert (abs((rect.y0 + rect.y1) / 2 - 150.0) < 1e-9) if expect_center else rect.y0 == 100.0
    # un aparato apoyado abajo ya no es válido en un perfil centrado
    layout = solve(order, resolve, base)
    assert "OUTSIDE_RAIL" in {i.code for i in check_layout(order, layout, resolve, centered)}

@pytest.mark.parametrize("n,width", [(1, 300.0), (8, 300.0), (16, 300.0), (24, 600.0)])
def test_invariante_tags_y_determinismo_en_distintas_capacidades(n, width):
    refs = ("BREAKER_X", "CONTACTOR_Y", "ANCHO", "SINMEDIDA", "NOEXISTE")
    components = tuple(Component("VENDOR_A", refs[i % len(refs)], (f"Q{i}",)) for i in range(n))
    o = order(*components, w=width)
    p = profile(rails=(RailSpec("R1", 20.0, 10.0, width - 10.0, 100.0),))
    result = solve(o, resolve, p)
    tags = [x.tag for x in result.placements] + [x.tag for x in result.unplaced]
    assert sorted(tags) == sorted(f"Q{i}" for i in range(n))
    assert result == solve(o, resolve, p)
    if result.complete:
        assert check_layout(o, result, resolve, p) == []
