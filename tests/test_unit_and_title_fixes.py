"""2026.12 规则修复单元测试与负例回归（真实图纸暴露的标题栏/单位/假阳性）。"""

from __future__ import annotations

from services.engineering import parse_engineering_items
from services.extractor import parse_document

CANVAS_META = {"image_width": 2400, "image_height": 1755}


def _block(
    block_id: str,
    text: str,
    left: float,
    top: float,
    width: float = 100.0,
    height: float = 28.0,
    confidence: float = 0.99,
) -> dict:
    return {
        "block_id": block_id,
        "text": text,
        "left": left,
        "top": top,
        "width": width,
        "height": height,
        "confidence": confidence,
    }


def _sample_title_blocks() -> list[dict]:
    return [
        _block("b01", "TOLERANCES", 1170, 1521, 140, 28),
        _block("b02", "MM", 1252, 1554, 48, 24),
        _block("b03", "ANGLE±2.0", 1170, 1650, 140, 26),
        _block("b04", "Part Numer", 1376, 1609, 148, 28),
        # 真实版式中值相对标签向右缩进 107px（> 60px）且存在水平重叠
        _block("b05", "MGAALU-001001", 1483, 1641, 219, 28),
        _block("b06", "Drawn", 1760, 1520, 90, 26),
        _block("b07", "Approved", 1920, 1520, 120, 26),
        _block("b08", "Rev.", 2120, 1520, 60, 26),
        _block("b09", "Scale", 1780, 1609, 75, 26),
        _block("b10", "1:3", 1800, 1641, 50, 24),
        _block("b11", "MM", 2051, 1674, 48, 24),
        _block("b12", "Sheet", 2140, 1609, 75, 26),
        _block("b13", "1/1", 2150, 1641, 45, 24),
        _block("b14", "Date 09/11/20", 1780, 1674, 150, 24),
    ]


def test_title_block_captures_part_numer_and_indented_value():
    blocks = [
        *_sample_title_blocks(),
        # 与 Part Numer 同行但位于远右侧别栏，不应抢走下方真实值
        _block("b15", "REV-A", 2050, 1609, 70, 26),
        _block("b16", "174", 700, 260, 52, 28),
    ]

    result = parse_document(blocks, image_meta=CANVAS_META, coordinate_space="original_pixels")

    title_regions = [region for region in result["regions"] if region["type"] == "title_block"]
    assert len(title_regions) == 1
    title_block_ids = set(title_regions[0]["block_ids"])
    assert {"b01", "b02", "b04", "b05", "b09", "b10", "b11", "b12", "b13"}.issubset(
        title_block_ids
    )

    fields = {field["type"]: field for field in result["fields"]}
    assert fields["part_number"]["value"] == "MGAALU-001001"
    assert fields["part_number"]["review_status"] == "unreviewed"
    assert fields["scale"]["value"] == "1:3"
    assert "MGAALU-001001" in result["part_numbers"]


def test_fractions_inside_title_do_not_produce_dimensions():
    title = "3/8 x .23 - 1/4 ID Bushing"
    blocks = _sample_title_blocks() + [
        _block("b15", "TITLE", 1800, 1550),
        _block("b16", title, 1910, 1550, 280),
    ]
    result = parse_document(blocks, image_meta=CANVAS_META)
    assert any(f["type"] == "title" and f["value"] == title for f in result["fields"])
    assert result["engineering_items"] == []


