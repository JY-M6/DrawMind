"""尺寸、孔注和角度的误识回归，保留不应合并或替换的相邻反例。"""

import pytest

from services.engineering import parse_engineering_items
from services.hole_marks import callout_groups


def parse(text):
    return parse_engineering_items([text], [{"allow_bare_number": True}])


@pytest.mark.parametrize("raw, value", [("1,6 X 25°", 1.6), ("0.75 × 65° (Tip.)", .75)])
def test_chamfer_occupies_whole_annotation(raw, value):
    item, = parse(raw)
    assert item["type"] == "chamfer" and item["value"] == value
    assert item["raw_text"].endswith("°") or item["raw_text"].endswith("(Tip.)")
    for other in ("Ø8×25°", "⌵ Ø12×65°", "20×120°", "4×90°", "4×30°均布"):
        assert all(a["type"] != "chamfer" for a in parse(other))


def test_angle_tolerance_and_ordinary_percent():
    item, = parse("32° (±0,2°)")
    assert item["type"] == "angle"
    assert item["tolerance"]["lower"] == -.2
    assert parse("32° (±0,2%)")[0]["tolerance"] is None


def test_annotation_notes_and_dimension_context():
    for raw in ("Los 2 rodamientos 608 van insertos", "(ver nota 3)", "/+0,05)", "1/"):
        assert not parse(raw)
    assert parse("608")[0]["value"] == 608
    assert parse("(75.0)")[0]["raw_text"] == "(75.0)"
    assert parse("7.0TYP")[0]["raw_text"] == "7.0 TYP"


def test_places_require_alignment_and_consistent_quantity():
    rows = {
        "a": ("Ø3.4 THRU", (50, 10, 200, 40), None),
        "b": ("⌴ Ø6.5 ↧3.0", (50, 50, 200, 80), None),
        "c": ("TYP3PLCS", (50, 90, 200, 120), None),
    }
    (keys, (text, _, _)), = callout_groups(rows)
    assert keys == list(rows)
    item, = parse(text)
    assert item["quantity"] == 3
    assert item["raw_text"] == "Ø3.4 THRU ⌴ Ø6.5 ↧3.0 TYP 3 PLCS"
    rows["a"] = ("2×Ø3.4 THRU", rows["a"][1], None)
    assert list(callout_groups(rows))[0][0] == ["a", "b"]
    rows["b"] = ("⌴ Ø6.5 ↧3.0", (300, 50, 450, 80), None)
    assert not list(callout_groups(rows))


@pytest.mark.parametrize("head,tail", [("M12", "Prof. 20"), ("rosca M3", "pasante")])
def test_thread_extensions(head, tail):
    rows = {"a": (head, (50, 10, 200, 40), None), "b": (tail, (50, 50, 200, 80), None)}
    (_, (text, _, _)), = callout_groups(rows)
    item, = parse(text)
    assert item["type"] == "thread" and item["raw_text"].endswith(tail)
    rows["c"] = rows["a"]
    assert not list(callout_groups(rows))


def test_frame_requires_adjacent_symbol_and_rules():
    cv2 = pytest.importorskip("cv2")
    import numpy as np
    from services.cad_symbols import framed_deviation, extended_drill, degree_tolerance

    gray = np.full((200, 460), 255, np.uint8)
    box = (180, 70, 260, 110)
    cv2.rectangle(gray, (170, 60), (270, 120), 0, 1)
    assert not framed_deviation(gray, box, "0.05")
    cv2.rectangle(gray, (110, 60), (170, 120), 0, 1)
    assert not framed_deviation(gray, box, "0.05")
    cv2.circle(gray, (140, 90), 14, 0, 2)
    assert framed_deviation(gray, box, "0.05")
    assert not framed_deviation(gray, box, "15")
    assert not extended_drill(gray, (100, 120, 400, 175), "M3 T 10.00")
    assert not degree_tolerance(gray, (100, 120, 400, 175), "32° (±0.2%)")


def test_tilted_angle_does_not_drop_leading_stroke():
    pytest.importorskip("cv2")
    import numpy as np
    from services.tilted_dimensions import _leading_ink

    gray = np.full((160, 180), 255, np.uint8)
    first = (90, 60, 20, 40, 180)
    assert not _leading_ink(gray, first, 0, 40)
    gray[61:98, 70:74] = 0
    assert _leading_ink(gray, first, 0, 40)
