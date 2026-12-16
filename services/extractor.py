from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Iterable

from services.annotation_zones import reference_tables
from services.engineering import geometry_raw_texts, parse_engineering_items
from services.general_tolerances import table_items
from services.regions import (
    ORIGINAL_PIXELS,
    TITLE_CORNER_X,
    TITLE_CORNER_Y,
    analyze_regions,
    region_of_blocks,
)
from services.textnorm import normalize_line as _normalize_line
from services.textnorm import normalize_text as normalize_engineering_text
from services.title_cells import cells, grade_options
from services.tolerance_pairs import pair_cross_block_tolerances
from services.validator import RULE_VERSION, compute_completeness, validate_result

SCHEMA_VERSION = "2026.10-b0.1"

PART_LABEL_RE = re.compile(
    r"(?:(?:零件号|零件编号|图号|图纸编号|件号|产品编号)\s*[:：]?|"
    r"(?:PART|DRAWING|DWG)\s*(?:NO\.?|NUMER|NUMBER)\b(?:\s*[:：]|(?<=\.)|\s+))"
    r"\s*([A-Za-z0-9][A-Za-z0-9._\-/]{1,})",
    re.IGNORECASE,
)
PART_GENERIC_RE = re.compile(
    r"(?<![A-Za-z0-9])([A-Z]{1,6}[-_/]?\d{2,8}(?:[-_/][A-Z0-9]+)*)(?![A-Za-z0-9])",
    re.IGNORECASE,
)
TITLE_LABEL_RE = re.compile(
    r"(?:图纸名称|标题|图名|名称|TITLE|DRAWING\s+TITLE)\s*[:：]?\s*(.+)",
    re.IGNORECASE,
)
MATERIAL_LABEL_RE = re.compile(
    r"(?:材料|材质|MATERIAL|MAT\.)\s*[:：]?\s*([^\n]{1,80})",
    re.IGNORECASE,
)
MATERIAL_DICT_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:"
    r"Q235[A-Z]?|Q345[A-Z]?|Q195[A-Z]?|"
    r"45(?:#|钢)|40Cr|42CrMo|20CrMnTi|38CrMoAl|"
    # 不锈钢牌号必须带 SUS 前缀或中文说明，避免把裸数字 304 当成材料。
    r"SUS\s?\d{3}[A-Z]?|304不锈钢|316不锈钢|"
    r"6061|7075|AL6061|"
    r"HT200|HT250|ZG230-450|"
    r"不锈钢|碳钢|合金钢|铝合金|黄铜|青铜|铸铁|尼龙|橡胶"
    r")(?![A-Za-z0-9])",
    re.IGNORECASE,
)
DIMENSION_LABEL_RE = re.compile(
    r"(?:尺寸|规格|SIZE|DIM(?:ENSION)?S?)\s*[:：]?\s*([^\n]{1,160})",
    re.IGNORECASE,
)
DIMENSION_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:"
    r"(?:Ø|R|M)\s*\d+(?:\.\d+)?(?:[×xX*]\s*\d+(?:\.\d+)?)*"
    r"(?:\s*[±＋+]\s*\d+(?:\.\d+)?)?|"
    r"\d+(?:\.\d+)?\s*[×xX*]\s*\d+(?:\.\d+)?"
    r"(?:\s*[×xX*]\s*\d+(?:\.\d+)?)*"
    r"(?:\s*[±＋+]\s*\d+(?:\.\d+)?)?|"
    r"\d+(?:\.\d+)?\s*[±＋+]\s*\d+(?:\.\d+)?"
    r")",
    re.IGNORECASE,
)
REMARK_LABEL_RE = re.compile(
    r"(?:备注|技术要求|技术条件|说明|NOTE|REMARKS?|"
    r"TECHNICAL\s+REQUIREMENTS?)\s*[:：]?\s*(.*)",
    re.IGNORECASE,
)


# 标题兜底时必须排除的工程标记行，避免把 Ra3.2、R5、M8、C1 当作图纸名称。
TITLE_BLOCKED_SYMBOL_RE = re.compile(
    r"(?:Ø|±|°|(?<![A-Za-z])R[azA-Z]?\s*\d|(?<![A-Za-z])[MC]\s*\d)",
    re.IGNORECASE,
)


QUANTITY_LABEL_RE = re.compile(
    r"(?:数量|QTY|QUANTITY)\s*[:：]?\s*([^\n]{1,40})",
    re.IGNORECASE,
)
SURFACE_LABEL_RE = re.compile(
    r"(?:表面处理|表面工艺|SURFACE\s+TREATMENT)\s*[:：]?\s*([^\n]{1,60})",
    re.IGNORECASE,
)
VOLTAGE_LABEL_RE = re.compile(
    r"(?:额定电压|工作电压|电压|VOLTAGE)\s*[:：]?\s*([^\n]{1,50})",
    re.IGNORECASE,
)
WIRE_LABEL_RE = re.compile(
    r"(?:导线规格|线径|电缆规格|WIRE\s+SPEC)\s*[:：]?\s*([^\n]{1,60})",
    re.IGNORECASE,
)
FUNCTION_LABEL_RE = re.compile(
    r"(?:功能|用途|控制方式|FUNCTION)\s*[:：]?\s*([^\n]{1,60})",
    re.IGNORECASE,
)


def _get_value(block: Any, key: str, default: Any = "") -> Any:
    if isinstance(block, dict):
        return block.get(key, default)
    return getattr(block, key, default)


# 字段类型的中文展示名；页面直接消费 type_label，避免显示英文枚举。
FIELD_TYPE_LABELS = {
    "drawing_number": "图号",
    "part_number": "零件号",
    "title": "名称",
    "material": "材料",
    "scale": "比例",
}


def iter_text_blocks(blocks: Iterable[Any]) -> list[dict[str, Any]]:
    """归一化 OCR 块并补稳定块ID。

    块ID优先取云响应自带的 block_id；缺失时按 b{序号:03d} 生成，
    与前端 adaptDocument 的兜底规则和 T04 样例（b001）保持一致。
    """

    normalized: list[dict[str, Any]] = []
    for index, block in enumerate(blocks):
        text = _normalize_line(str(_get_value(block, "text", "")))
        if not text:
            continue
        raw_id = _get_value(block, "block_id", None) or _get_value(block, "id", None)
        confidence = _get_value(block, "confidence", None)
        normalized.append(
            {
                "text": text,
                "left": float(_get_value(block, "left", 0) or 0),
                "top": float(_get_value(block, "top", 0) or 0),
                "width": float(_get_value(block, "width", 0) or 0),
                "height": float(_get_value(block, "height", 0) or 0),
                "block_id": str(raw_id) if raw_id else f"b{index + 1:03d}",
                "confidence": None if confidence is None else float(confidence),
            }
        )
    return normalized


def blocks_to_lines_with_sources(
    blocks: Iterable[Any], y_tolerance: float = 14.0
) -> list[dict[str, Any]]:
    """按 OCR 坐标重组阅读顺序，并保留每行对应的块ID与最低置信度。

    这是给展示与旧键使用的“行视图”，横向多列会被拼成一行；
    字段与工程条目必须使用 iter_text_blocks 的块级视图，避免标题栏串列。
    """

    normalized = iter_text_blocks(blocks)
    if not normalized:
        return []

    normalized.sort(key=lambda item: (item["top"], item["left"]))
    groups: list[dict[str, Any]] = []
    for block in normalized:
        best_group: dict[str, Any] | None = None
        best_distance = y_tolerance + 1
        for group in groups:
            distance = abs(block["top"] - group["top"])
            if distance <= y_tolerance and distance < best_distance:
                best_group = group
                best_distance = distance
        if best_group is None:
            groups.append({"top": block["top"], "blocks": [block]})
        else:
            best_group["blocks"].append(block)
            tops = [item["top"] for item in best_group["blocks"]]
            best_group["top"] = sum(tops) / len(tops)

    lines: list[dict[str, Any]] = []
    for group in sorted(groups, key=lambda item: item["top"]):
        ordered = sorted(group["blocks"], key=lambda item: item["left"])
        confidences = [
            item["confidence"] for item in ordered if item["confidence"] is not None
        ]
        lines.append(
            {
                "text": " ".join(item["text"] for item in ordered).strip(),
                "block_ids": [item["block_id"] for item in ordered],
                # 方案 6-1：多块合并时取最小值并说明口径。
                "confidence": min(confidences) if confidences else None,
            }
        )
    return lines


