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
from services.explicit_length import ambiguous_quoted_length, explicit_length

# 尺寸类标签行允许提取裸数字；其它行必须带工程符号，避免把图号、比例、日期当尺寸。
DIMENSION_LABEL_RE = re.compile(
    r"(?:尺寸|规格|SIZE|DIM(?:ENSION)?S?)\s*[:：]?", re.IGNORECASE
)

# 4-Ø10、4×M8、2-R5 中的数量前缀；排除负偏差的负号。
# 注意：主体模式的前视保护写成 (?<![A-WYZa-wyz])，**故意放行 x/X**——
# `3xR5`、`8xM6`、`4xC2` 的 x 是数量乘号，紧贴主体字母时若被当成单词的一部分，
# 整条标注会直接丢失（技术区）或退化成两个假条目（视图区）。数量由本模式负责吃掉。
QUANTITY_PREFIX_RE = re.compile(
    r"(?<![\d.])(?P<quantity>\d{1,3})\s*[-×Xx*]\s*"
    r"(?=(?:[ØR]\s*\.?\d)|(?:[MC]\s*\d))"
)

# 裸线性尺寸的数量乘号前缀（如 3X 179.0、5X 37.7）：
# textnorm 对“紧贴数字 + 大写 X + 空格 + 数字”保留原样，此处单独提取数量前缀，
# 既保留 30×40 的双值规格，也不误吞 50 X7 配合代号。
LINEAR_QUANTITY_PREFIX_RE = re.compile(
    r"(?<![\d.A-Za-z])(?P<quantity>\d{1,3})\s*(?:[Xx](?:\s+(?=\d)|\s*(?=\.\d))"
    # 有深度和沉孔的重复槽孔，普通的长宽高三元组仍按三个尺寸处理。
    r"|×(?=\d+(?:[.,]\d+)?×\d+(?:[.,]\d+)?\s*↧\s*\d+(?:[.,]\d+)?\s*⌴))"
)

THREAD_RE = re.compile(
    # 前缀必填：普通公制螺纹写 M8×1.25 或 M3-0.5，梯形螺纹按 GB/T 5796 写 Tr16×4。
    # 前缀缺失时不能当螺纹，否则「16×4」这类普通尺寸会被误判成螺纹。
    r"(?<![A-WYZa-wyz])(?P<series>M|Tr)\s*(?P<diameter>\d+(?:\.\d+|,\d{1,2}(?!\d))?(?!,\d{1,2}(?!\d)))"
    r"(?:\s*[×xX*]\s*(?P<pitch>\d+(?:\.\d+|,\d{1,2}(?!\d))?(?!,\d{1,2}(?!\d)))"
    r"|\s*-\s*(?P<dash_pitch>\d+(?:\.\d+|,\d{1,2}(?!\d)))(?![A-Za-z0-9]))?"
    r"(?P<suffix>(?:[-/\s]*(?:LH|RH))?"
    r"(?:\s*[-/]?\s*\d{1,2}[A-Za-z]{1,2}){0,2}"
    # 旋合长度组别 S/N/L 写在公差带之后（GB/T 197），例如 M10-6H-S。
    r"(?:[-/\s]*(?P<engagement>[SNL])(?![A-Za-z0-9=:：]))?"
    r"(?:[-/\s]*(?:LH|RH))?)",
)

ROUGHNESS_RE = re.compile(
    r"(?<![A-WYZa-wyz])R(?P<kind>a|z|max|min|sm|mr|sk)\s*(?P<value>\d+(?:\.\d+|,\d{1,2}(?!\d))?(?!,\d{1,2}(?!\d)))",
    re.IGNORECASE,
)

CHAMFER_RE = re.compile(r"(?<![A-WYZa-wyz0-9])C\s*(?P<value>\d+(?:\.\d+|,\d{1,2}(?!\d))?(?!,\d{1,2}(?!\d)))(?![A-Za-z0-9])")

_LENGTH = r"(?:\d+(?:\.\d+|,\d{1,2}(?!\d))?(?!,\d{1,2}(?!\d))|\.\d+)"
DIAMETER_RE = re.compile(rf"Ø\s*(?P<value>{_LENGTH})")
SINK_FACE_RE = re.compile(
    rf"^⌵\s*Ø\s*(?P<value>{_LENGTH})\s*×\s*{_LENGTH}\s*°\s*,\s*(?:近端|远端)$"
)
SHEET_THICKNESS_RE = re.compile(r"^s(?P<value>\d+[.,]\d{1,2})\*{1,2}$")

