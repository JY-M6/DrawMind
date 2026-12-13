"""在白底制图的原始文字框之外寻找漏检的小数尺寸。"""

import re

import numpy as np


def _decimal_runs(parts):
    """按共同基线聚类。至少两个完整字形和一个独立、靠近字底的小数点。"""
    x, y, w, h, area = parts.T
    digits = parts[
        (h >= 12) & (h <= 100) & (w >= 0.28 * h) & (w <= 0.88 * h)
        & (area > 0.1 * w * h) & (area < 0.79 * w * h)
    ]
    if not 2 <= len(digits) <= 3000:
        return
    dots = parts[(w >= 2) & (w <= 19) & (h >= 2) & (h <= 19) & (area > 0.55 * w * h)]
    if not len(dots):
        return
    digits = digits[digits[:, 0].argsort()]
    dx, dy, dw, dh, _ = digits.T
    px, py, pw, ph, _ = dots.T
    for left, top, width, height, _ in digits:
        baseline = top + height
        aligned = (abs(dy - top) <= 0.11 * height) & (abs(dy + dh - baseline) <= 0.11 * height)
        gap = left - dx - dw
        if np.any(aligned & (gap >= 0) & (gap <= 0.7 * height)):
            continue
        right = left + width
        count = 1
        gaps = []
        for xx, yy, ww, hh, _ in digits[aligned & (dx > left)]:
            if xx - right > 0.7 * height:
                break
            gaps.append((right, xx))
            right = xx + ww
            top, baseline = min(top, yy), max(baseline, yy + hh)
            count += 1
        if not 2 <= count <= 7 or right - left < 1.3 * height:
            continue
        marks = dots[
            (px > left) & (px + pw < right) & (abs(py + ph - baseline) <= 0.12 * height)
            & (pw >= height * 0.07) & (pw <= height * 0.24)
            & (ph >= height * 0.07) & (ph <= height * 0.24)
        ]
        if len(marks) != 1:
            continue
        xdot, _, wdot, _, _ = marks[0]
        places = [i for i, (a, b) in enumerate(gaps, 1) if a < xdot and xdot + wdot < b]
        if len(places) == 1:
            yield tuple(map(int, (left, top, right, baseline))), places[0], count


def _intersects(box, occupied):
    l, u, r, d = box
    return any(min(r, x2) > max(l, x) and min(d, y2) > max(u, y) for x, y, x2, y2 in occupied)


def missed_decimals(gray, parts, occupied, agree):
    """只复识未被已有文字块或非视图区域覆盖的候选，拒绝紧邻其它字符的数字子串。"""
    if len(parts) > 10000:
        return
    height, width = gray.shape
    for vertical in (False, True):
        page = np.rot90(gray, -1) if vertical else gray
        oriented = parts
        if vertical:
            x, y, w, h, area = parts.T
            oriented = np.column_stack((height - y - h, x, h, w, area))
        for bounds, dot, count in _decimal_runs(oriented):
            l, u, r, d = bounds
            box = (u, height - r, d, height - l) if vertical else bounds
            x, y, end_x, end_y = box
            if x < width * 0.04 or y < height * 0.04 or end_x > width * 0.96 or end_y > height * 0.96:
                continue
            if _intersects(box, occupied):
                continue
            margin = round(0.34 * (d - u))
            if l < margin or r + margin > page.shape[1]:
                continue
            # 斜尺寸线可以经过角部，文字左右中段仍须留白。
            edge = round(0.21 * (d - u))
            if ((page[u + edge:d - edge, l - margin:l] < 150).any()
                    or (page[u + edge:d - edge, r:r + margin] < 150).any()):
                continue
            value, score = agree(page[u:d, l:r])
            if not re.fullmatch(r"(?:0|[1-9]\d{0,4})\.\d{1,3}", value):
                continue
            if len(value) != count + 1 or value.index(".") != dot:
                continue
            pad = round((d - u) * 0.2)
            yield value, (max(0, x - pad), max(0, y - pad), min(width, end_x + pad), min(height, end_y + pad)), score


def split_decimals(gray, parts, text, agree):
    """黏连的两行必须基线不同，并在分别复识后逐字还原输入。"""
    runs = sorted(_decimal_runs(parts))
    if len(runs) != 2:
        return []
    (l, u, r, d), (x, y, right, bottom) = (row[0] for row in runs)
    if x <= r or abs(u - y) < 0.15 * (d - u) or abs(d - bottom) < 0.15 * (d - u):
        return []
    rows = []
    for box, dot, count in runs:
        l, u, r, d = box
        value, score = agree(gray[u:d, l:r])
        if not re.fullmatch(r"\d+\.\d+", value) or len(value) != count + 1 or value.index(".") != dot:
            return []
        rows.append((value, box, score))
    return rows if "".join(row[0] for row in rows) == text else []
