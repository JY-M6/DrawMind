"""用原图行方向配对上下偏差。行号、默认单位、常见公差表均不能提供缺失值。"""

import re
from collections import Counter

import numpy as np

from services.cad_symbols import _glyphs, label_axes, strip
from services.textnorm import normalize_line


_NUMBER = r"\d{1,5}(?:[.,]\d{1,4})?"
_ZERO = r"0(?:[.,]0{1,4})?"
_UPPER = re.compile(rf"(?:[+-]{_NUMBER}|{_ZERO})")
_BOTTOM = re.compile(
    rf"(?:(?P<count>[1-9]\d{{0,2}})\s*[×xX*]\s*)?"
    rf"(?P<mark>[RØQD]?)\s*(?P<size>{_NUMBER})(?P<fit>\s*[Hh]\d{{1,2}})?"
    rf"(?P<open>\s*\()?\s*(?P<low>[+-]{_NUMBER})?\s*(?P<through>(?:完全)?贯穿)?"
)


def _center(b):
    return np.array([b.left + b.width / 2, b.top + b.height / 2])


def _box(b):
    return (int(b.left), int(b.top), round(b.left + b.width), round(b.top + b.height))


def _bounds(blocks):
    x, y, right, bottom = zip(*(_box(b) for b in blocks))
    return min(x), min(y), max(right), max(bottom)


def _digit_count(text):
    return sum(c.isdigit() for c in text)


def _row(gray, geom, match):
    """返回主值、下偏差和偏差列的横向范围。识别带空隙的末尾零，禁止按数值猜测。"""
    center, axes, width, h = geom
    patch = strip(gray, geom, h)
    parts = sorted(g for g in _glyphs(patch, h, h, cutoff=185) if g[2] >= 0.32 * h)
    qty, mark, size, fit, paren, low, through = match.groups()
    rings = [x for x, w, _, tag in parts if tag == "Ø" and x >= -1.2 * h]
    if len(rings) == 1 and mark != "R":
        if ((not qty and -1.2 * h <= rings[0] <= 0.4 * h)
                or (qty and 0.66 * h < rings[0] < (len(qty) + 2) * h)):
            mark = "Ø"
    if mark in ("Q", "D") or (qty and not mark):
        return None
    prefix = ""
    if qty:
        if len(parts) <= len(qty) + 1:
            return None
        first, cross = parts[len(qty) - 1:len(qty) + 1]
        tight = cross[0] - first[0] - first[1] < 0.28 * first[2]
        prefix = qty + ("x " if tight else " x ")
    arrow = [p[0] for p in parts if p[3] == "↧"]
    if arrow and not through:
        return None
    if through and len(arrow) != 1:
        return None
    chars = [p for p in parts if p[0] >= 0 and not p[3] and (not arrow or p[0] < arrow[0])]
    if low:
        count = _digit_count(low)
        if len(chars) < count + _digit_count(size):
            return None
        left, right = chars[-count][0], chars[-1][0] + chars[-1][1]
    else:
        # 只有确实读出末尾 0，且字间隔足以容下一位数字时，才允许拆开。
        if (not size.endswith("0") or not re.fullmatch(_NUMBER, size[:-1]) or fit or paren
                or len(chars) < _digit_count(size)):
            return None
        last, zero = chars[-2:]
        if not 0.55 * h < zero[0] - last[0] - last[1] < 1.8 * h:
            return None
        left, right = zero[0], zero[0] + zero[1]
        size, low = size[:-1], "0"
    tail = " ↧" + through if through else ""
    extra = None
    if mark == "Ø" and rings and rings[0] < 0:
        extra = center + axes[0] * (rings[0] - width / 2)
    return prefix + mark + size + ((" " + fit.strip()) if fit else ""), low, left, right, tail, extra


def _neighbor_tail(gray, geom, rows):
    """独立的“完全贯穿”必须沿主尺寸基线，且两者之间仅有一个深度符号。"""
    center, axes, width, height = geom
    options = []
    for b, s in rows:
        if not (m := re.fullmatch(r"[亚VT↧]?((?:完全)?贯穿)", s)):
            continue
        x, y = axes @ (_center(b) - center)
        gap = x - width / 2
        if abs(y) > 0.48 * height or not 0.55 * height < gap < 4.25 * height:
            continue
        size = round(width + gap + height)
        crop = strip(gray, (center + axes[0] * (size - width) / 2, axes, size, height))
        arrows = [u for u, _, _, tag in _glyphs(crop, 0, height, 185) if tag == "↧"]
        if len(arrows) == 1 and width - 0.5 * height < arrows[0] < width + gap:
            options.append((" ↧" + m[1], (b,)))
    return options[0] if len(options) == 1 else ("", ())


def stacked(gray, blocks, *, vertical=False):
    """仅返回双向唯一的配对及原图包围框。同号偏差仍按上下位置排序。"""
    rows = [(b, normalize_line(b.text)) for b in blocks if b.width > 0 and b.height > 0]
    tops = [(b, s) for b, s in rows if _UPPER.fullmatch(s) or re.fullmatch(_ZERO + "V", s)]
    if not tops:
        return
    candidates = []
    for base, text in rows:
        m = _BOTTOM.fullmatch(text)
        if not m or not base.polygon or (not m["low"] and not m["size"].endswith("0")):
            continue
        geom = label_axes(base.polygon, vertical=vertical)
        if geom is None:
            continue
        center, axes, w, h = geom
        near = []
        for upper, value in tops:
            if upper is base or not (0.4 * h < min(upper.width, upper.height) < 2.2 * h):
                continue
            x, y = axes @ (_center(upper) - center)
            if not (0.55 * h < -y < 1.68 * h and -0.25 * w < x <= w / 2 + h):
                continue
            if value.endswith("V") and not m["open"]:
                continue
            near.append((upper, value.removesuffix("V"), x + w / 2))
        if not near or not (info := _row(gray, geom, m)):
            continue
        stem, low, left, right, tail, extra = info
        others = ()
        if not tail and "Ø" in stem:
            tail, others = _neighbor_tail(gray, geom, rows)
        for upper, value, x in near:
            if not left - 0.45 * h <= x <= right + 0.55 * h:
                continue
            if not (value.startswith(("+", "-")) or low.startswith(("+", "-"))):
                continue
            if float(value.replace(",", ".")) <= float(low.replace(",", ".")):
                continue
            deviation = value + "/" + low
            if m["open"]:
                deviation = "(" + deviation + ")"
            refs = (base, upper, *others)
            box = _bounds(refs)
            if extra is not None:
                x0, y0, x1, y1 = box
                box = min(x0, int(extra[0])), y0, x1, max(y1, round(extra[1]))
            candidates.append((stem + " " + deviation + tail, box, refs))

    uses = Counter(b.block_id for _, _, refs in candidates for b in refs)
    for row in candidates:
        if all(uses[b.block_id] == 1 for b in row[2]):
            yield row