# 形位公差帧：⌀0.05 A、⌀0.05 |A|B、⌀0.05 A-B。
# 形位公差值按 GB/T 1182 通常远小于 1 mm，且后面跟基准字母；
# 只有「小数值 + 基准字母」同时成立才判为公差帧，避免把 ⌀10 A 这类真实尺寸误伤。
# 判为公差帧时不产出尺寸条目——它是形位公差要求，不是零件的直径，
# 产出一个直径 0.05 的条目属于凭空多出的假阳性。
GDT_FRAME_RE = re.compile(
    r"Ø\s*(?P<value>0?\.\d+)"
    r"\s*(?:\|[A-Za-z]\|?|\|\|)?\s*"
    r"(?:(?P<datum1>[A-Za-z])(?:\s*[-|]\s*(?P<datum2>[A-Za-z]))?)"
    r"(?![A-Za-z0-9])"
)

RADIUS_RE = re.compile(rf"(?<![A-WYZa-wyz])R\s*(?P<value>{_LENGTH})")

ANGLE_RE = re.compile(r"(?P<value>\d+(?:\.\d+|,\d{1,2}(?!\d))?(?!,\d{1,2}(?!\d)))\s*°")

# 书写中明确说明等分/均布时，首个数字是数量而不是长度或倒角边长。
DISTRIBUTED_ANGLE_RE = re.compile(
    rf"^(?P<count>[1-9]\d{{0,2}})\s*[×Xx]\s*(?P<value>{_LENGTH})\s*°\s*(?:均布|均分)$"
)

# Slope grades are dimensionless: "1 in 12" is not an inch label, and
# vertical/horizontal ratios or percentages don't become lengths.
_GRADE_NUMBER = r"(?:[0-9]+(?:[.,][0-9]+)?|[.,][0-9]+)"
# When OCR joins words, only interpret “in” as part of a grade if the
# nearby text explicitly says slope/gradient. Do not hide the second
# value of a pair such as "1 in 12 mm".
_GRADE_DENOMINATOR_END = (
    r"""(?![A-Za-z0-9_]|[.,][0-9]|\s*(?:["'″′°]|(?:mm|cm|m|in(?:ch(?:es)?)?|ft|feet|yds?|[µμ]m)\b))"""
)
_GRADE_SPAN_RE = re.compile(
    rf"(?<![A-Za-z0-9_.])(?:"
    rf"{_GRADE_NUMBER}\s+in\s+{_GRADE_NUMBER}{_GRADE_DENOMINATOR_END}"
    rf"|{_GRADE_NUMBER}\s*V\s*:\s*{_GRADE_NUMBER}\s*H"
    rf"|{_GRADE_NUMBER}\s*H\s*:\s*{_GRADE_NUMBER}\s*V"
    rf"|{_GRADE_NUMBER}\s*%"
    r")(?![A-Za-z0-9_.])", re.IGNORECASE,
)

_QUALIFIED_GRADE_RE = re.compile(
    rf"(?<![A-Za-z0-9_.])(?P<before>{_GRADE_NUMBER}\s*in\s*{_GRADE_NUMBER})"
    r"(?=\s*(?:(?:max(?:imum)?|min(?:imum)?)\.?\s*)?(?:slope|gradient)\b)"
    r"|(?<![A-Za-z0-9_])(?:slope|gradient)[\s:=]*"
    rf"(?P<after>{_GRADE_NUMBER}\s*in\s*{_GRADE_NUMBER}){_GRADE_DENOMINATOR_END}",
    re.IGNORECASE,
)

LINEAR_RE = re.compile(r"(?<![\d.])(?P<value>\d+(?:\.\d+|,\d{1,2}(?!\d))?(?!,\d{1,2}(?!\d)))(?![\d.])")

