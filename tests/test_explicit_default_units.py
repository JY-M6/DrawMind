"""默认单位只来自明确全图声明；不得从尺寸数值、范围或局部说明猜测。"""

import pytest

from services.extractor import parse_document


def parse(*texts):
    blocks = [
        {"block_id": f"phrase{i}", "text": text, "left": 90, "top": 80 + 65 * i,
         "width": 200, "height": 20, "confidence": 0.98}
        for i, text in enumerate(texts)
    ]
    return parse_document(blocks, image_meta={"image_width": 1000, "image_height": 800})


@pytest.mark.parametrize(
    ("note", "unit"),
    [
        ("Dimensions in millimeters", "mm"),
        (" DIMENSIONS IN INCHES ", "inch"),
        ("DIMENSIONSINMM", "mm"),
        ("Dimensions in centimeters", "cm"),
        ("Drawn for discussion. ALL DIMENSIONS ARE IN MM.", "mm"),
        ("UNITS: INCH", "inch"),
    ],
)
def test_explicit_absolute_default_is_preserved(note, unit):
    payload = parse(note, "Ø13")
    (item,) = payload["engineering_items"]
    assert payload["default_length_unit"] == unit
    assert item["value"] == 13 and item["unit"] == unit


@pytest.mark.parametrize(
    "notes",
    [
        (),
        ("Reference dimensions in millimeters",),
        ("Small dimensions in millimeters",),
        ("Not all dimensions in millimeters",),
        ("Only tolerances in inches",),
        ("Dimensions in mmHg",),
        ("Dimensions in millimeters / inches",),
        ("Dimensions in (mm) AND (inches)",),
        ("Dimensions in millimeters", "UNITS: INCH"),
    ],
)
def test_no_default_for_reference_qualifier_conflict_or_unknown(notes):
    payload = parse(*notes, "Ø13")
    item = next(it for it in payload["engineering_items"] if it["raw_text"] == "Ø13")
    assert payload["default_length_unit"] is None and item["unit"] is None


def test_do_not_change_numbers_or_override_an_explicit_item_unit():
    payload = parse("Dimensions in inches", "Ø13 mm", "12°")
    assert payload["default_length_unit"] == "inch"
    assert [(it["value"], it["unit"]) for it in payload["engineering_items"]] == [(13, "mm"), (12, "deg")]
