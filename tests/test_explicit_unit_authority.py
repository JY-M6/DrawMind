import pytest

from services.extractor import _default_length_unit_evidence, parse_document


def b(key, text, x=50, y=50, w=92, h=24):
    return dict(block_id=key, text=text, left=x, top=y, width=w, height=h, confidence=0.99)


def source(blocks):
    return _default_length_unit_evidence(blocks, {x["block_id"]: "title" for x in blocks}, {"title"})


@pytest.mark.parametrize("line", [
    "MM", "CENTIMETERS", "INCHES", "IN", "SCALE UNITS: CM",
    "TOLERANCES IN MM AND ANGLE ±2.0", "ALL DIMENSIONS IN MM FOR REFERENCE ONLY",
    "DIMENSIONS IN INCHES ON THIS DETAIL",
    "NOT ALL DIMENSIONS IN MILLIMETERS", "VIEW A: ALL DIMENSIONS IN MM",
])
def test_only_explicit_general_decl_authorizes_whole_sheet(line):
    assert source([b("unit", line)]) == {"status": "unknown", "unit": None, "source_block_ids": []}


@pytest.mark.parametrize("line,unit", [
    ("DIMENSIONS IN MILLIMETERS UNLESS OTHERWISE NOTED", "mm"),
    ("Unless otherwise specified, all dimensions are in inches", "inch"),
    ("Notes: All dimensions in centimeters", "cm"),
    ("Linear units: mm", "mm"),
    ("尺寸单位：毫米", "mm"),
])
def test_retains_scope_and_links_declared_note(line, unit):
    assert source([b("written", line), b("scale", "CENTIMETERS", 500)]) == {
        "status": "declared", "unit": unit, "source_block_ids": ["written"],
    }


def test_label_requires_nearby_value_and_provenance():
    evidence = source([b("u", "UNITS IN"), b("mm", "MM", 157)])
    assert evidence == {"status": "declared", "unit": "mm", "source_block_ids": ["mm", "u"]}
    assert source([b("u", "UNITS"), b("other", "SHEET", 158, w=35),
                   b("unrelated", "INCH", 203)])["unit"] is None


def test_two_authoritative_notes_disagree_and_both_remain_linked():
    evidence = source([b("b03", "DIMENSIONS IN MILLIMETERS"), b("b01", "UNITS: INCH")])
    assert evidence == {"status": "conflicting", "unit": None, "source_block_ids": ["b01", "b03"]}


def test_explicit_item_unit_and_original_number_are_not_changed():
    data = parse_document([b("caption", "TOLERANCES IN MM", 50, 600),
                           b("a", "Ø14", 250, 220), b("b", "Ø18 mm", 400, 220)],
                          image_meta={"image_width": 1000, "image_height": 800})
    assert data["default_length_unit"] is None
    assert data["default_length_unit_evidence"]["status"] == "unknown"
    assert [(it["value"], it["unit"]) for it in data["engineering_items"]] == [(14, None), (18, "mm")]



def test_three_cells_units_mm_inches_are_conflicting():
    evidence = source([b("u", "UNITS", w=55), b("m", "MM", 111, w=18), b("i", "INCHES", 139, w=50)])
    assert evidence == {"status": "conflicting", "unit": None, "source_block_ids": ["i", "m", "u"]}
