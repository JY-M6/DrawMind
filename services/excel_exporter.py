from __future__ import annotations

from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter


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


def export_excel(result: dict[str, Any], output_path: str | Path) -> Path:
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "结构化结果"
    sheet.append(HEADERS)

    sheet.append(
        [
            result.get("file_name", ""),
            result.get("title", ""),
            _joined(result.get("part_numbers", [])),
            _joined(result.get("dimensions", [])),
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
        detail.append([row.get("field", ""), row.get("value", ""), "规则引擎提取"])

    raw = workbook.create_sheet("OCR原文")
    raw.append(["行号", "文本"])
    for index, line in enumerate(result.get("lines", []), start=1):
        raw.append([index, line])

    header_fill = PatternFill("solid", fgColor="1F4E78")
    header_font = Font(color="FFFFFF", bold=True)
    thin = Side(style="thin", color="D9E2F3")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    for current_sheet in (sheet, detail, raw):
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
        current_sheet.row_dimensions[1].height = 24

    widths = {
        "结构化结果": [26, 20, 24, 36, 18, 40, 12, 18, 16, 18, 18, 18, 14, 22],
        "字段明细": [18, 70, 18],
        "OCR原文": [10, 100],
    }
    for current_sheet in (sheet, detail, raw):
        for index, width in enumerate(widths[current_sheet.title], start=1):
            current_sheet.column_dimensions[get_column_letter(index)].width = width

    workbook.save(output_path)
    return output_path
