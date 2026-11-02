"""工程语义解析：把 OCR 文本行拆成可核对的工程条目。

设计边界（与 docs/contracts/fields.md 一致）：
- 保留原文：每个条目保存 raw_text，符号归一不删除原表达。
- 不补猜：跨行、跨块无法唯一确定的公差关系不强行配对。
- 不推断属性：Ø 只表示直径，不判断孔或轴；未接入标准公差表时不推算偏差。
- 单位不默认：只有原文明确写出单位时才记录，否则为 null。
"""

from __future__ import annotations

import re
from typing import Any

from services.textnorm import normalize_line

# 尺寸类标签行允许提取裸数字；其它行必须带工程符号，避免把图号、比例、日期当尺寸。
DIMENSION_LABEL_RE = re.compile(
    r"(?:尺寸|规格|SIZE|DIM(?:ENSION)?S?)\s*[:：]?", re.IGNORECASE
)

# 4-Ø10、4×M8、2-R5 中的数量前缀；排除负偏差的负号。
QUANTITY_PREFIX_RE = re.compile(
    r"(?<![\d.])(?P<quantity>\d{1,3})\s*[-×]\s*(?=(?:Ø\s*\d)|(?:[MR]\s*\d)|(?:C\s*\d))"
)

THREAD_RE = re.compile(
    r"(?<![A-Za-z])M\s*(?P<diameter>\d+(?:\.\d+)?)"
    r"(?:\s*[×xX*]\s*(?P<pitch>\d+(?:\.\d+)?))?"
    r"(?P<suffix>(?:[-/\s]*(?:LH|RH))?"
    r"(?:\s*[-/]?\s*\d{1,2}[A-Za-z]{1,2}){0,2}"
    # 旋合长度组别 S/N/L 写在公差带之后（GB/T 197），例如 M10-6H-S。
    r"(?:[-/\s]*(?P<engagement>[SNL])(?![A-Za-z0-9=:：]))?"
    r"(?:[-/\s]*(?:LH|RH))?)",
)

ROUGHNESS_RE = re.compile(
    r"(?<![A-Za-z])R(?P<kind>a|z|max|min|sm|mr|sk)\s*(?P<value>\d+(?:\.\d+)?)",
    re.IGNORECASE,
)

CHAMFER_RE = re.compile(r"(?<![A-Za-z0-9])C\s*(?P<value>\d+(?:\.\d+)?)(?![A-Za-z0-9])")

DIAMETER_RE = re.compile(r"Ø\s*(?P<value>\d+(?:\.\d+)?)")

RADIUS_RE = re.compile(r"(?<![A-Za-z])R\s*(?P<value>\d+(?:\.\d+)?)")

ANGLE_RE = re.compile(r"(?P<value>\d+(?:\.\d+)?)\s*°")

LINEAR_RE = re.compile(r"(?<![\d.])(?P<value>\d+(?:\.\d+)?)(?![\d.])")

# 管螺纹：G1/2、Rc1/2、NPT 1/2。只保留原文与系列，不推算螺距。
PIPE_THREAD_RE = re.compile(
    r"(?<![A-Za-z])(?P<series>G|Rc|Rp|NPT)\s*(?P<size>\d+(?:\.\d+)?(?:/\d+)?)"
    r"\s*(?P<class>[A-Za-z]?)(?![A-Za-z0-9])"
)

# 主体之后紧跟的第二种数值，如 Ø32×120 的 120。
EXTRA_VALUE_RE = re.compile(r"\s*×\s*(?P<value>\d+(?:\.\d+)?)")

SYMMETRIC_TOLERANCE_RE = re.compile(r"\s*±\s*(?P<value>\d+(?:\.\d+)?)")

DEVIATION_TOLERANCE_RE = re.compile(
    r"\s*\(?\s*(?P<upper>[+\-]?\d+(?:\.\d+)?)\s*(?:/|\s)\s*"
    r"(?P<lower>[+\-]?\d+(?:\.\d+)?)\s*\)?"
)

# 配合代号只接受形位公差带常用字母，且排除 M（螺纹）与 R/C 开头的粗糙度、倒角写法。
FIT_CODE_RE = re.compile(
    r"\s*(?P<fit>(?![MRr]|IT)(?:[A-Z]{1,2}|[a-z]{1,2})\d{1,2}"
    r"(?:\s*/\s*(?![MRr])(?:[A-Z]{1,2}|[a-z]{1,2})\d{1,2})?)(?![A-Za-z0-9])"
)

UNIT_RE = re.compile(r"\s*(?P<unit>mm|MM|毫米)")

# 公差或分隔符后缺少数值，例如 “120±”“Φ50 +0.02/”。
INCOMPLETE_TAIL_HINT_RE = re.compile(
    r"\s*(?:±\s*$|[+\-]?\s*\d+(?:\.\d+)?\s*/\s*$|[+\-]?\s*/\s*$|[+\-]\s*$)"
)

