"""二维图复核的固定样例。只验证解析、几何和溯源，不作为模型精度证据。"""

from io import BytesIO

from PIL import Image, ImageDraw
import pytest

from services.engineering import parse_engineering_items
from services.extractor import parse_document
from services.hole_marks import callout_groups
from services.ocr_provider import OCRBlock
from services.title_cells import cells
from services.vertical_ocr import replacements


CANVAS = {"image_width": 1000, "image_height": 800}


def block(key, text, left, top, width=60, height=30, confidence=0.99):
    return OCRBlock(text, left, top, width, height, confidence, key)


def sample(draw):
    page = Image.new("L", (1000, 800), 255)
    draw(ImageDraw.Draw(page))
    stream = BytesIO()
    page.save(stream, format="PNG")
    return stream.getvalue()


def test_title_cells_reject_conflicting_materials_and_detail_metadata():
    blocks = [
        block("n", "标题", 580, 606), block("m", "材料", 580, 660),
        block("plate", "厚3mm", 270, 200), block("alloy", "304不锈钢", 270, 236, 110),
    ]
    assert [(t, v) for t, v, _ in cells([b.to_dict() for b in blocks], CANVAS)] == [("material", "304不锈钢")]
    blocks.append(block("other", "6061铝合金", 270, 280, 110))
    assert not list(cells([b.to_dict() for b in blocks], CANVAS))
    result = parse_document([
        block("a", "“图样名称”", 760, 620), block("b", "Sheet Size: A3", 655, 700),
        block("c", "Isometric (1 : 3)", 200, 170), block("d", "Ø26", 230, 230),
    ], image_meta=CANVAS)
    assert not [f for f in result["fields"] if f["type"] == "title"]
    assert [i["raw_text"] for i in result["engineering_items"]] == ["Ø26"]


def test_list_column_preserves_unrelated_single_dimension():
    rows = [
        block("a", "1", 108, 220, 14), block("b", "2", 108, 259, 14),
        block("c", "3", 108, 312, 14), block("d", "4", 690, 220, 14),
        block("n1", "* Reference dimensions.", 146, 220, 265),
        block("n2", "GeneraltoleranceDINIS02768-medium.", 146, 259, 420),
        block("n3", "Coating: RAL 9016.", 146, 312, 205),
    ]
    items = parse_document(rows, image_meta=CANVAS)["engineering_items"]
    assert [(i["value"], i["source_block_ids"]) for i in items] == [(4, ["d"])]
    lone = parse_document([rows[1], rows[5]], image_meta=CANVAS)["engineering_items"]
    assert [i["value"] for i in lone] == [2]


def test_chinese_notes_and_single_sided_deviation():
    rows = ["直径32mm打穿", "2退刀槽", "圆柱台高3", "M8 内螺纹", "12(有效≥10)", "Ø30 h7 -0.02", "8 H9 +0,036"]
    items = parse_engineering_items(rows, [{"allow_bare_number": True}] * len(rows))
    assert [i["raw_text"] for i in items] == rows
    assert (items[0]["type"], items[0]["value"], items[0]["unit"]) == ("diameter", 32, "mm")
    assert items[-2]["tolerance"] == {"kind": "lower_only", "upper": None, "lower": -0.02, "raw_text": "-0.02"}
    assert items[-1]["tolerance"] == {"kind": "upper_only", "upper": 0.036, "lower": None, "raw_text": "+0,036"}
    result = parse_document([
        block("a", "8 H9", 200, 160), block("b", "+0,036", 266, 156),
    ], image_meta=CANVAS)
    row, = result["engineering_items"]
    assert row["review_status"] == "needs_review" and row["source_block_ids"] == ["a", "b"]
    assert row["raw_text"] == "8 H9 +0,036" and row["tolerance"]["upper"] == 0.036


