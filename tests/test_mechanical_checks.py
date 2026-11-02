"""T09 公差/螺纹/粗糙度结构校核：正反例。

规则只判「标注写法能否成立」，不判设计合理性；标准表缺项时不触发。
"""

import pytest

from services.extractor import build_blocks, parse_document


def _rules(*lines: str) -> list[str]:
    result = parse_document(build_blocks(list(lines)), filename="t09.png")
    return [issue["rule_id"] for issue in result["issues"]]


def _items(*lines: str) -> list[dict]:
    return parse_document(build_blocks(list(lines)), filename="t09.png")["engineering_items"]


# ---------- 螺纹：螺距 ----------

def test_coarse_pitch_is_accepted():
    assert "thread_pitch_suspected" not in _rules("M10×1.5")


def test_fine_pitch_below_coarse_is_accepted():
    # 细牙必须小于粗牙，1.25 < 1.5 属于正常细牙。
    assert "thread_pitch_suspected" not in _rules("M10×1.25")


def test_pitch_larger_than_coarse_is_flagged():
    assert "thread_pitch_suspected" in _rules("M10×3")


def test_unknown_diameter_is_not_judged():
    # M100×2 是合法细牙；表里没有 M100，规则必须沉默，不能拿“5% 直径”这类猜测下界误报。
    assert "thread_pitch_suspected" not in _rules("M100×2")


def test_zero_pitch_is_flagged():
    assert "thread_pitch_suspected" in _rules("M10×0")


# ---------- 螺纹：公差带 ----------

def test_thread_class_within_range_is_accepted():
    assert "thread_class_suspected" not in _rules("M10×1.5-6H")


def test_thread_class_grade_out_of_range_is_flagged():
    assert "thread_class_suspected" in _rules("M10×1.5-12H")


def test_thread_class_letter_out_of_table_is_flagged():
    assert "thread_class_suspected" in _rules("M10×1.5-6Z")


def test_thread_without_class_is_not_flagged():
    assert "thread_class_suspected" not in _rules("M6")


# ---------- 粗糙度 ----------

def test_preferred_ra_is_accepted():
    assert "roughness_not_preferred" not in _rules("Ra3.2")


def test_non_preferred_ra_is_only_information():
    issues = parse_document(build_blocks(["Ra2.5"]), filename="t09.png")["issues"]
    matched = [issue for issue in issues if issue["rule_id"] == "roughness_not_preferred"]
    assert matched and matched[0]["severity"] == "info"


def test_ra_out_of_range_is_flagged():
    assert "roughness_out_of_range" in _rules("Ra150")


def test_rz_reasonable_value_is_accepted():
    assert "roughness_out_of_range" not in _rules("Rz6.3")


def test_rz_first_series_upper_bound_is_accepted():
    # GB/T 1031 Rz 第一系列上限 1600，不能再按 1000 误报。
    assert "roughness_out_of_range" not in _rules("Rz1600")


def test_rz_out_of_range_is_flagged():
    assert "roughness_out_of_range" in _rules("Rz1700")


# ---------- 配合代号与公差 ----------

def test_valid_fit_codes_are_accepted():
    assert "fit_code_invalid" not in _rules("Ø50 H7")
    assert "fit_code_invalid" not in _rules("Ø50 H7/g6")


@pytest.mark.parametrize("line", ["Ø50 Q7", "Ø50 H19"])
def test_invalid_fit_codes_are_flagged(line):
    assert "fit_code_invalid" in _rules(line)


def test_zero_symmetric_tolerance_is_flagged():
    assert "tolerance_zero" in _rules("Ø50±0")


def test_normal_deviation_is_not_flagged():
    rules = _rules("Ø50 +0.02/-0.01")
    assert "tolerance_zero" not in rules
    assert "value_suspected" not in rules


# ---------- 规则不该改坏已有结构 ----------

def test_findings_bind_item_and_blocks():
    result = parse_document(build_blocks(["M10×3"]), filename="t09.png")
    item = result["engineering_items"][0]
    issue = next(entry for entry in result["issues"] if entry["rule_id"] == "thread_pitch_suspected")
    assert issue["item_id"] == item["item_id"]
    assert issue["source_block_ids"] == item["source_block_ids"]
    assert issue["issue_id"]


def test_mechanical_rules_do_not_create_items():
    # 校核只读条目，不得反向修改解析结果。
    items = _items("M10×3", "Ra150", "Ø50 Q7")
    assert [item["type"] for item in items] == ["thread", "roughness", "diameter"]


# ---------- 未解析的形位公差要显式说出来 ----------

def test_gdt_symbols_are_reported_as_unparsed():
    issues = parse_document(build_blocks(["⌖0.02 A", "⏥0.05"]), filename="t09.png")["issues"]
    matched = [issue for issue in issues if issue["rule_id"] == "gdt_unparsed"]

    assert len(matched) == 1
    assert matched[0]["severity"] == "info"
    assert "2 处" in matched[0]["message"]
    assert "不能视为已校核" in matched[0]["message"]


def test_plain_drawing_has_no_gdt_issue():
    assert "gdt_unparsed" not in _rules("Ø10", "材料：45钢", "Ra3.2")


# ---------- 规则版本：规则变了必须递增，结构版本不动 ----------

def test_rule_version_is_stamped_on_result_and_issues():
    from services.extractor import SCHEMA_VERSION
    from services.validator import RULE_VERSION

    result = parse_document(build_blocks(["M10×3", "Ra150"]), filename="version.png")

    assert result["schema_version"] == SCHEMA_VERSION == "2026.10-b0.1"
    assert result["rule_version"] == RULE_VERSION == "2026.11-b0.5"
    assert result["issues"]
    assert {issue["rule_version"] for issue in result["issues"]} == {RULE_VERSION}
# ---------- 审计补充：常见写法不能误报 ----------

def test_thread_length_like_spec_is_info_not_needs_review():
    issues = [issue for issue in parse_document(
        build_blocks(["M8×20"]), filename="t09.png"
    )["issues"] if issue["rule_id"] == "thread_pitch_suspected"]

    assert len(issues) == 1
    assert issues[0]["severity"] == "info"
    assert "疑似长度" in issues[0]["message"]


def test_c_fit_code_is_not_invalid():
    assert "fit_code_invalid" not in _rules("Ø50 C11", "Ø50 CD10", "Ø50 X7")


def test_it_grade_is_not_a_fit_code_error():
    assert "fit_code_invalid" not in _rules("Ø50 IT7")


def test_combined_thread_class_is_accepted():
    assert "thread_class_suspected" not in _rules("M8×1.25-6H/6g", "M8×1.25-4H5H")


def test_thread_engagement_group_is_accepted():
    assert "thread_class_suspected" not in _rules("M10-6H-S", "M10×1.5-6H-S", "M8-6H-L")


def test_engagement_without_tolerance_class_is_flagged():
    issues = [issue for issue in parse_document(
        build_blocks(["M10-S"]), filename="t09.png"
    )["issues"] if issue["rule_id"] == "thread_class_suspected"]

    assert len(issues) == 1
    assert "缺少公差带" in issues[0]["message"]


def test_rmax_and_rmr_ranges_are_checked():
    # Rmax 与 Rz 同为最大轮廓高度，沿用同一上限；Rmr 是百分比。
    assert "roughness_out_of_range" not in _rules("Rmax6.3", "Rmr80")
    assert "roughness_out_of_range" in _rules("Rmax2000")
    assert "roughness_out_of_range" in _rules("Rmr120")