def test_default_unit_propagation_and_conflict_guard():
    blocks_with_mm = [
        *_sample_title_blocks(),
        _block("d01", "174", 700, 260, 52, 28),
        _block("d02", "Ø19.5", 350, 580, 90, 28),
        _block("d03", "R5", 450, 620, 50, 26),
        _block("d04", "C2", 520, 620, 50, 26),
        _block("d05", "M6", 600, 620, 50, 26),
        _block("d06", "45°", 680, 620, 55, 26),
        _block("d07", "Ra3.2", 760, 620, 75, 26),
    ]
    result = parse_document(blocks_with_mm, image_meta=CANVAS_META, coordinate_space="original_pixels")
    by_text = {item["raw_text"]: item for item in result["engineering_items"]}

    for text in ("174", "Ø19.5", "R5", "C2", "M6"):
        assert by_text[text]["unit"] == "mm"
    assert by_text["45°"]["unit"] == "deg"
    assert by_text["Ra3.2"]["unit"] is None
    # 标题栏里的日期、比例、Sheet 1/1 与 ANGLE±2.0 不应变成尺寸条目
    assert set(by_text) == {"174", "Ø19.5", "R5", "C2", "M6", "45°", "Ra3.2"}

    # 出现冲突单位（MM 与 INCH 并存）时不猜测单位
    conflicting = [*blocks_with_mm, _block("u_conflict", "INCH", 2051, 1698, 60, 22)]
    conflict_result = parse_document(
        conflicting, image_meta=CANVAS_META, coordinate_space="original_pixels"
    )
    conflict_by_text = {item["raw_text"]: item for item in conflict_result["engineering_items"]}
    assert conflict_by_text["174"]["unit"] is None
    assert conflict_by_text["Ø19.5"]["unit"] is None

    # 没有任何单位声明时保持 unit=None
    plain_result = parse_document(
        [
            _block("p01", "Part Number", 1400, 1609, 140, 28),
            _block("p02", "Scale", 1780, 1609, 75, 26),
            _block("p03", "1:1", 1800, 1641, 50, 24),
            _block("p04", "174", 700, 260, 52, 28),
        ],
        image_meta=CANVAS_META,
        coordinate_space="original_pixels",
    )
    assert plain_result["engineering_items"][0]["unit"] is None


def test_border_ticks_and_auxiliary_tables_suppressed_without_hurting_view_dims():
    blocks = [
        *_sample_title_blocks(),
        # 外框分度带刻度 1..8 / 边号
        _block("z_top1", "1", 280, 22, 22, 24),
        _block("z_top8", "8", 2100, 25, 22, 24),
        _block("z_bot4", "4", 1100, 1705, 22, 24),
        _block("z_bot7", "7", 1900, 1705, 22, 24),
        _block("z_left", "3", 25, 860, 22, 24),
        _block("z_right", "2", 2350, 860, 22, 24),
        # 左上角 Bend Table
        _block("bt_title", "Bend Table", 180, 70, 140, 26),
        _block("bt_h1", "Bend", 75, 108, 70, 24),
        _block("bt_h2", "Direction", 165, 108, 100, 24),
        _block("bt_h3", "Angle", 285, 108, 75, 24),
        _block("bt_h4", "Inner Radius", 380, 108, 130, 24),
        _block("bt_r1_1", "1", 90, 142, 24, 22),
        _block("bt_r1_2", "Down", 175, 142, 65, 22),
        _block("bt_r1_3", "90.00", 285, 142, 65, 22),
        _block("bt_r1_4", "1.60", 405, 142, 55, 22),
        _block("bt_r2_3", "90.00°", 285, 176, 75, 22),
        # 右上角 Revision History
        _block("rh_title", "Revision History", 1820, 70, 190, 26),
        _block("rh_h1", "Rev.", 1650, 108, 60, 24),
        _block("rh_h2", "Description", 1760, 108, 130, 24),
        _block("rh_h3", "Date", 1960, 108, 65, 24),
        _block("rh_r1_1", "1", 1660, 142, 24, 22),
        _block("rh_r1_3", "09/11/20", 1955, 142, 100, 22),
        # 视图区内真实尺寸不能被误杀（含折弯表下方 44px 外的真实尺寸 10.2）
        _block("bt_after_gap", "10.2", 124, 248, 56, 28),
        _block("v01", "174", 720, 260, 52, 28),
        _block("v02", "477", 1020, 845, 52, 28),
        _block("v03", "Ø19.5", 350, 580, 90, 28),
    ]

    result = parse_document(blocks, image_meta=CANVAS_META, coordinate_space="original_pixels")
    texts = [item["raw_text"] for item in result["engineering_items"]]
    assert texts == ["10.2", "174", "477", "Ø19.5"]
    # 标题栏底端外的分区刻度 7 不能并入 title_block
    title_ids = set(
        next(region["block_ids"] for region in result["regions"] if region["type"] == "title_block")
    )
    assert "z_bot7" not in title_ids


