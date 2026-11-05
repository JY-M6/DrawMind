"""区域划分回归：标题栏、技术要求区与视图区不得互相吞并。"""

from services.regions import (
    REGION_BASIS_IMAGE,
    REGION_BASIS_KEYWORD_ONLY,
    REGION_BASIS_NOT_APPLICABLE,
    REGION_NAMES,
    analyze_regions,
    detect_regions,
    region_of_blocks,
)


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


# ---------- 回归：文本包围盒不得冒充原图边界（维护者复现场景） ----------

远离标题栏的四个块 = [
    _block("名称", 300, 700, 80, 24, "b001"),
    _block("轴", 400, 700, 40, 24, "b002"),
    _block("材料", 300, 750, 80, 24, "b003"),
    _block("45钢", 400, 750, 64, 24, "b004"),
]


def test_missing_image_size_does_not_use_text_bbox_as_canvas():
    # 不传尺寸时，过去会把 max(right)/max(bottom)（约 464×774）当画布，
    # x=300 / y=700 因此“落进右下角”，误判成标题栏。
    report = analyze_regions(远离标题栏的四个块)

    assert report["regions"], "缺尺寸仍应给出退化后的区域，便于页面显示"
    assert all(region["type"] != "title_block" for region in report["regions"])
    assert report["meta"]["basis"] == REGION_BASIS_KEYWORD_ONLY
    assert report["meta"]["degraded"] is True
    assert report["meta"]["image_width"] is None
    assert "缺少原图宽高" in report["meta"]["degraded_reason"]


def test_real_canvas_keeps_these_blocks_in_drawing_area():
    # 同一批块在真实 1700×1200 原图里不属于右下角。
    report = analyze_regions(远离标题栏的四个块, {"image_width": 1700, "image_height": 1200})

    assert [region["type"] for region in report["regions"]] == ["drawing_area"]
    assert report["meta"]["basis"] == REGION_BASIS_IMAGE
    assert report["meta"]["degraded"] is False


def test_degraded_regions_lower_their_confidence():
    blocks = [_block("技术要求", 70, 879, 108, 29, "b001"), _block("1. 去毛刺。", 90, 927, 120, 26, "b002")]
    with_canvas = analyze_regions(blocks, {"image_width": 1700, "image_height": 1200})
    without_canvas = analyze_regions(blocks)

    assert with_canvas["regions"][0]["confidence"] == "high"
    assert without_canvas["regions"][0]["confidence"] == "medium"


def test_region_carries_page_readable_name():
    regions = detect_regions(远离标题栏的四个块, {"image_width": 1700, "image_height": 1200})

    assert regions[0]["name"] == REGION_NAMES["drawing_area"] == "视图区"


def test_demo_coordinates_are_not_region_evidence():
    # 演示坐标是占位值：给再真实的原图尺寸也不能据此判区域。
    report = analyze_regions(
        远离标题栏的四个块,
        {"image_width": 1700, "image_height": 1200},
        coordinate_space="demo_placeholder",
    )

    assert report["regions"] == []
    assert report["meta"]["basis"] == REGION_BASIS_NOT_APPLICABLE
    assert report["meta"]["degraded"] is True
    assert "占位值" in report["meta"]["degraded_reason"]


# ---------- 审计补充：标签与值同块、行高不一致 ----------

def test_title_block_with_two_inline_label_value_blocks():
    blocks = [
        _block("零件号：JX-2024-001", 1000, 900, 200, 24, "b001"),
        _block("材料：45钢", 1000, 950, 140, 24, "b002"),
    ]

    regions = analyze_regions(blocks, {"image_width": 1700, "image_height": 1200})["regions"]

    assert [region["type"] for region in regions] == ["title_block"]
    assert regions[0]["block_ids"] == ["b001", "b002"]


def test_title_row_uses_vertical_overlap_not_top_only():
    blocks = [
        _block("零件号", 1000, 900, 80, 24, "b001"),
        _block("JX-2024-001", 1120, 900, 160, 24, "b002"),
        _block("材料", 1000, 950, 80, 24, "b003"),
        _block("45钢", 1120, 950, 80, 24, "b004"),
        # 数量标签更高，值与标签 top 差 25，但纵向明显重叠。
        _block("数量", 1000, 1010, 44, 44, "b005"),
        _block("2", 1298, 1035, 30, 20, "b006"),
    ]

    regions = analyze_regions(blocks, {"image_width": 1700, "image_height": 1200})["regions"]
    title = next(region for region in regions if region["type"] == "title_block")

    assert "b006" in title["block_ids"]


def test_title_block_keeps_values_at_canvas_right_edge():
    """极窄标题栏也不能漏掉贴近图像右边界的值块。

    标题栏按「右下角先验 + 同排标签密度」判定，不设置标题栏右边界；
    右侧值块的右缘可以正好贴到原图右边界，不能被裁掉。
    """
    blocks = [
        _block("零件号", 1500, 900, 60, 24, "b001"),
        _block("JX-001", 1580, 900, 110, 24, "b002"),
        _block("材料", 1500, 950, 60, 24, "b003"),
        _block("45钢", 1580, 950, 110, 24, "b004"),
    ]

    report = analyze_regions(blocks, {"image_width": 1700, "image_height": 1200})
    title = next(region for region in report["regions"] if region["type"] == "title_block")

    assert title["block_ids"] == ["b001", "b002", "b003", "b004"]
    assert title["bbox"]["left"] + title["bbox"]["width"] == 1690
    assert report["meta"]["basis"] == REGION_BASIS_IMAGE


def test_title_block_does_not_collect_unrelated_block_left_of_label():
    """标签左侧的无关尺寸不能被顺手并进标题栏。"""
    blocks = [
        _block("25", 1450, 900, 40, 24, "dim"),
        _block("零件号", 1500, 900, 60, 24, "b001"),
        _block("JX-001", 1580, 900, 110, 24, "b002"),
        _block("材料", 1500, 950, 60, 24, "b003"),
        _block("45钢", 1580, 950, 110, 24, "b004"),
    ]

    regions = analyze_regions(blocks, {"image_width": 1700, "image_height": 1200})["regions"]
    by_type = {region["type"]: region for region in regions}

    assert by_type["drawing_area"]["block_ids"] == ["dim"]
    assert "dim" not in by_type["title_block"]["block_ids"]
