"""B 侧工程解析与校核回归：覆盖 A 接管记录中的失败样例及新规则正反例。"""

from services.engineering import parse_engineering_items
from services.extractor import build_blocks, parse_document


def _run(*lines: str) -> dict:
    return parse_document(build_blocks(list(lines)), "case.png")


def _items(result: dict, item_type: str) -> list[dict]:
    return [item for item in result["engineering_items"] if item["type"] == item_type]


def _issues(result: dict, rule_id: str) -> list[dict]:
    return [issue for issue in result["issues"] if issue["rule_id"] == rule_id]


def test_fractional_dimensions_are_not_split_or_guessed():
    meta = [{"allow_bare_number": True}]
    for text, kind, value, count in (
        (".375", "linear", 0.375, None),
        ("30X .010", "linear", 0.01, 30),
        ("2X R.350", "radius", 0.35, 2),
        ('4X Ø.315 ("O" Drill) THRU', "diameter", 0.315, 4),
        ("Ø.191 (No. 11 Drill) THRU both", "diameter", 0.191, None),
        ("Ø.250THRU", "diameter", 0.25, None),
        ("Ø.730 sphere", "diameter", 0.73, None),
    ):
        item, = parse_engineering_items([text], meta)
        assert (item["type"], item["value"], item["quantity"]) == (kind, value, count)
        assert item["raw_text"] == text
    assert not parse_engineering_items([".375"])
    for text in ("Ø.05 A", "±.003", "+.025", "REV.125", "SCALE 1.5:1", "3D printed part"):
        assert not parse_engineering_items([text], meta), text


def test_unified_threads_do_not_become_metric_or_linear():
    for line, series, size in [('1/4"-20 UNC', "UNC", '1/4"-20'), ("10-32 UNF Thread", "UNF", "10-32")]:
        item, = parse_engineering_items([line], [{"allow_bare_number": True}])
        assert item["type"] == "thread" and item["value"] is None
        assert item["thread"] == {"series": series, "size": size}
        assert item["raw_text"] == line
    assert not any(i["type"] == "thread" for i in parse_engineering_items(["10-32"]))


def test_repeated_chamfer_does_not_split_into_length_and_angle():
    item, = parse_engineering_items(["4X 0.5 x 45°"], [{"allow_bare_number": True}])
    assert (item["type"], item["value"], item["quantity"]) == ("chamfer", 0.5, 4)
    assert all(i["type"] != "chamfer" for i in parse_engineering_items(["Ø8 × 45°"]))


def test_title_scale_takes_precedence_over_detail_scale():
    from services.extractor import _scan_fields

    blocks = [{"block_id": str(i), "text": text} for i, text in enumerate(
        ("SCALE 3:1", "SCALE 1.25:1", "SCALE 1:1.5", "SCALE 1.75")
    )]
    fields = _scan_fields(blocks, {"0": "view", "1": "title", "2": "title", "3": "title"}, {"title"})
    assert [f["value"] for f in fields] == ["1.25:1", "1:1.5", "1.75"]


def test_quantity_and_diameter_are_kept():
    result = _run("尺寸：4-Φ10")
    items = _items(result, "diameter")

    assert len(items) == 1
    assert items[0]["quantity"] == 4
    assert items[0]["value"] == 10.0
    assert items[0]["raw_text"] == "4-Ø10"
    assert "4-Ø10" in result["dimensions"]
    # 数量前缀不能作为独立尺寸再次计入。
    assert _items(result, "linear") == []


def test_asymmetric_tolerance_is_split():
    result = _run("尺寸：Φ50 +0.02/-0.01")
    item = _items(result, "diameter")[0]

    assert item["value"] == 50.0
    assert item["tolerance"]["upper"] == 0.02
    assert item["tolerance"]["lower"] == -0.01
    assert item["tolerance"]["kind"] == "deviation"


