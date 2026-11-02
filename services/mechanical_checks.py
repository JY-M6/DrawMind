"""公差、螺纹与粗糙度的结构校核（T09）。

只回答「这条标注的写法能不能成立」，不回答「设计是否合理」：

- 不推算标准公差数值，不判断配合性质、粗糙度要求或螺纹选型是否恰当；
- 标准表缺项时一律不触发（见 services/standards.py 的边界说明）；
- 命中只作为疑点交人工复核，不判为设计错误。

返回值是「待编号的问题描述」，由 services/validator.py 统一套用 issues 结构，
避免两处各自维护一份字段。
"""

from __future__ import annotations

import re
from typing import Any, Mapping

from services.standards import (
    COARSE_THREAD_PITCH,
    FIT_GRADES,
    FIT_LETTERS,
    GDT_SYMBOLS,
    PREFERRED_RA,
    ROUGHNESS_PARAMETERS,
    ROUGHNESS_RANGE,
    THREAD_CLASS_GRADES,
    THREAD_CLASS_LETTERS,
)

NEEDS_REVIEW = "needs_review"
INFO = "info"

# 螺纹公差带：等级 + 位置代号，例如 6H、6g。
THREAD_CLASS_RE = re.compile(
    r"^(?P<grade>\d{1,2})(?P<letters>[A-Za-z]{1,2})"
    r"(?:[/-]?\d{1,2}[A-Za-z]{1,2})?$"
)
# 配合代号单侧：位置代号 + 等级，例如 H7、g6。
FIT_SIDE_RE = re.compile(r"^(?P<letters>[A-Za-z]{1,2})(?P<grade>\d{1,2})$")

# 浮点相等容差：Ra 值来自十进制文本，避免 3.2 与 3.20 比较出现抖动。
EPSILON = 1e-9


def _finding(
    *,
    rule_id: str,
    severity: str,
    message: str,
    suggested_action: str,
    item: Mapping[str, Any],
) -> dict[str, Any]:
    return {
        "rule_id": rule_id,
        "severity": severity,
        "message": message,
        "suggested_action": suggested_action,
        "item_id": item.get("item_id"),
        "source_block_ids": item.get("source_block_ids"),
    }


def _number(value: Any) -> float | None:
    try:
        return None if value is None else float(value)
    except (TypeError, ValueError):
        return None