def blocks_to_lines(blocks: Iterable[Any], y_tolerance: float = 14.0) -> list[str]:
    """按 OCR 坐标重组阅读顺序，减少整图 OCR 返回顺序不稳定的影响。"""

    return [
        line["text"]
        for line in blocks_to_lines_with_sources(blocks, y_tolerance)
        if line["text"]
    ]


def _split_values(value: str) -> list[str]:
    value = _normalize_line(value)
    value = re.sub(r"^(?:为|是)\s*", "", value)
    parts = re.split(r"[,，;；、|]", value)
    return [part.strip(" :-：") for part in parts if part.strip(" :-：")]


def _unique(values: Iterable[str], limit: int = 30) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        value = str(value).strip(" \t:-：,，;；")
        if not value:
            continue
        key = value.casefold()
        if key in seen:
            continue
        seen.add(key)
        result.append(value)
        if len(result) >= limit:
            break
    return result


def _extract_title(lines: list[str], filename: str) -> str:
    for line in lines:
        match = TITLE_LABEL_RE.search(line)
        if match:
            value = match.group(1).strip()
            if value:
                return value

    blocked_words = (
        "零件号",
        "图号",
        "材料",
        "尺寸",
        "技术要求",
        "备注",
        "数量",
        "比例",
    )
    for line in lines[:10]:
        if len(line) < 2 or len(line) > 40:
            continue
        if any(word in line for word in blocked_words):
            continue
        if PART_GENERIC_RE.search(line) or DIMENSION_TOKEN_RE.search(line):
            continue
        # Ra3.2、Rz6.3、C1 等工程标记不能被当作图纸名称。
        if TITLE_BLOCKED_SYMBOL_RE.search(line):
            continue
        if MATERIAL_DICT_RE.search(line):
            continue
        return line
    return Path(filename).stem if filename else "未命名图纸"


def _extract_part_numbers(lines: list[str]) -> list[str]:
    found: list[str] = []
    for line in lines:
        for match in PART_LABEL_RE.finditer(line):
            found.append(match.group(1))

    for line in lines:
        # 材料标签行不参与零件号候选，避免 SUS304 同时成为材料和零件号。
        if MATERIAL_LABEL_RE.search(line):
            continue
        for match in PART_GENERIC_RE.finditer(line):
            token = match.group(1)
            upper = token.upper()
            if upper.startswith(("GB", "ISO", "DIN", "ASTM", "EN", "JIS")):
                continue
            if _is_material_like(token):
                continue
            if DIMENSION_TOKEN_RE.fullmatch(token):
                continue
            found.append(token)

    return _unique(found)


def _is_material_like(token: str) -> bool:
    """判断 token 是否更像材料牌号；材料不兼任零件号。"""

    token = str(token or "").strip()
    if not token:
        return False
    return bool(MATERIAL_DICT_RE.fullmatch(token))


def _extract_dimensions(lines: list[str]) -> list[str]:
    found: list[str] = []
    for line in lines:
        label_match = DIMENSION_LABEL_RE.search(line)
        if label_match:
            label_value = label_match.group(1)
            label_tokens = [
                match.group(0).strip()
                for match in DIMENSION_TOKEN_RE.finditer(label_value)
            ]
            if label_tokens:
                found.extend(label_tokens)
            else:
                found.extend(_split_values(label_value))
        found.extend(match.group(0).strip() for match in DIMENSION_TOKEN_RE.finditer(line))
    return _unique(found, limit=60)


def _extract_materials(lines: list[str]) -> list[str]:
    found: list[str] = []
    for line in lines:
        label_match = MATERIAL_LABEL_RE.search(line)
        if label_match:
            found.extend(_split_values(label_match.group(1)))
        found.extend(match.group(0) for match in MATERIAL_DICT_RE.finditer(line))
    return _unique(found)


def _extract_remarks(lines: list[str]) -> list[str]:
    found: list[str] = []
    for index, line in enumerate(lines):
        match = REMARK_LABEL_RE.search(line)
        if not match:
            continue
        value = match.group(1).strip()
        if value:
            found.append(value)
            continue
        for next_line in lines[index + 1 : index + 5]:
            if (
                REMARK_LABEL_RE.search(next_line)
                or PART_LABEL_RE.search(next_line)
                or TITLE_LABEL_RE.search(next_line)
                or MATERIAL_LABEL_RE.search(next_line)
                or DIMENSION_LABEL_RE.search(next_line)
            ):
                break
            if next_line:
                found.append(next_line)
    return _unique(found, limit=30)


def _extract_labeled_value(lines: list[str], pattern: re.Pattern[str]) -> str:
    for line in lines:
        match = pattern.search(line)
        if not match:
            continue
        value = match.group(1).strip(" \t:-：")
        if value:
            return value
    return ""


# 基础字段标签；图号与零件号分开保存，材料不兼任零件号。
FIELD_LABEL_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "drawing_number",
        re.compile(
            r"(?:(?:图号|图纸编号)\s*[:：]?|"
            r"(?:DWG|DRAWING)\s*(?:NO\.?|NUMER|NUMBER)\b(?:\s*[:：]|(?<=\.)|\s+))"
            r"\s*(?P<value>[A-Za-z0-9][A-Za-z0-9._\-/]{1,})",
            re.IGNORECASE,
        ),
    ),
    (
        "part_number",
        re.compile(
            r"(?:(?:零件号|零件编号|件号|产品编号)\s*[:：]?|"
            r"PART\s*(?:NO\.?|NUMER|NUMBER)\b(?:\s*[:：]|(?<=\.)|\s+))"
            r"\s*(?P<value>[A-Za-z0-9][A-Za-z0-9._\-/]{1,})",
            re.IGNORECASE,
        ),
    ),
    (
        "title",
        re.compile(
            r"(?:图纸名称|图纸标题|图名|标题|名称|DRAWING\s+TITLE|TITLE)"
            r"\s*[:：]?\s*(?P<value>[^\n]{1,60})",
            re.IGNORECASE,
        ),
    ),
    (
        "material",
        re.compile(
            r"(?:材料|材质|MATERIAL|MAT\.)\s*[:：]?\s*(?P<value>[^\n]{1,80})",
            re.IGNORECASE,
        ),
    ),
    (
        "scale",
        re.compile(
            r"(?:比例|\bSCALE)\s*[:：]?\s*(?P<value>\d+(?:\.\d+)?\s*[:：]\s*\d+(?:\.\d+)?)",
            re.IGNORECASE,
        ),
    ),
)

# 用于截断“同一行含多个标签”的标题栏；只做值边界，不参与字段判定。
NEXT_LABEL_RE = re.compile(
    r"(?:图号|图纸编号|零件号|零件编号|件号|产品编号|图纸名称|图纸标题|图名|"
    r"标题|名称|材料|材质|比例|数量|表面处理|技术要求|技术条件|备注|"
    r"TITLE|MATERIAL|SCALE|PART\s*(?:NO\.?|NUMER|NUMBER)|DWG\s*(?:NO\.?|NUMER|NUMBER)|QTY|NOTE)",
    re.IGNORECASE,
)


def _clean_field_value(line: str, match: re.Match[str]) -> str:
    value_start = match.start("value")
    next_label = NEXT_LABEL_RE.search(line, match.end())
    end = next_label.start() if next_label and next_label.start() > value_start else len(line)
    return line[value_start:end].strip(" \t:：,，;；")