# 按优先级排列的强符号模式；同一区间只归一个类型。
_SYMBOL_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("thread", THREAD_RE),
    ("pipe_thread", PIPE_THREAD_RE),
    ("roughness", ROUGHNESS_RE),
    ("chamfer", CHAMFER_RE),
    ("diameter", DIAMETER_RE),
    ("radius", RADIUS_RE),
    ("angle", ANGLE_RE),
)

# 进入扁平 dimensions 键的几何类型；粗糙度与倒角单独在条目中报告。
GEOMETRY_TYPES = ("thread", "diameter", "radius", "angle", "linear")


def _to_float(value: str | None) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _parse_tolerance(text: str, start: int) -> tuple[dict[str, Any] | None, int]:
    """从 start 起解析公差或配合代号，返回 (公差, 结束位置)。"""

    match = SYMMETRIC_TOLERANCE_RE.match(text, start)
    if match:
        value = _to_float(match.group("value"))
        if value is None:
            return None, start
        return (
            {
                "kind": "symmetric",
                "upper": value,
                "lower": -value,
                "raw_text": match.group(0).strip(),
            },
            match.end(),
        )

    match = DEVIATION_TOLERANCE_RE.match(text, start)
    if match:
        upper = _to_float(match.group("upper"))
        lower = _to_float(match.group("lower"))
        if upper is None or lower is None:
            return None, start
        return (
            {
                "kind": "deviation",
                "upper": upper,
                "lower": lower,
                "raw_text": match.group(0).strip(),
            },
            match.end(),
        )

    return None, start


def _parse_fit_code(text: str, start: int) -> tuple[str | None, int]:
    match = FIT_CODE_RE.match(text, start)
    if not match:
        return None, start
    return match.group("fit").strip(), match.end()


def _parse_unit(text: str, start: int) -> tuple[str | None, int]:
    match = UNIT_RE.match(text, start)
    if not match:
        return None, start
    # mm 与“毫米”统一记为 mm；原文仍保留在 raw_text。
    return "mm", match.end()


def _quantity_before(text: str, start: int) -> tuple[int | None, int]:
    """识别紧贴主体左侧的数量前缀，返回 (数量, 新的起点)。"""

    window_start = max(0, start - 12)
    best: re.Match[str] | None = None
    # 不能用 endpos 限制，否则前置 lookahead 看不到主体符号，数量前缀会全部漏掉。
    for match in QUANTITY_PREFIX_RE.finditer(text, window_start):
        if match.end() > start:
            break
        if text[match.end() : start].strip() == "":
            best = match
    if best is None:
        return None, start
    return int(best.group("quantity")), best.start()


def _build_item(
    *,
    item_type: str,
    match: re.Match[str],
    line: str,
    line_index: int,
    line_meta: dict[str, Any],
) -> tuple[dict[str, Any], int, int]:
    start = match.start()
    end = match.end()

    quantity, start = _quantity_before(line, start)

    extra_values: list[float] = []
    if item_type in ("diameter", "linear"):
        while True:
            extra = EXTRA_VALUE_RE.match(line, end)
            if not extra:
                break
            value = _to_float(extra.group("value"))
            if value is None:
                break
            extra_values.append(value)
            end = extra.end()

    tolerance, end = _parse_tolerance(line, end)
    fit_code, end = _parse_fit_code(line, end)
    if tolerance is None:
        # 配合代号后的括号偏差，如 H7(+0.025/0)。
        tolerance, end = _parse_tolerance(line, end)
    tolerance_grade = None
    grade = re.match(r"\s*(?P<grade>IT\d{1,2})(?![A-Za-z0-9])", line[end:])
    if grade:
        tolerance_grade = grade.group("grade")
        end += grade.end()
    unit, end = _parse_unit(line, end)

    # 公差符号后没有数值时保留残缺原文，交给校核提示，禁止补猜。
    incomplete_tail = False
    if tolerance is None:
        tail = INCOMPLETE_TAIL_HINT_RE.match(line, end)
        if tail:
            incomplete_tail = True
            end = tail.end()

    raw_text = line[start:end].strip()
    item: dict[str, Any] = {
        "item_id": "",
        "type": item_type,
        "raw_text": raw_text,
        "raw_line": line,
        "line_index": line_index,
        "quantity": quantity,
        "value": None,
        "value_text": "",
        "extra_values": extra_values,
        "unit": unit,
        "tolerance": tolerance,
        "tolerance_grade": tolerance_grade,
        "incomplete_tail": incomplete_tail,
        "thread": None,
        "fit_code": fit_code,
        "source_block_ids": list(line_meta.get("block_ids", [])),
        "ocr_confidence": line_meta.get("confidence"),
        "value_origin": "ocr",
        # 契约：无法绑定来源的条目必须待复核。
        "review_status": "unreviewed"
        if line_meta.get("block_ids")
        else "needs_review",
    }

    if item_type == "pipe_thread":
        item["type"] = "thread"
        item["value_text"] = match.group("size")
        item["thread"] = {
            "series": match.group("series"),
            "size": match.group("size"),
            "tolerance_class": match.group("class") or None,
            "kind": "pipe",
        }
    elif item_type == "thread":
        suffix = str(match.group("suffix") or "")
        class_match = re.search(
            r"\d{1,2}[A-Za-z]{1,2}(?:\s*[/-]?\s*\d{1,2}[A-Za-z]{1,2})?", suffix
        )
        item["value"] = _to_float(match.group("diameter"))
        item["value_text"] = match.group("diameter")
        item["thread"] = {
            "nominal_diameter": _to_float(match.group("diameter")),
            "pitch": _to_float(match.group("pitch")),
            "tolerance_class": class_match.group(0).strip() if class_match else None,
            "hand": "LH" if "LH" in suffix.upper() else None,
            # S/N/L：短/中等/长旋合长度；没有写就是 null，不替图纸补默认组别。
            "engagement": (match.group("engagement") or "").upper() or None,
        }
    elif item_type == "roughness":
        item["value"] = _to_float(match.group("value"))
        item["value_text"] = match.group("value")
        item["roughness"] = {"kind": f"r{match.group('kind').lower()}"}
    else:
        item["value"] = _to_float(match.group("value"))
        item["value_text"] = match.group("value")

    return item, start, end


