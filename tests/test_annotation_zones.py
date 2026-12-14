"""版面与标注的合成负例，验证解析边界，不用作 OCR 成绩。"""

import pytest

from services.annotation_zones import reference_tables
from services.extractor import iter_text_blocks, parse_document
from services.ocr_provider import OCRBlock


CANVAS = {"image_width": 1200, "image_height": 900}


def block(key, text, x, y, w=58, h=24):
    return OCRBlock(text, x, y, w, h, 0.98, key)


def chart():
    return [
        block("grade", "公差等级", 30, 100), block("range", "尺寸分段", 305, 100),
        block("a", "0-10", 200, 126), block("b", ">10~50", 275, 126),
        block("c", ">50", 345, 126), block("d", ">120", 415, 126),
        block("e", "±0.2", 200, 153), block("f", "±0. 4", 275, 153),
        block("g", "±1", 345, 153), block("h", "±2", 415, 153),
    ]


def test_range_chart_keeps_raw_blocks_and_dimensions_beside_and_below():
    table = chart()
    blocks = table + [
        block("dia", "Ø18", 490, 126), block("near", "16", 480, 154),
        block("low", "25", 290, 185), block("lim", "±0.1", 354, 185),
    ]
    ids, boxes = reference_tables(iter_text_blocks(blocks))
    assert ids == set("abcdefgh") | {"range"}
    assert boxes == [(200, 126, 473, 177)]
    doc = parse_document(blocks, image_meta=CANVAS)
    assert ">10~50" in doc["raw_text"]
    assert [i["value"] for i in doc["engineering_items"]] == [18, 16, 25]
    assert doc["engineering_items"][-1]["tolerance"]["upper"] == 0.1
    assert not doc["tolerance_pairs"]["unpaired"]
    assert not parse_document(table, image_meta=CANVAS)["dimensions"]
    assert reference_tables(iter_text_blocks([b for b in blocks if b.block_id != "g"]))[0] == ids - {"g"}


def test_no_reference_table_from_partial_header_misalignment_or_demo_coordinates():
    blocks = chart()
    assert reference_tables(iter_text_blocks(blocks[1:])) == (set(), [])
    no_limits = iter_text_blocks(blocks)
    for b in no_limits[-4:]:
        b["top"] += 100
    assert reference_tables(no_limits) == (set(), [])
    doc = parse_document(blocks, image_meta=CANVAS, coordinate_space="synthetic")
    assert doc["tolerance_pairs"]["degraded"]


@pytest.mark.parametrize("note", ["☆3、去毛刺", "★4.与孔垂直的平面", "1、所有公差尺寸", "☆1、处理方式：☆1、处理方式"])
def test_note_numbers_are_not_sizes_but_roughness_and_decimals_survive(note):
    doc = parse_document([
        block("note", note, 135, 325), block("real", "3.5", 330, 266),
        block("mark", "2.与孔垂直的平面粗糙度为Ra1.6", 170, 410),
    ], image_meta=CANVAS)
    assert [i["raw_text"] for i in doc["engineering_items"]] == ["3.5", "Ra1.6"]


@pytest.mark.parametrize("grade", ["6061", "7075"])
def test_material_grade_keeps_both_sources_and_flags_disagreement(grade):
    result = parse_document([
        block("head", "材料", 670, 621), block("grade", grade, 720, 651),
        block("note", "6061铝3件", 850, 621), block("name", "名称", 830, 680),
        block("code", "BR-02—04", 925, 690), block("label", "图号", 830, 760),
        block("version", "版本", 912, 759), block("mark", "图纸标记", 750, 758),
    ], image_meta=CANVAS)
    assert result["title"] == "BR-02-04"
    assert not any(f["type"] == "drawing_number" for f in result["fields"])
    candidates = [f for f in result["fields"] if f["type"] == "material"]
    assert {f["value"] for f in candidates} == {grade, "6061"}
    assert {key for f in candidates for key in f["source_block_ids"]} == {"head", "grade", "note"}
    assert all(f["review_status"] == "needs_review" for f in candidates)
    assert any(i["rule_id"] == "field_conflict" for i in result["issues"]) == (grade != "6061")