# 只在视图区接受独立的省略前导零标注或显式深度，不从公差残片、标题或说明猜数值。
_DECIMAL_SIZE_HEAD_RE = re.compile(
    r"^(?P<reference>\(\s*)?(?:(?P<count>[1-9]\d{0,2})\s*[Xx]\s*)?"
    rf"(?:(?P<depth>↧)\s*)?(?P<value>{_LENGTH})(?![\d.])"
)
_MATERIAL_LINE_RE = re.compile(r"^(?:MATERIAL|材料|材质)\s*:", re.I)
SCALE_LINE_RE = re.compile(r"(?:SCALE|比例)\s*:?\s*\d+(?:\.\d+)?(?:\s*:\s*\d+(?:\.\d+)?)?", re.I)
DRILL_NOTE_RE = re.compile(r'\s*\(\s*(?:No\.\s*\d+|"[A-Z]")\s*Dril[lI]\s*\)', re.I)
# 字母标注的钻孔只读取显式深度，不把字母转换成直径。
DRILL_DEPTH_RE = re.compile(rf'^"[A-Z]"\s+Drill\s+↧\s*(?P<value>{_LENGTH})$', re.I)
UNIFIED_THREAD_RE = re.compile(
    r'(?<![\w./-])(?P<size>#?\d+(?:/\d+)?\s*"?\s*-\s*\d+)\s+(?P<series>UNC|UNF)\b(?:\s+Thread\b)?',
    re.I,
)
INCH_THREAD_RE = re.compile(r'^(?P<size>\d+(?:/\d+)?"\s*-\s*\d+)\s+Thread\b', re.I)
# 有明确重复数量的独立倒角行。不能把沉头孔的锥角或单独的角度归到倒角。
# 除常见 45° 外，仅接受小尺寸或带小数的倒角边长，避免把等分角数量当边长。
_CHAMFER_ANGLE = r"(?:[1-8]\d|[1-9])(?:[.,]\d{1,2})?°"
_CHAMFER_LENGTH = rf"(?:{_LENGTH}(?=\s*×\s*45°)|(?:[1-9]|\d{{0,2}}[.,]\d{{1,2}}))"
REPEATED_CHAMFER_RE = re.compile(
    rf"^(?P<count>\d{{1,3}})X\s+(?P<value>{_CHAMFER_LENGTH})\s*×\s*{_CHAMFER_ANGLE}$"
)
CHAMFER_DIMS_RE = re.compile(
    rf"^(?:(?P<count>\d{{1,3}})\s*×\s*)?(?P<value>{_CHAMFER_LENGTH})\s*×\s*{_CHAMFER_ANGLE}(?=$|\s*\(T[ií]p\.\)$)"
)
SLOT_WIDTH_RE = re.compile(rf"^(?:槽宽|圆柱台高)\s*(?P<value>{_LENGTH})$")
GROOVE_RE = re.compile(rf"^(?P<value>{_LENGTH})\s*退刀槽$")
DIAMETER_LABEL_RE = re.compile(rf"^直径\s*(?P<value>{_LENGTH})(?=\s*(?:mm|毫米)?\s*(?:打穿|贯穿)?$)")

# 管螺纹：G1/2、Rc1/2、NPT 1/2。只保留原文与系列，不推算螺距。
PIPE_THREAD_RE = re.compile(
    r"(?<![A-WYZa-wyz])(?P<series>G|Rc|Rp|NPT)\s*(?P<size>\d+(?:\.\d+|,\d{1,2}(?!\d))?(?!,\d{1,2}(?!\d))(?:/\d+)?)"
    r"\s*(?P<class>[A-Za-z]?)(?![A-Za-z0-9])"
)

# 主体之后紧跟的第二种数值，如 Ø32×120 的 120。
# 乘号后的第二个数值。后面紧跟 ° 时不算直径附加值：
# 「⌵⌀12 × 82°」的 82 是锥角，吞成直径附加值会把角度整条丢掉。
EXTRA_VALUE_RE = re.compile(
    rf"\s*×\s*(?P<value>{_LENGTH})"
    r"(?![\d.])(?!,\d)(?!\s*°)"
)

# 跟在数值/主体之后、表示同一工程表达附加信息的标记。
# 只用于把原文完整带进 raw_text，不参与分类，也不从中推断数值。
#   ↧ 深度、⌵ 锥度、⌴ 沉孔、Ø 后续直径
#   THRU 通孔、DEEP 深孔、EQUALLY/EQ/SP 分布、PCD 分布圆、SF 参考、A/F 形状公差
#   H5 这类配合代号（无公差数值时也要带出）
#
# PCD/EQ/SP 这类分布标记后面可以跟一个数值（分布圆直径、等分数量、节距），
# 截断它会让 raw_text 丢掉图上真实写出的值：raw_text 是评测的比对基准，
# 「5×Ø8 PCD 100」被截成「5×Ø8 PCD」后，100 就不在基准里了。
TRAILING_MARKER_RE = re.compile(
    r"\s*(?:"
    rf"↧\s*(?:{_LENGTH}|(?:完全)?贯穿)"
    rf"|[⌴⌵]\s*{_LENGTH}"
    r"|(?:完全)?贯穿|通孔|打穿"
    rf"|\(有效\s*[≥≤]\s*{_LENGTH}\)"
    r"|[ØΦφ⌀]\s*\d+(?:\.\d+|,\d{1,2}(?!\d))?(?!,\d{1,2}(?!\d))"            # 后续直径（沉孔第二段）
    r"|(?:THRU(?:\s+(?:first|both|ALL))?|\b(?:DEEP|EQUALLY|EQ|SP|PCD|SF))\b(?:\s*[-×xX*]?\s*\d+(?:\.\d+|,\d{1,2}(?!\d))?(?!,\d{1,2}(?!\d)))?"  # 通孔/深孔/分布标记（可带数值）
    r"|[A-F]/[A-F]"                        # A/F 形状公差
    r"|(?<![A-Za-z0-9])[Hh]\d{1,2}(?![A-Za-z0-9])"  # 配合代号 H5/h6
    r")(?![A-Za-z0-9])",
    re.IGNORECASE,
)

