from __future__ import annotations

import json
from io import BytesIO
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter


REVIEW_ARTIFACT = "review_artifact_only"
DRAWING_COVERAGE = "not_signed_off"
REVIEW_WARNING = "逐项确认只涉及已复核条目；不代表全图无漏识或已签发。字段完整度不是图纸覆盖率。"


def _mark_review_artifact(workbook):
    """Keep data columns stable; carry review-only status on every tab."""
    for sheet in workbook.worksheets:
        first = sheet.max_column + 1
        for offset, (header, value) in enumerate((
            ("artifact_kind", REVIEW_ARTIFACT), ("drawing_coverage", DRAWING_COVERAGE),
        )):
            sheet.cell(1, first + offset, header)
            for row in range(2, max(2, sheet.max_row) + 1):
                sheet.cell(row, first + offset, value)
    summary = workbook.active
    note_column = summary.max_column + 1
    summary.cell(1, note_column, "未签发：复核用")
    summary.cell(2, note_column, REVIEW_WARNING)
    summary["D1"].comment = Comment(REVIEW_WARNING, "DrawMind")
    return note_column


HEADERS = [
    "文件名",
    "标题",
    "零件号",
    "尺寸",
    "材料",
    "备注/技术要求",
    "数量",
    "表面处理",
    "额定电压",
    "导线规格",
    "功能",
    "OCR提供方",
    "OCR置信度",
    "识别时间",
]


def _joined(value: Any) -> str:
    if isinstance(value, (list, tuple, set)):
        return "；".join(str(item) for item in value)
    return "" if value is None else str(value)


def _snapshot_sheets(workbook, snapshot):
    """所有明细只读取调用方选定的快照，不另行查询最新任务。"""
    result = snapshot.get("result", {})
    task = snapshot.get("task", {})
    approved = {item["item_id"]: item for item in result.get("confirmed_engineering_items", [])}
    engineering_rows = [
        {
            **item,
            "location_status": (item.get("location") or {}).get("status", "not_available"),
            "confirmed_text": approved[item["item_id"]]["raw_text"] if item["item_id"] in approved else None,
            "confirmed": approved.get(item["item_id"]),
            "item_review_reason": (item.get("item_review") or {}).get("reason"),
        }
        for item in result.get("engineering_items", [])
    ]
    definitions = [
        ("字段复核", result.get("fields", []), [
            ("字段ID", "field_id"), ("字段类型", "type"), ("字段名称", "type_label"),
            ("当前值", "value"), ("OCR原值", "original_value"), ("OCR原文", "raw_text"),
            ("复核状态", "review_status"), ("当前值来源", "value_origin"),
            ("证据类型", "evidence_type"), ("当前来源块", "source_block_ids"),
            ("原始来源块", "original_source_block_ids"), ("OCR置信度", "ocr_confidence"),
            ("复核原因", "review_reason"), ("单位", "unit")]),
        ("校核问题", result.get("issues", []), [
            ("问题ID", "issue_id"), ("规则ID", "rule_id"), ("严重程度", "severity"),
            ("字段ID", "field_id"), ("工程条目ID", "item_id"), ("问题说明", "message"),
            ("建议处理", "suggested_action"), ("来源块", "source_block_ids")]),
        ("OCR证据", snapshot.get("blocks", []), [
            ("块ID", "block_id"), ("OCR原文", "text_raw"), ("兼容文本", "text"),
            ("真实四点", "polygon"), ("左", "left"), ("上", "top"),
            ("宽", "width"), ("高", "height"), ("OCR置信度", "confidence")]),
        ("工程条目", engineering_rows, [
            ("条目ID", "item_id"), ("类型", "type"), ("原文", "raw_text"),
            ("数量", "quantity"), ("值", "value"), ("单位", "unit"),
            ("公差", "tolerance"), ("螺纹", "thread"), ("配合代号", "fit_code"),
            ("来源块", "source_block_ids"), ("OCR置信度", "ocr_confidence"),
            ("复核状态", "review_status"), ("定位状态", "location_status"),
            ("待核原因代码", "review_flags"), ("人工确认原文", "confirmed_text"),
            ("人工确认结构与位置", "confirmed"), ("人工决定原因", "item_review_reason")]),
        ("复核记录", snapshot.get("review_history", []), [
            ("修订至版本", "result_version"), ("原因", "reason"), ("修订时间UTC", "created_at"),
            ("修改前", "before"), ("修改后", "after"), ("目标", "target"), ("动作", "action")]),
        ("人工区域", snapshot.get("manual_regions", []), [
            ("区域ID", "region_id"), ("原图四点", "polygon"), ("坐标空间", "coordinate_space"),
            ("原图宽", "image_width"), ("原图高", "image_height"),
            ("处理状态", "status"), ("备注", "note")]),
    ]
    for title, entries, columns in definitions:
        sheet = workbook.create_sheet(title)
        sheet.append([label for label, key in columns])
        for entry in entries:
            sheet.append([json.dumps(entry.get(key), ensure_ascii=False, allow_nan=False)
                          if isinstance(entry.get(key), (list, dict)) else entry.get(key)
                          for label, key in columns])
    info = workbook.create_sheet("任务信息")
    info.append(["项目", "内容"])
    for label, value in [
        ("处理状态", snapshot.get("status")), ("文件名", result.get("file_name")),
        ("原图宽", task.get("image_width")), ("原图高", task.get("image_height")),
        ("坐标空间", task.get("coordinate_space")), ("完整度", result.get("completeness")),
        ("说明", "Demo为预置文本演示；置信度不是准确率；空白置信度表示未提供。"),
        ("工程条目说明", "工程条目表的原文和数值列是识别候选。仅人工确认列是逐项核对结果；不代表图纸没有漏识或已签发。"),
        ("工程条目复核", result.get("engineering_review") or {"coverage": "not_signed_off"}),
        ("人工区域说明", "recorded_not_processed仅表示已保存，尚未执行区域重解析。"),
    ]:
        info.append([label, json.dumps(value, ensure_ascii=False) if isinstance(value, dict) else value])
    headers = ["任务编号", "结果版本", "结构版本", "规则版本", "识别尝试", "任务提供方", "运行模式"]
    values = [task.get("task_id", snapshot.get("job_id")), task.get("result_version", snapshot.get("result_version", 1)),
              task.get("schema_version"), task.get("rule_version"), task.get("attempt_id"),
              task.get("provider", snapshot.get("provider")), task.get("mode")]
    for sheet in workbook.worksheets:
        column = sheet.max_column + 1
        for offset, header in enumerate(headers):
            sheet.cell(1, column + offset, header)
            for row in range(2, max(2, sheet.max_row) + 1):
                sheet.cell(row, column + offset, values[offset])