def test_thread_keeps_pitch_and_accuracy_class():
    result = _run("尺寸：M8×1.25-6H")
    item = _items(result, "thread")[0]

    assert item["thread"]["nominal_diameter"] == 8.0
    assert item["thread"]["pitch"] == 1.25
    assert item["thread"]["tolerance_class"] == "6H"
    # 螺纹的 M8 不能被当成配合代号。
    assert item["fit_code"] is None


def test_roughness_and_chamfer_are_not_dimensions():
    result = _run("尺寸：Ra3.2，C2")

    assert _items(result, "roughness")[0]["value"] == 3.2
    assert _items(result, "chamfer")[0]["value"] == 2.0
    assert result["dimensions"] == []


def test_fit_code_is_recognized():
    result = _run("尺寸：Φ20 H7/h6")
    item = _items(result, "diameter")[0]

    assert item["value"] == 20.0
    assert item["fit_code"] == "H7/h6"
    # 未接入标准公差表时不推算偏差。
    assert item["tolerance"] is None


def test_material_is_not_part_number():
    result = _run("材料：SUS304", "图号：DWG-2024-001-A", "SUS304")

    assert result["materials"] == ["SUS304"]
    assert "SUS304" not in result["part_numbers"]
    assert "DWG-2024-001-A" in result["part_numbers"]


def test_title_ignores_engineering_marks():
    result = _run("Ra3.2", "C1", "尺寸：Ø20")

    assert result["title"] == "case"
    assert _issues(result, "required_field_missing")


def test_title_is_taken_from_label():
    result = _run("图纸名称：传动轴组件", "材料：45钢")

    assert result["title"] == "传动轴组件"


def test_field_sources_are_bound_to_split_blocks():
    blocks = [
        {
            "text": "图纸名称",
            "left": 100,
            "top": 60,
            "width": 70,
            "height": 20,
            "confidence": 0.99,
        },
        {
            "text": "传动轴组件",
            "left": 220,
            "top": 60,
            "width": 100,
            "height": 20,
            "confidence": 0.98,
        },
        {
            "text": "材料",
            "left": 100,
            "top": 100,
            "width": 40,
            "height": 20,
            "confidence": 0.97,
        },
        {
            "text": "45钢",
            "left": 200,
            "top": 101,
            "width": 60,
            "height": 20,
            "confidence": 0.96,
        },
        {
            "text": "45",
            "left": 300,
            "top": 101,
            "width": 20,
            "height": 20,
            "confidence": 0.95,
        },
    ]
    result = parse_document(blocks, "split.png")
    by_type = {field["type"]: field for field in result["fields"]}

    assert by_type["title"]["value"] == "传动轴组件"
    assert by_type["title"]["source_block_ids"] == ["b001", "b002"]
    assert by_type["title"]["type_label"] == "名称"
    # 只关联最近同排列，不把更右侧的其它列当作材料值。
    assert by_type["material"]["value"] == "45钢"
    assert by_type["material"]["source_block_ids"] == ["b003", "b004"]
    assert by_type["material"]["value_origin"] == "ocr_adjacent_block"
    assert by_type["material"]["review_status"] == "needs_review"


def test_reversed_tolerance_is_flagged_as_suspected():
    result = _run("尺寸：Φ50 -0.01/+0.02")

    assert _issues(result, "value_suspected")


def test_incomplete_tolerance_is_flagged_not_guessed():
    result = _run("尺寸：120±", "尺寸：Φ50 +0.02/")

    incomplete = _issues(result, "incomplete_expression")
    assert len(incomplete) == 2
    assert {item["raw_text"] for item in result["engineering_items"]} == {"120±", "Ø50 +0.02/"}


def test_required_fields_missing_are_reported():
    result = _run("尺寸：Ø20")

    missing = _issues(result, "required_field_missing")
    assert len(missing) == 3
    assert result["completeness"]["ratio"] == 0.0
    assert result["completeness"]["denominator"] == 3


def test_low_confidence_is_reported():
    blocks = [
        {
            "text": "材料：45钢",
            "left": 10,
            "top": 10,
            "width": 100,
            "height": 20,
            "confidence": 0.55,
        }
    ]
    result = parse_document(blocks, "low.png")

    assert _issues(result, "low_confidence")
    assert result["fields"][0]["ocr_confidence"] == 0.55


