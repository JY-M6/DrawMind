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


def _separate_limits(rows, vertical, gray):
    """主值与上下偏差各一框。只接受有符号的上偏差和明确读出的零或负下偏差。"""
    def rect(b):
        l, u, r, d = _box(b)
        return (-d, l, -u, r) if vertical else (l, u, r, d)

    valid = [(b, s, rect(b)) for b, s in rows if (b.confidence or 0) >= (
        0.82 if re.fullmatch(r"[/(][+-]0[.,]\d+[)\\]|0[.,]0+", s) else 0.90
    )]
    for upper, text, (l, u, r, d) in valid:
        # 上下偏差共用圆括号，框可能仅截到左括号上半部，OCR 读成斜杠。
        match = re.fullmatch(r"(?:[(/]([+-]\d+[.,]\d+)[)\\]|([+-]\d+[.,]\d+))", text)
        if not match:
            continue
        high = match[1] or match[2]
        h = d - u
        if not 14 <= h <= 160 or r - l < 1.3 * h:
            continue
        for lower, low, (a, b, c, e) in valid:
            if not re.fullmatch(rf"(?:{_ZERO}|-{_NUMBER})", low):
                continue
            if not (0.6 * h < e - b < 1.35 * h and -0.28 * h <= b - d < 0.38 * h
                    and l - 0.2 * h < a < r and c < r + 0.3 * h and abs(a + c - l - r) < 0.9 * h):
                continue
            if float(high.replace(",", ".")) <= float(low.replace(",", ".")):
                continue
            for base, value, (x, y, right, bottom) in valid:
                if not re.fullmatch(rf"[ØR]?{_NUMBER}", value) or re.fullmatch(_ZERO, value):
                    continue
                if not (0.65 * h < bottom - y < 1.7 * h and -0.12 * h <= l - right < 0.77 * h
                        and abs(bottom + y - b - e) < 0.68 * h and right - x >= (0.55 if len(value) == 1 else 0.8) * h):
                    continue
                refs = base, upper, lower
                dev = f"{high}/{low}"
                # OCR 可能把跨行括号识别成斜杠。检查下偏差左侧的括号下半段。
                if match[1] and gray is not None and a > l:
                    image = np.rot90(gray, -1) if vertical else gray
                    left = image[b:e, l:a]
                    right_side = image[b:e, c:r + round(.2 * h)]
                    if (left < 180).sum() > .4*h and (right_side < 180).sum() > .4*h:
                        dev = f"({dev})"
                yield f"{value} {dev}", _bounds(refs), refs


def stacked(gray, blocks, *, vertical=False):
    """仅返回双向唯一的配对及原图包围框。同号偏差仍按上下位置排序。"""
    rows = [(b, normalize_line(b.text)) for b in blocks if b.width > 0 and b.height > 0]
    tops = [(b, s) for b, s in rows if _UPPER.fullmatch(s) or re.fullmatch(_ZERO + "V", s)]
    candidates = list(_separate_limits(rows, vertical, gray))
    if not tops and not candidates:
        return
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


def inclined_limits(gray, labels, parts, blocks, allowed, excluded, agree):
    """主值漏框时，从有小数点的上偏差找相邻的斜排直径。仅支持印出的单字零下偏差。"""
    import cv2
    from services.cad_symbols import _slashed_ring, depth_mark
    from services.dimension_scan import _intersects
    from services.tilted_dimensions import _rotate, _rows

    if parts is None or len(parts) > 10000:
        return

    def crop(ids, angle):
        glyphs = parts[ids]
        l, u = glyphs[:, :2].min(axis=0)
        r, d = (glyphs[:, :2] + glyphs[:, 2:4]).max(axis=0)
        ink = np.isin(labels[u:d, l:r], np.asarray(ids) + 1)
        return _rotate(np.where(ink, gray[u:d, l:r], 255).astype(np.uint8), angle)

    def has_symbol(index, angle, check):
        mask = (crop([index], angle) < 175).astype(np.uint8)
        a, b, w, h = cv2.boundingRect(mask)
        return check(mask[b:b + h, a:a + w])

    centers = parts[:, :2] + parts[:, 2:4] / 2
    sizes = parts[:, 2:4].max(axis=1)
    for ids, point, upper, angle, size in _rows(parts, excluded, *gray.shape[::-1]):
        if upper or point != 2 or len(ids) < 4:
            continue
        c, s = np.cos(np.radians(angle)), np.sin(np.radians(angle))
        x, y = ((centers - centers[ids[0]]) @ np.array([[c, -s], [s, c]])).T / size
        band = (y > 0.82) & (y < 2.08) & (x > -7) & (x < x[ids[-2]] + 0.6)
        # 下排如另有点或短划，不能当作零偏差或整数直径。
        near = np.flatnonzero(band & (sizes > 0.09 * size))
        row = near[x[near].argsort()]
        if not 3 <= len(row) <= 8 or np.ptp(y[row]) > 0.4:
            continue
        if not (0.1 < x[row[-1]] < 1.4 and -2 < x[row[-2]] < -0.35):
            continue
        qty = len(row) >= 5 and crop([row[1]], angle).shape[0] < 0.28 * size
        ring = 2 if qty else 0
        if not 0.5 < sizes[row[-1]] / size < 1.45 or np.max(np.diff(x[row[:-1]])) > 1.6:
            continue
        if not has_symbol(row[ring], angle, _slashed_ring):
            continue
        if qty and not 0.38 * size < crop([row[1]], angle).shape[1] < size:
            continue
        # 偏差右边的孔深箭头意味着还有后半行，不输出截断的孔标注。
        following = (x > x[ids[-2]]) & (x < x[ids[-2]] + 2.2) & (abs(y - y[row[-1]]) < 0.55)
        tail = np.flatnonzero(following & (sizes > 0.55 * size) & (sizes < 1.7 * size))
        if any(has_symbol(k, angle, depth_mark) for k in tail):
            continue
        group = parts[ids + list(row)]
        l, u = map(int, group[:, :2].min(axis=0))
        r, d = map(int, (group[:, :2] + group[:, 2:4]).max(axis=0))
        if _intersects((l, u, r, d), excluded):
            continue
        old = [o for o in blocks if _intersects((l, u, r, d), [_box(o)])]
        if any(o.block_id not in allowed or not re.fullmatch(r"[\d.,+]{1,3}", o.text)
               or max(o.width, o.height) > 2.5 * size for o in old):
            continue

        def read(indices):
            value, score = agree(crop(indices, angle))
            return value if score >= 0.95 else ""

        high = read(ids)
        if not re.fullmatch(r"\+0[.,]\d{1,3}", high) or len(high) != len(ids) or not float(high[1:].replace(",", ".")):
            continue
        digits = row[ring + 1:-1]
        size_text = read(digits)
        if not re.fullmatch(r"[1-9]\d{0,3}", size_text) or len(digits) != len(size_text) or read([row[-1]]) != "0":
            continue
        prefix = ""
        if qty:
            count = read([row[0]])
            if not re.fullmatch(r"[1-9]", count):
                continue
            prefix = count + "-"
        yield f"{prefix}Ø{size_text} {high}/0", (l, u, r, d), old
