from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Iterable

from services.engineering import geometry_raw_texts, parse_engineering_items
from services.regions import (
    ORIGINAL_PIXELS,
    TITLE_CORNER_X,
    TITLE_CORNER_Y,
    analyze_regions,
    region_of_blocks,
)
from services.textnorm import normalize_line as _normalize_line
from services.textnorm import normalize_text as normalize_engineering_text
from services.tolerance_pairs import pair_cross_block_tolerances
from services.validator import RULE_VERSION, compute_completeness, validate_result

SCHEMA_VERSION = "2026.10-b0.1"

PART_LABEL_RE = re.compile(
    r"(?:零件号|零件编号|图号|图纸编号|件号|产品编号|"
    r"PART\s*(?:NO|NUMBER)|DRAWING\s*(?:NO|NUMBER)|DWG\s*(?:NO|NUMBER))"
    r"\s*[:：]?\s*([A-Za-z0-9][A-Za-z0-9._\-/]{1,})",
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
            r"(?:图号|图纸编号|DWG\s*(?:NO|NUMBER)|DRAWING\s*(?:NO|NUMBER))"
            r"\s*[:：]?\s*(?P<value>[A-Za-z0-9][A-Za-z0-9._\-/]{1,})",
            re.IGNORECASE,
        ),
    ),
    (
        "part_number",
        re.compile(
            r"(?:零件号|零件编号|件号|产品编号|PART\s*(?:NO|NUMBER))"
            r"\s*[:：]?\s*(?P<value>[A-Za-z0-9][A-Za-z0-9._\-/]{1,})",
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
            r"(?:比例|SCALE)\s*[:：]?\s*(?P<value>\d+\s*[:：]\s*\d+)",
            re.IGNORECASE,
        ),
    ),
)

# 用于截断“同一行含多个标签”的标题栏；只做值边界，不参与字段判定。
NEXT_LABEL_RE = re.compile(
    r"(?:图号|图纸编号|零件号|零件编号|件号|产品编号|图纸名称|图纸标题|图名|"
    r"标题|名称|材料|材质|比例|数量|表面处理|技术要求|技术条件|备注|"
    r"TITLE|MATERIAL|SCALE|PART\s*NO|DWG\s*NO|QTY|NOTE)",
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
            r"(?:图号|图纸编号|DWG\s*(?:NO|NUMBER)|DRAWING\s*(?:NO|NUMBER))",
            re.IGNORECASE,
        ),
    ),
    (
        "part_number",
        re.compile(r"(?:零件号|零件编号|件号|产品编号|PART\s*(?:NO|NUMBER))", re.IGNORECASE),
    ),
    (
        "title",
        re.compile(r"(?:图纸名称|图纸标题|图名|标题|名称|DRAWING\s+TITLE|TITLE)", re.IGNORECASE),
    ),
    ("material", re.compile(r"(?:材料|材质|MATERIAL|MAT\.)", re.IGNORECASE)),
    ("scale", re.compile(r"(?:比例|SCALE)", re.IGNORECASE)),
)

ROW_TOLERANCE = 14.0
NEXT_ROW_TOLERANCE = 44.0
COLUMN_TOLERANCE = 60.0
MAX_VALUE_LENGTH = 40


def _is_label_block(text: str) -> bool:
    stripped = text.strip(" \t:：")
    return any(pattern.fullmatch(stripped) for _, pattern in FIELD_LABEL_ONLY_PATTERNS)


def _contains_label(text: str) -> bool:
    return any(pattern.search(text) for _, pattern in FIELD_LABEL_ONLY_PATTERNS)


def _value_block_allowed(candidate: dict[str, Any], label: dict[str, Any]) -> bool:
    text = str(candidate.get("text", "")).strip()
    if not text or text == label.get("text"):
        return False
    if len(text) > MAX_VALUE_LENGTH:
        return False
    if _is_label_block(text) or _contains_label(text):
        return False
    return True


def _find_right_value(
    label: dict[str, Any], text_blocks: list[dict[str, Any]]
) -> dict[str, Any] | None:
    """同一行右侧最近的值块；标题栏“标签|值”分列时使用。"""

    best: dict[str, Any] | None = None
    best_distance: float | None = None
    for candidate in text_blocks:
        if candidate is label:
            continue
        if abs(candidate["top"] - label["top"]) > ROW_TOLERANCE:
            continue
        if candidate["left"] <= label["left"]:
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
    """下一行同列最近的值块；标签在上、值在下的版式使用。"""

    best: dict[str, Any] | None = None
    best_distance: float | None = None
    for candidate in text_blocks:
        if candidate is label:
            continue
        delta_top = candidate["top"] - label["top"]
        if delta_top <= 0 or delta_top > NEXT_ROW_TOLERANCE:
            continue
        if abs(candidate["left"] - label["left"]) > COLUMN_TOLERANCE:
            continue
        if not _value_block_allowed(candidate, label):
            continue
        if best_distance is None or delta_top < best_distance:
            best = candidate
            best_distance = delta_top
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