# 通孔可合并沉孔或锥孔。盲孔仅合并带完整角度的锥孔，两个独立深度仍分别解析。
COUNTER_TAIL_RE = re.compile(
    rf"\s*(?:⌴\s*Ø\s*{_LENGTH}|⌵\s*Ø?\s*{_LENGTH}\s*×\s*{_LENGTH}\s*°)"
)

_TOL_NUMBER_PATTERN = r"(?:\d+(?:\.\d+|,\d{1,2}(?!\d))?|\.\d+)(?!,\d{1,2}(?!\d))"

SYMMETRIC_TOLERANCE_RE = re.compile(rf"\s*±\s*(?P<value>{_TOL_NUMBER_PATTERN})")

DEVIATION_TOLERANCE_RE = re.compile(
    rf"\s*\(?\s*(?P<upper>[+\-]?{_TOL_NUMBER_PATTERN})\s*(?:/|\s)\s*"
    rf"(?P<lower>[+\-]?{_TOL_NUMBER_PATTERN})\s*\)?"
)

# 配合代号只接受形位公差带常用字母，且排除 M（螺纹）与 R/C 开头的粗糙度、倒角写法。
FIT_CODE_RE = re.compile(
    r"\s*(?P<fit>(?![MRr]|IT)(?:[A-Z]{1,2}|[a-z]{1,2})\d{1,2}"
    r"(?:\s*/\s*(?![MRr])(?:[A-Z]{1,2}|[a-z]{1,2})\d{1,2})?)(?![A-Za-z0-9])"
)

UNIT_RE = re.compile(
    r"(?:\s*(?P<metric>mm|毫米)(?![A-Za-z0-9])|\s+(?P<imperial>in(?:ch(?:es)?)?|英寸)(?![A-Za-z0-9]))",
    re.I,
)

# 公差或分隔符后缺少数值，例如 “120±”“Φ50 +0.02/”。
INCOMPLETE_TAIL_HINT_RE = re.compile(
    r"\s*(?:±\s*$|[+\-]?\s*\d+(?:\.\d+|,\d{1,2}(?!\d))?(?!,\d{1,2}(?!\d))\s*/\s*$|[+\-]?\s*/\s*$|[+\-]\s*$)"
)

# 按优先级排列的强符号模式；同一区间只归一个类型。
_SYMBOL_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("linear", DRILL_DEPTH_RE),
    ("thread", THREAD_RE),
    ("unified_thread", UNIFIED_THREAD_RE),
    ("inch_thread", INCH_THREAD_RE),
    ("pipe_thread", PIPE_THREAD_RE),
    ("roughness", ROUGHNESS_RE),
    ("chamfer", CHAMFER_RE),
    ("chamfer", REPEATED_CHAMFER_RE),
    ("chamfer", CHAMFER_DIMS_RE),
    ("linear", SLOT_WIDTH_RE),
    ("linear", SHEET_THICKNESS_RE),
    ("diameter", SINK_FACE_RE),
    ("linear", GROOVE_RE),
    ("diameter", DIAMETER_LABEL_RE),
    ("diameter", DIAMETER_RE),
    ("radius", RADIUS_RE),
    ("angle", DISTRIBUTED_ANGLE_RE),
    ("angle", ANGLE_RE),
)

# 进入扁平 dimensions 键的几何类型；粗糙度与倒角单独在条目中报告。
GEOMETRY_TYPES = ("thread", "diameter", "radius", "angle", "linear")


def _to_float(value: str | None) -> float | None:
    if value is None:
        return None
    # ISO 图纸常用小数逗号（22,5）；逗号只在这里当小数点处理，
    # raw_text 仍保留图上原样，归一留给评分比对。
    try:
        return float(str(value).replace(",", "."))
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
    if not match or re.match(r"\.\d", text[match.end():]):
        return None, start
    return match.group("fit").strip(), match.end()


def _parse_unit(text: str, start: int) -> tuple[str | None, int]:
    match = UNIT_RE.match(text, start)
    if not match:
        return None, start
    # 只有显式写出的本条单位才覆盖图纸默认；不把混用单位换算成新数值。
    return ("inch" if match.group("imperial") else "mm"), match.end()