def test_unlabeled_composite_name_requires_metadata_and_unique_candidate():
    blocks = [
        block("a", "阶段标记", 650, 680), block("b", "重量", 745, 680),
        block("c", "比例", 850, 680), block("d", "1:2", 850, 730),
        block("e", "AB123_01_滚轮", 942, 696), block("f", "45钢", 723, 612),
    ]
    result = parse_document(blocks, image_meta=CANVAS)
    assert result["title"] == "AB123_01_滚轮"
    assert result["materials"] == ["45钢"]
    assert not result["engineering_items"]
    for ambiguous in [blocks[1:], blocks + [block("g", "AB123_02_隔套", 941, 735)]]:
        fields = parse_document(ambiguous, image_meta=CANVAS)["fields"]
        assert not any(f["type"] == "title" for f in fields)


def test_portrait_signature_panel_separates_the_part_from_print_settings():
    page = {"image_width": 850, "image_height": 1200}
    blocks = [
        block("process", "Parámetros de impresión 3D:", 90, 760, 280),
        block("m", "Soporte MaterialPeso[g]", 494, 797, 188), block("stock", "PLA+", 535, 828),
        block("speed", "100", 230, 828), block("w", "0,8", 339, 828),
        block("date", "FECHA", 185, 873), block("name", "NOMBRE", 269, 872),
        block("signature", "FIRMA", 352, 873), block("title", "TAPA MOTOR", 515, 880, 152, 31),
        block("scale", "Esc.:", 255, 949), block("ratio", "2:1", 340, 953),
        block("plan", "Plano N°:", 550, 1020), block("value", "TS-04-03", 551, 1050),
        block("dim", "Ø35", 230, 700), block("local", "ESCALA 4 : 1", 385, 709),
    ]
    result = parse_document(blocks, image_meta=page)
    assert {f["type"]: f["value"] for f in result["fields"]} == {
        "title": "TAPA MOTOR", "drawing_number": "TS-04-03", "scale": "2:1", "material": "PLA+",
    }
    assert [i["raw_text"] for i in result["engineering_items"]] == ["Ø35"]
    assert all(f["review_status"] == "needs_review" for f in result["fields"])
    partial = parse_document([b for b in blocks if b.block_id != "signature"], image_meta=page)
    assert not any(f["type"] in ("title", "drawing_number") for f in partial["fields"])


def test_title_gaps_require_an_exact_glyph_count():
    pytest.importorskip("cv2")
    from services.cad_symbols import _title_words

    glyphs = [(x, 0, 12, 20) for x in (0, 14, 28, 55, 69, 83, 112, 126)]
    assert _title_words("ABCD1234", glyphs) == "ABC D12 34"
    assert _title_words("ABCD1234", glyphs[:-1]) is None
    assert _title_words("ABCD1234", glyphs[:-2] + [(112, 0, 34, 20)]) == "ABC D12 34"


def test_metric_split_requires_one_arrow_and_exact_digit_count():
    pytest.importorskip("cv2")
    from services.cad_symbols import _metric_text

    chars = [(x, 10, 25, "") for x in (5, 34, 61, 75)]
    arrow = (92, 24, 25, "↧")
    digits = [(123, 10, 25, ""), (148, 10, 25, "")]
    assert _metric_text("2 x M37.5", chars + [arrow] + digits) == "2 x M3 ↧7.5"
    assert _metric_text("2 x M37.5", chars + digits) == "2 x M37.5"
    assert _metric_text("M37.5", chars[2:] + digits) is None
    assert _metric_text("2 x M37.5", chars + [arrow, arrow] + digits) is None
    assert _metric_text("2 x M37.5", chars[:-1] + [arrow] + digits) is None
    assert _metric_text("M4完全贯穿", chars[-2:] + [arrow] + digits) == "M4 ↧完全贯穿"
    assert _metric_text("M4完全贯穿", chars[-2:] + digits) == "M4 完全贯穿"
    assert _metric_text("M5-6H √12", chars + [arrow] + digits) == "M5 - 6H ↧12"
    result = parse_document([block("thread", "3 x M4 ↧完全贯穿", 280, 180)], image_meta=CANVAS)
    assert result["engineering_items"][0]["raw_text"] == "3 x M4 ↧完全贯穿"
    assert result["engineering_items"][0]["quantity"] == 3


def test_spanish_quantity_and_qualifier_are_not_independent_sizes():
    doc = parse_document([
        block("a", "Ø8,5 Cant. 2 (pasante)", 150, 120), block("b", "M6 Cant. 4", 219, 207),
        block("c", "5 X 45° (Tip.)", 130, 350), block("d", "R1 (Típ.)", 146, 530),
        block("e", "Cant. 6", 134, 632), block("f", "Ø4 pasa cables", 650, 182),
    ], image_meta=CANVAS)
    assert [(r["raw_text"], r["quantity"]) for r in doc["engineering_items"]] == [
        ("Ø8,5 Cant. 2 (pasante)", 2), ("M6 Cant. 4", 4), ("5×45° (Tip.)", None),
        ("R1 (Típ.)", None), ("Ø4 pasa cables", None),
    ]


