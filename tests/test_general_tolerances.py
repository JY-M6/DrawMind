"""未注公差独立评测，不作为普通尺寸，不得把表格偏差配给视图。"""

import pytest

from services.engineering import parse_engineering_items
from services.extractor import parse_document


def block(key, text, x, y, w=52, h=20):
    return {"block_id": key, "text": text, "left": x, "top": y, "width": w, "height": h, "confidence": 0.97}


def table():
    return [
        block("h", "TOLERANCES", 150, 100, 120),
        block("u", "UNLESS OTHERWISE SPECIFIED:", 150, 121, 200),
        block("s", "X", 170, 150, 16),
        block("v", "±1.0", 230, 150),
        block("r", ".XX ±.15", 170, 175, 115),
        block("a", "ANGLE±2.0", 150, 200, 135),
    ]


def parse(blocks, space="original_pixels"):
    return parse_document(
        blocks, image_meta={"image_width": 800, "image_height": 600}, coordinate_space=space
    )


def test_general_rows_keep_precision_and_sources_without_assigning_to_dimension():
    result = parse(table() + [block("d", "Ø25", 87, 150)])
    size, first, second, angle = result["engineering_items"]
    assert result["dimensions"] == ["Ø25"] and size["tolerance"] is None
    assert first["type"] == "tolerance" and first["source_block_ids"] == ["s", "v"]
    assert first["review_status"] == "needs_review" and first["unit"] is None
    assert second["raw_text"] == ".XX ±.15" and second["tolerance"]["lower"] == -0.15
    assert angle["value"] == 2 and angle["unit"] == "deg"
    assert result["tolerance_pairs"]["pairs"] == []


@pytest.mark.parametrize(
    "extra",
    [
        block("dup", "±.50", 236, 148),
        block("dup", ".X", 171, 151, 15),
        block("dup", "X ±2", 170, 230),
        block("dup", "TOLERANCES", 148, 104, 120),
    ],
)
def test_ambiguous_label_or_limit_is_not_guessed(extra):
    items = parse(table() + [extra])["engineering_items"]
    assert not any("s" in item["source_block_ids"] for item in items)


def test_no_invented_table_without_header_location_or_label():
    for blocks, space in [
        (table()[1:], "original_pixels"),
        (table(), "demo_placeholder"),
        (table()[:2] + table()[3:4], "original_pixels"),
    ]:
        assert not any(i["type"] == "tolerance" for i in parse(blocks, space)["engineering_items"])


def test_table_limit_with_missing_label_cannot_attach_to_nearby_diameter():
    result = parse(table()[:2] + [block("v", "±1.0", 230, 150), block("d", "Ø25", 87, 150)])
    (item,) = result["engineering_items"]
    assert item["raw_text"] == "Ø25" and item["tolerance"] is None
    assert result["tolerance_pairs"]["unpaired"][0]["block_id"] == "v"


def test_depth_and_fit_code_are_not_interchangeable():
    items = parse_engineering_items(["9X M3-0.5 TAPPED HOLE ↧7.0", "Ø9.0 V1.0", "Ø10 V7"])
    assert items[0]["raw_text"] == "9X M3-0.5 TAPPED HOLE ↧7.0"
    assert items[0]["thread"]["pitch"] == 0.5 and items[0]["quantity"] == 9
    assert items[1]["fit_code"] is None and "↧" not in items[1]["raw_text"]
    assert items[2]["fit_code"] == "V7"


def test_small_bend_table_stops_before_real_dimension():
    blocks = [
        block("h", "Bend Table", 140, 32, 80, 16),
        block("direction", "Direction", 125, 54, 65, 16),
        block("angle", "Angle", 210, 54, 44, 16),
        block("up", "Up", 146, 76, 22, 15),
        block("n", "90.00", 209, 76, 42, 15),
        block("size", "9.6", 155, 114, 27, 15),
    ]
    assert parse(blocks)["dimensions"] == ["9.6"]


def test_scaled_revision_column_is_not_a_single_digit_dimension():
    blocks = [
        block("h", "Revision History", 2623, 93, 310, 48),
        block("r", "Rev.", 2092, 154, 80, 42),
        block("d", "Description", 2542, 151, 210, 51),
        block("n", "1", 2092, 219, 30, 45),
        block("size", "12", 1600, 219, 60, 45),
    ]
    result = parse_document(blocks, image_meta={"image_width": 3600, "image_height": 2632})
    assert result["dimensions"] == ["12"]