def _check_thread(item: Mapping[str, Any], findings: list[dict[str, Any]]) -> None:
    thread = item.get("thread") or {}
    diameter = _number(thread.get("nominal_diameter"))
    pitch = _number(thread.get("pitch"))
    raw_text = str(item.get("raw_text", "")).strip()

    if diameter is not None and pitch is not None:
        coarse = COARSE_THREAD_PITCH.get(round(diameter, 3))
        if pitch <= 0:
            findings.append(
                _finding(
                    rule_id="thread_pitch_suspected",
                    severity=NEEDS_REVIEW,
                    message=f"螺纹 {raw_text} 的螺距不是正数。",
                    suggested_action="对照原图核对螺距，不要按默认粗牙补全。",
                    item=item,
                )
            )
        elif coarse is not None and pitch > coarse + EPSILON:
            if pitch >= diameter:
                # M8×20 更像“螺纹长 20”或紧固件规格，不能按细牙螺距报错。
                findings.append(
                    _finding(
                        rule_id="thread_pitch_suspected",
                        severity=INFO,
                        message=(
                            f"螺纹 {raw_text} 的 × 后数值 {pitch:g} 不小于直径 {diameter:g}，"
                            "疑似长度或紧固件规格，不是螺距。"
                        ),
                        suggested_action="确认该写法是螺距还是长度/规格；本提示不判错。",
                        item=item,
                    )
                )
            else:
                findings.append(
                    _finding(
                        rule_id="thread_pitch_suspected",
                        severity=NEEDS_REVIEW,
                        message=(
                            f"螺纹 {raw_text} 的螺距 {pitch:g} 大于 M{diameter:g} 的粗牙螺距 "
                            f"{coarse:g}，细牙不可能更大。"
                        ),
                        suggested_action="确认是否把直径、螺距或其它数字误读成螺距。",
                        item=item,
                    )
                )
        # 表里没有的直径不判定：细牙螺距可远小于直径的 5%，拍脑袋的下界会误报大规格螺纹。

    engagement = thread.get("engagement")
    tolerance_class = thread.get("tolerance_class")
    if engagement:
        group = str(engagement).strip().upper()
        if group not in {"S", "N", "L"}:
            findings.append(
                _finding(
                    rule_id="thread_class_suspected",
                    severity=NEEDS_REVIEW,
                    message=f"螺纹 {raw_text} 的旋合长度代号 {engagement} 不是 S/N/L。",
                    suggested_action="核对是否为短/中等/长旋合长度代号（GB/T 197）。",
                    item=item,
                )
            )
        elif not tolerance_class:
            findings.append(
                _finding(
                    rule_id="thread_class_suspected",
                    severity=NEEDS_REVIEW,
                    message=(
                        f"螺纹 {raw_text} 带旋合长度代号 {group}，但缺少公差带；"
                        "旋合长度代号应写在公差带之后。"
                    ),
                    suggested_action="按“公差带+旋合长度”（如 6H-S）核对原图，不要补猜公差带。",
                    item=item,
                )
            )

    tolerance_class = thread.get("tolerance_class")
    if tolerance_class:
        matched = THREAD_CLASS_RE.match(str(tolerance_class))
        if matched is None:
            findings.append(
                _finding(
                    rule_id="thread_class_suspected",
                    severity=NEEDS_REVIEW,
                    message=f"螺纹 {raw_text} 的公差带 {tolerance_class} 写法不完整。",
                    suggested_action="按“等级+位置代号”（如 6H、6g）核对原图。",
                    item=item,
                )
            )
            return
        grade = int(matched.group("grade"))
        letters = matched.group("letters")
        if grade not in THREAD_CLASS_GRADES:
            findings.append(
                _finding(
                    rule_id="thread_class_suspected",
                    severity=NEEDS_REVIEW,
                    message=(
                        f"螺纹 {raw_text} 的公差等级 {grade} 不在常用区间 "
                        f"{min(THREAD_CLASS_GRADES)}—{max(THREAD_CLASS_GRADES)}。"
                    ),
                    suggested_action="对照原图确认等级数字，不要按常用等级改写。",
                    item=item,
                )
            )
        elif letters not in THREAD_CLASS_LETTERS:
            findings.append(
                _finding(
                    rule_id="thread_class_suspected",
                    severity=NEEDS_REVIEW,
                    message=f"螺纹 {raw_text} 的公差带位置代号 {letters} 不是常用内/外螺纹代号。",
                    suggested_action="核对是否为 OCR 把 H/G 误识成其它字母。",
                    item=item,
                )
            )


def _check_roughness(item: Mapping[str, Any], findings: list[dict[str, Any]]) -> None:
    roughness = item.get("roughness") or {}
    kind = str(roughness.get("kind") or "").strip()
    value = _number(item.get("value"))
    if not kind or value is None:
        return

    key = ROUGHNESS_PARAMETERS.get(kind.lower(), kind)
    raw_text = str(item.get("raw_text", "")).strip()
    low, high = ROUGHNESS_RANGE.get(key, (0.0, float("inf")))
    if value <= low or value > high:
        findings.append(
            _finding(
                rule_id="roughness_out_of_range",
                severity=NEEDS_REVIEW,
                message=f"粗糙度 {raw_text} 的数值 {value:g} 超出 {key} 常用范围（0—{high:g}）。",
                suggested_action="核对数值与小数点，不要按常用粗糙度改写。",
                item=item,
            )
        )
        return

    if key == "Ra" and not any(abs(value - candidate) < EPSILON for candidate in PREFERRED_RA):
        findings.append(
            _finding(
                rule_id="roughness_not_preferred",
                severity=INFO,
                message=f"粗糙度 {raw_text} 的数值 {value:g} 不在 GB/T 1031 的 Ra 优先数系。",
                suggested_action="确认是否为设计指定的非优先值；本规则只提示，不判错。",
                item=item,
            )
        )