def test_dates_and_general_tol_prefix_do_not_break_real_tolerances():
    items = parse_engineering_items(
        [
            "Date 09/11/20",
            "2026-12-07",
            "ANGLE±2.0",
            "Ø50 +0.02/-0.01",
            "120±0.1",
            "±0.05",
        ],
        [{"allow_bare_number": False}] * 6,
    )
    raw_texts = [item["raw_text"] for item in items]
    assert raw_texts == ["Ø50 +0.02/-0.01", "120±0.1", "0.05"]
    assert items[0]["type"] == "diameter"
    assert items[0]["tolerance"] == {
        "kind": "deviation",
        "upper": 0.02,
        "lower": -0.01,
        "raw_text": "+0.02/-0.01",
    }
    assert items[1]["type"] == "linear"
    assert items[1]["tolerance"] == {
        "kind": "symmetric",
        "upper": 0.1,
        "lower": -0.1,
        "raw_text": "±0.1",
    }


def test_quantity_linear_dash_pitch_leading_dot_tol_and_zero_noise():
    items = parse_engineering_items(
        [
            "3X 179.0",
            "80×60",
            "50 X7",
            "9X M3-0.5",
            "M10-6H-S",
            "1.6 ±.8",
            "Ø50 +.02/-.01",
            "system76",
            "system7o",
            "logo_1.png",
            "0",
            "0000",
            "03",
            "0.5",
        ],
        [{"allow_bare_number": True}] * 14,
    )
    assert [(item["type"], item["raw_text"]) for item in items] == [
        ("linear", "3X 179.0"),
        ("linear", "80×60"),
        ("linear", "50 X7"),
        ("thread", "9X M3-0.5"),
        ("thread", "M10-6H-S"),
        ("linear", "1.6 ±.8"),
        ("diameter", "Ø50 +.02/-.01"),
        ("linear", "0.5"),
    ]
    assert items[0]["quantity"] == 3 and items[0]["value"] == 179.0
    assert items[1]["quantity"] is None and items[1]["value"] == 80.0 and items[1]["extra_values"] == [60.0]
    assert items[2]["fit_code"] == "X7"
    assert items[3]["quantity"] == 9 and items[3]["thread"]["pitch"] == 0.5
    assert items[4]["thread"]["pitch"] is None and items[4]["thread"]["tolerance_class"] == "6H"
    assert items[5]["tolerance"] == {"kind": "symmetric", "upper": 0.8, "lower": -0.8, "raw_text": "±.8"}
    assert items[6]["tolerance"] == {"kind": "deviation", "upper": 0.02, "lower": -0.01, "raw_text": "+.02/-.01"}


def test_detected_title_block_frees_drawing_area_dims_above_title_box():
    blocks_with_title = [
        *_sample_title_blocks(),
        # 原 0.45/0.60 先验曾误拦位于真实标题栏（top>=1520）上方视图区的尺寸
        _block("d_mid", "15.0", 1258, 1102, 60, 34),
        _block("d_qty", "5X 37.7", 1909, 1288, 99, 30),
    ]
    result = parse_document(blocks_with_title, image_meta=CANVAS_META, coordinate_space="original_pixels")
    by_text = {item["raw_text"]: item for item in result["engineering_items"]}
    assert by_text["15.0"]["unit"] == "mm"
    assert by_text["5X 37.7"]["quantity"] == 5
    assert by_text["5X 37.7"]["value"] == 37.7
    assert by_text["5X 37.7"]["unit"] == "mm"

    # 若标题栏标签漏检（未定位出 title_block），保守右下角兜底护栏仍必须拦截
    fallback_result = parse_document(
        [_block("d_mid", "15.0", 1258, 1102, 60, 34)],
        image_meta=CANVAS_META,
        coordinate_space="original_pixels",
    )
    assert fallback_result["engineering_items"] == []


DUAL_UNIT_LINES = (
    "UNITS: MM / INCH",
    "UNITS: INCH / MM",
    "UNITS: MM/INCH",
    "UNITS: MM OR INCH",
    "UNITS: MM AND INCH",
    "UNITS: MM / IN",
    "UNITS: MM // INCH",
    "UNITS: MM | INCH",
    "UNITS: MM + INCH",
    "UNITS: MM-INCH",
    "UNITS: MM | IN | INCH",
    "UNITS: MM / IN.",
    # 单位被括号包起来时，斜杠后的第二个单位也要采集
    "UNITS IN (MM) / (INCH)",
    "UNITS IN [INCH] / [MM]",
    "UNITS IN (MM) / (IN)",
    "UNITS: (MM)/(INCH)",
    "UNITS: MILLIMETERS / INCHES",
    "单位：毫米 / 英寸",
    "ALL DIMENSIONS IN MM / INCH",
    "UNITS:MM、INCH",
)