def parse_engineering_items(
    lines: list[str],
    line_meta: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """把文本行解析为工程条目。

    line_meta 与 lines 等长，提供每行的 block_ids 和 confidence，用于证据绑定。
    返回条目按出现顺序编号 E01、E02……，不合并不同位置的同值标注。
    """

    items: list[dict[str, Any]] = []
    for line_index, raw_line in enumerate(lines):
        line = normalize_line(raw_line)
        if not line:
            continue
        meta = (line_meta or [{}] * len(lines))[line_index] if line_meta else {}
        meta = meta or {}

        occupied: list[tuple[int, int]] = []
        candidates: list[tuple[int, re.Match[str], str]] = []
        for item_type, pattern in _SYMBOL_PATTERNS:
            for match in pattern.finditer(line):
                candidates.append((match.start(), match, item_type))

        # 位置靠前者优先；同起点按模式优先级（线程 > 粗糙度 > 倒角 > 直径 > 半径 > 角度）。
        priority = {name: index for index, (name, _) in enumerate(_SYMBOL_PATTERNS)}
        candidates.sort(key=lambda item: (item[0], priority[item[2]]))

        for _start, match, item_type in candidates:
            if any(match.start() < end and start < match.end() for start, end in occupied):
                continue
            item, start, end = _build_item(
                item_type=item_type,
                match=match,
                line=line,
                line_index=line_index,
                line_meta=meta,
            )
            # 条目区间含数量前缀与尾部公差，避免后续裸数字重复计数。
            occupied.append((start, end))
            item["item_id"] = f"E{len(items) + 1:02d}"
            items.append(item)

        # 裸数字必须有局部工程上下文：尺寸标签，或紧邻 ±/×/°/公差符号；
        # 不能因为行内别处有 × 就把螺纹后的 “6H” 数字也当尺寸。
        label_line = bool(DIMENSION_LABEL_RE.search(line))
        for match in LINEAR_RE.finditer(line):
            before = line[: match.start()].rstrip()
            after = line[match.end() :].lstrip()
            local = before.endswith(("±", "×", "°", "+", "-", "/", "Ø")) or after.startswith(
                ("±", "×", "°", "+", "-", "/")
            )
            if not label_line and not local:
                continue
            if any(match.start() < end and start < match.end() for start, end in occupied):
                continue
            item, start, end = _build_item(
                item_type="linear",
                match=match,
                line=line,
                line_index=line_index,
                line_meta=meta,
            )
            occupied.append((start, end))
            item["item_id"] = f"E{len(items) + 1:02d}"
            items.append(item)

    return items


def geometry_raw_texts(items: list[dict[str, Any]], limit: int = 60) -> list[str]:
    """供旧 dimensions 键使用的几何表达列表，保留完整原文并去重。"""

    result: list[str] = []
    seen: set[str] = set()
    for item in items:
        if item["type"] not in GEOMETRY_TYPES:
            continue
        raw_text = str(item.get("raw_text", "")).strip()
        if not raw_text:
            continue
        key = raw_text.casefold()
        if key in seen:
            continue
        seen.add(key)
        result.append(raw_text)
        if len(result) >= limit:
            break
    return result