def test_unique_chinese_hole_and_slot_pairing():
    def pair(a, b):
        return list(callout_groups({"a": (a, (50, 20, 250, 52), None), "b": (b, (50, 56, 250, 85), None)}))

    for a, b in [("2 x Ø6 贯穿", "⌴ Ø10 ↧4"), ("4×2.6×10 ↧8", "⌴ 5.5 ↧2.9"), ("5-Ø6 ↧12", "⌵ Ø9×90°")]:
        (keys, (raw, _, _)), = pair(a, b)
        assert keys == ["a", "b"] and raw == a + " " + b
        item, = parse_engineering_items([raw], [{"allow_bare_number": True}])
        assert item["raw_text"] == raw
        if a.startswith("4×"):
            assert item["quantity"] == 4 and item["value"] == 2.6 and item["extra_values"] == [10]
    plain, = parse_engineering_items(["4×2.6×10"], [{"allow_bare_number": True}])
    assert plain["quantity"] is None and plain["extra_values"] == [2.6, 10]
    assert not pair("Ø6 ↧12", "⌴ Ø8 ↧6")
    assert not pair("Ø6 ↧12", "⌵ Ø8")
    assert pair("12", "(有效≥10)")[0][1][0] == "12(有效≥10)"


def test_no_vertical_replacement_of_metadata_or_confident_horizontal_rows():
    old = [block("old", "M8-6H", 120, 180, 120, 25).to_dict(), block("t", "4", 730, 680, 24, 53).to_dict()]
    turned = [
        block("cross", "120", 154, 170, 25, 58),
        block("title", "30", 730, 654, 24, 78),
        block("table", "28", 510, 170, 24, 72),
        block("low", "39", 384, 300, 24, 62, 0.61),
        block("one", "3", 298, 319, 25, 41),
        block("ok", "96", 455, 405, 22, 68),
    ]
    rows = list(replacements(old, turned, {"old"}, 1000, 800, [(480, 160, 570, 290)]))
    assert [(v.block_id, ids) for v, ids in rows] == [("ok", [])]


@pytest.fixture
def local(monkeypatch):
    pytest.importorskip("cv2")
    from services import local_ocr
    monkeypatch.setattr(local_ocr, "recognizer", lambda: None)
    return local_ocr


def test_vertical_block_extends_region_and_keeps_source(local):
    old = [block("old", "M8", 120, 180)]
    more = [block("v", "120", 510, 390, 28, 92)]
    review = local.LocalReview(sample(lambda d: None), old, discover=True, turned=more)
    result = parse_document(old, image_meta=CANVAS, local_review=review)
    item = next(i for i in result["engineering_items"] if i["raw_text"] == "120")
    assert item["review_status"] == "needs_review" and item["source_block_ids"] == ["local-turn-v"]
    assert old[0].text == "M8" and more[0].text == "120"
    view = next(v for v in result["regions"] if v["type"] == "drawing_area")
    box = view["bbox"]
    assert box["left"] + box["width"] >= 538 and box["top"] + box["height"] >= 482


@pytest.mark.parametrize("symbol", ["完整", "无箭头", "无斜线", "普通数字"])
def test_missing_symbols_require_visible_shape(local, symbol):
    def draw(d):
        if symbol != "普通数字":
            d.ellipse((107, 111, 130, 134), outline=0, width=2)
            if symbol != "无斜线":
                d.line((111, 138, 126, 106), fill=0, width=2)
        for x in (140, 157, 232, 247):
            d.rectangle((x, 111, x + 10, 135), outline=0, width=2)
        if symbol != "普通数字":
            d.line((183, 108, 211, 108), fill=0, width=2)
            d.line((197, 108, 197, 135), fill=0, width=2)
            if symbol != "无箭头":
                d.line((186, 120, 197, 135, 208, 120), fill=0, width=2)

    old = [block("o", "9614", 100, 100, 166, 43)]
    review = local.LocalReview(sample(draw), old, discover=True)
    result = parse_document(old, image_meta=CANVAS, local_review=review)
    item, = result["engineering_items"]
    if symbol == "完整":
        assert item["type"] == "diameter" and item["value"] == 96 and item["raw_text"] == "Ø96 ↧14"
        assert item["review_status"] == "needs_review"
    else:
        assert "↧" not in item["raw_text"] and item["value"] == 9614
    assert old[0].text == "9614"