def _bare_number_allowed(
    block: dict[str, Any],
    region_map: dict[str, str],
    drawing_region_ids: set[str],
    image_meta: dict[str, Any] | None,
    coordinate_space: str,
) -> bool:
    """裸数字能否按线性尺寸处理。

    视图区里的「25」「22.5」是真实尺寸标注；标题栏里的「2024」「1:2」「001」不是尺寸。
    区域判定依赖标题栏标签密度——标签没被 OCR 出来时，标题栏的数字会落进视图区兜底，
    因此这里再叠一道几何护栏：右下角标题栏位置的裸数字一律不放行。
    """

    if region_map.get(block.get("block_id")) not in drawing_region_ids:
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
    if left >= width * TITLE_CORNER_X and top >= height * TITLE_CORNER_Y:
        return False
    return True


def _scan_fields(
    text_blocks: list[dict[str, Any]],
    region_map: dict[str, str] | None = None,
    title_region_ids: frozenset[str] | set[str] = frozenset(),
) -> list[dict[str, Any]]:
    """扫描基础字段并绑定来源块，供 C 做字段与原图联动。

    优先在同一块内取标签值；分块时取同行右侧最近块，再退到下一行同列块。
    分块关联一律标记 needs_review，避免把几何邻近当成确定归属。
    """

    fields: list[dict[str, Any]] = []
    for block in text_blocks:
        text = str(block.get("text", ""))
        matched_field: tuple[str, str] | None = None
        for field_type, pattern in FIELD_LABEL_PATTERNS:
            match = pattern.search(text)
            if not match:
                continue
            value = _clean_field_value(text, match)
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
        for field_type, pattern in FIELD_LABEL_ONLY_PATTERNS:
            if not pattern.fullmatch(stripped):
                continue
            neighbor = _find_right_value(block, text_blocks) or _find_below_value(
                block, text_blocks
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

    return _merge_fields(fields)


def parse_document(
    blocks: Iterable[Any],
    filename: str = "",
    image_meta: dict[str, Any] | None = None,
    config: dict[str, Any] | None = None,
    coordinate_space: str = ORIGINAL_PIXELS,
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
    fields = _scan_fields(text_blocks, region_map, title_region_ids)
    # 视图区的裸数字是真实尺寸标注（「25」「22.5」没有符号），标题栏与技术要求区里的
    # 裸数字（图号、比例、日期、序号）不是尺寸。只放行视图区，避免把标题栏数字当尺寸。
    drawing_region_ids = {
        region["region_id"] for region in regions if region["type"] == "drawing_area"
    }
    engineering_items = parse_engineering_items(
        [item["text"] for item in text_blocks],
        [
            {
                "block_ids": [item["block_id"]],
                "confidence": item.get("confidence"),
                "allow_bare_number": _bare_number_allowed(
                    item, region_map, drawing_region_ids, image_meta, coordinate_space
                ),
            }
            for item in text_blocks
        ],
    )

    # 字段与条目记录来源区域，供区域级校核与评测分层。
    for field in fields:
        first_block = next(iter(field.get("source_block_ids", [])), "")
        field["region_id"] = region_map.get(first_block)
    for item in engineering_items:
        first_block = next(iter(item.get("source_block_ids", [])), "")
        item["region_id"] = region_map.get(first_block)

    # 跨块公差：尺寸与偏差分处两块时保守配对，不唯一则不配。
    # 演示坐标是占位值，配出来的距离毫无几何意义，直接不配对。
    if coordinate_space == ORIGINAL_PIXELS:
        tolerance_report = pair_cross_block_tolerances(
            engineering_items, text_blocks, region_map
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

    # 条目的几何表达是权威来源；只有完全没有条目时才退回旧正则以兼容历史样例。
    dimensions = geometry_raw_texts(engineering_items)
    if not engineering_items:
        dimensions = _extract_dimensions(lines)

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

    title = _extract_title(lines, filename)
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
    result["completeness"] = compute_completeness(result["fields"])
    return result


def extract_structured(
    blocks: Iterable[Any],
    filename: str = "",
    image_meta: dict[str, Any] | None = None,
    coordinate_space: str = ORIGINAL_PIXELS,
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