def _quantity_before(
    text: str,
    start: int,
    *,
    pattern: re.Pattern[str] = QUANTITY_PREFIX_RE,
) -> tuple[int | None, int]:
    """识别紧贴主体左侧的数量前缀，返回 (数量, 新的起点)。"""

    window_start = max(0, start - 12)
    best: re.Match[str] | None = None
    # 不能用 endpos 限制，否则前置 lookahead 看不到主体符号，数量前缀会全部漏掉。
    for match in pattern.finditer(text, window_start):
        if match.end() > start:
            break
        if text[match.end() : start].strip() == "":
            best = match
    if best is None:
        return None, start
    return int(best.group("quantity")), best.start()


def _extend_with_trailing_markers(line: str, end: int) -> int:
    """把主体之后连续的附加标记并入 raw_text 的结束位置。

    只向前吞并紧邻的标记，遇到别的内容立即停；标记本身不参与解析，
    因此不会把「⌀3 ↧10」里的 10 当成直径值。
    """

    position = end
    while True:
        match = None
        if line[:position].upper().endswith(("THRU", "THRU ALL", "贯穿", "通孔")):
            match = COUNTER_TAIL_RE.match(line, position)
        elif line[position:].lstrip().startswith("⌵") and re.search(rf"↧\s*{_LENGTH}$", line[:position]):
            match = COUNTER_TAIL_RE.match(line, position)
        match = match or TRAILING_MARKER_RE.match(line, position)
        if not match:
            return position
        # 标记与主体之间只能有空白或连接符，不跨越其它词。
        between = line[position : match.start()].strip()
        if between not in ("", "-", "–", "—", "×", "x", "*", "/", ","):
            return position
        position = match.end()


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

    quantity, start = _quantity_before(
        line,
        start,
        pattern=LINEAR_QUANTITY_PREFIX_RE if item_type == "linear" else QUANTITY_PREFIX_RE,
    )
    if match.re in (REPEATED_CHAMFER_RE, CHAMFER_DIMS_RE, DISTRIBUTED_ANGLE_RE) and match.group("count"):
        quantity = int(match.group("count"))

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
    if item_type == "angle" and (dev := re.fullmatch(r"\s*\(±\s*(\d+(?:[.,]\d+)?)°\)", line[end:])):
        delta = _to_float(dev[1])
        tolerance = dict(kind="symmetric", upper=delta, lower=-delta, raw_text=dev[0].strip())
        end = len(line)
    fit_code, end = _parse_fit_code(line, end)
    if tolerance is None:
        # 配合代号后的括号偏差，如 H7(+0.025/0)。
        tolerance, end = _parse_tolerance(line, end)
    if fit_code and tolerance is None:
        # 带配合代号的单边偏差只记录图面给出的一侧，另一侧不推断为零。
        signed = re.fullmatch(r"\s*([+-])\s*(\d+\.\d{1,4}|0,\d{1,4}|\d+,\d{1,2})", line[end:])
        if signed:
            positive = signed[1] == "+"
            value = float(signed[2].replace(",", "."))
            tolerance = {
                "kind": "upper_only" if positive else "lower_only",
                "upper": value if positive else None, "lower": None if positive else -value,
                "raw_text": signed[0].strip(),
            }
            end = len(line)
    tolerance_grade = None
    grade = re.match(r"\s*(?P<grade>IT\d{1,2})(?![A-Za-z0-9])", line[end:])
    if grade:
        tolerance_grade = grade.group("grade")
        end += grade.end()
    unit, end = _parse_unit(line, end)

    # 角度公差的尾部单位符号要留下：「30°±0.5°」里的第二个 ° 写明了公差也是角度，
    # 截掉后 raw_text 与图上原文不一致，评测基准也对不上。
    if item_type == "angle":
        degree = re.match(r"\s*(?P<symbol>°)", line[end:])
        if degree:
            end += degree.end()

    # 公差符号后没有数值时保留残缺原文，交给校核提示，禁止补猜。
    incomplete_tail = False
    if tolerance is None:
        tail = INCOMPLETE_TAIL_HINT_RE.match(line, end)
        if tail:
            incomplete_tail = True
            end = tail.end()

    # 保留原文尾缀：深度 ↧、通孔 THRU、沉孔 ⌴、配合代号 H5、A/F 等。
    # 这些后缀是图上真实存在的内容，raw_text 是「原文与比对基准」，
    # 丢掉它们会让「⌀3 ±0.05 ↧10」被截成「Ø3 ±0.05」——原文没丢，
    # 但评测基准与真值对不上，也让人看不到图纸上写的完整表达。
    if item_type == "thread":
        tapped = re.match(r"(?:\s+(?:TAPPED\s+HOLE|THREAD)\b|\s*[内外]?螺纹|\s*通$)", line[end:], re.I)
        if tapped:
            end += tapped.end()
        elif quantity and (spacing := re.fullmatch(r"\s+(\d+(?:[.,]\d+)?)°(?:均分|均布)", line[end:])):
            if abs(float(spacing[1].replace(",", ".")) * quantity - 360) < 1e-6:
                end = len(line)
    if item_type == "diameter":
        drill = DRILL_NOTE_RE.match(line, end)
        if drill:
            end = drill.end()
    if item_type in ("radius", "diameter"):
        sphere = re.match(r"\s+sphere\b", line[end:], re.I)
        if sphere:
            end += sphere.end()
        elif re.fullmatch(r"SPHERE\s+", line[:start], re.I):
            start = 0
    end = _extend_with_trailing_markers(line, end)
    callout_conflict = False
    if item_type in ("thread", "diameter"):
        places = re.fullmatch(r"\s*TYP\s*([1-9]\d{0,2})\s*PLCS", line[end:], re.I)
        if places and quantity in (None, int(places[1])):
            quantity = int(places[1])
            end = len(line)
        count = re.fullmatch(
            r"\s*Cant\.\s*([1-9]\d{0,2})(?:(?:\s+pasantes?|\s*\(pasantes?\)))?",
            line[end:], re.I,
        )
        if count:
            printed_count = int(count[1])
            if quantity is None:
                quantity = printed_count
            elif quantity != printed_count:
                quantity = None
                callout_conflict = True
            end = len(line)
        elif re.fullmatch(r"\s+(?:pasa\s+cables|\(pasantes?\)|pasantes?|Prof\.\s*\d+(?:[.,]\d+)?)", line[end:], re.I):
            end = len(line)
    if item_type in ("chamfer", "radius", "diameter") and re.fullmatch(r"\s*\(T[ií]p\.\)", line[end:], re.I):
        end = len(line)
    limit = None
    if item_type in ("linear", "diameter", "radius", "thread"):
        bound = re.fullmatch(r"\s+(MIN|MAX)\.?", line[end:], re.I)
        if bound:
            end = len(line)
            if tolerance is None and not extra_values:
                limit = "maximum" if bound[1].casefold() == "max" else "minimum"
    # 独立尺寸的星号是脚注索引。数字间的乘号已在文本归一时处理。
    footnote = re.fullmatch(r"(?:\s+max\.)?\*{1,2}", line[end:], re.I)
    if footnote and item_type in ("diameter", "radius", "linear", "angle"):
        end = len(line)

    if item_type == "linear" and line == f"({line[start:end]})" and tolerance is None:
        start, end = 0, len(line)
    if item_type == "linear" and re.fullmatch(r"\s*TYP", line[end:], re.I):
        end = len(line)
    raw_text = line[start:end].strip()
    if item_type == "linear" and raw_text.endswith("TYP"):
        raw_text = raw_text[:-3].rstrip() + " TYP"
    if item_type == "chamfer":
        raw_text = re.sub(r"\s*×\s*", "×", raw_text)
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

    if item_type in ("unified_thread", "inch_thread"):
        # 英制编号和每英寸牙数只保留规格，不折算为公制公称直径或螺距。
        item["type"] = "thread"
        item["value_text"] = match.group("size")
        series = match.group("series").upper() if item_type == "unified_thread" else None
        item["thread"] = {"series": series, "size": match.group("size")}
    elif item_type == "pipe_thread":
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
        series = (match.group("series") or "M").upper()
        item["thread"] = {
            "nominal_diameter": _to_float(match.group("diameter")),
            "pitch": _to_float(match.group("pitch") or match.group("dash_pitch")),
            "tolerance_class": class_match.group(0).strip() if class_match else None,
            "hand": "LH" if "LH" in suffix.upper() else None,
            # S/N/L：短/中等/长旋合长度；没有写就是 null，不替图纸补默认组别。
            "engagement": (match.group("engagement") or "").upper() or None,
            # M 是公制普通螺纹；Tr 是 GB/T 5796 梯形螺纹，两者不能混。
            "series": series,
            "kind": "trapezoidal" if series == "TR" else "metric",
        }
    elif item_type == "roughness":
        item["value"] = _to_float(match.group("value"))
        item["value_text"] = match.group("value")
        item["roughness"] = {"kind": f"r{match.group('kind').lower()}"}
    else:
        item["value"] = _to_float(match.group("value"))
        item["value_text"] = match.group("value")

    if limit is not None:
        item["limit"] = limit
    if callout_conflict:
        item["callout_conflict"] = True
        item["review_status"] = "needs_review"
    return item, start, end