def test_missing_confidence_never_defaults_to_high_score():
    blocks = [{"text": "材料：45钢", "left": 10, "top": 10, "width": 100, "height": 20}]
    result = parse_document(blocks, "noconf.png")

    assert result["fields"][0]["ocr_confidence"] is None
    assert _issues(result, "confidence_missing")


def test_item_without_source_is_marked_needs_review():
    items = parse_engineering_items(["尺寸：4-Φ10"], [{}])

    assert items[0]["source_block_ids"] == []
    assert items[0]["review_status"] == "needs_review"


# ---------- 对抗审计补充：真实图纸常见写法 ----------

def test_linear_deviation_without_diameter_is_kept():
    result = _run("50 +0.02/-0.01")
    item = _items(result, "linear")[0]

    assert item["value"] == 50.0
    assert item["tolerance"]["kind"] == "deviation"
    assert item["tolerance"]["upper"] == 0.02
    assert item["tolerance"]["lower"] == -0.01
    assert item["raw_text"] == "50 +0.02/-0.01"


def test_stacked_deviation_without_slash_is_kept():
    item = _items(_run("Ø50 +0.02 -0.01"), "diameter")[0]

    assert item["tolerance"]["upper"] == 0.02
    assert item["tolerance"]["lower"] == -0.01


def test_deviation_inside_parentheses_is_kept():
    item = _items(_run("Ø50 H7(+0.025/0)"), "diameter")[0]

    assert item["fit_code"] == "H7"
    assert item["tolerance"]["upper"] == 0.025
    assert item["tolerance"]["lower"] == 0.0


def test_c_fit_codes_are_not_chamfers():
    for text, expected in (("Ø50 C11", "C11"), ("Ø50 CD10", "CD10"), ("Ø50 X7", "X7")):
        result = _run(text)
        item = _items(result, "diameter")[0]

        assert item["fit_code"] == expected, text
        assert _items(result, "chamfer") == [], text
        assert item["raw_text"] == text


def test_it_grade_is_not_a_fit_code():
    result = _run("Ø50 IT7")
    item = _items(result, "diameter")[0]

    assert item["fit_code"] is None
    assert item["tolerance_grade"] == "IT7"
    assert _issues(result, "fit_code_invalid") == []


def test_thread_suffix_variants_do_not_leave_extra_dimensions():
    for text in ("M8×1.25 6H", "M8×1.25-6H/6g", "M8×1.25-4H5H", "M8×1.25LH-6g"):
        result = _run(text)
        thread = _items(result, "thread")[0]

        assert thread["raw_text"] == text
        assert _items(result, "linear") == [], text
        assert result["dimensions"] == [text], text


def test_pipe_threads_are_preserved_not_split():
    result = _run("G1/2", "NPT 1/2", "Rc1/2")
    threads = _items(result, "thread")

    assert [thread["raw_text"] for thread in threads] == ["G1/2", "NPT 1/2", "Rc1/2"]
    assert {thread["thread"]["kind"] for thread in threads} == {"pipe"}
    assert _items(result, "linear") == []


def test_roughness_kind_matches_contract_lowercase():
    assert _items(_run("Ra3.2"), "roughness")[0]["roughness"]["kind"] == "ra"
    assert _items(_run("Rz6.3"), "roughness")[0]["roughness"]["kind"] == "rz"
    assert _items(_run("Rmax6.3"), "roughness")[0]["roughness"]["kind"] == "rmax"


def test_common_gdt_symbols_are_reported():
    result = _run("⌖0.02 A", "⊥0.05 B", "◎0.03 C", "○0.01")

    matched = _issues(result, "gdt_unparsed")
    assert len(matched) == 1
    assert "4 处" in matched[0]["message"]
    assert "⊥" in matched[0]["message"]


# ---------- 直径符号与原文保真（2026-11-02） ----------


