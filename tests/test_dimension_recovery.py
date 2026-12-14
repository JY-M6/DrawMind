"""分行标注与补识的可复现正反例。图形均为测试构造，不参与识别评分。"""

from io import BytesIO

import pytest
from PIL import Image, ImageDraw

from services.engineering import parse_engineering_items
from services.extractor import parse_document
from services.hole_marks import callout_groups
from services.ocr_provider import OCRBlock


def test_counter_marks_do_not_swallow_independent_diameters_or_angles():
    for raw in ("Ø8 THRU ⌴ Ø12 ↧4", "4X Ø4 thru ⌵7.5×90°", "Ø6 thru ⌵ Ø11×90°",
                "Ø.040 (No. 60 Drill) ↧.500", "M5×0.8 thread ↧12.0", "SPHERE R.24",
                '"T" Drill ↧1.500', '1/4" - 20 Thread'):
        item, = parse_engineering_items([raw], [{"allow_bare_number": True}])
        assert item["raw_text"] == raw
    assert item["thread"] == {"series": None, "size": '1/4" - 20'}
    assert [i["raw_text"] for i in parse_engineering_items(["Ø4 ↧6 ⌴Ø6.5 ↧4"])] == ["Ø4 ↧6", "Ø6.5 ↧4"]
    assert [i["type"] for i in parse_engineering_items(["⌵ Ø6×90°"])] == ["diameter", "angle"]
    assert not parse_engineering_items(["1:1 scale drawing"], [{"allow_bare_number": True}])


def test_unambiguous_link_required_in_both_directions():
    case = {"a": ("Ø8 THRU", (10, 5, 110, 25), None), "b": ("⌴ Ø12", (10, 28, 110, 48), None),
            "c": ("↧5", (10, 50, 50, 70), None)}
    assert list(callout_groups(case)) == [(["a", "b", "c"], ("Ø8 THRU ⌴ Ø12 ↧5", (10, 5, 110, 70), None))]
    first = {"a": ("Ø8", (10, 28, 110, 48), None), "c": case["c"]}
    for extra in [("Ø7", (10, 28, 60, 48), None), ("↧8", (70, 50, 110, 70), None)]:
        assert not list(callout_groups({**first, "d": extra}))
    for extra in [("V5", (10, 50, 50, 70), None), ("↧5", (10, 120, 50, 140), None),
                  ("↧5", (115, 50, 155, 70), None), ("↧5", (10, 50, 50, 100), None)]:
        assert not list(callout_groups({"a": first["a"], "b": extra}))


def test_marked_dimensions_and_explicit_units():
    rows = ["Ø8 通孔", "M5 螺纹", "槽宽2.5", "4,2**", "R1,6 max.*", "2×0,4×45°"]
    items = parse_engineering_items(rows, [{"allow_bare_number": True}] * len(rows))
    assert [i["raw_text"] for i in items] == rows
    assert items[-1]["type"] == "chamfer" and items[-1]["quantity"] == 2 and items[-1]["value"] == 0.4
    assert [item["raw_text"] for item in parse_engineering_items(["Ø8*12"])] == ["Ø8×12"]
    result = parse_document([OCRBlock("30°"), OCRBlock("Ø20")])
    assert [i["unit"] for i in result["engineering_items"]] == ["deg", None]


def test_signature_header_is_not_a_part_name():
    blocks = [OCRBlock("名称", 420, 310, 50, 20), OCRBlock("签名", 495, 310, 50, 20),
              OCRBlock("日期", 570, 310, 50, 20), OCRBlock("设计", 420, 340, 50, 20)]
    assert not parse_document(blocks, image_meta={"image_width": 700, "image_height": 430})["fields"]