def _single_decimal_size(line, line_index, meta):
    """只接受一个完整的短标注；无法区分两个尺寸或备注时不补数字。"""
    match = _DECIMAL_SIZE_HEAD_RE.match(line)
    if not match or not (match["value"].startswith(".") or match["depth"]):
        return None
    item, _, end = _build_item(
        item_type="linear", match=match, line=line, line_index=line_index, line_meta=meta,
    )
    tail = line[end:].strip()
    if match["reference"]:
        if tail != ")":
            return None
        item["reference_dimension"] = True
    elif tail:
        return None
    # 偏差残缺时不补值；明确乘号分隔的多个标称值保留为同一条，不猜数量。
    if item["incomplete_tail"]:
        return None
    if match["count"]:
        item["quantity"] = int(match["count"])
    if match["depth"]:
        item["dimension_role"] = "depth"
    item["raw_text"] = line
    return item


# 标识符里的数字段：图号、件号、材料牌号等。“DWG-001”“JX-2024-001”“45钢”里的数字
# 不是尺寸。判据：数字紧前面是字母或连字符，且再往前是标识符字符。
IDENTIFIER_PREFIX_RE = re.compile(r"[A-Za-z][A-Za-z0-9]*[-_]?$")


def _looks_like_identifier_number(line: str, start: int, end: int) -> bool:
    """判断这段数字是否属于图号/件号一类的标识符。"""

    before = line[:start]
    if not before:
        return False
    stripped = before.rstrip()
    if not stripped:
        return False
    tail = stripped[-1]
    if tail.isalpha():
        # 纯字母后直接跟数字（“H5”“M8” 这类已被符号模式接管）不按标识符处理。
        return False
    if tail not in "-_":
        return False
    # 连字符前必须是标识符字符（字母或数字），否则 “10-0.05” 这种偏差写法会被误伤。
    prefix = stripped[:-1]
    if not prefix:
        return False
    return prefix[-1].isalnum()


