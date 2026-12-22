"""Checks for the independently authored fictional A4 title-block fixture."""
from pathlib import Path
from autocad_agentico.standards_loader import load_profile


def test_a4_title_block_example_has_valid_profile_and_bounds():
    p = Path(__file__).resolve().parents[1] / "standards" / "plantillas" / "cajetin" / "cajetin_estandar_A4.json"
    profile = load_profile(p)
    assert profile.is_valid, profile.problems
    data = profile.data
    assert data["page_mm"] == [297, 210]
    margin = data["margin_mm"]
    x, y = data["title_block"]["origin_mm"]
    w, h = data["title_block"]["size_mm"]
    assert margin <= x <= 297 - margin - w
    assert margin <= y <= 210 - margin - h
    rectangles = [field["rect_mm"] for field in data["title_block"]["fields"]]
    for a, b, c, e in rectangles:
        assert min(a, b) >= 0 and c > 0 and e > 0
        assert a + c <= w and b + e <= h
    for n, (a, b, c, e) in enumerate(rectangles):
        for f, g, i, j in rectangles[n + 1:]:
            assert min(a + c, f + i) <= max(a, f) or min(b + e, g + j) <= max(b, g)