def test_diameter_sign_u2300_is_normalized():
    """⌀（U+2300）与 Ø（U+00D8）同义：漏掉会让符号在原文里丢失。"""

    items = _items(_run("⌀3 ±0.05"), "diameter")
    assert items[0]["raw_text"] == "Ø3 ±0.05"

    items = _items(_run("⌀3"), "diameter")
    assert items[0]["raw_text"] == "Ø3"


def test_trailing_markers_stay_in_raw_text():
    """深度、通孔、沉孔、配合代号是图上真实内容，raw_text 不能截断。"""

    assert _items(_run("⌀3 ±0.05 ↧10"), "diameter")[0]["raw_text"] == "Ø3 ±0.05 ↧10"
    assert _items(_run("⌀3 THRU"), "diameter")[0]["raw_text"] == "Ø3 THRU"
    assert _items(_run("Ø50 H7/h6"), "diameter")[0]["raw_text"] == "Ø50 H7/h6"
    assert _items(_run("⌀4 ↧6 ⌴⌀6.5 ↧4"), "diameter")[0]["raw_text"] == "Ø4 ↧6"


def test_distribution_marker_keeps_its_value():
    """分布标记后面的数值是图上写出的值，raw_text 不能把它截掉。

    raw_text 是评测的比对基准：「5×Ø8 PCD 100」被截成「5×Ø8 PCD」之后，
    分布圆直径 100 就不在基准里了，真值与预测会因此对不上。
    """

    assert _items(_run("5×Ø8 PCD 100"), "diameter")[0]["raw_text"] == "5×Ø8 PCD 100"
    assert _items(_run("4×⌀6.6 EQ 60"), "diameter")[0]["raw_text"] == "4×Ø6.6 EQ 60"


def test_trapezoidal_thread_is_not_a_linear_dimension():
    """梯形螺纹按 GB/T 5796 写 Tr16×4，不能当成线性尺寸丢掉 Tr 前缀。"""

    item = _items(_run("Tr16×4"), "thread")[0]
    assert item["raw_text"] == "Tr16×4"
    assert item["thread"]["nominal_diameter"] == 16.0
    assert item["thread"]["pitch"] == 4.0
    assert item["thread"]["kind"] == "trapezoidal"
    assert item["thread"]["series"] == "TR"
    # 梯形螺纹不能同时被当成线性尺寸重复计入。
    assert _items(_run("Tr16×4"), "linear") == []
    # 普通公制螺纹仍是 metric，不能被梯形分支影响。
    metric = _items(_run("M8×1.25"), "thread")[0]
    assert metric["thread"]["kind"] == "metric"
    assert metric["thread"]["series"] == "M"
    # 没有螺纹前缀的「16×4」是普通尺寸，不得误判成螺纹。
    assert _items(_run("16×4"), "thread") == []


def test_gdt_frame_is_not_reported_as_a_diameter():
    """形位公差帧 ⌀0.05 A 是公差带要求，不是零件直径，不能产出尺寸条目。

    机械校核会用 gdt_unparsed 显式声明「形位公差未校核」，
    解析层再补一个直径 0.05 的条目只会制造假阳性。
    """

    assert _items(_run("⌀0.05 A"), "diameter") == []
    assert _items(_run("⌀0.05 A"), "linear") == []
    assert _items(_run("⌀0.05 |A|B"), "diameter") == []
    assert _items(_run("⌀0.05 A-B"), "diameter") == []
    # 真实小直径不能被误伤。
    assert _items(_run("⌀0.05"), "diameter")[0]["value"] == 0.05
    # 真实尺寸后面跟字母也不是公差帧。
    assert _items(_run("⌀10 A"), "diameter")[0]["value"] == 10.0
    assert _items(_run("⌀12 h7"), "diameter")[0]["value"] == 12.0


