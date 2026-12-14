"""为原图中的查表区确定边界。保留原始文本，不把表中每一档读成零件尺寸。"""

import re


_HEADER = re.compile(r"(?:基本|公称)?尺寸(?:分段|段|范围|区间)")
_GRADE = re.compile(r"(?:公差等级|公差级别|允许偏差|极限偏差)")
_CELL = re.compile(r"[±<>≥≤~+\-.,°′'\"\d\s至]+")
_RANGE = re.compile(r"^[>≥<≤]|[\d.]\s*[-~至]")


def _x(b):
    return b["left"] + b["width"] / 2


def _y(b):
    return b["top"] + b["height"] / 2


PLAN_LABEL = re.compile(r"Plano\s*N(?:[°ºo.]|ro\.?)?\s*:?", re.I)
_PROCESS = re.compile(r"(?:Par[aá]metros\s*de\s*impresi[oó]n\s*3D\s*:?|POS\.?)", re.I)


def signature_panel(blocks, image_meta):
    """识别带西语会签行的标题栏。竖版图纸的左侧格可能超出一般的右下角先验。"""
    w, h = image_meta.get("image_width", 0), image_meta.get("image_height", 0)
    if not w or not h:
        return []
    lower = [b for b in blocks if b["top"] > 0.58 * h and b["width"] > 0 and b["height"] > 0]
    plans = [b for b in lower if PLAN_LABEL.fullmatch(b["text"]) and _x(b) > 0.5 * w]
    if len(plans) != 1:
        return []
    plan = plans[0]
    dates = [b for b in lower if b["text"].upper() == "FECHA"]
    if len(dates) != 1:
        return []
    date = dates[0]
    unit = date["height"]
    row = sorted(
        (b for b in lower if abs(_y(b) - _y(date)) < 0.6 * unit
         and b["text"].upper() in {"FECHA", "NOMBRE", "FIRMA"}), key=_x
    )
    if ([b["text"].upper() for b in row] != ["FECHA", "NOMBRE", "FIRMA"]
            or not _x(row[-1]) < _x(plan) or not 2 * unit < _y(plan) - _y(date) <= 24 * unit):
        return []
    # 表格与图面标注可能共处一排。从已读出的首列开始，不跨越表头左侧。
    starts = [
        b for b in lower if _PROCESS.fullmatch(b["text"]) and 0 < date["top"] - b["top"] <= 12 * unit
        and 0 < date["left"] - b["left"] <= 9 * unit
    ]
    top, left = date["top"], date["left"]
    if len(starts) == 1:
        top, left = starts[0]["top"], starts[0]["left"]
    return [b for b in lower if _x(b) >= left - 0.5 * unit
            and top - 0.4 * unit <= _y(b) <= plan["top"] + 4 * plan["height"]]


def _rows(group, height):
    rows = []
    for b in sorted(group, key=_y):
        if not rows or _y(b) - _y(rows[-1][0]) > 0.45 * height:
            rows.append([])
        rows[-1].append(b)
    return rows


def _matches(split, limits, height):
    # 每个范围格的正下方须有单独的偏差值。避免将同一行旁边的尺寸纳入表格。
    for cell in split:
        if cell["text"].startswith("±"):
            continue
        below = [
            v for v in limits if v["text"].startswith("±")
            and abs(_x(cell) - _x(v)) <= max(0.6 * height, 0.48 * cell["width"])
            and 0.45 * height < _y(v) - _y(cell) <= 1.8 * height
        ]
        if len(below) == 1:
            yield cell, below[0]


def reference_tables(blocks):
    """仅隔离双表头、至少三列、含多个范围符的对齐行对。按行给出局部搜索禁区。"""
    reserved, boxes = set(), []
    located = [b for b in blocks if b["height"] > 0 and b["width"] > 0]
    grades = [b for b in located if _GRADE.fullmatch(b["text"].replace(" ", ""))]
    if not grades:
        return reserved, boxes
    for header in located:
        if not _HEADER.fullmatch(header["text"].replace(" ", "")):
            continue
        x, y, h = _x(header), _y(header), header["height"]
        if not any(abs(_y(g) - y) < 0.65 * h and 0 < x - _x(g) <= 24 * h for g in grades):
            continue
        group = [
            b for b in located if abs(_x(b) - x) <= 10 * h and 0.4 * h < _y(b) - y < 18 * h
            and 0.35 * h < b["height"] < 1.7 * h and _CELL.fullmatch(b["text"])
        ]
        rows = _rows(group, h)
        last = y
        for split, limits in zip(rows, rows[1:]):
            if _y(split[0]) - last > 2 * h:
                break
            if not 3 <= len(split) <= 24 or not 3 <= len(limits) <= 24:
                continue
            pairs = list(_matches(split, limits, h))
            if (len({v["block_id"] for _, v in pairs}) < 3
                    or sum(bool(_RANGE.search(b["text"])) for b, _ in pairs) < 2):
                continue
            cells = [b for pair in pairs for b in pair]
            left = min(b["left"] for b in cells)
            right = max(b["left"] + b["width"] for b in cells)
            if not left - h <= x <= right + h:
                continue
            # 两侧列已对齐时，列间漏读了偏差的区间也不能被重新当成裸尺寸。
            cells.extend(b for b in split if left < _x(b) < right and _RANGE.search(b["text"]))
            last = _y(limits[0])
            reserved.add(header["block_id"])
            reserved.update(b["block_id"] for b in cells)
            boxes.append((left, min(b["top"] for b in cells), right, max(b["top"] + b["height"] for b in cells)))
    return reserved, boxes