def test_title_region_scales_with_text_and_excludes_local_detail():
    blocks = [
        OCRBlock("DETAIL A", 2000, 1280, 220, 40, block_id="d1"),
        OCRBlock("SCALE 3", 2000, 1330, 220, 40, block_id="d2"),
        OCRBlock("13.5", 2520, 1330, 80, 40, block_id="d3"),
        OCRBlock("TITLE", 2000, 1610, 120, 42, block_id="b1"),
        OCRBlock("Sample part", 2040, 1660, 490, 65, block_id="b2"),
        OCRBlock("10.5", 1710, 1770, 70, 32, block_id="b3"),
        OCRBlock("SCALE 1:2", 2000, 1840, 200, 40, block_id="b4"),
        OCRBlock("尺寸使用毫米", 2400, 1840, 200, 40, block_id="b5"),
    ]
    result = parse_document(blocks, image_meta={"image_width": 3000, "image_height": 2000})
    assert [(i["raw_text"], i["unit"]) for i in result["engineering_items"]] == [("13.5", "mm"), ("10.5", "mm")]
    assert [f["value"] for f in result["fields"]] == ["Sample part", "1:2"]
    conflict = parse_document(blocks + [OCRBlock("UNITS: INCH", 1150, 150, 230, 30, block_id="b6")],
                              image_meta={"image_width": 3000, "image_height": 2000})
    assert all(i["unit"] is None for i in conflict["engineering_items"])


@pytest.fixture
def local(monkeypatch):
    pytest.importorskip("cv2")
    from services import local_ocr
    monkeypatch.setattr(local_ocr, "recognizer", lambda: lambda im, pad: ("4.5", 0.995))
    return local_ocr


def _data(draw):
    im = Image.new("L", (600, 400), 255)
    draw(ImageDraw.Draw(im))
    out = BytesIO()
    im.save(out, format="PNG")
    return out.getvalue()


@pytest.mark.parametrize("arrow", [True, False])
def test_stacked_depth_provenance_and_no_plain_letter(local, arrow):
    def draw(d):
        d.line((105, 146, 124, 146), fill=0, width=2)
        d.line((114, 146, 114, 165), fill=0, width=2)
        if arrow:
            d.line((106, 154, 114, 165, 123, 154), fill=0, width=2)
    blocks = [OCRBlock("M6×1.0 Thread", 100, 106, 180, 30, block_id="b1"),
              OCRBlock("T12.0", 100, 141, 80, 30, block_id="b2")]
    review = local.LocalReview(_data(draw), blocks)
    result = parse_document(blocks, image_meta={"image_width": 600, "image_height": 400}, local_review=review)
    item = result["engineering_items"][0]
    if arrow:
        assert item["raw_text"] == "M6×1.0 Thread ↧12.0"
        assert item["source_block_ids"] == ["local-b1-1", "b1", "b2"]
        assert item["review_status"] == "needs_review"
        assert blocks[1].text == "T12.0"
    else:
        assert "↧" not in item["raw_text"] and not review.extra


@pytest.mark.parametrize("end", [175, 204])
def test_dimension_line_must_cross_box_boundary(local, end):
    block = OCRBlock("15.0-", 100, 100, 80, 30, block_id="b1")
    review = local.LocalReview(_data(lambda d: d.line((168, 115, end, 115), fill=0, width=2)), [block])
    rows = review.apply([block.to_dict()], {"b1"}, [])
    assert rows[0]["text"] == ("15.0" if end > 180 else "15.0-")


@pytest.mark.parametrize("dot,covered", [(True, False), (False, False), (True, True)])
def test_orphan_decimal_requires_point_and_no_duplicate(local, dot, covered):
    def draw(d):
        for x in (92, 118):
            d.ellipse((x, 92, x + 13, 113), outline=0, width=2)
        if dot:
            d.rectangle((110, 111, 112, 113), fill=0)
    blocks = [OCRBlock("R4", 200, 72, 44, 22, block_id="b1")]
    if covered:
        blocks.append(OCRBlock("4.5", 84, 84, 58, 34, block_id="b2"))
    review = local.LocalReview(_data(draw), blocks, discover=True)
    result = parse_document(blocks, image_meta={"image_width": 600, "image_height": 400}, local_review=review)
    assert sum(i["raw_text"] == "4.5" for i in result["engineering_items"]) == int(dot)
    assert bool(review.extra) == (dot and not covered)
    if review.extra:
        assert review.extra[0].block_id == "local-page-1"
        assert result["engineering_items"][-1]["review_status"] == "needs_review"
