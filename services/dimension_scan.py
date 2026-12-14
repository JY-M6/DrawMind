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


def _short_runs(parts, max_height):
    """查找同字高、同基线的短标注。倾斜字体外接框可以轻微重叠。"""
    x, y, w, h, area = parts.T
    letters = parts[
        (h >= 14) & (h <= max_height) & (w >= 0.10 * h) & (w <= 1.15 * h)
        & (area >= 0.08 * w * h) & (area < 0.92 * w * h)
    ]
    if not 1 <= len(letters) <= 3000:
        return
    letters = letters[letters[:, 0].argsort()]
    dx, dy, dw, dh, _ = letters.T
    for left, top, width, height, _ in letters:
        baseline = top + height
        aligned = (abs(dy - top) <= 0.12 * height) & (abs(dy + dh - baseline) <= 0.12 * height)
        gap = left - dx - dw
        if np.any(aligned & (dx < left) & (gap >= -0.25 * height) & (gap <= 0.76 * height)):
            continue
        right = left + width
        count = 1
        for xx, yy, ww, hh, _ in letters[aligned & (dx > left)]:
            if xx - right > 0.76 * height:
                break
            if xx < right - 0.25 * height:
                count = 0
                break
            right = xx + ww
            top, baseline = min(top, yy), max(baseline, yy + hh)
            count += 1
        if 1 <= count <= 6 and (count > 1 or 0.27 * height <= width <= 0.84 * height):
            yield tuple(map(int, (left, top, right, baseline))), count


def reference_stars(gray, box, count, *, vertical=False):
    """仅在有参考尺寸脚注的页上查找紧邻右上角的六臂星号。"""
    import cv2

    l, u, r, d = box
    if vertical:
        gray = np.rot90(gray, -1)
        l, u, r, d = gray.shape[1] - d, l, gray.shape[1] - u, r
    size = d - u
    if not 14 <= size <= 130 or r - l > 8 * size or l < 0 or u < 0:
        return "", box
    y0, x0 = max(0, u - 4), max(0, l - 4)
    patch = gray[y0:d + 5, x0:r + 2 * size]
    if not patch.size:
        return "", box
    _, labels, info, _ = cv2.connectedComponentsWithStats((patch < 160).astype(np.uint8))
    digits = [(x, y, w, h) for x, y, w, h, _ in info[1:] if 0.44 * size < h <= 1.18 * size
              and x + x0 < r and 0.1 * h < w < 0.9 * h]
    if len(digits) != count:
        return "", box
    end = max(x + w for x, _, w, _ in digits)
    top = min(y for _, y, _, _ in digits)
    height = max(h for _, _, _, h in digits)
    stars = []
    for i, (x, y, w, h, area) in enumerate(info[1:], 1):
        if not (end < x and abs(y - top) <= 0.16 * height and 0.25 * height < h < 0.5 * height
                and 0.74 * h < w < 1.35 * h and 0.24 * w * h < area < 0.67 * w * h):
            continue
        glyph = labels[y:y + h, x:x + w] == i
        if glyph.sum(axis=1).max() < 0.74 * w:
            continue
        if not (glyph[:h // 3, -w // 3:].any() and glyph[-h // 3:, :w // 3].any()
                and glyph[h // 3: 2 * h // 3, w // 3:2 * w // 3].mean() >= 0.72):
            continue
        stars.append((x, w))
    number = 0
    for x, w in sorted(stars):
        if x - end > 0.55 * height:
            break
        end = x + w
        number += 1
    if number not in (1, 2):
        return "", box
    r = max(r, int(x0 + end))
    if vertical:
        return "*" * number, (u, gray.shape[1] - r, d, gray.shape[1] - l)
    return "*" * number, (l, u, r, d)


def missed_numbers(gray, parts, occupied, agree, *, references=False):
    """仅处理白底未覆盖的小块。数字个数须与字形吻合，独立的 0 和 1 不作推断。"""
    if len(parts) > 10000:
        return
    height, width = gray.shape
    options = []
    for vertical in (False, True):
        page = np.rot90(gray, -1) if vertical else gray
        oriented = parts
        if vertical:
            x, y, w, h, area = parts.T
            oriented = np.column_stack((height - y - h, x, h, w, area))
        for bounds, count in _short_runs(oriented, max(32, min(96, min(height, width) * 0.03))):
            l, u, r, d = bounds
            size = d - u
            box = (u, height - r, d, height - l) if vertical else bounds
            x, y, end_x, end_y = box
            if x < width * 0.04 or y < height * 0.04 or end_x > width * 0.96 or end_y > height * 0.96:
                continue
            if _intersects(box, occupied):
                continue
            stars, extended = reference_stars(gray, box, count, vertical=vertical) if references else ("", box)
            margin = round(0.53 * size)
            if l < margin or r + margin > page.shape[1]:
                continue
            edge = round(0.17 * size)
            if ((page[u + edge:d - edge, l - margin:l] < 205).any()
                    or (not stars and (page[u + edge:d - edge, r:r + margin] < 205).any())):
                continue
            # 有邻接字符、表格线或切开的数字时不能拿局部当成整个标注。
            if u < 2 or d + 2 >= page.shape[0] or (page[u - 2:u, l:r] < 155).any() or (page[d:d + 2, l:r] < 155).any():
                continue
            options.append((count, box, page[u:d, l:r], stars, extended))
    for count, box, crop, stars, extended in sorted(options, key=lambda t: -t[0]):
        if _intersects(box, occupied):
            continue
        value, score = agree(crop)
        if not re.fullmatch(r"(?:[CRM])?[1-9]\d{0,4}", value) or len(value) != count:
            continue
        if count == 1 and (value == "1" or score < 0.985):
            continue
        x, y, end_x, end_y = extended
        value += stars
        pad = round(crop.shape[0] * 0.2)
        yield value, (max(0, x - pad), max(0, y - pad), min(width, end_x + pad), min(height, end_y + pad)), score