def test_depth_rejects_mismatched_glyph_count_on_either_side(local):
    from services.cad_symbols import _read_depth

    glyphs = [(0, 24, 30, "Ø"), (30, 11, 25, ""), (47, 11, 25, ""), (65, 27, 26, "↧"),
              (100, 13, 25, ""), (115, 13, 25, "")]
    assert _read_depth("Ø9614", glyphs, 38) == "Ø96 ↧14"
    assert _read_depth("Ø9614", glyphs[:-1], 38) is None
    assert _read_depth("Ø9614", glyphs[:1] + glyphs[2:], 38) is None
    assert _read_depth("Ø9614", glyphs + [(141, 12, 18, "↧")], 38) is None


def test_diameter_leading_point_and_two_independent_values(local):
    def check(text, readings, *, point=False, two=False):
        def draw(d):
            for x in ((107, 225) if two else (107,)):
                d.ellipse((x, 111, x + 23, 134), outline=0, width=2)
                d.line((x + 4, 138, x + 19, 106), fill=0, width=2)
                for j in range(3):
                    a = x + 39 + j * 16
                    d.rectangle((a, 111, a + 10, 135), outline=0, width=2)
            if point:
                d.ellipse((137, 131, 141, 135), fill=0)

        b = block("a", text, 100, 100, 220 if two else 98, 43)
        review = local.LocalReview(sample(draw), [b], discover=True)
        review.read = True
        it = iter(readings)
        review._agree = lambda crop: (next(it), 0.995)
        return review._round_sizes(b.to_dict())

    assert not check("Ø.520", [], point=True)
    assert not check("Ø.520", ["520", "52.0"])
    assert check("Ø.520", ["520", "520"])[0][0] == "Ø520"
    assert not check("Ø12.3Ø456", ["1.23", "456"], two=True)
    a, b = check("Ø123Ø456", ["123", "456"], two=True)
    assert a[0] == "Ø123" and b[0] == "Ø456" and a[1][2] < b[1][0]
    assert not check("2 x Ø.520", [], point=False)


def test_title_decimal_requires_two_aligned_dots_and_reread(local):
    from services.cad_symbols import title_text

    def ask(dots, text="1.2", prediction=("1", 0.995)):
        def draw(d):
            d.rectangle((121, 111, 126, 137), fill=0)
            d.rectangle((152, 111, 168, 137), outline=0, width=3)
            for x, y in dots:
                d.rectangle((x, y, x + 3, y + 3), fill=0)

        gray = local.LocalReview(sample(draw), [], discover=True).gray
        return title_text(gray, (110, 104, 178, 145), text, lambda crop: prediction)

    colon = [(138, 115), (138, 129)]
    assert ask([(138, 133)]) == ask([(133, 115), (141, 129)]) == "1.2"
    assert ask(colon) == "1:2"
    assert ask(colon, "7:4", ("1", 0.91)) == "7:4"
    assert ask(colon, "7:4") == "1:4"


def test_bend_angle_and_radius_keep_separate_boxes_and_visible_decimal(local):
    import numpy as np
    from services.cad_symbols import bend_tokens

    def draw(d):
        for x in [107, 124, 148, 165, 205, 227, 250]:
            d.rectangle((x, 109, x + 11, 136), outline=0, width=2)
        d.ellipse((181, 108, 188, 115), outline=0, width=2)
        d.rectangle((242, 133, 245, 136), fill=0)

    gray = local.LocalReview(sample(draw), [], discover=True).gray
    patch = gray[100:145, 100:270]
    for turn, rotated in [(False, patch), (True, np.rot90(patch))]:
        h, w = rotated.shape
        a, b = bend_tokens(rotated, (0, 0, w, h), "Up 90R 12", 0.97)
        assert (a[0], b[0]) == ("90°", "R 1.2")
        if turn:
            assert b[1][3] == a[1][1] and b[1][1] == 0
        else:
            assert a[1][2] == b[1][0] and b[1][2] == w
        assert not bend_tokens(rotated, (0, 0, w, h), "Up 90° R 123", 0.97)
    blank = patch.copy()
    blank[:18, 79:94] = 255
    assert not bend_tokens(blank, (0, 0, 170, 45), "Up 90R 12", 0.97)


