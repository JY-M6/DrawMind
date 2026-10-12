from __future__ import annotations

import re
import unicodedata
from pathlib import Path
from typing import Any, Iterable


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
    r"304L?|316L?|6061|7075|AL6061|"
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


def _normalize_line(line: str) -> str:
    line = unicodedata.normalize("NFKC", str(line or ""))
    line = (
        line.replace("Φ", "Ø")
        .replace("φ", "Ø")
        .replace("∅", "Ø")
        .replace("ø", "Ø")
    )
    # 只在数字之间把 x/X/* 归一化为乘号，避免破坏零件号中的 X。
    line = re.sub(r"(?<=\d)\s*[xX*]\s*(?=\d)", "×", line)
    line = re.sub(r"[ \t]+", " ", line)
    return line.strip()


def normalize_engineering_text(text: str) -> str:
    return "\n".join(_normalize_line(line) for line in str(text or "").splitlines())


def blocks_to_lines(blocks: Iterable[Any], y_tolerance: float = 14.0) -> list[str]:
    """按 OCR 坐标重组阅读顺序，减少整图 OCR 返回顺序不稳定的影响。"""

    normalized: list[dict[str, Any]] = []
    for block in blocks:
        text = _normalize_line(str(_get_value(block, "text", "")))
        if not text:
            continue
        normalized.append(
            {
                "text": text,
                "left": float(_get_value(block, "left", 0) or 0),
                "top": float(_get_value(block, "top", 0) or 0),
            }
        )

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

    lines: list[str] = []
    for group in sorted(groups, key=lambda item: item["top"]):
        ordered = sorted(group["blocks"], key=lambda item: item["left"])
        lines.append(" ".join(item["text"] for item in ordered).strip())
    return lines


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
        for match in PART_GENERIC_RE.finditer(line):
            token = match.group(1)
            upper = token.upper()
            if upper.startswith(("GB", "ISO", "DIN", "ASTM", "EN", "JIS")):
                continue
            if MATERIAL_DICT_RE.fullmatch(token):
                continue
            if DIMENSION_TOKEN_RE.fullmatch(token):
                continue
            found.append(token)

    return _unique(found)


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


def extract_structured(blocks: Iterable[Any], filename: str = "") -> dict[str, Any]:
    blocks = list(blocks)
    raw_lines = blocks_to_lines(blocks)
    lines = [line for line in raw_lines if line]
    part_numbers = _extract_part_numbers(lines)
    dimensions = _extract_dimensions(lines)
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
    return {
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
        "confidence": round(sum(confidences) / len(confidences), 4)
        if confidences
        else None,
    }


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
