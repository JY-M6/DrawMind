"""信息完整性与识别可靠性校核。

边界（与 docs/contracts/fields.md 一致）：
- 只判断“能不能提取、是否可追溯、表达是否残缺”，不判断零件设计是否正确。
- 未实现的规则不假装通过：issues 为空只表示已定义的规则未发现问题。
- 低置信度阈值是暂定值，尚未在验证集上标定，报告时必须说明。
"""

from __future__ import annotations

import re
from typing import Any, Mapping

from services.mechanical_checks import mechanical_findings

# 规则版本随规则或阈值变更递增（docs/contracts/fields.md）。历史：
# - 2026.10-b0.1：字段完整性、置信度、来源与上偏差颠倒等基础规则；
# - 2026.11-b0.2：T09 增加螺纹/粗糙度/配合/对称公差与 gdt_unparsed，结构未变；
# - 2026.11-b0.3：T09 补 Rmax/Rmr 范围与螺纹旋合长度 S/N/L 校核，thread 增 engagement；
# - 2026.11-b0.4：⌀（U+2300）纳入直径符号归一；原文保留深度/通孔/沉孔/配合代号等尾缀；
#   视图区放行裸数字尺寸；图号件号里的数字段不再当尺寸。
# - 2026.11-b0.5：梯形螺纹 Tr 单列 series/kind；分布标记保留其数值；
#   形位公差帧（⌀0.05 A）不再产出直径条目；角度公差保留尾部单位符号。
# - 2026.11-b0.6：数字支持 ISO 小数逗号（22,5）；数量前缀接受 X/x/* 写法（2X R5）。
# - 2026.11-b0.7：乘号后的数值后接 ° 时不再吞成直径附加值。
# - 2026.11-b0.8：数量前缀紧贴主体字母时不再吃掉主体（3xR5、8xM6、4xC2）；
#   大写 X 两侧带空格时按乘号处理（b0.7 声明过但实际未落地，本次补上）。
# - 2026.12-b0.9：标题栏识别补 TOLERANCES/Part Numer/Drawn/Approved/Sheet/Rev 与下方错位单元格，
#   从标题栏 MM 声明传播默认长度/角度单位，拦截外边框刻度、折弯表/修订记录、日历日期与 ANGLE± 假阳性。
# - 2026.12-b0.10：补裸线性尺寸数量前缀（3X 179.0/5X 37.7）、M3-0.5 连字符螺距、
#   省前导零公差小数（±.8）、已定位标题栏上方的视图尺寸放行与 0/000/03 整数噪点拦截。
# - 2026.12-b0.11：标题栏单位值并列两种单位（UNITS: MM / INCH、UNITS: INCH / MM 及 /、OR、AND 写法）
#   时不再只取首个单位，整段采集后按冲突处理，默认单位保持未知；括号包裹的并列单位
#   （UNITS IN (MM) / (INCH)）同样采集；UNITS IN MM/INCH 里的介词 IN 不再被读成英寸缩写，
#   ISO 引用句保持未知。
# - 2026.12-b0.12：一般公差表独立成条，保留攻丝孔尾缀，支持可选原图局部复识。
# - 2026.12-b0.13：原图直径符号和前导小数点复核，支持英制尺寸、钻孔说明和小数比例。
# - 2026.12-b0.14：区分局部比例与标题栏，复核尺寸线干扰、分行孔标注和深度字形。
# - 2026.12-b0.15：补标题格候选、折弯和竖向标注，减少说明性文字误报。
# - 2026.12-b0.16：隔离分段表，补充多语标题栏、螺纹深度与双层偏差证据。
# - 2026.12-b0.17：补英文单位声明、通孔尾缀和签字栏标题定位。
# - 2026.12-b0.18：沿尺寸线复读小字，核对竖排残字和粘连尺寸。
# - 2026.12-b0.19：复核通孔斜圈、沉孔和孔深，隔离料号，标记低置信条目。
# - 2026.12-b0.20：补斜排与分框偏差，复核竖排残字并恢复灰底线图对比度。
# - 2026.12-b0.21：用可选数字模型交叉复核尺寸线上的粘连双字。
# - 2026.12-b0.22：合并孔注与位置数量，复核倒角及斜排角度，过滤公差框误报。
# - 2026.12-b0.23：明确均布角度数量与 Cant. 通孔尾缀，矛盾时不猜数量。
# - 2026.12-b0.24：整条核对省零小数、公差和显式深度，不把表面件数或材料说明当尺寸。
# - 2026.12-b0.25：量词与数值之间的完整斜圈可由原图局部复核补回。
# - 2026.12-b0.26：接纳显式短式单位声明并保留冲突与未知，不换算量值。
# - 2026.12-b0.27：全图量纲仅来自明确整页声明或独立单位标签配对。
# - 2026.12-b0.28：严格复合英尺英寸、原画布扫描补读和人工复核门禁。
RULE_VERSION = "2026.12-b0.28"

