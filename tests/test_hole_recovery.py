"""孔标注和残字的固定几何回归，复读值由测试提供。"""

import pytest

from services.engineering import parse_engineering_items
from services.hole_marks import callout_groups


def test_identifiers_keep_actual_dimensions_and_thread_suffix():
    lines = ["041-CRS-02-XXX-XXX", "Example: 041-CRS-02-M61-MRW", "M61: Machined 6061",
             "Total mass: ~171.89g from 6061 Aluminum", "2-M4通", "M4通用", "7075", "Ø6 THRU ALL ⌴ Ø10 ↧4"]
    items = parse_engineering_items(lines, [{"allow_bare_number": True}] * len(lines))
    assert [i["raw_text"] for i in items] == ["2-M4通", "M4", "7075", "Ø6 THRU ALL ⌴ Ø10 ↧4"]


def test_all_through_group_requires_unique_head():
    rows = {"a": ("Ø5 THRU ALL", (101, 100, 211, 140), None),
            "b": ("⌴ Ø8 ↧3", (105, 144, 210, 182), None)}
    assert list(callout_groups(rows))[0][1][0] == "Ø5 THRU ALL ⌴ Ø8 ↧3"
    rows["c"] = rows["a"]
    assert not list(callout_groups(rows))


@pytest.fixture
def page():
    pytest.importorskip("cv2")
    import numpy as np
    return np.full((400, 600), 255, dtype=np.uint8)


def test_quantity_arrow_needs_matching_glyph_count(page):
    from services.cad_symbols import _metric_text

    digit = (0, 12, 28, "")
    arrow = (52, 31, 31, "↧")
    glyphs = [digit] * 3 + [arrow, digit, digit]
    assert _metric_text("4-M410", glyphs) == "4-M4 ↧10"
    assert not _metric_text("4-M410", [digit] * 5)
    assert not _metric_text("4-M410", glyphs[:-1])
    assert not _metric_text("14-M410", glyphs)


def _polygon(l, u, r, d):
    return [{"x": x, "y": y} for x, y in [(l, u), (r, u), (r, d), (l, d)]]


def test_gray_through_requires_slashed_ring(page):
    import cv2
    from services.cad_symbols import recover_hole

    box = (115, 80, 395, 132)
    cv2.circle(page, (128, 105), 15, 175, 2)
    cv2.putText(page, "3.2 THRU ALL", (155, 117), 0, 1, 175, 2)

    def read():
        return recover_hole(page, box, "3.2THRUALL", _polygon(*box), None)

    assert read() is None
    cv2.line(page, (116, 126), (140, 84), 175, 2)
    assert read()[0] == "Ø3.2 THRU ALL"
    page[:, 305:] = 255
    assert read() is None


def test_counter_requires_both_reads_and_physical_arrow(page):
    import cv2
    from services.cad_symbols import recover_hole

    box = (200, 80, 365, 132)
    import numpy as np
    cv2.polylines(page, [np.int32([[119, 89], [119, 121], [183, 121], [183, 89]])], False, 0, 2)
    cv2.circle(page, (215, 105), 15, 0, 2)
    cv2.line(page, (203, 126), (227, 84), 0, 2)
    cv2.putText(page, "8", (238, 117), 0, 1, 0, 2)
    cv2.putText(page, "10", (318, 117), 0, 1, 0, 2)

    def verify(score):
        reads = iter([("8", 0.99), ("10", score)])
        return recover_hole(page, box, "8Q", _polygon(*box), lambda crop: next(reads))

    assert not verify(0.99)
    for end in [(272, 87), (308, 87)]:
        cv2.line(page, (290, 87), end, 0, 2)
    for end in [(290, 87), (274, 105), (306, 105)]:
        cv2.line(page, (290, 123), end, 0, 2)
    assert not verify(0.7)
    assert verify(0.99)[0] == "⌴ Ø8 ↧10"


def test_touching_digits_require_thin_bridge_and_three_consistent_reads(page):
    import cv2
    from services.guided_sizes import touching_pair

    for x in [161, 181]:
        cv2.rectangle(page, (x, 100), (x + 15, 130), 0, 2)
    page[115, 176:182] = 0
    page[138:140, 125:245] = 0

    def read(second="8", score=0.7):
        votes = iter(["88", "8", second])
        return touching_pair(page, (156, 94, 202, 136), "8", score, lambda crop: (next(votes), 0.999))

    assert read()[0] == "88"
    assert not read("6")
    assert not read(score=0.99)
    page[110:120, 176:182] = 0
    assert not read()


def test_min_max_and_compact_unit_conflict():
    from services.extractor import _detect_default_length_unit

    values = ["Ø2.50 ↧6.00 max.", "M3×0.5 - 6H ↧5.00 min.", "5.00 min.", "6.00 max."]
    items = parse_engineering_items(values, [{"allow_bare_number": True}] * len(values))
    assert [q["raw_text"] for q in items] == values
    blocks = [{"text": "DIMENSIONSAREINMM"}]
    assert _detect_default_length_unit(blocks, {}, set()) == "mm"
    blocks.append({"text": "UNITS: INCH"})
    assert _detect_default_length_unit(blocks, {}, set()) is None


def test_limited_depth_needs_matching_arrow_and_ring(page, monkeypatch):
    from services import cad_symbols

    box = (160, 80, 480, 132)
    glyphs = [(-35, 38, 45, "Ø")] + [(x, 10, 30, "") for x in [12, 34, 55]]
    glyphs += [(91, 43, 42, "↧")] + [(x, 11, 30, "") for x in [146, 170, 192, 215, 239, 261]]
    monkeypatch.setattr(cad_symbols, "_glyphs", lambda *args, **kwargs: glyphs)

    def check():
        return cad_symbols.recover_hole(page, box, "2.50 T 6.00 max.", _polygon(*box), None)

    assert check()[0] == "Ø2.50 ↧6.00 max."
    glyphs[4] = (91, 43, 42, "")
    assert not check()
    glyphs[4] = (91, 43, 42, "↧")
    glyphs.pop(0)
    assert not check()