def _title_blocks_with_unit_line(unit_text: str) -> list[dict]:
    """构造一个已定位标题栏，单位声明只用一块文本，避免其他 MM 来源掩盖冲突。"""

    return [
        _block("b01", "TOLERANCES", 1170, 1521, 140, 28),
        _block("b04", "Part Numer", 1376, 1609, 148, 28),
        _block("b05", "MGAALU-001001", 1483, 1641, 219, 28),
        _block("b09", "Scale", 1780, 1609, 75, 26),
        _block("b10", "1:3", 1800, 1641, 50, 24),
        _block("b12", "Sheet", 2140, 1609, 75, 26),
        _block("b13", "1/1", 2150, 1641, 45, 24),
        _block("u01", unit_text, 1170, 1554, 260, 24),
        _block("d01", "174", 700, 260, 52, 28),
        _block("d02", "Ø19.5", 350, 580, 90, 28),
    ]


def test_dual_unit_lines_keep_default_unit_unknown():
    """同一行并列 MM 与 INCH（两种顺序及常见分隔写法）时不推断默认单位。"""

    for unit_text in DUAL_UNIT_LINES:
        result = parse_document(
            _title_blocks_with_unit_line(unit_text),
            image_meta=CANVAS_META,
            coordinate_space="original_pixels",
        )
        units = {item["raw_text"]: item["unit"] for item in result["engineering_items"]}
        assert units == {"174": None, "Ø19.5": None}, unit_text


def test_parenthesized_dual_unit_lines_keep_unit_unknown():
    """括号包裹的并列单位不能把首个单位传播给无单位尺寸；单个括号单位仍要推断。"""

    for unit_text in ("UNITS IN (MM) / (INCH)", "UNITS IN [INCH] / [MM]"):
        result = parse_document(
            _title_blocks_with_unit_line(unit_text),
            image_meta=CANVAS_META,
            coordinate_space="original_pixels",
        )
        assert {item["unit"] for item in result["engineering_items"]} == {None}, unit_text

    single = parse_document(
        _title_blocks_with_unit_line("UNITS IN (MM)"),
        image_meta=CANVAS_META,
        coordinate_space="original_pixels",
    )
    assert {item["unit"] for item in single["engineering_items"]} == {"mm"}


def test_split_unit_label_and_dual_value_cell_conflict():
    """OCR 把「UNITS:」与「MM / INCH」拆成两块时，同样不能落成单单位。"""

    base = [
        _block("b01", "TOLERANCES", 1170, 1521, 140, 28),
        # 图上另一处单单位来源，只有并列单元格也被采集时才会形成冲突
        _block("b02", "MM", 1252, 1554, 48, 24),
        _block("b04", "Part Numer", 1376, 1609, 148, 28),
        _block("b05", "MGAALU-001001", 1483, 1641, 219, 28),
        _block("b09", "Scale", 1780, 1609, 75, 26),
        _block("b10", "1:3", 1800, 1641, 50, 24),
        _block("u00", "UNITS:", 1170, 1590, 70, 24),
        _block("d01", "174", 700, 260, 52, 28),
    ]
    for cell in ("MM / INCH", "INCH / MM", "英寸 / 毫米", "MM / IN", "IN"):
        result = parse_document(
            [*base, _block("u01", cell, 1252, 1590, 110, 24)],
            image_meta=CANVAS_META,
            coordinate_space="original_pixels",
        )
        units = {item["raw_text"]: item["unit"] for item in result["engineering_items"]}
        assert units == {"174": None}, cell

    single = parse_document(
        [*base, _block("u01", "MM", 1252, 1590, 48, 24)],
        image_meta=CANVAS_META,
        coordinate_space="original_pixels",
    )
    assert {item["unit"] for item in single["engineering_items"]} == {"mm"}