# 暂定阈值：仅在开发样例上验证过触发逻辑，未用验证集标定。
DEFAULT_LOW_CONFIDENCE = 0.9

# 方案 6-1：图号、名称、材料为必要字段。
REQUIRED_FIELDS = ("drawing_number", "title", "material")

SEVERITY_FAILED = "failed"
SEVERITY_NEEDS_REVIEW = "needs_review"
SEVERITY_INFO = "info"

INCOMPLETE_TAIL_RE = re.compile(r"(?:±|[+\-]|/)\s*$")

_ENGINEERING_SYMBOL_RE = re.compile(r"(?:Ø|±|°|\bR[az]\s*\d|\bM\s*\d|\bC\s*\d|\d\s*×\s*\d)")


def _fields_by_type(result: Mapping[str, Any]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for item in result.get("fields", []) or []:
        grouped.setdefault(str(item.get("type", "")), []).append(item)
    return grouped


def _issue(
    *,
    rule_id: str,
    severity: str,
    message: str,
    suggested_action: str,
    field_id: str | None = None,
    item_id: str | None = None,
    source_block_ids: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "issue_id": "",
        "rule_id": rule_id,
        "rule_version": RULE_VERSION,
        "severity": severity,
        "field_id": field_id,
        "item_id": item_id,
        "source_block_ids": list(source_block_ids or []),
        "message": message,
        "suggested_action": suggested_action,
    }


def _confidence_value(value: Any) -> float | None:
    try:
        return None if value is None else float(value)
    except (TypeError, ValueError):
        return None


def _check_required_fields(
    grouped: dict[str, list[dict[str, Any]]], issues: list[dict[str, Any]]
) -> None:
    for field_type in REQUIRED_FIELDS:
        entries = grouped.get(field_type, [])
        if entries and all(item.get("review_status") == "not_applicable" for item in entries):
            continue
        candidates = [item for item in entries if item.get("value") is not None
                      and str(item["value"]).strip() and item.get("review_status") != "not_applicable"]
        if not candidates:
            issues.append(
                _issue(
                    rule_id="required_field_missing",
                    severity=SEVERITY_NEEDS_REVIEW,
                    message=f"未识别到必要字段 {field_type}，请人工确认图上是否存在。",
                    suggested_action="对照原图补录，或确认该字段不适用。",
                )
            )

    # 零件号不是所有图纸都标注，缺失只作一般提示，不判为必要字段缺失。
    if not grouped.get("part_number"):
        issues.append(
            _issue(
                rule_id="part_number_absent",
                severity=SEVERITY_INFO,
                message="未识别到零件号，图号与零件号需分别保留。",
                suggested_action="如原图有零件号，人工补录并注明来源。",
            )
        )


def _check_confidence(
    result: Mapping[str, Any], issues: list[dict[str, Any]], threshold: float
) -> None:
    entries = list(result.get("fields", []) or []) + list(result.get("engineering_items", []) or [])
    entries = [entry for entry in entries if entry.get("review_status") != "not_applicable"]
    seen_confidence = False
    low_items: list[dict[str, Any]] = []
    missing_items: list[dict[str, Any]] = []

    for entry in entries:
        confidence = _confidence_value(entry.get("ocr_confidence"))
        if confidence is None:
            if entry.get("source_block_ids"):
                missing_items.append(entry)
            continue
        seen_confidence = True
        if confidence < threshold:
            low_items.append(entry)

    if not seen_confidence and entries:
        issues.append(
            _issue(
                rule_id="confidence_missing",
                severity=SEVERITY_NEEDS_REVIEW,
                message="OCR 响应未提供置信度，不能以任何默认高分替代。",
                suggested_action="页面显示“未提供”，并将相关字段置为待复核。",
            )
        )
    elif missing_items:
        issues.append(
            _issue(
                rule_id="confidence_missing",
                severity=SEVERITY_INFO,
                message=f"{len(missing_items)} 个字段或条目的来源块未提供置信度。",
                suggested_action="仅对这些字段显示“未提供”，其余字段按实际分数展示。",
                source_block_ids=missing_items[0].get("source_block_ids"),
            )
        )

    for entry in low_items:
        issues.append(
            _issue(
                rule_id="low_confidence",
                severity=SEVERITY_NEEDS_REVIEW,
                message=(
                    f"字段 {entry.get('type')} 的来源置信度 {entry.get('ocr_confidence')} "
                    f"低于暂定阈值 {threshold}。"
                ),
                suggested_action="对照原图复核该字段，不要直接采用识别值。",
                field_id=entry.get("field_id"),
                item_id=entry.get("item_id"),
                source_block_ids=entry.get("source_block_ids"),
            )
        )


def _check_conflicts(
    grouped: dict[str, list[dict[str, Any]]], issues: list[dict[str, Any]]
) -> None:
    for field_type, entries in grouped.items():
        if field_type in {"remarks", "technical_requirements"}:
            continue
        values = [str(entry.get("value") or "").strip() for entry in entries
                  if entry.get("review_status") != "not_applicable"]
        distinct = {value.casefold() for value in values if value}
        if len(distinct) > 1:
            issues.append(
                _issue(
                    rule_id="field_conflict",
                    severity=SEVERITY_NEEDS_REVIEW,
                    message=f"字段 {field_type} 存在多个不同候选：{'、'.join(values)}。",
                    suggested_action="并列展示候选来源，由人工确认，禁止静默选取。",
                    source_block_ids=entries[0].get("source_block_ids"),
                )
            )


def _check_material_misclassified(
    grouped: dict[str, list[dict[str, Any]]], issues: list[dict[str, Any]]
) -> None:
    materials = {
        str(entry.get("value", "")).strip().casefold()
        for entry in grouped.get("material", [])
        if entry.get("value") is not None and str(entry["value"]).strip()
        and entry.get("review_status") != "not_applicable"
    }
    if not materials:
        return
    for entry in grouped.get("part_number", []):
        if entry.get("review_status") == "not_applicable":
            continue
        value = str(entry.get("value", "")).strip()
        if value.casefold() in materials:
            issues.append(
                _issue(
                    rule_id="material_misclassified",
                    severity=SEVERITY_NEEDS_REVIEW,
                    message=f"材料值 {value} 同时出现在零件号候选，属于字段归属冲突。",
                    suggested_action="按区域和标签确认归属，材料不兼任零件号。",
                    field_id=entry.get("field_id"),
                    source_block_ids=entry.get("source_block_ids"),
                )
            )


def _check_items(
    result: Mapping[str, Any], issues: list[dict[str, Any]]
) -> None:
    for item in result.get("engineering_items", []) or []:
        raw_text = str(item.get("raw_text", "")).strip()
        tolerance = item.get("tolerance") or {}

        if item.get("callout_conflict"):
            issues.append(_issue(
                rule_id="quantity_conflict",
                severity=SEVERITY_NEEDS_REVIEW,
                message=f"工程表达 {raw_text} 给出互相矛盾的数量。",
                suggested_action="核对原图后人工修订，禁止自动选择其中一个数量。",
                item_id=item.get("item_id"),
                source_block_ids=item.get("source_block_ids"),
            ))

        if INCOMPLETE_TAIL_RE.search(raw_text):
            issues.append(
                _issue(
                    rule_id="incomplete_expression",
                    severity=SEVERITY_NEEDS_REVIEW,
                    message=f"工程表达 {raw_text} 在公差或分隔符后缺少数值。",
                    suggested_action="对照原文确认完整表达，禁止补猜数值。",
                    item_id=item.get("item_id"),
                    source_block_ids=item.get("source_block_ids"),
                )
            )

        upper = tolerance.get("upper")
        lower = tolerance.get("lower")
        if upper is not None and lower is not None and float(upper) < float(lower):
            issues.append(
                _issue(
                    rule_id="value_suspected",
                    severity=SEVERITY_NEEDS_REVIEW,
                    message=f"尺寸 {raw_text} 的上偏差小于下偏差，疑似上下颠倒。",
                    suggested_action="标记识别疑点并由人工核对，不判定设计错误。",
                    item_id=item.get("item_id"),
                    source_block_ids=item.get("source_block_ids"),
                )
            )

        if item.get("value") is not None and not item.get("source_block_ids"):
            issues.append(
                _issue(
                    rule_id="evidence_missing",
                    severity=SEVERITY_NEEDS_REVIEW,
                    message=f"条目 {raw_text} 无法绑定 OCR 文本块。",
                    suggested_action="保留数值为待复核，不呈现为确定结论。",
                    item_id=item.get("item_id"),
                )
            )


def _check_title_suspected(
    grouped: dict[str, list[dict[str, Any]]], issues: list[dict[str, Any]]
) -> None:
    for entry in grouped.get("title", []):
        if entry.get("review_status") == "not_applicable":
            continue
        value = str(entry.get("value", "")).strip()
        if value and _ENGINEERING_SYMBOL_RE.search(value):
            issues.append(
                _issue(
                    rule_id="value_suspected",
                    severity=SEVERITY_NEEDS_REVIEW,
                    message=f"名称字段 {value} 含工程符号或尺寸表达，疑似误归类。",
                    suggested_action="确认该文本是否属于尺寸或粗糙度标注，不要当作图纸名称。",
                    field_id=entry.get("field_id"),
                    source_block_ids=entry.get("source_block_ids"),
                )
            )


def _check_tolerance_pairs(
    result: Mapping[str, Any], issues: list[dict[str, Any]]
) -> None:
    """跨块公差：不唯一或冲突时只提示，不自动补配。"""

    report = result.get("tolerance_pairs") or {}
    for entry in report.get("unpaired", []) or []:
        in_table = entry.get("reason") == "ambiguous_table_row"
        issues.append(
            _issue(
                rule_id="tolerance_unpaired",
                severity=SEVERITY_NEEDS_REVIEW,
                message=f"公差表中的 {entry.get('text')} 无法唯一对应精度行。" if in_table else (
                    f"公差 {entry.get('text')} 没有唯一尺寸候选"
                    f"（原因：{entry.get('reason')}）。"
                ),
                suggested_action=("核对未注公差表的行标签和偏差值。" if in_table
                                  else "人工确认该公差属于哪个尺寸，禁止自动配对。"),
                source_block_ids=[
                    block_id for block_id in [entry.get("block_id")] if block_id
                ],
            )
        )
    for entry in report.get("conflicts", []) or []:
        issues.append(
            _issue(
                rule_id="tolerance_conflict",
                severity=SEVERITY_NEEDS_REVIEW,
                message=(
                    f"尺寸 {entry.get('item_id')} 已有公差，块 {entry.get('text')} 未覆盖。"
                ),
                suggested_action="并列展示两个公差候选，由人工确认。",
                item_id=entry.get("item_id"),
                source_block_ids=[
                    block_id for block_id in [entry.get("block_id")] if block_id
                ],
            )
        )


def compute_completeness(fields: list[dict[str, Any]]) -> dict[str, Any]:
    """字段完整度 = 已识别的适用必要字段数 ÷ 适用必要字段总数。"""

    recognized = {
        str(item.get("type", ""))
        for item in fields
        if item.get("value") is not None and str(item["value"]).strip()
        and item.get("review_status") != "not_applicable"
    }
    grouped = _fields_by_type({"fields": fields})
    excluded = {kind for kind, entries in grouped.items()
                if all(item.get("review_status") == "not_applicable" for item in entries)}
    applicable = [field for field in REQUIRED_FIELDS if field not in excluded]
    hit = [field for field in applicable if field in recognized]
    denominator = len(applicable)
    return {
        "applicable_fields": applicable,
        "recognized_fields": hit,
        "numerator": len(hit),
        "denominator": denominator,
        "ratio": round(len(hit) / denominator, 4) if denominator else None,
    }


def validate_result(
    result: Mapping[str, Any], config: Mapping[str, Any] | None = None
) -> list[dict[str, Any]]:
    """按已实现的规则返回问题清单；不修改入参。"""

    config = config or {}
    threshold = _confidence_value(config.get("low_confidence_threshold"))
    if threshold is None:
        threshold = DEFAULT_LOW_CONFIDENCE

    grouped = _fields_by_type(result)
    issues: list[dict[str, Any]] = []
    _check_required_fields(grouped, issues)
    _check_confidence(result, issues, threshold)
    _check_conflicts(grouped, issues)
    _check_material_misclassified(grouped, issues)
    _check_items(result, issues)
    _check_title_suspected(grouped, issues)
    _check_tolerance_pairs(result, issues)

    # 公差/螺纹/粗糙度的结构校核（T09）：只判写法能否成立，不判设计合理性。
    for finding in mechanical_findings(result):
        issues.append(_issue(**finding))

    for index, issue in enumerate(issues, start=1):
        issue["issue_id"] = f"I{index:02d}"
    return issues