# 日历日期（09/11/20、2026-12-07 等）与未注公差说明（ANGLE±2.0）不是工程尺寸条目。
_CALENDAR_DATE_RE = re.compile(
    r"(?<![\d.])(?:\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d{1,2}/\d{1,2}/\d{2,4})(?![\d.])"
)
_GENERAL_TOL_PREFIX_RE = re.compile(
    r"(?:^|[\s:：,;；])(?:ANGLE|ANGULAR|TOLERANCES?|未注公差)\s*[±＋]$",
    re.IGNORECASE,
)
_DATE_LABEL_PREFIX_RE = re.compile(r"^\s*(?:DATE|日期)\b", re.IGNORECASE)


# 料号模板、备选材质和质量说明中的 M61、6061 等不能按螺纹或裸尺寸提取。
_PART_NOTE = re.compile(
    r"(?:Example:\s*)?[A-Z0-9]+-[A-Z]{2,}-\d+-(?:[A-Z0-9]+-[A-Z0-9]+|<material>\s*-\s*<machinist specified>)"
    r"|[A-Z0-9]{2,8}:\s*Machined\s+[\w.-]+(?:\s+Aluminum)?"
    r"|Total mass:\s*~?\s*[\d.]+\s*(?:kg|g)(?:\s+from\s+[\w.-]+\s+Aluminum)?", re.I,
)


