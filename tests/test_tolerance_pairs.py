"""跨块公差配对回归：唯一候选才配对，模糊/冲突/跨区域一律不猜。"""

from services.extractor import build_blocks, parse_document
from services.tolerance_pairs import pair_cross_block_tolerances


def _block(block_id, text, left, top, width=60, height=22):
    return {
        "block_id": block_id,
        "text": text,
        "left": left,
        "top": top,
        "width": width,
        "height": height,
    }


def _item(item_id, item_type, raw_text, value, block_ids, region_id="R1", tolerance=None):
    return {
        "item_id": item_id,
        "type": item_type,
        "raw_text": raw_text,
        "value": value,
        "source_block_ids": list(block_ids),
        "region_id": region_id,
        "tolerance": tolerance,
        "review_status": "unreviewed",
    }


def test_same_row_deviation_is_merged():
    items = [_item("E01", "diameter", "Ø50", 50.0, ["b001"])]
    blocks = [
        _block("b001", "Ø50", 100, 200),
        _block("b002", "+0.02", 180, 200, 45),
        _block("b003", "-0.01", 240, 200, 45),
    ]
    region_of = {"b001": "R1", "b002": "R1", "b003": "R1"}

    report = pair_cross_block_tolerances(items, blocks, region_of)

    assert len(report["pairs"]) == 2
    assert items[0]["tolerance"]["kind"] == "deviation"
    assert items[0]["tolerance"]["upper"] == 0.02
    assert items[0]["tolerance"]["lower"] == -0.01
    assert items[0]["tolerance"]["relation"] == "cross_block"
    assert items[0]["review_status"] == "needs_review"
    assert set(items[0]["source_block_ids"]) == {"b001", "b002", "b003"}


def test_next_row_symmetric_tolerance_is_merged():
    items = [_item("E01", "diameter", "Ø50", 50.0, ["b001"])]
    blocks = [_block("b001", "Ø50", 100, 200), _block("b002", "±0.05", 100, 240)]
    region_of = {"b001": "R1", "b002": "R1"}

    pair_cross_block_tolerances(items, blocks, region_of)

    assert items[0]["tolerance"]["kind"] == "symmetric"
    assert items[0]["tolerance"]["upper"] == 0.05
    assert items[0]["tolerance"]["lower"] == -0.05


def test_ambiguous_candidates_are_not_paired():
    # 两个尺寸块与公差块距离接近，不能静默选一个。
    items = [
        _item("E01", "linear", "20", 20.0, ["b001"]),
        _item("E02", "linear", "30", 30.0, ["b002"]),
    ]
    blocks = [
        _block("b001", "20", 100, 200, 20),
        _block("b002", "30", 100, 200, 100),
        _block("b003", "+0.02", 150, 200, 40),
    ]
    region_of = {"b001": "R1", "b002": "R1", "b003": "R1"}

    report = pair_cross_block_tolerances(items, blocks, region_of)

    assert report["pairs"] == []
    assert report["unpaired"][0]["reason"] == "ambiguous"
    assert all(item["tolerance"] is None for item in items)


def test_existing_tolerance_is_not_overwritten():
    items = [
        _item(
            "E01",
            "linear",
            "120±0.05",
            120.0,
            ["b001"],
            tolerance={"kind": "symmetric", "upper": 0.05, "lower": -0.05},
        )
    ]
    blocks = [_block("b001", "120±0.05", 100, 200), _block("b002", "+0.02", 180, 200)]
    region_of = {"b001": "R1", "b002": "R1"}

    report = pair_cross_block_tolerances(items, blocks, region_of)

    assert report["pairs"] == []
    assert report["conflicts"][0]["item_id"] == "E01"
    assert items[0]["tolerance"]["kind"] == "symmetric"


def test_cross_region_tolerance_is_not_paired():
    items = [_item("E01", "diameter", "Ø50", 50.0, ["b001"], region_id="R1")]
    blocks = [_block("b001", "Ø50", 100, 200), _block("b002", "+0.02", 180, 200)]
    region_of = {"b001": "R1", "b002": "R2"}

    report = pair_cross_block_tolerances(items, blocks, region_of)

    assert report["pairs"] == []
    assert report["unpaired"][0]["reason"] == "no_candidate"


def test_parse_document_removes_dangling_tolerance_items():
    result = parse_document(
        build_blocks(["尺寸：Ø50", "+0.02", "-0.01"]), "tolerance.png"
    )

    items = result["engineering_items"]
    assert len(items) == 1
    assert items[0]["type"] == "diameter"
    assert items[0]["tolerance"]["upper"] == 0.02
    assert items[0]["tolerance"]["lower"] == -0.01
    assert "+0.02" in items[0]["raw_text"] and "-0.01" in items[0]["raw_text"]
    # 公差块不再作为独立尺寸重复计入。
    assert len(result["dimensions"]) == 1
    assert result["dimensions"][0].startswith("Ø50")


def test_unpaired_tolerance_becomes_issue():
    result = parse_document(build_blocks(["技术要求", "1. 去毛刺。", "±0.05"]), "notes.png")
    issue_ids = {issue["rule_id"] for issue in result["issues"]}

    assert "tolerance_unpaired" in issue_ids


# ---------- 审计补充：清零块不能当几何证据 ----------

def test_zeroed_blocks_do_not_pair():
    items = [_item("E01", "diameter", "Ø50", 50.0, ["b001"])]
    blocks = [
        _block("b001", "Ø50", 0, 0, 0, 0),
        _block("b002", "+0.02", 0, 0, 0, 0),
    ]

    report = pair_cross_block_tolerances(items, blocks, {"b001": "R1", "b002": "R1"})

    assert report["pairs"] == []
    assert report["unpaired"]


def test_tolerance_conflict_marks_item_needs_review():
    result = parse_document(build_blocks(["尺寸：Ø50±0.05", "+0.02"]), "conflict.png")

    assert result["tolerance_pairs"]["conflicts"]
    assert result["engineering_items"][0]["review_status"] == "needs_review"