def test_reference_marks_and_covered_candidates(local):
    import cv2
    import numpy as np
    from services.dimension_scan import missed_numbers, reference_stars

    def draw(d):
        d.rectangle((175, 200, 191, 230), outline=0, width=2)
        for x in [201, 216]:
            d.line((x - 5, 205, x + 5, 205), fill=0, width=2)
            d.line((x - 3, 200, x + 3, 210), fill=0, width=2)
            d.line((x - 3, 210, x + 3, 200), fill=0, width=2)

    g = local.LocalReview(sample(draw), [], discover=True).gray
    box = (175, 200, 192, 231)
    marks, expanded = reference_stars(g, box, 1)
    assert marks == "**" and expanded[2] >= 222
    assert reference_stars(g, box, 2) == ("", box)
    turn = np.rot90(g)
    assert reference_stars(turn, (200, 808, 231, 825), 1, vertical=True)[0] == "**"
    parts = cv2.connectedComponentsWithStats((g < 215).astype(np.uint8))[2][1:]

    def find(text, confidence, occupied=()):
        return list(missed_numbers(g, parts, occupied, lambda crop: (text, confidence), references=True))

    assert not find("1", 1.0) and not find("2", 0.98)
    assert not find("2", 1.0, [box])
    found, = find("2", 0.998)
    assert found[0] == "2**"


def test_tilted_reading_requires_decimal_in_the_same_position(local):
    from services.tilted_dimensions import _matches

    assert not _matches("17", 2, 1, False)
    assert not _matches("15.5", 3, 1, False)
    assert _matches("15,5", 3, 2, False)
    assert _matches("1.7", 2, 1, False)
    assert not _matches("R5", 2, None, True)
    assert not _matches("450", 3, None, True)
    assert _matches("45", 2, None, True)


def test_tilted_diameter_symbol_cannot_be_interpreted_as_degree(local):
    import cv2
    import numpy as np
    from services.tilted_dimensions import _degree

    mask = np.zeros((15, 15), np.uint8)
    cv2.circle(mask, (7, 7), 6, 1, 2)
    assert _degree(mask)
    cv2.line(mask, (0, 14), (14, 0), 1, 2)
    assert not _degree(mask)


def test_independent_countersink_and_equal_spacing_thread(local):
    rows = ["⌵ Ø10.05×90°, 近端", "⌵ Ø6×82°, 远端", "s0.8*"]
    items = parse_engineering_items(rows)
    assert [(i["raw_text"], i["value"]) for i in items] == list(zip(rows, [10.05, 6, 0.8]))
    assert not parse_engineering_items(["s0.8", "S235"])
    old = [block("o", "3-M5120°均分", 210, 220, 185)]
    review = local.LocalReview(sample(lambda d: None), old, discover=True)
    result = parse_document(old, image_meta=CANVAS, local_review=review)
    item, = result["engineering_items"]
    assert item["raw_text"] == "3-M5 120°均分" and item["quantity"] == 3 and item["value"] == 5
    assert item["review_status"] == "needs_review"
    assert review._notation(block("n", "3-M5110°均分", 210, 220, 185).to_dict()) is None
    separate = parse_engineering_items(["3-M5 90°均布"])
    assert [v["value"] for v in separate] == [5, 90]


