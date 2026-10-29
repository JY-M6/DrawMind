"""区域划分回归：标题栏、技术要求区与视图区不得互相吞并。"""

from services.regions import detect_regions, region_of_blocks


def _block(text, left, top, width=80, height=24, block_id=""):
    return {
        "block_id": block_id,
        "text": text,
        "left": left,
        "top": top,
        "width": width,
        "height": height,
    }


def test_title_block_and_notes_are_separated():
    blocks = [
        _block("技术要求", 70, 879, 108, 29, "b001"),
        _block("1. 未注圆角 R3。", 90, 927, 173, 26, "b002"),
        _block("2. 未注公差按 GB/T 1804-m 执行。", 90, 965, 361, 26, "b003"),
        _block("Ø500", 898, 256, 66, 22, "b004"),
        _block("零件号", 1000, 869, 64, 24, "b005"),
        _block("FG-2024-018", 1298, 873, 143, 21, "b006"),
        _block("材料", 1000, 973, 44, 24, "b007"),
        _block("HT200", 1298, 977, 73, 21, "b008"),
    ]
    regions = detect_regions(blocks, {"image_width": 1700, "image_height": 1200})
    by_type = {region["type"]: region for region in regions}

    assert set(by_type["technical_notes"]["block_ids"]) == {"b001", "b002", "b003"}
    assert set(by_type["title_block"]["block_ids"]) == {"b005", "b006", "b007", "b008"}
    assert by_type["drawing_area"]["block_ids"] == ["b004"]

    mapping = region_of_blocks(regions)
    assert mapping["b003"] == by_type["technical_notes"]["region_id"]
    assert mapping["b006"] == by_type["title_block"]["region_id"]
    assert mapping["b004"] == by_type["drawing_area"]["region_id"]


def test_single_title_label_is_not_enough():
    # 只有一个标签命中时不判标题栏，避免把普通标注误当标题栏。
    blocks = [
        _block("零件号", 1000, 869, 64, 24, "b001"),
        _block("FG-2024-018", 1298, 873, 143, 21, "b002"),
        _block("Ø500", 898, 256, 66, 22, "b003"),
    ]
    regions = detect_regions(blocks, {"image_width": 1700, "image_height": 1200})

    assert [region["type"] for region in regions] == ["drawing_area"]
    assert set(regions[0]["block_ids"]) == {"b001", "b002", "b003"}


def test_notes_stop_before_title_block():
    blocks = [
        _block("技术要求", 70, 879, 108, 29, "b001"),
        _block("1. 去毛刺。", 90, 927, 120, 26, "b002"),
        # 同一列但已经进入标题栏标签行，不能并进技术要求。
        _block("材料", 90, 973, 44, 24, "b003"),
        _block("HT200", 1298, 977, 73, 21, "b004"),
    ]
    regions = detect_regions(blocks, {"image_width": 1700, "image_height": 1200})
    notes = next(region for region in regions if region["type"] == "technical_notes")

    assert set(notes["block_ids"]) == {"b001", "b002"}


def test_no_coordinates_returns_empty_regions():
    blocks = [_block("材料", 0, 0, 0, 0, "b001"), _block("45钢", 0, 0, 0, 0, "b002")]

    assert detect_regions(blocks) == []