def _check_fit_code(item: Mapping[str, Any], findings: list[dict[str, Any]]) -> None:
    fit_code = item.get("fit_code")
    if not fit_code:
        return
    raw_text = str(item.get("raw_text", "")).strip()
    parts = [part for part in str(fit_code).replace(" ", "").split("/") if part]

    for part in parts:
        matched = FIT_SIDE_RE.match(part)
        if matched is None:
            findings.append(
                _finding(
                    rule_id="fit_code_invalid",
                    severity=NEEDS_REVIEW,
                    message=f"{raw_text} 的配合代号片段 {part} 结构不完整。",
                    suggested_action="按“位置代号+等级”（如 H7、g6）或“H7/g6”核对原图。",
                    item=item,
                )
            )
            continue
        letters = matched.group("letters")
        grade = matched.group("grade")
        if letters.upper() not in FIT_LETTERS:
            findings.append(
                _finding(
                    rule_id="fit_code_invalid",
                    severity=NEEDS_REVIEW,
                    message=f"{raw_text} 的配合代号 {part} 位置代号 {letters} 不是标准基本偏差代号。",
                    suggested_action="核对是否把字母误识（I、L、O、Q、W 在标准中不使用）。",
                    item=item,
                )
            )
        elif grade not in FIT_GRADES:
            findings.append(
                _finding(
                    rule_id="fit_code_invalid",
                    severity=NEEDS_REVIEW,
                    message=f"{raw_text} 的配合代号 {part} 公差等级 {grade} 超出 IT01—IT18。",
                    suggested_action="核对等级数字，不要按常用等级改写。",
                    item=item,
                )
            )


def _check_tolerance(item: Mapping[str, Any], findings: list[dict[str, Any]]) -> None:
    tolerance = item.get("tolerance") or {}
    upper = _number(tolerance.get("upper"))
    lower = _number(tolerance.get("lower"))
    if upper is None or lower is None:
        return
    if tolerance.get("kind") == "symmetric" and upper == 0 and lower == 0:
        findings.append(
            _finding(
                rule_id="tolerance_zero",
                severity=NEEDS_REVIEW,
                message=f"{str(item.get('raw_text', '')).strip()} 的对称公差为零，等于没有公差。",
                suggested_action="确认是漏识别数值还是误把分隔符识别成 ±。",
                item=item,
            )
        )


def _check_gdt(result: Mapping[str, Any], findings: list[dict[str, Any]]) -> None:
    """把「形位公差没解析」显式说出来，而不是让它消失在空 issues 里。"""

    text = str(result.get("raw_text") or "")
    hits = [character for character in text if character in GDT_SYMBOLS]
    if not hits:
        return
    unique = sorted(set(hits))
    findings.append(
        {
            "rule_id": "gdt_unparsed",
            "severity": INFO,
            "message": (
                f"检测到 {len(hits)} 处形位公差/基准符号（{'、'.join(unique)}），"
                "当前版本不解析，不能视为已校核。"
            ),
            "suggested_action": "人工核对形位公差框与基准；本项不计入已校核范围。",
            "item_id": None,
            "source_block_ids": [],
        }
    )


def mechanical_findings(result: Mapping[str, Any]) -> list[dict[str, Any]]:
    """返回公差/螺纹/粗糙度相关的待编号问题；不修改入参。"""

    findings: list[dict[str, Any]] = []
    for item in result.get("engineering_items", []) or []:
        if not isinstance(item, Mapping):
            continue
        item_type = item.get("type")
        if item_type == "thread":
            _check_thread(item, findings)
        elif item_type == "roughness":
            _check_roughness(item, findings)
        _check_fit_code(item, findings)
        _check_tolerance(item, findings)
    _check_gdt(result, findings)
    return findings