def test_angle_tolerance_keeps_its_degree_symbol():
    """角度公差尾部单位符号是图上写出的内容，raw_text 不能截掉。

    「30°±0.5°」截成「30°±0.5」后，看不出公差也是角度。
    """

    assert _items(_run("30°±0.5°"), "angle")[0]["raw_text"] == "30°±0.5°"
    # 图上没写尾部 ° 时不补猜。
    assert _items(_run("30°±0.5"), "angle")[0]["raw_text"] == "30°±0.5"


def test_identifier_numbers_are_not_treated_as_dimensions():
    """图号/件号里的数字段不是尺寸。"""

    assert _items(_run("DWG-001"), "linear") == []
    assert _items(_run("JX-2024-001"), "linear") == []
    assert _items(_run("图号:DWG-001"), "linear") == []


def test_deviation_written_with_hyphen_is_not_blocked():
    """“10-0.05” 这样的偏差写法仍要能拆出尺寸。"""

    items = _items(_run("10-0.05"), "linear")
    assert items and items[0]["raw_text"] == "10"


def test_bare_number_needs_context_or_explicit_allowance():
    """裸数字默认不当尺寸；显式放行（视图区）才产出。"""

    assert _items(_run("25"), "linear") == []

    items = parse_engineering_items(
        ["25"], [{"block_ids": ["b001"], "allow_bare_number": True}]
    )
    assert items[0]["raw_text"] == "25"
def test_thread_engagement_group_is_parsed():
    cases = {
        "M10-6H-S": ("6H", "S", None),
        "M10×1.5-6H-S": ("6H", "S", None),
        "M8-6H-L": ("6H", "L", None),
        "M12-6g-N-LH": ("6g", "N", "LH"),
        "M10-6H-LH": ("6H", None, "LH"),
    }
    for text, (tolerance_class, engagement, hand) in cases.items():
        result = _run(text)
        thread = _items(result, "thread")[0]

        assert thread["raw_text"] == text, text
        assert thread["thread"]["tolerance_class"] == tolerance_class, text
        assert thread["thread"]["engagement"] == engagement, text
        assert thread["thread"]["hand"] == hand, text
        assert _items(result, "linear") == [], text
        assert result["dimensions"] == [text], text


def test_engagement_letter_is_not_stolen_from_length_label():
    # “L=20” 是长度标注，不能被当成旋合长度 L。
    thread = _items(_run("M8-6H L=20"), "thread")[0]

    assert thread["thread"]["engagement"] is None
    assert thread["raw_text"] == "M8-6H"



def test_decimal_comma_is_parsed_as_decimal_point():
    """ISO 图纸常用小数逗号（22,5），不能截成 22。

    raw_text 保留图上原样（逗号），数值按小数点解析；
    评分比对时再由 normalize_value 统一，真值写逗号、预测写点也能匹配。
    """

    radius = _items(_run("R1,5"), "radius")[0]
    assert radius["value"] == 1.5
    assert radius["raw_text"] == "R1,5"

    chamfer = _items(_run("C0,5"), "chamfer")[0]
    assert chamfer["value"] == 0.5

    diameter = _items(_run("⌀4,5"), "diameter")[0]
    assert diameter["value"] == 4.5
    assert diameter["raw_text"] == "Ø4,5"

    thread = _items(_run("M8×1,25-6H"), "thread")[0]
    assert thread["thread"]["pitch"] == 1.25
    assert thread["thread"]["tolerance_class"] == "6H"

    tolerance = _items(_run("⌀3 ±0,05 ↧10"), "diameter")[0]
    assert tolerance["tolerance"]["upper"] == 0.05
    assert tolerance["raw_text"] == "Ø3 ±0,05 ↧10"


def test_decimal_comma_bare_number_in_drawing_area():
    result = parse_engineering_items(["22,5"], [{"allow_bare_number": True}])

    assert result[0]["type"] == "linear"
    assert result[0]["value"] == 22.5
    assert result[0]["raw_text"] == "22,5"