@pytest.mark.parametrize("second, expected", [("42", 2), ("142", 1)])
def test_short_dimension_verification_retains_original_and_never_adds_an_item(local, second, expected):
    def draw(d):
        for x in (201, 225):
            d.rectangle((x, 153, x + 14, 180), outline=0, width=2)

    old = [block("first", "42", 196, 149, 47, 35)]
    review = local.LocalReview(sample(draw), old, discover=True)
    review.read = lambda crop, pad: (second if pad else "42", 0.999)
    result = parse_document(old, image_meta=CANVAS, local_review=review)
    item, = result["engineering_items"]
    assert item["raw_text"] == "42" and item["source_block_ids"][0] == "first"
    assert len(item["source_block_ids"]) == expected
    assert old[0].left == 196 and old[0].width == 47 and old[0].text == "42"
    if expected == 2:
        verified, = review.extra
        assert item["source_block_ids"][-1] == verified.block_id == "local-check-first"
        assert verified.left < old[0].left and verified.width > old[0].width
        assert any(verified.block_id in r["block_ids"] for r in result["regions"])
    else:
        assert not review.extra and item["review_status"] == "needs_review"


@pytest.mark.parametrize(("value", "score", "expected"), [("35", 0.998, "35"), ("35", 0.97, "5"), ("36", 0.999, "5")])
def test_compact_vertical_requires_two_complete_glyphs_and_consensus(local, value, score, expected):
    def draw(d):
        for y in (157, 170):
            d.rectangle((206, y, 230, y + 9), outline=180, width=2)

    raw = [block("a", "5", 200, 152, 37, 36)]
    review = local.LocalReview(sample(draw), raw, discover=True)
    review.read = lambda crop, pad: (value, score)
    result = parse_document(raw, image_meta=CANVAS, local_review=review)
    item, = result["engineering_items"]
    assert item["raw_text"] == expected and raw[0].text == "5"
    if value == expected:
        assert item["review_status"] == "needs_review"


def test_tilted_proposal_and_covered_area(local):
    import cv2
    import numpy as np
    from services.tilted_dimensions import missed_tilted

    gray = np.full((400, 600), 255, np.uint8)
    for x in (148, 170):
        cv2.rectangle(gray, (x, 150), (x + 13, 175), 0, 2)
    cv2.circle(gray, (198, 154), 5, 0, 2)
    matrix = cv2.getRotationMatrix2D((170, 165), 37, 1)
    image = cv2.warpAffine(gray, matrix, (600, 400), borderValue=255)
    _, labels, stats, _ = cv2.connectedComponentsWithStats((image < 215).astype(np.uint8))

    def read(crop):
        assert crop.shape[1] > crop.shape[0]
        return "45", 0.99

    item, = missed_tilted(image, labels, stats[1:], [], read)
    assert item[0] == "45°" and item[2] == 0.99
    assert not list(missed_tilted(image, labels, stats[1:], [item[1]], read))


def test_grouped_thousands_are_not_signed_decimal_deviations():
    from services.tolerance_pairs import _parse_tolerance_text

    assert _parse_tolerance_text("+1,000") is None
    pair = _parse_tolerance_text("+0,025 / -0,001")
    assert pair["upper"] == 0.025 and pair["lower"] == -0.001
    items = parse_engineering_items(["Ø25 H7 +1,000"])
    assert not items[0]["tolerance"]


@pytest.mark.parametrize("threshold, expected", [(0.9, "needs_review"), (0.7, "unreviewed")])
def test_local_low_confidence_tracks_configured_threshold(local, threshold, expected):
    old = [block("old", "M8", 220, 240, confidence=0.8)]
    review = local.LocalReview(sample(lambda d: None), old, discover=True)
    result = parse_document(old, image_meta=CANVAS, local_review=review,
                            config={"low_confidence_threshold": threshold})
    item, = result["engineering_items"]
    assert item["review_status"] == expected
    assert item["ocr_confidence"] == 0.8