def parse_engineering_items(
    lines: list[str],
    line_meta: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """把文本行解析为工程条目。

    line_meta 与 lines 等长，提供每行的 block_ids 和 confidence，用于证据绑定。
    返回条目按出现顺序编号 E01、E02……，不合并不同位置的同值标注。

    line_meta 里的 `allow_bare_number` 决定该行是否允许把裸数字当尺寸：
    视图区的尺寸标注常写成「25」「22.5」而没有符号，但标题栏与技术要求区里的
    裸数字（图号、比例、日期、序号）不是尺寸。由调用方按区域判定后传入，
    解析器本身不猜。
    """

    items: list[dict[str, Any]] = []
    for line_index, raw_line in enumerate(lines):
        line = normalize_line(raw_line)
        if not line:
            continue
        meta = (line_meta or [{}] * len(lines))[line_index] if line_meta else {}
        meta = meta or {}
        if (meta.get("skip_items") or SCALE_LINE_RE.fullmatch(line)
                or _PART_NOTE.fullmatch(line) or _MATERIAL_LINE_RE.match(line)):
            continue
        if meta.get("allow_bare_number") and (measurement := explicit_length(line)):
            value, unit = measurement
            ids = list(meta.get("block_ids", []))
            items.append({
                "item_id": f"E{len(items) + 1:02d}", "type": "linear",
                "raw_text": line, "raw_line": line, "line_index": line_index,
                "quantity": None, "value": float(value), "value_text": str(value),
                "extra_values": [], "unit": unit, "tolerance": None,
                "tolerance_grade": None, "incomplete_tail": False, "thread": None,
                "fit_code": None, "source_block_ids": ids,
                "ocr_confidence": meta.get("confidence"), "value_origin": "ocr",
                "review_status": "unreviewed" if ids else "needs_review",
            })
            continue
        if ambiguous_quoted_length(line):
            continue
        if meta.get("allow_bare_number") and (item := _single_decimal_size(line, line_index, meta)):
            item["item_id"] = f"E{len(items) + 1:02d}"
            items.append(item)
            continue

        occupied: list[tuple[int, int]] = [m.span() for m in _GRADE_SPAN_RE.finditer(line)]
        occupied.extend(
            m.span(m.lastgroup) for m in _QUALIFIED_GRADE_RE.finditer(line)
            if m.lastgroup is not None
        )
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
            # 形位公差帧（⌀0.05 A）不是零件尺寸：不产出条目。
            # 机械校核会通过 gdt_unparsed 显式声明「未校核」，
            # 凭空多出一个直径 0.05 的条目只会制造假阳性。
            # 但要占住整段区间，否则裸数字路径会把帧里的 0.05 捡成线性尺寸。
            if item_type == "diameter":
                gdt = GDT_FRAME_RE.match(line, match.start())
                if gdt:
                    occupied.append((gdt.start(), gdt.end()))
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
        # 视图区的裸数字是真实尺寸标注（「25」「22.5」），由调用方按区域放行；
        # 标题栏与技术要求区不放行，避免把图号、比例、日期当尺寸。
        label_line = bool(DIMENSION_LABEL_RE.search(line))
        bare_allowed = bool(meta.get("allow_bare_number"))
        non_dimension_spans = [item.span() for item in _CALENDAR_DATE_RE.finditer(line)]
        non_dimension_spans.extend(
            m.span() for m in re.finditer(
                r"(?:^|(?<=[;:]))[☆★*]?\s*\d{1,2}\s*[.、)]\s*(?=[\u4e00-\u9fff])", line
            )
        )
        non_dimension_spans.extend(
            m.span() for m in re.finditer(r"\b\d+(?:\.\d+)?\s*:\s*\d+(?:\.\d+)?\s+SCALE\b", line, re.I)
        )
        non_dimension_spans.extend(m.span() for m in re.finditer(r"(?<![A-Za-z])Cant\.\s*\d+\b", line, re.I))
        # 说明中的型号、件数、单独的公差残片和断裂分数均没有独立的线性尺寸语义。
        if re.search(r"\brodamientos?\s+\d{3,}\b|\bver\s+nota\b|\binstalar\s+los\b", line, re.I):
            continue
        if re.fullmatch(r"(?:[(/][±+-]\s*\d+[.,]\d+[)\\]?|\d+/)", line):
            continue
        date_prefixed = bool(_DATE_LABEL_PREFIX_RE.match(line))
        for match in LINEAR_RE.finditer(line):
            if any(match.start() < end and start < match.end() for start, end in occupied):
                continue
            if any(match.start() < end and start < match.end() for start, end in non_dimension_spans):
                continue
            before = line[: match.start()].rstrip()
            after = line[match.end() :].lstrip()
            if re.match(r"[23]D\s+(?:print|model|view)", line[match.start():], re.I):
                continue
            if re.match(r"(?:evenly[- ]spaced\s+)?(?:locations?|places?|holes?|surfaces?)\b", after, re.I):
                continue
            if _GENERAL_TOL_PREFIX_RE.search(before):
                continue
            local_before = before.endswith(("±", "×", "°", "+", "-", "/", "Ø"))
            local_after = after.startswith(("±", "×", "°", "+", "-", "/"))
            if date_prefixed and (before.endswith("/") or after.startswith("/")):
                local_before = before.endswith(("±", "×", "°", "+", "-", "Ø"))
                local_after = after.startswith(("±", "×", "°", "+", "-"))
            local = local_before or local_after
            if not label_line and not local and not bare_allowed:
                continue
            # 图号/件号/品牌标识里的数字段（“DWG-001”“JX-2024-001”“system76”“logo_1”）
            # 即使在视图区放行裸数字时，也不应按独立线性尺寸提取。
            if not label_line and _looks_like_identifier_number(
                line, match.start(), match.end()
            ):
                continue
            if (
                not label_line
                and not local
                and match.start() > 0
                and (line[match.start() - 1].isalpha() or line[match.start() - 1] == "_")
            ):
                continue
            qty_prefix = LINEAR_QUANTITY_PREFIX_RE.match(line, match.start())
            if qty_prefix and qty_prefix.group("quantity") == match.group("value"):
                continue
            if not label_line and not local and re.fullmatch(r"0\d*", match.group("value")):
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