def test_quantity_prefix_accepts_letter_x():
    """`2X R5`、`4X C0.5` 的 X 是数量乘号，不能把数量丢掉。"""

    radius = _items(_run("2X R5"), "radius")[0]
    assert radius["quantity"] == 2
    assert radius["raw_text"] == "2X R5"

    chamfer = _items(_run("4X C0.5"), "chamfer")[0]
    assert chamfer["quantity"] == 4
    assert chamfer["raw_text"] == "4X C0.5"

    thread = _items(_run("2X M8"), "thread")[0]
    assert thread["quantity"] == 2

    # 没有数量语义的普通尺寸不能被误加数量。
    assert _items(_run("16×4"), "thread") == []


def test_cone_angle_is_not_swallowed_as_diameter_extra_value():
    """`⌵⌀12 × 82°` 的 82 是锥角，不是第二个直径值。

    乘号后的数值如果紧跟 `°`，是角度而不是直径附加值；吞掉它会让角度整条丢失，
    还会把 `82` 截成 `8`。`Ø32×120` 这类没有 ° 的第二段仍按 extra_values 保留。
    """

    items = parse_engineering_items(["⌵⌀12 X 82°"])
    types = [(item["type"], item["raw_text"]) for item in items]

    assert ("diameter", "Ø12") in types
    assert ("angle", "82°") in types

    plain = parse_engineering_items(["Ø32×120"])[0]
    assert plain["value"] == 32.0
    assert plain["extra_values"] == [120.0]


# ---------- 数量前缀紧贴主体字母：不能把主体吃掉 ----------

def test_quantity_prefix_glued_to_subject_keeps_subject():
    """`3xR5`、`8xM6`、`4xC2` 里的 x 是数量乘号，主体不能被丢掉。

    主体模式的 (?<![A-Za-z]) 保护本意是防止把单词里的 R/M/C 当标注开头；
    但它同时会挡住紧贴的 x，让整条标注在技术区直接消失、在视图区退化成
    「3」和「5」两个假条目。这里锁定两件事：主体仍在、数量仍在、原文完整。
    """

    radius = parse_engineering_items(["3xR5"])[0]
    assert radius["type"] == "radius"
    assert radius["quantity"] == 3
    assert radius["raw_text"] == "3xR5"

    thread = parse_engineering_items(["8xM6"])[0]
    assert thread["type"] == "thread"
    assert thread["quantity"] == 8

    chamfer = parse_engineering_items(["4xC2"])[0]
    assert chamfer["type"] == "chamfer"
    assert chamfer["quantity"] == 4


def test_glued_quantity_does_not_produce_bare_numbers_in_drawing_area():
    """同一写法在视图区必须产出同一条主体，而不是两个裸数字。"""

    items = parse_engineering_items(["3xR5"], [{"allow_bare_number": True}])

    assert [(item["type"], item["raw_text"]) for item in items] == [("radius", "3xR5")]


def test_fit_code_is_not_turned_into_multiplication():
    """`50 X7` 是配合代号，X 后面没有空格，不能被当成乘号。"""

    result = _run("配合：Ø50 X7")
    diameters = _items(result, "diameter")

    assert diameters[0]["fit_code"] == "X7"


# ---------- 大写 X 两侧带空格：按乘号处理 ----------

def test_uppercase_x_with_spaces_behaves_like_multiplication():
    """`Ø32 X 120` 与 `Ø32X120` 必须同解，否则同一张图换空格就换个结果。"""

    spaced = parse_engineering_items(["Ø32 X 120"])[0]
    tight = parse_engineering_items(["Ø32X120"])[0]

    assert spaced["type"] == tight["type"] == "diameter"
    assert spaced["value"] == tight["value"] == 32.0
    assert spaced["extra_values"] == tight["extra_values"] == [120.0]


def test_uppercase_x_with_spaces_keeps_multi_dimension_together():
    """`30 X 40 X 4 DEEP` 是一个槽的多维标注，不能拆成三个裸数字。"""

    items = parse_engineering_items(["30 X 40 X 4 DEEP"], [{"allow_bare_number": True}])

    assert len(items) == 1
    assert items[0]["value"] == 30.0
    assert items[0]["extra_values"] == [40.0, 4.0]