def _build_workbook(result: dict[str, Any], *, snapshot=None) -> Workbook:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "结构化结果"
    headers = HEADERS.copy()
    approved_text = None
    if snapshot is not None:
        headers[3] = "工程标注（仅人工确认）"
        approved_text = [item["raw_text"] for item in result.get("confirmed_engineering_items", [])]
    sheet.append(headers)

    sheet.append(
        [
            result.get("file_name", ""),
            result.get("title", ""),
            _joined(result.get("part_numbers", [])),
            _joined(result.get("dimensions", []) if approved_text is None else approved_text),
            _joined(result.get("materials", [])),
            _joined(result.get("remarks", [])),
            result.get("quantity", ""),
            result.get("surface_treatment", ""),
            result.get("voltage", ""),
            result.get("wire_spec", ""),
            result.get("function", ""),
            result.get("provider", ""),
            result.get("confidence", ""),
            result.get("created_at", ""),
        ]
    )

    detail = workbook.create_sheet("字段明细")
    detail.append(["字段", "结果", "说明"])
    for row in result.get("rows", []):
        if approved_text is not None and row.get("field") == "尺寸":
            detail.append([headers[3], _joined(approved_text), "不含待复核候选；其它位置可能仍有漏识，见工程条目表"])
        else:
            detail.append([row.get("field", ""), row.get("value", ""), "已存储结构化结果，来源与复核见字段复核表"])

    raw = workbook.create_sheet("OCR原文")
    raw.append(["行号", "文本"])
    for index, line in enumerate(result.get("lines", []), start=1):
        raw.append([index, line])

    if snapshot is not None:
        _snapshot_sheets(workbook, snapshot)
    review_note_column = _mark_review_artifact(workbook)

    header_fill = PatternFill("solid", fgColor="1F4E78")
    header_font = Font(color="FFFFFF", bold=True)
    thin = Side(style="thin", color="D9E2F3")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    for current_sheet in workbook.worksheets:
        for cell in current_sheet[1]:
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center", vertical="center")
            cell.border = border

        for row in current_sheet.iter_rows(min_row=2):
            for cell in row:
                # OCR及人工文本按原文导出，不让等号开头的内容变成Excel公式。
                if isinstance(cell.value, str):
                    cell.data_type = "s"
                cell.alignment = Alignment(vertical="top", wrap_text=True)
                cell.border = border

        current_sheet.freeze_panes = "A2"
        current_sheet.auto_filter.ref = current_sheet.dimensions
        current_sheet.row_dimensions[1].height = 24

    widths = {
        "结构化结果": [26, 20, 24, 36, 18, 40, 12, 18, 16, 18, 18, 18, 14, 22],
        "字段明细": [18, 70, 18],
        "OCR原文": [10, 100],
    }
    for current_sheet in workbook.worksheets:
        current_widths = widths.get(current_sheet.title, [24] * current_sheet.max_column)
        current_widths += [24] * (current_sheet.max_column - len(current_widths))
        for index, width in enumerate(current_widths, start=1):
            current_sheet.column_dimensions[get_column_letter(index)].width = width

    sheet.column_dimensions[get_column_letter(review_note_column)].width = 57
    sheet["D1"].fill = PatternFill("solid", fgColor="815800")
    sheet.row_dimensions[2].height = 34
    sheet.cell(1, review_note_column).fill = PatternFill("solid", fgColor="815800")
    return workbook


def export_excel(result: dict[str, Any], output_path: str | Path, *, snapshot=None) -> Path:
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    _build_workbook(result, snapshot=snapshot).save(output_path)
    return output_path


def export_excel_stream(result: dict[str, Any], *, snapshot=None) -> BytesIO:
    # 每次下载独立缓冲，避免同时读取同版时两个请求覆盖同一 ZIP 文件。
    stream = BytesIO()
    _build_workbook(result, snapshot=snapshot).save(stream)
    stream.seek(0)
    return stream