def test_count_joins_only_unique_and_aligned_hole_labels():
    from services.hole_marks import callout_groups

    parts = {
        "top": ("insertoM5", (80, 60, 206, 96), 0.9),
        "bottom": ("Cant. 3", (80, 99, 205, 130), 0.9),
    }
    assert list(callout_groups(parts)) == [
        (["top", "bottom"], ("M5 Cant. 3", (80, 60, 206, 130), None))
    ]
    parts["side"] = ("M4", (89, 62, 145, 96), 0.9)
    assert not list(callout_groups(parts))


def test_q_alone_is_not_a_diameter_and_no_arrow_is_added_to_white_pixels():
    pytest.importorskip("cv2")
    import numpy as np
    from services.cad_symbols import callout, thread_callout

    gray = np.full((100, 350), 255, dtype=np.uint8)
    polygon = [{"x": x, "y": y} for x, y in ((10, 25), (225, 25), (225, 65), (10, 65))]
    assert not callout(gray, (10, 25, 225, 65), "Q5,6 Cant. 4")
    assert not thread_callout(gray, (10, 25, 225, 65), "M37.5", polygon)


def test_stacked_tolerance_recovers_only_an_aligned_printed_zero():
    pytest.importorskip("cv2")
    import numpy as np
    from services.stacked_dimensions import stacked

    def source(key, text, x, y, w):
        corners = [(x, y), (x + w, y), (x + w, y + 32), (x, y + 32)]
        return OCRBlock(text, x, y, w, 32, 0.95, key, text, [{"x": a, "y": b} for a, b in corners])

    gray = np.full((200, 310), 255, dtype=np.uint8)
    for x in (82, 94, 132):
        gray[88:108, x:x + 8] = 0
    size = source("main", "120", 78, 82, 68)
    upper = source("hi", "+0.05", 111, 50, 65)
    options = list(stacked(gray, [size, upper]))
    assert len(options) == 1
    assert options[0][0] == "12 +0.05/0"
    assert options[0][2] == (size, upper)
    assert not list(stacked(gray, [size]))
    assert not list(stacked(gray, [size, upper, source("dup", "+0.02", 113, 49, 63)]))
    assert not list(stacked(gray, [size, source("hi", "+0.05", 165, 50, 65)]))
    assert not list(stacked(gray, [source("short", "12", 78, 82, 68), upper]))
    assert not list(stacked(gray, [size, source("hi", "-0.05", 111, 50, 65)]))
    gray[88:108, 132:140] = 255
    gray[88:108, 106:114] = 0
    assert not list(stacked(gray, [size, upper]))

def test_dimension_declaration_and_through_all():
    result = parse_document([
        block("units", "Dimensions are in mm.", 70, 650),
        block("drill", "Ø3.20 THRU ALL", 120, 260),
        block("length", "57.00", 220, 130),
    ], image_meta=CANVAS)
    assert [(i["raw_text"], i["unit"]) for i in result["engineering_items"]] == [
        ("Ø3.20 THRU ALL", "mm"), ("57.00", "mm"),
    ]
    for line in ("Some dimensions are in mm.", "Dimensions are in mm / inch"):
        doc = parse_document([block("u", line, 100, 600), block("d", "Ø7", 200, 200)], image_meta=CANVAS)
        assert doc["engineering_items"][0]["unit"] is None


def test_author_and_revision_title_needs_both_anchors():
    blocks = [
        block("author", "Created by:", 755, 680), block("edit", "Last edited:", 910, 680),
        block("ratio", "SCALE: 2:1", 780, 780), block("sheet", "SHEET 1 OF 1", 960, 780),
        block("alloy", "7075 Aluminum", 610, 780), block("t", "Wheel Plate", 790, 637),
    ]
    result = parse_document(blocks, image_meta=CANVAS)
    assert result["title"] == "Wheel Plate"
    assert result["materials"] == ["7075 Aluminum"]
    missing = parse_document(blocks[1:], image_meta=CANVAS)
    assert not [f for f in missing["fields"] if f["type"] == "title"]
