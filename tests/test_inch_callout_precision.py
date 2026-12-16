"""NIST FTC development failures, with separate synthetic negative cases."""

import pytest

from services.engineering import parse_engineering_items
from services.extractor import parse_document


def items(text, *, drawing_area=True):
    return parse_engineering_items([text], [{"allow_bare_number": drawing_area}])


@pytest.mark.parametrize(
    ("text", "value", "quantity", "upper", "lower", "unit"),
    [
        (".425 ±.003", 0.425, None, 0.003, -0.003, None),
        (".395+.007/-.002", 0.395, None, 0.007, -0.002, None),
        ("4X .250 ±.008", 0.25, 4, 0.008, -0.008, None),
        ("8X .345 ±.006 inch", 0.345, 8, 0.006, -0.006, "inch"),
        (".252 ±.015 mm", 0.252, None, 0.015, -0.015, "mm"),
    ],
)
def test_entire_leading_decimal_with_tolerance(text, value, quantity, upper, lower, unit):
    (row,) = items(text)
    assert row["raw_text"] == text and row["type"] == "linear"
    assert (row["value"], row["quantity"], row["unit"]) == (value, quantity, unit)
    assert (row["tolerance"]["upper"], row["tolerance"]["lower"]) == (upper, lower)


def test_preserve_explicit_depth_reference_and_bound():
    (depth,) = items("↧ .30 ±.02")
    assert (depth["value"], depth["dimension_role"], depth["quantity"]) == (0.30, "depth", None)
    assert depth["tolerance"]["kind"] == "symmetric"
    (ref,) = items("(.425)")
    assert ref["raw_text"] == "(.425)" and ref["reference_dimension"]
    (bound,) = items("Ø.045 MAX")
    assert bound["raw_text"] == "Ø.045 MAX"
    assert bound["value"] == 0.045 and bound["limit"] == "maximum"
    assert bound["tolerance"] is None


def test_quantity_prefix_never_replaces_a_printed_second_nominal():
    (width,) = items("4×.250")
    assert width["raw_text"] == "4×.250"
    assert width["quantity"] is None and width["value"] == 4 and width["extra_values"] == [0.25]
    (extent,) = items(".250×.125")
    assert extent["quantity"] is None and extent["extra_values"] == [0.125]


@pytest.mark.parametrize(
    "text",
    [
        "Ø.020 Ⓟ .425 | A | B", ".06 | A | B | C",
        "2 SURFACES F1.1 AND F1.2", "MATERIAL: (.1195 THICK) 11 GA 304 SST SHT, ASTM A240.",
        "x.30 ±.02", "√.30 ±.02", ".250+", ".425 ±", ".250 to be decided",
        ".250 IN/PX", "version .425", "4X .03 ±.01 X .03 ±.01",
    ],
)
def test_no_numeric_guess_from_notes_corrupted_symbols_or_fragments(text):
    assert items(text) == []


def test_leading_decimal_is_geometry_gated():
    assert items(".425±.003", drawing_area=False) == []
    assert items("↧ .30 ±.02", drawing_area=False) == []


def test_standard_and_numbered_unit_declarations_keep_raw_but_not_dimensions():
    texts = ["ASMEY14.41-2003APPLIESTODATASET.", "6.UNITS:INCHES", "Ø.234 ±.008"]
    blocks = [
        {"block_id": f"x{i}", "text": text, "left": 100, "top": 100 + i * 80,
         "width": 160, "height": 18, "confidence": 0.99}
        for i, text in enumerate(texts)
    ]
    doc = parse_document(blocks, image_meta={"image_width": 800, "image_height": 600})
    assert all(text in doc["raw_text"] for text in texts)
    (size,) = doc["engineering_items"]
    assert size["type"] == "diameter" and size["value"] == 0.234 and size["unit"] == "inch"