# 只有标签、没有值的块，用于和右侧或下方最近的值块关联。
FIELD_LABEL_ONLY_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "drawing_number",
        re.compile(
            r"(?:图号|图纸编号|DWG\s*(?:NO\.?|NUMER|NUMBER)|DRAWING\s*(?:NO\.?|NUMER|NUMBER))",
            re.IGNORECASE,
        ),
    ),
    (
        "part_number",
        re.compile(r"(?:零件号|零件编号|件号|产品编号|PART\s*(?:NO\.?|NUMER|NUMBER))", re.IGNORECASE),
    ),
    (
        "title",
        re.compile(r"(?:图纸名称|图纸标题|图名|标题|名称|DRAWING\s+TITLE|TITLE)", re.IGNORECASE),
    ),
    ("material", re.compile(r"(?:材料|材质|MATERIAL|MAT\.)", re.IGNORECASE)),
    ("scale", re.compile(r"(?:比例|SCALE)", re.IGNORECASE)),
)

# 标题栏里的非目标表头/单位标签，避免分块关联时被抓成相邻字段的值。
NON_VALUE_LABEL_RE = re.compile(
    r"(?:TOLERANCES?|DATE|DRAWN(?:\s+BY)?|APPROVED(?:\s+BY)?|SHEET|REV(?:\.|ISION)?|"
    r"FINISH|WEIGHT|UNITS?|MM|MILLIMETERS?|CM|INCH(?:ES)?|毫米|厘米|英寸|日期|页码|审核|制图|版次|"
    r"签名|签字|设计|校核|批准|工艺|标准化|重量|修订|图纸|工程图号|不调整工程图比例|版本|图纸标记|图样标记|阶段标记|"
    r"图纸\s*\d+\s*\(共\s*\d+\)|(?:重量|WEIGHT)\s*[:：]?\s*\d+(?:[.,]\d+)?|"
    r"(?:DATE|日期)\s*[:：]?\s*\d[\d\-/]+|(?:SHEET|页码)\s*[:：]?\s*\d+\s*/\s*\d+)",
    re.IGNORECASE,
)

ROW_TOLERANCE = 14.0
NEXT_ROW_TOLERANCE = 44.0
COLUMN_TOLERANCE = 60.0
RIGHT_VALUE_MAX_GAP = 180.0
MAX_VALUE_LENGTH = 40


def _is_label_block(text: str) -> bool:
    stripped = text.strip(" \t:：")
    return any(pattern.fullmatch(stripped) for _, pattern in FIELD_LABEL_ONLY_PATTERNS)


def _contains_label(text: str) -> bool:
    return any(pattern.search(text) for _, pattern in FIELD_LABEL_ONLY_PATTERNS)


def _horizontal_overlap(first: dict[str, Any], second: dict[str, Any]) -> bool:
    first_width = float(first.get("width") or 0.0)
    second_width = float(second.get("width") or 0.0)
    if first_width <= 0 or second_width <= 0:
        return False
    first_right = float(first["left"]) + first_width
    second_right = float(second["left"]) + second_width
    return min(first_right, second_right) > max(float(first["left"]), float(second["left"]))


def _value_block_allowed(candidate: dict[str, Any], label: dict[str, Any]) -> bool:
    text = str(candidate.get("text", "")).strip()
    if not text or text == label.get("text"):
        return False
    if label["text"].strip(" :").upper() in ("材料", "材质", "MATERIAL") and re.fullmatch(r"A[0-6]|[A-Z]", text):
        return False
    if len(text) > MAX_VALUE_LENGTH:
        return False
    if _is_label_block(text) or _contains_label(text):
        return False
    if NON_VALUE_LABEL_RE.fullmatch(text.strip(" \t:：.")):
        return False
    return True


def _find_right_value(
    label: dict[str, Any],
    text_blocks: list[dict[str, Any]],
    *,
    max_gap: float | None = None,
) -> dict[str, Any] | None:
    """同一行右侧最近的值块；标题栏“标签|值”分列时使用。"""

    label_width = max(float(label.get("width") or 0.0), 0.0)
    label_right = float(label["left"]) + label_width
    best: dict[str, Any] | None = None
    best_distance: float | None = None
    for candidate in text_blocks:
        if candidate is label:
            continue
        if abs(candidate["top"] - label["top"]) > ROW_TOLERANCE:
            continue
        if candidate["left"] <= label["left"]:
            continue
        if max_gap is not None and label_width > 0 and candidate["left"] - label_right > max_gap:
            continue
        if not _value_block_allowed(candidate, label):
            continue
        distance = candidate["left"] - label["left"]
        if best_distance is None or distance < best_distance:
            best = candidate
            best_distance = distance
    return best


def _find_below_value(
    label: dict[str, Any], text_blocks: list[dict[str, Any]]
) -> dict[str, Any] | None:
    """下一行同列或水平重叠的最近值块；标签在上、值在下的版式使用。"""

    best: dict[str, Any] | None = None
    best_score: tuple[float, float] | None = None
    for candidate in text_blocks:
        if candidate is label:
            continue
        delta_top = candidate["top"] - label["top"]
        # 标题格的字号随整图分辨率变化。只在列对齐且已贴近标签下沿时放宽固定像素上限。
        if delta_top <= 0 or delta_top > max(NEXT_ROW_TOLERANCE, 1.5 * label.get("height", 0)):
            continue
        left_gap = abs(candidate["left"] - label["left"])
        if left_gap > COLUMN_TOLERANCE and not _horizontal_overlap(candidate, label):
            continue
        if not _value_block_allowed(candidate, label):
            continue
        score = (delta_top, left_gap)
        if best_score is None or score < best_score:
            best = candidate
            best_score = score
    return best