def test_split_units_in_label_pairs_with_value_cell():
    """标签块只写「UNITS IN」时单位在相邻单元格，不能把结尾的 IN 当英寸。"""

    base = [
        _block("b04", "Part Numer", 1376, 1609, 148, 28),
        _block("b05", "MGAALU-001001", 1483, 1641, 219, 28),
        _block("b09", "Scale", 1780, 1609, 75, 26),
        _block("b10", "1:3", 1800, 1641, 50, 24),
        _block("u00", "UNITS IN", 1170, 1590, 80, 24),
        _block("d01", "174", 700, 260, 52, 28),
    ]
    for cell, expected in {"MM": "mm", "INCH": "inch"}.items():
        result = parse_document(
            [*base, _block("u01", cell, 1260, 1590, 110, 24)],
            image_meta=CANVAS_META,
            coordinate_space="original_pixels",
        )
        assert {item["unit"] for item in result["engineering_items"]} == {expected}, cell

    dual = parse_document(
        [*base, _block("u01", "MM / INCH", 1260, 1590, 110, 24)],
        image_meta=CANVAS_META,
        coordinate_space="original_pixels",
    )
    assert {item["unit"] for item in dual["engineering_items"]} == {None}


def test_unit_preposition_in_is_not_inch():
    """「UNITS IN MM/INCH」里的 IN 是介词，不能当英寸；ISO 引用句保持未知。"""

    cases = {
        "UNITS IN MM": "mm",
        "UNITS IN INCH": "inch",
        "UNITS IN INCHES": "inch",
        "UNITS IN (MM)": "mm",
        "UNITS IN [INCH]": "inch",
        # 括号里的 IN 仍是英寸缩写
        "UNITS IN (IN)": "inch",
        "UNITS OF MEASURE IN MM": "mm",
        # 冒号后单独写 IN 仍是英寸缩写
        "UNITS: IN": "inch",
    }
    for unit_text, expected in cases.items():
        result = parse_document(
            _title_blocks_with_unit_line(unit_text),
            image_meta=CANVAS_META,
            coordinate_space="original_pixels",
        )
        units = {item["raw_text"]: item["unit"] for item in result["engineering_items"]}
        assert units == {"174": expected, "Ø19.5": expected}, unit_text

    # ISO 2768 是公差标准，介词 IN 后面不是单位，此时不猜单位
    for unit_text in (
        "UNITS IN ACCORDANCE WITH ISO 2768",
        "UNITS: IN ACCORDANCE WITH ISO 2768",
        "UNITS IN (ACCORDANCE WITH ISO 2768)",
        "UNITS: IN (SEE NOTE 3)",
        # 标识符 IN2 不是英寸缩写
        "UNITS: IN2",
    ):
        result = parse_document(
            _title_blocks_with_unit_line(unit_text),
            image_meta=CANVAS_META,
            coordinate_space="original_pixels",
        )
        assert {item["unit"] for item in result["engineering_items"]} == {None}, unit_text


def test_single_unit_and_unrelated_suffix_still_infer():
    """单单位声明仍要正常传播，分隔符后的非单位文本不能被当成第二种单位。"""

    cases = {
        "UNITS: MM": "mm",
        "UNITS: INCH": "inch",
        "UNITS: MILLIMETERS": "mm",
        "ALL DIMENSIONS IN MM": "mm",
        # 数值、孤立分隔符与并列表头都不是第二种单位
        "UNITS: MM 0.5": "mm",
        "UNITS: MM /": "mm",
        "TOLERANCES IN MM AND ANGLE ±2.0": "mm",
        # 裸 IN 只在行尾/分隔符前按英寸缩写处理，不能把单词 in 吃成单位
        "UNITS: MM, IN HOUSE": "mm",
        "UNITS: MM / IN ACCORDANCE": "mm",
        "UNITS: MM / IN.STAINLESS": "mm",
    }
    for unit_text, expected in cases.items():
        result = parse_document(
            _title_blocks_with_unit_line(unit_text),
            image_meta=CANVAS_META,
            coordinate_space="original_pixels",
        )
        units = {item["raw_text"]: item["unit"] for item in result["engineering_items"]}
        assert units == {"174": expected, "Ø19.5": expected}, unit_text