def _merge_fields(fields: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """同类型同值合并来源；不同值保留为多个候选，交给校核判冲突。"""

    merged: dict[tuple[str, str], dict[str, Any]] = {}
    order: list[tuple[str, str]] = []
    for item in fields:
        key = (str(item["type"]), str(item["value"]).strip().casefold())
        if key not in merged:
            merged[key] = dict(item)
            order.append(key)
            continue
        target = merged[key]
        target["source_block_ids"] = _unique(
            [*target["source_block_ids"], *item["source_block_ids"]], limit=50
        )
        confidences = [
            value
            for value in (target.get("ocr_confidence"), item.get("ocr_confidence"))
            if value is not None
        ]
        target["ocr_confidence"] = min(confidences) if confidences else None
        if target.get("value_origin") != item.get("value_origin"):
            target["value_origin"] = "ocr"

    result: list[dict[str, Any]] = []
    for index, key in enumerate(order, start=1):
        item = merged[key]
        item["field_id"] = f"F{index:02d}"
        result.append(item)
    return result


BORDER_ZONE_MARGIN_X = 0.045
BORDER_ZONE_MARGIN_Y = 0.05
BORDER_ZONE_TICK_RE = re.compile(r"\d{1,2}")

AUX_TABLE_TITLE_RE = re.compile(
    r"\b(?:BEND\s+TABLE|REVISION\s+HISTORY|REV\.?\s+HISTORY)\b|"
    r"(?:折弯表|修订记录|修改记录|更改记录)",
    re.IGNORECASE,
)
_TABLE_CALLOUT_TOKEN_RE = re.compile(
    r"^(?:\d+(?:\.\d+)?|(?:Ø|R|M|C)\s*\d+(?:\.\d+)?)$",
    re.IGNORECASE,
)

LENGTH_UNIT_ALIASES: dict[str, str] = {
    "mm": "mm",
    "millimeter": "mm",
    "millimeters": "mm",
    "毫米": "mm",
    "cm": "cm",
    "centimeter": "cm",
    "centimeters": "cm",
    "厘米": "cm",
    "inch": "inch",
    "inches": "inch",
    "in": "inch",
    "英寸": "inch",
}
_LENGTH_UNIT_CELL_LABEL_RE = (
    r"(?:尺寸单位|线性单位|单位|(?:(?:LINEAR|LENGTH|DIMENSION(?:AL)?)\s+)?UNITS?(?:\s+OF\s+MEASURE)?)"
)
EXPLICIT_UNIT_LINE_RE = re.compile(
    r"(?:^|(?<=[.;!?。；]))\s*(?:\d{1,2}[.)]\s*)?"
    r"(?:(?:GENERAL\s+NOTES?|NOTES?|说明|备注)\s*[:：]\s*)?"
    r"(?:(?:UNLESS\s+OTHERWISE\s+(?:SPECIFIED|NOTED|INDICATED))\s*[,;:]?\s*)?"
    rf"(?:{_LENGTH_UNIT_CELL_LABEL_RE}(?:\s+IN\b)?|"
    r"尺寸\s*(?:使用|采用|均为)|(?:ALL\s*)?DIMENSIONS\s*(?:ARE\s*)?IN)"
    r"\s*[:：]?\s*[(\[]?\s*(?P<unit>mm|millimeters?|毫米|cm|centimeters?|厘米|"
    r"inch(?:es)?|in(?!\s*[A-Za-z0-9_(\[])|英寸)(?![A-Za-z0-9])",
    re.IGNORECASE,
)
UNIT_LABEL_ONLY_RE = re.compile(rf"^{_LENGTH_UNIT_CELL_LABEL_RE}(?:\s+IN)?$", re.IGNORECASE)
# 后置的适用范围不能冒充全图声明；通常的 UNLESS OTHERWISE NOTED 全图例外仍允许。
_UNIT_LOCAL_SCOPE_RE = re.compile(
    r"^[\s,;:.()\[\]]*(?:FOR\s+(?:REFERENCE|(?:THIS\s+)?(?:DETAIL|FIGURE|VIEW|SCALE))\b|"
    r"(?:ON|IN)\s+(?:THIS\s+)?(?:DETAIL|FIGURE|VIEW)\b|REF(?:ERENCE)?\s+ONLY\b|"
    r"仅供参考|仅用于|参考用)",
    re.IGNORECASE,
)
STANDALONE_UNIT_RE = re.compile(
    r"^(?P<unit>mm|millimeters?|毫米|cm|centimeters?|厘米|inch(?:es)?|英寸)$",
    re.IGNORECASE,
)
# 单位值里可能并列多种单位（MM / INCH、MM/INCH、MM OR INCH）。只认显式分隔符，
# 避免把「UNITS IN MM」「UNITS: MM 0.5」这类相邻文本误当成第二种单位。
UNIT_CHAIN_SEPARATOR_RE = re.compile(
    r"(?:\s*(?:[/、,，&;；|+\-]|\bOR\b|\bAND\b|或|和)\s*)+",
    re.IGNORECASE,
)
CHAINED_UNIT_RE = re.compile(
    r"(?P<unit>millimeters?|centimeters?|inch(?:es)?|"
    r"in(?=\s*(?:$|[/、,，&;；|+\-)\]]|\bOR\b|\bAND\b|或|和|\.(?=\s|$)))|mm|cm|毫米|厘米|英寸)"
    r"(?![A-Za-z])",
    re.IGNORECASE,
)
# 单位值可能被括号包起来（UNITS IN (MM) / (INCH)），匹配与串联时都要容许括号。
_UNIT_WRAP_OPEN_RE = re.compile(r"\s*[(\[]\s*")
_UNIT_WRAP_CLOSE_RE = re.compile(r"(?:\s*[)\]]\s*)+")
DEFAULT_LENGTH_TYPES = frozenset({"linear", "diameter", "radius", "chamfer", "thread"})

_SKIP_TITLE_METADATA_RE = re.compile(
    r"(?:(?:DATE|日期)\s*[:：]?\s*\d[\d\-/]+|"
    r"(?:SHEET|页码)\s*[:：]?\s*\d+\s*/\s*\d+|"
    r"\d{1,2}\s*/\s*\d{1,2}|"
    r"(?:REV(?:\.|ISION)?|版次)\s*[:：]?\s*[A-Z0-9]{1,3}|"
    r"(?:ANGLE|ANGULAR|TOLERANCES?|未注公差)\s*[±＋].*|"
    r"\.?X+\s*[±＋]\s*\.?\d+(?:\.\d+)?)",
    re.IGNORECASE,
)

# 材料牌号、下料文件名、折弯系数和工艺说明保留在原文，不能拆成独立的视图尺寸。
_NON_DIMENSION_NOTE = re.compile(
    r"(?:[\d.]+mm\s*)?\d{3,4}(?:-[A-Z]\d+)?\s*(?:铝合金|不锈钢(?:方管|管|板)?)$"
    r"|(?:\d+[*×]?/?\s*)?(?:外径\s*[\d.]+×[\d.]+(?:\s*mm)?\s*(?:壁厚|$)|[\d.]+×[\d.]+\s*mm\s*壁厚)"
    r"|(?:\d+\s*(?:[根件]一组|个.+焊接)|\d{3,4}不锈钢圆管$)"
    r"|(?:ESCALA\s*\d+(?:[.,]\d+)?\s*:\s*\d+(?:[.,]\d+)?\s*$|Parte\s*del\s*c[ou]njunto\s*:)"
    r"|(?:\d+\s*\)\s*(?:Pintar|Aplicar|Acabado)\b|Ajustar\s*las\s*medidas|Las\s+\d+\s+tuercas\b)"
    r"|(?:Sheet\s*Size\s*:?\s*[AB]\d\b|\d+\s*[*]+\s*(?:Reference\s*dimensions?|Dimensions?\s*provided))"
    r"|(?:\d+\s*)?(?:File\s*.*\.dxf|General\s*[tf]olerance(?:s?\b|s?(?:DIN|IS[O0]))|Deburr\s*and\s*break|Coating\s*:)"
    r"|(?:\d+\s*)?(?:Inner\s*b[ae]nding\s*)?R\s*=.*\bK\s*(?:-?\s*Factor\s*)?="
    r"|(?:(?:[A-Z](?:-[A-Z])?|[Il]sometric|\[)\s*)?\(\s*\d+\s*:\s*\d+(?:\.\d+)?\s*\)$",
    re.I,
)


_LIST_TEXT = re.compile(
    r"^[*.\s]*(?:Reference\s*dimensions?|Dimensions?\s*provided|All\s*dimensions?|"
    r"File.*\.dxf|General\s*[tf]olerance|Deburr|Coating|Inner\s*b[ae]nding|"
    r"去毛刺|表面处理|未注公差|未注尺寸|锐边|未注倒角)", re.I,
)


def _list_indices(blocks):
    """用多行对齐的说明正文划出窄序号列，供主识别、转正和漏检搜索共用。"""
    notes = [b for b in blocks if b["height"] > 0 and _LIST_TEXT.match(b["text"])]
    columns = []
    for line in notes:
        h = line["height"]
        if any(abs(line["left"] - row["left"]) <= h
               and 0.55 * h < abs(line["top"] - row["top"]) <= 4 * h for row in notes):
            x, y = line["left"], line["top"]
            columns.append((x - 2.1 * h, y - 0.1 * h, x, y + 1.1 * h))
    indices = {
        b["block_id"] for b in blocks
        if re.fullmatch(r"\d{1,2}[.、]?", b["text"])
        and any(l <= b["left"] and _block_right(b) <= r
                and u <= b["top"] + b["height"] / 2 <= d for l, u, r, d in columns)
    }
    return indices, columns


def _block_right(block: dict[str, Any]) -> float:
    return float(block["left"]) + max(float(block.get("width") or 0.0), 0.0)


def _block_bottom(block: dict[str, Any]) -> float:
    return float(block["top"]) + max(float(block.get("height") or 0.0), 0.0)


def _has_block_position(block: dict[str, Any]) -> bool:
    return any(float(block.get(key) or 0.0) != 0.0 for key in ("left", "top", "width", "height"))


def _auxiliary_table_block_ids(
    text_blocks: list[dict[str, Any]],
    region_map: dict[str, str],
    title_region_ids: set[str],
) -> set[str]:
    """识别折弯表、修订记录等非尺寸辅助表格，避免把表内行号/角度当零件尺寸。"""

    positioned = [
        block
        for block in text_blocks
        if _has_block_position(block) and region_map.get(block["block_id"]) not in title_region_ids
    ]
    if not positioned:
        return set()

    table_ids: set[str] = set()
    for anchor in positioned:
        if not AUX_TABLE_TITLE_RE.search(str(anchor.get("text") or "")):
            continue
        table_ids.add(anchor["block_id"])
        anchor_top = float(anchor["top"])
        anchor_left = float(anchor["left"])
        anchor_right = _block_right(anchor)
        anchor_center_x = (anchor_left + anchor_right) / 2.0
        anchor_height = max(float(anchor.get("height") or 20.0), 16.0)
        # 大图的修订表左端 Rev. 列可能离标题中心超过原先的 650px。
        horizontal_scale = max(1.0, anchor_height / 32.0)

        below_blocks = sorted(
            (
                block
                for block in positioned
                if float(block["top"]) > anchor_top
                and abs(((float(block["left"]) + _block_right(block)) / 2.0) - anchor_center_x)
                <= 650.0 * horizontal_scale
            ),
            key=lambda item: (float(item["top"]), float(item["left"])),
        )
        bands: list[list[dict[str, Any]]] = []
        for block in below_blocks:
            if not bands or float(block["top"]) - float(bands[-1][0]["top"]) > 18.0:
                bands.append([block])
            else:
                bands[-1].append(block)
        if not bands:
            continue

        # 用紧邻标题下方的表头行确定表格横坐标跨度，避免把同行空白另一侧的视图尺寸吞进来。
        first_band = bands[0]
        table_left = anchor_left - 120.0
        table_right = anchor_right + 120.0
        if float(first_band[0]["top"]) - anchor_top <= max(65.0, anchor_height * 3.0):
            header_candidates = [
                block
                for block in first_band
                if not _TABLE_CALLOUT_TOKEN_RE.fullmatch(str(block.get("text") or "").strip())
            ]
            cluster = [
                block
                for block in header_candidates
                if _block_right(block) >= anchor_left - 160.0 * horizontal_scale
                and float(block["left"]) <= anchor_right + 160.0 * horizontal_scale
            ]
            changed = bool(cluster)
            while changed:
                changed = False
                cluster_left = min(float(item["left"]) for item in cluster)
                cluster_right = max(_block_right(item) for item in cluster)
                for block in header_candidates:
                    if block in cluster:
                        continue
                    if (
                        _block_right(block) >= cluster_left - 320.0 * horizontal_scale
                        and float(block["left"]) <= cluster_right + 320.0 * horizontal_scale
                    ):
                        cluster.append(block)
                        changed = True
            if cluster:
                table_left = min(float(item["left"]) for item in cluster) - 35.0
                table_right = max(_block_right(item) for item in cluster) + 35.0

        # 确定表宽后仅按表列范围内的块重组行带，防止右侧紧邻的视图尺寸（如 13.6）隔断折弯表下一行。
        col_blocks = [
            block
            for block in below_blocks
            if _block_right(block) >= table_left and float(block["left"]) <= table_right
        ]
        col_bands: list[list[dict[str, Any]]] = []
        for block in col_blocks:
            if not col_bands or float(block["top"]) - float(col_bands[-1][0]["top"]) > 18.0:
                col_bands.append([block])
            else:
                col_bands[-1].append(block)

        prev_bottom = _block_bottom(anchor)
        for band in col_bands[:25]:
            band_top = min(float(block["top"]) for block in band)
            row_height = max(float(block.get("height") or 20.0) for block in band)
            # 小图中固定的 32px 可跨过两行，把表下方的视图尺寸一起吞入。
            if band_top - prev_bottom > max(min(32.0, anchor_height), row_height * 1.1):
                break
            for block in band:
                table_ids.add(block["block_id"])
            prev_bottom = max(_block_bottom(block) for block in band)

    return table_ids


def _match_unit_token(text: str, position: int) -> tuple[str, int] | None:
    """匹配一个可带括号的单位 token，返回（规范单位, 结束位置）。"""

    opened = _UNIT_WRAP_OPEN_RE.match(text, position)
    token = CHAINED_UNIT_RE.match(text, opened.end() if opened else position)
    if not token:
        return None
    canonical = LENGTH_UNIT_ALIASES.get(token.group("unit").lower())
    if not canonical:
        return None
    end = token.end()
    closed = _UNIT_WRAP_CLOSE_RE.match(text, end)
    if closed:
        end = closed.end()
    return canonical, end


def _chained_units_after(text: str, start: int) -> set[str]:
    """采集单位值中用分隔符串联的后续单位，如「(MM) / (INCH)」里的 INCH。"""

    units: set[str] = set()
    position = start
    trailing = _UNIT_WRAP_CLOSE_RE.match(text, position)
    if trailing:
        position = trailing.end()
    while True:
        separator = UNIT_CHAIN_SEPARATOR_RE.match(text, position)
        if not separator:
            return units
        matched = _match_unit_token(text, separator.end())
        if not matched:
            return units
        canonical, position = matched
        units.add(canonical)


def _unit_value_units(text: str) -> set[str]:
    """把独立的单位值整段解析成单位集合，单值与并列写法（MM、IN、MM / INCH）都算。

    标题栏里「UNITS:」与「MM / INCH」常被 OCR 拆成两个块，必须同样按冲突处理。
    """

    value = text.strip()
    if not value:
        return set()
    parts = [
        part.strip()
        for part in UNIT_CHAIN_SEPARATOR_RE.split(value)
        if part.strip()
    ]
    if not parts:
        return set()
    units: set[str] = set()
    for part in parts:
        matched = _match_unit_token(part, 0)
        if not matched:
            return set()
        canonical, end = matched
        if part[end:].strip():
            return set()
        units.add(canonical)
    return units


def _paired_unit_cells(
    label: dict[str, Any],
    text_blocks: list[dict[str, Any]],
    region_map: dict[str, str],
    title_region_ids: set[str],
):
    """A literal label is required; pair only nearby cells with no intervening content."""
    right = _block_right(label)
    bottom = _block_bottom(label)
    for candidate in text_blocks:
        if candidate is label:
            continue
        text = str(candidate.get("text") or "").strip(" \t:：.")
        units = _unit_value_units(text)
        if not units:
            continue
        height = max(1.0, label["height"], candidate["height"])
        horiz_gap = candidate["left"] - right
        same_row = (
            abs(candidate["top"] - label["top"]) <= max(ROW_TOLERANCE, 0.6 * height)
            and candidate["left"] > label["left"]
            and -0.25 * height <= horiz_gap <= min(RIGHT_VALUE_MAX_GAP, 4.0 * height)
        )
        label_region = region_map.get(label["block_id"])
        below = (
            label_region in title_region_ids and label_region == region_map.get(candidate["block_id"])
            and 0 <= candidate["top"] - bottom <= min(NEXT_ROW_TOLERANCE, 1.5 * height)
            and _horizontal_overlap(candidate, label)
        )
        intervenes = any(
            other is not candidate and other is not label
            and str(other.get("text") or "").strip()
            and not _unit_value_units(str(other.get("text") or "").strip(" \t:：."))
            and (
                (same_row and right <= other["left"] < candidate["left"]
                 and abs(other["top"] - label["top"]) <= max(ROW_TOLERANCE, 0.6 * height))
                or (below and bottom <= other["top"] < candidate["top"]
                    and _horizontal_overlap(other, label))
            )
            for other in text_blocks
        )
        if (same_row or below) and not intervenes:
            yield units, candidate["block_id"]


def _default_length_unit_evidence(
    text_blocks: list[dict[str, Any]],
    region_map: dict[str, str],
    title_region_ids: set[str],
) -> dict[str, Any]:
    """Only sheet-wide written declarations or a matched unit-label cell have authority."""
    found: dict[str, set[str]] = {}
    for block in text_blocks:
        text = str(block.get("text") or "").strip()
        if not text:
            continue
        if UNIT_LABEL_ONLY_RE.fullmatch(text.strip(" \t:：.")):
            for units, source_id in _paired_unit_cells(block, text_blocks, region_map, title_region_ids):
                for unit in units:
                    found.setdefault(unit, set()).update({block["block_id"], source_id})
            continue
        for match in EXPLICIT_UNIT_LINE_RE.finditer(text):
            if _UNIT_LOCAL_SCOPE_RE.match(text[match.end():]):
                continue
            units = _chained_units_after(text, match.end())
            units.add(LENGTH_UNIT_ALIASES[match.group("unit").lower()])
            for unit in units:
                refs = found.setdefault(unit, set())
                if block.get("block_id"):
                    refs.add(block["block_id"])
    return {
        "status": "declared" if len(found) == 1 else "conflicting" if found else "unknown",
        "unit": next(iter(found)) if len(found) == 1 else None,
        "source_block_ids": sorted({key for refs in found.values() for key in refs}),
    }


def _detect_default_length_unit(
    text_blocks: list[dict[str, Any]],
    region_map: dict[str, str],
    title_region_ids: set[str],
) -> str | None:
    return _default_length_unit_evidence(text_blocks, region_map, title_region_ids)["unit"]


def _apply_default_units(
    engineering_items: list[dict[str, Any]],
    default_length_unit: str | None,
) -> None:
    for item in engineering_items:
        if item.get("unit") is not None:
            continue
        item_type = item.get("type")
        if item_type in DEFAULT_LENGTH_TYPES and default_length_unit:
            item["unit"] = default_length_unit
        elif item_type == "angle":
            item["unit"] = "deg"


def _should_skip_engineering_block(
    block: dict[str, Any],
    auxiliary_table_ids: set[str],
    region_map: dict[str, str],
    title_region_ids: set[str],
) -> bool:
    block_id = block.get("block_id")
    if block_id in auxiliary_table_ids:
        return True
    text = str(block.get("text") or "").strip()
    if re.match(r"^(?:TOLERANCES?\s*(?:ARE|:)\s*(?:±|\+/-)|Realizar\s+roscado\b)", text, re.I):
        return True
    # 带编号的单位声明以及明确开头的标准引用是上下文，不是视图区尺寸。
    # 单位推断/原文仍可使用该块。不要用某张图特有的日期或标准版本号来筛数字。
    if _NON_DIMENSION_NOTE.match(text) or re.match(
        r"^(?:\d{1,2}\s*[.)]\s*)?(?:(?:ASME|ANSI)\s*[A-Z]\s*\d+(?:\.\d+)?"
        r"|(?:ISO|ASTM|DIN|JIS|GB\s*/?\s*T)\s*[A-Z]?\s*\d{2,}"
        r"|UNITS?\s*[:：])", text, re.I,
    ):
        return True
    if region_map.get(block_id) in title_region_ids:
        if _SKIP_TITLE_METADATA_RE.fullmatch(text):
            return True
    return False


_LEADING_ZERO_INT_RE = re.compile(r"0\d*")


def _bare_number_allowed(
    block: dict[str, Any],
    region_map: dict[str, str],
    drawing_region_ids: set[str],
    image_meta: dict[str, Any] | None,
    coordinate_space: str,
    excluded_block_ids: set[str] | frozenset[str] = frozenset(),
    title_block_boxes: tuple[dict[str, float], ...] = (),
) -> bool:
    """裸数字能否按线性尺寸处理。

    视图区里的「25」「22.5」是真实尺寸标注；标题栏里的「2024」「1:2」「001」不是尺寸。
    区域判定依赖标题栏标签密度——标签没被 OCR 出来时，标题栏的数字会落进视图区兜底，
    因此这里再叠一道几何护栏：未检出标题栏时使用右下角先验兜底，已检出标题栏时收紧到真实标题栏框外围；
    同时拦截外围图框分度带、辅助表格与全零/前导零整数噪声。
    """

    block_id = block.get("block_id")
    if block_id in excluded_block_ids:
        return False
    if region_map.get(block_id) not in drawing_region_ids:
        return False
    if coordinate_space != ORIGINAL_PIXELS:
        # 演示坐标不对应原图，几何护栏无从判断；此时不放行裸数字。
        return False
    width = float((image_meta or {}).get("image_width") or 0)
    height = float((image_meta or {}).get("image_height") or 0)
    if not width or not height:
        return False
    left = float(block.get("left") or 0)
    top = float(block.get("top") or 0)
    if title_block_boxes:
        # 已检出真实标题栏时，只拦标题栏真实边界（含 24px 缓冲）及其右侧底带，不误伤上方视图尺寸。
        for bbox in title_block_boxes:
            tb_left = float(bbox.get("left") or width * TITLE_CORNER_X)
            tb_top = float(bbox.get("top") or height)
            if left >= tb_left - 24.0 and top >= tb_top - 24.0:
                return False
    elif left >= width * TITLE_CORNER_X and top >= height * TITLE_CORNER_Y:
        return False
    text = str(block.get("text") or "").strip()
    if _LEADING_ZERO_INT_RE.fullmatch(text):
        return False
    # 贴近图框四边外侧的纯整数分度号（1..8 / 1..4 / 边号）不按零件尺寸放行。
    if BORDER_ZONE_TICK_RE.fullmatch(text):
        right = left + max(float(block.get("width") or 0.0), 0.0)
        bottom = top + max(float(block.get("height") or 0.0), 0.0)
        if (
            top <= height * BORDER_ZONE_MARGIN_Y
            or bottom >= height * (1.0 - BORDER_ZONE_MARGIN_Y)
            or left <= width * BORDER_ZONE_MARGIN_X
            or right >= width * (1.0 - BORDER_ZONE_MARGIN_X)
        ):
            return False
    return True


def _candidate(kind, value, evidence):
    """相邻、多格及复读结果统一待核，包含最弱一块的置信度。"""
    scores = [b["confidence"] for b in evidence if b["confidence"] is not None]
    return {
        "field_id": "", "type": kind, "type_label": FIELD_TYPE_LABELS[kind],
        "value": value, "raw_text": " ".join(b["text"] for b in evidence),
        "source_block_ids": [b["block_id"] for b in evidence],
        "ocr_confidence": min(scores) if scores else None, "value_origin": "ocr_adjacent_block",
        "review_status": "needs_review",
    }


def _scan_fields(
    text_blocks: list[dict[str, Any]],
    region_map: dict[str, str] | None = None,
    title_region_ids: frozenset[str] | set[str] = frozenset(),
) -> list[dict[str, Any]]:
    """扫描基础字段并绑定来源块，供 C 做字段与原图联动。

    优先在同一块内取标签值；分块时先看同行近邻右块，再看下一行同列/重叠块，最后退回同行远右块。
    分块关联一律标记 needs_review，避免把几何邻近当成确定归属。
    """

    fields: list[dict[str, Any]] = []
    for block in text_blocks:
        text = str(block.get("text", ""))
        if re.fullmatch(r'["“]图样(?:名称|代号)["”]', text):
            continue
        matched_field: tuple[str, str] | None = None
        for field_type, pattern in FIELD_LABEL_PATTERNS:
            if field_type == "material" and re.search(r"<\s*material\s*>", text, re.I):
                continue
            match = pattern.search(text)
            if (
                field_type == "scale" and not match and region_map
                and region_map.get(block["block_id"]) in title_region_ids
            ):
                # 部分标题栏直接印缩放因子。保留原值，不补写 :1。
                match = re.fullmatch(r"(?:比例|SCALE)\s*[:：]?\s*(?P<value>\d+(?:\.\d+)?)", text, re.I)
            if not match:
                continue
            value = match.group("value") if field_type == "scale" else _clean_field_value(text, match)
            if value:
                matched_field = (field_type, value)
                break

        if matched_field:
            field_type, value = matched_field
            source_ids = [block["block_id"]]
            fields.append(
                {
                    "field_id": "",
                    "type": field_type,
                    "type_label": FIELD_TYPE_LABELS.get(field_type, field_type),
                    "value": value,
                    "raw_text": text,
                    "source_block_ids": source_ids,
                    # 契约：无法绑定来源时必须待复核，不呈现为确定结论。
                    "ocr_confidence": block.get("confidence"),
                    "value_origin": "ocr",
                    "review_status": "unreviewed" if source_ids else "needs_review",
                }
            )
            continue

        stripped = text.strip(" \t:：")
        if stripped == "名称" and any(
            other["text"] in ("签名", "签字") and other["left"] > block["left"]
            and abs(other["top"] - block["top"]) <= ROW_TOLERANCE
            for other in text_blocks
        ):
            # 会签表第一列的“名称”是人员栏，不指代零件名称。
            continue
        for field_type, pattern in FIELD_LABEL_ONLY_PATTERNS:
            if not pattern.fullmatch(stripped):
                continue
            if (field_type == "material" and region_map and region_map.get(block["block_id"]) in title_region_ids
                    and (options := grade_options(block, text_blocks))):
                fields.extend(_candidate(field_type, value, evidence) for value, evidence in options)
                break
            neighbor = (
                _find_right_value(block, text_blocks, max_gap=RIGHT_VALUE_MAX_GAP)
                or _find_below_value(block, text_blocks)
                or _find_right_value(block, text_blocks)
            )
            if neighbor is None:
                continue
            confidences = [
                value
                for value in (block.get("confidence"), neighbor.get("confidence"))
                if value is not None
            ]
            source_ids = [block["block_id"], neighbor["block_id"]]
            # 标题栏内同排唯一值属于结构化版式，可视为确定关联；
            # 其他区域的分块关联只算几何邻近，必须人工确认。
            in_title_block = bool(
                region_map
                and title_region_ids
                and region_map.get(block["block_id"]) in title_region_ids
                and region_map.get(neighbor["block_id"]) in title_region_ids
            )
            fields.append(
                {
                    "field_id": "",
                    "type": field_type,
                    "type_label": FIELD_TYPE_LABELS.get(field_type, field_type),
                    "value": str(neighbor["text"]).strip(" \t:："),
                    "raw_text": f"{text} {neighbor['text']}".strip(),
                    "source_block_ids": source_ids,
                    "ocr_confidence": min(confidences) if confidences else None,
                    "value_origin": "ocr_adjacent_block",
                    "review_status": "unreviewed" if in_title_block else "needs_review",
                }
            )
            break

    # 视图区局部放大图有自己的比例。标题栏内的多个候选仍交由校核判冲突。
    def title_scale(field):
        return field["type"] == "scale" and all(
            (region_map or {}).get(key) in title_region_ids for key in field["source_block_ids"]
        )

    if any(title_scale(f) for f in fields):
        fields = [f for f in fields if f["type"] != "scale" or title_scale(f)]
    return _merge_fields(fields)


def parse_document(
    blocks: Iterable[Any],
    filename: str = "",
    image_meta: dict[str, Any] | None = None,
    config: dict[str, Any] | None = None,
    coordinate_space: str = ORIGINAL_PIXELS,
    local_review=None,
) -> dict[str, Any]:
    """标准 OCR 块 → 字段、工程条目、校核项与来源。

    契约见 docs/contracts/fields.md。旧键（title、part_numbers、dimensions 等）
    保留，避免打断 A 的接口与 C 的页面消费。

    image_meta 必须是上传图的真实宽高；缺省时区域判定会退化，
    coordinate_space 不是 original_pixels 时区域结果不参与复核。
    """

    blocks = list(blocks)
    text_blocks = iter_text_blocks(blocks)
    region_report = analyze_regions(text_blocks, image_meta, coordinate_space)
    regions = region_report["regions"]
    region_map = region_of_blocks(regions)
    meta_lines = blocks_to_lines_with_sources(blocks)
    lines = [item["text"] for item in meta_lines]

    # 字段与条目使用块级视图：标题栏同一行常有多个独立列，
    # 合并成一行会把相邻列的值串进字段，导致材料、零件号等误归属。
    title_region_ids = {
        region["region_id"] for region in regions if region["type"] == "title_block"
    }
    panel_ids = {
        key for r in regions if r.get("method") == "signature_row+plan" for key in r["block_ids"]
    }
    panel = [b for b in text_blocks if b["block_id"] in panel_ids]
    # 工艺表头有时连成 MaterialPeso[g]，不能交给单行材料标签匹配。
    fields = _scan_fields([b for b in text_blocks if b["block_id"] not in panel_ids], region_map, title_region_ids)
    if title_region_ids and image_meta and coordinate_space == ORIGINAL_PIXELS:
        existing = {f["type"] for f in fields}
        read_cell = local_review.cell_text if local_review is not None else None
        for kind, value, evidence in cells(text_blocks, image_meta, read_cell, panel):
            ids = [b["block_id"] for b in evidence]
            if kind in existing:
                for field in fields:
                    if (kind == field["type"] == "scale" and read_cell and ids == field["source_block_ids"]
                            and field["value"].replace(" ", "") != value):
                        field.update(value=value, review_status="needs_review")
                continue
            candidate = _candidate(kind, value, evidence)
            candidate["field_id"] = f"F{len(fields) + 1:02d}"
            fields.append(candidate)
            existing.add(kind)
    title_sources = {
        key for field in fields for key in field["source_block_ids"]
        if region_map.get(key) in title_region_ids or (
            title_region_ids and field["value_origin"] == "ocr_adjacent_block"
            and field["review_status"] == "needs_review"
        )
    }
    # 视图区的裸数字是真实尺寸标注（「25」「22.5」没有符号），标题栏与技术要求区里的
    # 裸数字（图号、比例、日期、序号）不是尺寸。只放行视图区，并拦截辅助表格与边框刻度。
    drawing_region_ids = {
        region["region_id"] for region in regions if region["type"] == "drawing_area"
    }
    auxiliary_table_ids = _auxiliary_table_block_ids(
        text_blocks, region_map, title_region_ids
    )
    note_indices, columns = _list_indices(text_blocks) if coordinate_space == ORIGINAL_PIXELS else (set(), [])
    unit_evidence = _default_length_unit_evidence(text_blocks, region_map, title_region_ids)
    default_length_unit = unit_evidence["unit"]
    # 分段查表值不参与尺寸提取、局部复识或跨块配对，原始块和区域仍供查看。
    chart_ids = set()
    if coordinate_space == ORIGINAL_PIXELS:
        chart_ids, chart_boxes = reference_tables(text_blocks)
        chart_ids.update(panel_ids)
        if chart_ids:
            text_blocks = [b for b in text_blocks if b["block_id"] not in chart_ids]
            columns.extend(chart_boxes)
    title_block_boxes = tuple(
        region["bbox"]
        for region in regions
        if region["type"] == "title_block" and region.get("bbox")
    )
    if local_review is not None and coordinate_space == ORIGINAL_PIXELS:
        excluded = auxiliary_table_ids | note_indices
        eligible = {
            b["block_id"] for b in text_blocks
            if _bare_number_allowed(
                b, region_map, drawing_region_ids, image_meta, coordinate_space,
                excluded_block_ids=excluded, title_block_boxes=title_block_boxes,
            )
        }
        text_blocks = local_review.apply(text_blocks, eligible, regions, auxiliary_table_ids, columns=columns)
        region_map = region_of_blocks(regions)
    general, table_ids = [], set()
    if coordinate_space == ORIGINAL_PIXELS:
        general, table_ids = table_items(text_blocks, default_length_unit)
    skip = title_sources | note_indices | table_ids
    engineering_items = parse_engineering_items(
        [item["text"] for item in text_blocks],
        [
            {
                "block_ids": [item["block_id"]],
                "confidence": item.get("confidence"),
                "allow_bare_number": _bare_number_allowed(
                    item,
                    region_map,
                    drawing_region_ids,
                    image_meta,
                    coordinate_space,
                    excluded_block_ids=auxiliary_table_ids,
                    title_block_boxes=title_block_boxes,
                ),
                "skip_items": item["block_id"] in skip or _should_skip_engineering_block(
                    item, auxiliary_table_ids, region_map, title_region_ids
                ),
            }
            for item in text_blocks
        ],
    )
    _apply_default_units(engineering_items, default_length_unit)
    for row in general:
        row["item_id"] = f"E{len(engineering_items) + 1:02d}"
        engineering_items.append(row)

    # 字段与条目记录来源区域，供区域级校核与评测分层。
    for field in fields:
        first_block = next(iter(field.get("source_block_ids", [])), "")
        field["region_id"] = region_map.get(first_block)
    for item in engineering_items:
        first_block = next(iter(item.get("source_block_ids", [])), "")
        item["region_id"] = region_map.get(first_block)
        if local_review is not None and first_block.startswith("local-"):
            item["review_status"] = "needs_review"

    # 跨块公差：尺寸与偏差分处两块时保守配对，不唯一则不配。
    # 演示坐标是占位值，配出来的距离毫无几何意义，直接不配对。
    if coordinate_space == ORIGINAL_PIXELS:
        tolerance_report = pair_cross_block_tolerances(
            engineering_items, [b for b in text_blocks if b["block_id"] not in table_ids], region_map
        )
        unresolved = table_ids - {key for row in general for key in row["source_block_ids"]}
        tolerance_report["unpaired"].extend(
            {"block_id": b["block_id"], "text": b["text"], "reason": "ambiguous_table_row"}
            for b in text_blocks if b["block_id"] in unresolved
        )
    else:
        tolerance_report = {
            "pairs": [],
            "unpaired": [],
            "conflicts": [],
            "dangling_item_ids": [],
            "degraded": True,
            "degraded_reason": "坐标不是原图像素，跳过跨块公差配对",
        }
    dangling = set(tolerance_report.get("dangling_item_ids", []))
    if dangling:
        engineering_items = [
            item for item in engineering_items if item["item_id"] not in dangling
        ]
    # 直接定位框和其它复识/原始追溯块不是同一角色。保留工程条目真正用来定位的块，
    # 防止复读扩大框或宽的合并原块把两个同值标注当作同一处。
    for item in engineering_items:
        item["location_block_ids"] = list(item["source_block_ids"])
    # 跨块公差按复识后的框配对，完成后再补回合并标注所依据的每个原始块。
    if local_review is not None:
        sources = local_review.sources
        for item in engineering_items:
            ids = item["source_block_ids"]
            if ids and ids[0] in sources:
                item["source_block_ids"] = list(dict.fromkeys([*ids, *sources[ids[0]]]))
        local_review.confirm_dimensions(engineering_items, regions)

    # 条目的几何表达是权威来源；只有完全没有条目时才退回旧正则以兼容历史样例。
    dimensions = geometry_raw_texts(engineering_items)
    if not engineering_items:
        dimensions = _extract_dimensions(blocks_to_lines(text_blocks) if chart_ids else lines)

    field_part_numbers = [
        str(item["value"])
        for item in fields
        if item["type"] in ("drawing_number", "part_number")
    ]
    part_numbers = _unique([*field_part_numbers, *_extract_part_numbers(lines)])
    # 材料优先取块级字段值，避免“材料 45钢 A A”这类同行串列污染。
    materials = _unique(
        str(item["value"]) for item in fields if item["type"] == "material"
    )
    if not materials:
        materials = _extract_materials(lines)

    names = _unique(field["value"] for field in fields if field["type"] == "title")
    title = names[0] if len(names) == 1 else _extract_title(lines, filename)
    remarks = _extract_remarks(lines)
    quantity = _extract_labeled_value(lines, QUANTITY_LABEL_RE)
    surface_treatment = _extract_labeled_value(lines, SURFACE_LABEL_RE)
    voltage = _extract_labeled_value(lines, VOLTAGE_LABEL_RE)
    wire_spec = _extract_labeled_value(lines, WIRE_LABEL_RE)
    function = _extract_labeled_value(lines, FUNCTION_LABEL_RE)

    rows = [
        {"field": "标题", "value": title or "未识别"},
        {"field": "零件号", "value": "；".join(part_numbers) or "未识别"},
        {"field": "尺寸", "value": "；".join(dimensions) or "未识别"},
        {"field": "材料", "value": "；".join(materials) or "未识别"},
        {"field": "备注/技术要求", "value": "；".join(remarks) or "未识别"},
    ]
    for field, value in (
        ("数量", quantity),
        ("表面处理", surface_treatment),
        ("额定电压", voltage),
        ("导线规格", wire_spec),
        ("功能", function),
    ):
        if value:
            rows.append({"field": field, "value": value})

    confidences = [
        float(_get_value(block, "confidence"))
        for block in blocks
        if _get_value(block, "confidence", None) is not None
    ]
    result: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "rule_version": RULE_VERSION,
        "file_name": filename,
        "title": title,
        "part_numbers": part_numbers,
        "dimensions": dimensions,
        "materials": materials,
        "remarks": remarks,
        "quantity": quantity,
        "surface_treatment": surface_treatment,
        "voltage": voltage,
        "wire_spec": wire_spec,
        "function": function,
        "raw_text": "\n".join(lines),
        "lines": lines,
        "rows": rows,
        "fields": fields,
        "engineering_items": engineering_items,
        "default_length_unit": default_length_unit,
        "default_length_unit_evidence": unit_evidence,
        "regions": regions,
        "region_meta": region_report["meta"],
        "tolerance_pairs": tolerance_report,
        "issues": [],
        "completeness": {},
        "confidence": round(sum(confidences) / len(confidences), 4)
        if confidences
        else None,
    }
    if image_meta:
        result["image_meta"] = dict(image_meta)

    result["issues"] = validate_result(result, config)
    if local_review is not None and local_review.discover:
        low = {issue.get("item_id") for issue in result["issues"] if issue["rule_id"] == "low_confidence"}
        for item in engineering_items:
            if item.get("item_id") in low and item["review_status"] == "unreviewed":
                item["review_status"] = "needs_review"
    result["completeness"] = compute_completeness(result["fields"])
    return result


def extract_structured(
    blocks: Iterable[Any],
    filename: str = "",
    image_meta: dict[str, Any] | None = None,
    coordinate_space: str = ORIGINAL_PIXELS,
    local_review=None,
) -> dict[str, Any]:
    """兼容入口；新代码请使用 parse_document。

    兼容旧签名，但**必须**把上传图真实宽高通过 image_meta 传进来：
    区域划分的右下角标题栏先验依赖原图比例，缺了只能退化。
    """

    return parse_document(
        blocks,
        filename=filename,
        image_meta=image_meta,
        coordinate_space=coordinate_space,
        local_review=local_review,
    )


def build_blocks(lines: Iterable[str]) -> list[dict[str, Any]]:
    """把普通文本行转成带坐标的 OCRBlock 风格数据，供测试和演示使用。"""

    return [
        {
            "text": str(line).strip(),
            "left": 10.0,
            "top": float(index * 24),
            "width": 160.0,
            "height": 20.0,
            "confidence": 1.0,
        }
        for index, line in enumerate(lines)
        if str(line).strip()
    ]
