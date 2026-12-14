"""在细尺寸线旁复核短标注。清理图层只用来寻找候选，原始图像与证据不变。"""

import re

import cv2
import numpy as np

from services.cad_symbols import label_axes, strip
from services.dimension_scan import _intersects, _short_runs


def _underlined(page, box):
    """下方必须有与文字方向一致、覆盖整串并向外延伸的尺寸线。"""
    l, u, r, d = box
    h = d - u
    pad = round(0.36 * h)
    band = page[d + max(1, round(0.06 * h)):d + round(0.58 * h), l - pad:r + pad]
    if not band.size:
        return False
    hits = (band < 175).mean(axis=1) > 0.90
    return 0 < hits.sum() <= max(3, round(0.21 * h))


def _clean(gray):
    # 只擦去贯穿多个字高的细长直线，避免把 1 的竖笔当成界线。
    ink = (gray < 210).astype(np.uint8)
    # 奇数核的锚点在正中，避免开运算后残留一列偏移的线边。
    length = max(43, round(min(gray.shape) * 0.020)) | 1
    clean = ink.copy()
    for shape in ((1, length), (length, 1)):
        lines = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones(shape, np.uint8),
                                 borderType=cv2.BORDER_CONSTANT, borderValue=0)
        clean[lines != 0] = 0
    return clean


def _runs(page, ink, parts, vertical, occupied):
    height, width = page.shape
    for box, count in _short_runs(parts, min(78, max(32, round(min(page.shape) * 0.026)))):
        l, u, r, d = box
        size = d - u
        if not (0.045 * width < l < r < 0.955 * width and 0.05 * height < u < d < 0.95 * height):
            continue
        if not _underlined(page, box):
            continue
        mapped = (u, width - r, d, width - l) if vertical else box
        if _intersects(mapped, occupied):
            continue
        edge = max(2, round(0.13 * size))
        margin = round(0.47 * size)
        if l < margin or r + margin > width:
            continue
        if ink[u + edge:d - edge, l - margin:l].any() or ink[u + edge:d - edge, r:r + margin].any():
            continue
        # 不截取邻近小数的一半，也不把引线穿过的局部笔画当成数字。
        if ink[u - 2:u, l:r].any() or ink[d:d + 2, l:r].any():
            continue
        # 小数点位于字底，不能只查字身中段。跨越长界线的字符属于不同标注。
        if ink[d - edge:d + 2, l - margin:l].any() or ink[d - edge:d + 2, r:r + margin].any():
            continue
        erased = (page[u:d, l:r] < 175) & (ink[u:d, l:r] == 0)
        if (erased.sum(axis=0) > 0.30 * size).any():
            continue
        crop = page[u:d, l:r].copy()
        mask = ink[u:d, l:r]
        crop[mask == 0] = 255
        if np.count_nonzero(erased) > 0.20 * crop.size:
            continue
        yield mapped, crop, count


def guided_sizes(gray, occupied, agree):
    """按图面横竖两个方向补读，限制密集页的额外推理开销。"""
    ink = _clean(gray)
    num, _, stats, _ = cv2.connectedComponentsWithStats(ink)
    if num > 10001:
        return
    height, width = gray.shape
    parts = stats[1:]
    options = list(_runs(gray, ink, parts, False, occupied))
    x, y, w, h, area = parts.T
    turned = np.column_stack((height - y - h, x, h, w, area))
    options.extend(_runs(np.rot90(gray, -1), np.rot90(ink, -1), turned, True, occupied))
    for box, crop, count in sorted(options, key=lambda item: -item[2])[:16]:
        if _intersects(box, occupied):
            continue
        text, score = agree(crop)
        if not re.fullmatch(r"(?:R|C)?(?:0|[1-9]\d{0,4})(?:[.,]\d{1,3})?", text):
            continue
        if len(text.replace(".", "").replace(",", "")) != count or text in ("0", "1"):
            continue
        if score < (0.98 if count == 1 else 0.965):
            continue
        l, u, r, d = box
        # 留出约半个字高，便于核对相邻界线。密集处退回到最小留白。
        for ratio in (0.50, 0.29, 0):
            pad = round(ratio * crop.shape[0])
            bounds = max(0, l - pad), max(0, u - pad), min(width, r + pad), min(height, d + pad)
            if not _intersects(bounds, occupied):
                yield text, bounds, score
                break


def split_sizes(gray, source, agree):
    """在原四点框内验证异常大字距，分别复读并映回原图，不能凭小数位数拆分。"""
    if not source.polygon or not re.fullmatch(r"\d{1,6}[.,]?\d{3,7}", source.text):
        return []
    geometry = label_axes(source.polygon, vertical=source.height > source.width)
    if geometry is None:
        return []
    center, axes, width, height = geometry
    patch = strip(gray, geometry)
    stats = cv2.connectedComponentsWithStats((patch < 205).astype(np.uint8))[2][1:]
    chars = sorted((int(x), int(y), int(w), int(h)) for x, y, w, h, _ in stats
                   if 0.43 * height <= h < height and 0.09 * h <= w <= 1.04 * h)
    if len(chars) != sum(c.isdigit() for c in source.text):
        return []
    ch = max(g[3] for g in chars)
    gaps = [i for i in range(1, len(chars)) if chars[i][0] - chars[i - 1][0] - chars[i - 1][2] > 0.91 * ch]
    if len(gaps) != 1 or min(gaps[0], len(chars) - gaps[0]) < 2:
        return []
    cut = gaps[0]
    # 分隔带上须有尺寸界线。空格或千位分隔本身不能证明是两个尺寸。
    middle = patch[:, chars[cut - 1][0] + chars[cut - 1][2]:chars[cut][0]]
    # 深度箭头和配合符号也会形成大间隙，界线在文字上半部只能有一根窄竖线。
    upper = middle[:round(height * 0.68)] < 180
    if upper.any(axis=0).sum() > max(3, round(0.15 * ch)):
        return []
    if not ((middle < 180).sum(axis=0) >= 0.36 * ch).any():
        return []
    rows = []
    for segment in (chars[:cut], chars[cut:]):
        l = segment[0][0]
        r = segment[-1][0] + segment[-1][2]
        u = min(g[1] for g in segment)
        d = max(g[1] + g[3] for g in segment)
        text, score = agree(patch[u:d, l:r])
        if (score < 0.97 or not re.fullmatch(r"(?:0|[1-9]\d{0,4})(?:[.,]\d{1,3})?", text)
                or sum(c.isdigit() for c in text) != len(segment)):
            return []
        margin = round(0.15 * ch)
        corners = np.array([[x, y] for x in (l - margin, r + margin) for y in (u - margin, d + margin)])
        points = (corners - [width / 2, height / 2]) @ axes + center
        bounds = np.clip(points, (0, 0), gray.shape[::-1])
        box = tuple(map(round, (*bounds.min(axis=0), *bounds.max(axis=0))))
        rows.append((text, box, score))
    return rows if "".join(row[0] for row in rows) == source.text else []


def touching_pair(gray, box, text, confidence, agree, *, digits=None):
    l, u, r, d = box
    if d - u > r - l:
        # 竖排按自下而上读，复核结果仍绑定原图坐标。
        rotated = _touching_pair(np.rot90(gray, -1), (gray.shape[0] - d, l, gray.shape[0] - u, r),
                                 text, confidence, agree, digits)
        if rotated:
            return rotated[0], box, rotated[2]
    return _touching_pair(gray, box, text, confidence, agree, digits)


def _touching_pair(gray, box, text, confidence, agree, digits):
    """仅复查尺寸线上低置信的单字。逐字复核失败时可用数字模型交叉验证。"""
    l, u, r, d = box
    if not re.fullmatch(r"\d", text) or confidence is None or confidence >= 0.9:
        return None
    if not 18 <= d - u <= 120 or not 0.85 < (r - l) / (d - u) < 1.8:
        return None
    patch = gray[u:d, l:r]
    ink = (patch < 180).astype(np.uint8)
    count, _, stats, _ = cv2.connectedComponentsWithStats(ink)
    if count != 2:
        return None
    x, y, w, h, _ = map(int, stats[1])
    if min(x, y, patch.shape[1] - x - w, patch.shape[0] - y - h) < 1 or not 0.94 < w / h < (1.85 if digits else 1.64):
        return None
    if not _underlined(gray, (l + x, u + y, l + x + w, u + y + h)):
        return None
    glyph = patch[y:y + h, x:x + w].copy()
    projection = (glyph < 180).sum(axis=0)
    bridge = np.flatnonzero(projection <= max(1, round(0.06 * h)))
    bridge = bridge[(bridge > w * 0.34) & (bridge < w * 0.66)]
    thin = bool(len(bridge))
    if not thin and digits is not None:
        middle = np.arange(w)
        middle = middle[(middle > w * 0.34) & (middle < w * 0.66)]
        depth = projection[middle].min()
        if depth > round(0.27 * h):
            return None
        bridge = middle[projection[middle] == depth]
        # 较厚连接必须是连续的窄横条，不能从闭环数字中间挖掉两笔。
        rows = np.flatnonzero(glyph[:, bridge[0]] < 180)
        if len(bridge) < 2 or np.any(np.diff(rows) != 1) or not np.all(glyph[np.ix_(rows, bridge)] < 180):
            return None
    if not len(bridge) or len(bridge) > 0.18 * h or np.any(np.diff(bridge) != 1):
        return None
    left, right = bridge[0], bridge[-1] + 1
    glyph[:, left:right] = 255
    pieces = cv2.connectedComponentsWithStats((glyph < 180).astype(np.uint8))[2][1:]
    if len(pieces) != 2 or any(ph < 0.9 * h or pw < 0.32 * h for _, _, pw, ph, _ in pieces):
        return None
    value, score = agree(glyph)
    if score < 0.98 or not re.fullmatch(r"[1-9]\d", value) or text not in value:
        return None
    if thin and w / h < 1.64:
        single_score = score
        for expected, crop in zip(value, (glyph[:, :left], glyph[:, right:])):
            digit, confidence = agree(crop)
            if digit != expected or confidence < 0.98:
                break
            single_score = min(single_score, confidence)
        else:
            return value, box, single_score
    if digits is None:
        return None
    for crop in (patch[y:y + h, x:x + w], glyph):
        pair, confidence = digits(crop)
        if pair != value or confidence < 0.98:
            return None
        score = min(score, confidence)
    return value, box, score


def spaced_decimal(gray, block):
    """只有小数点在预测位置、字数和基线吻合时，才合并半径中的多余空格。"""
    from dataclasses import replace

    match = re.fullmatch(r"(R\d{1,3})\s+([.,]\d{1,3})", block.text)
    if not match or not block.polygon or (block.confidence or 0) < 0.92:
        return block
    geom = label_axes(block.polygon, vertical=True)
    if not geom:
        return block
    patch = strip(gray, geom)
    h = patch.shape[0]
    stats = cv2.connectedComponentsWithStats((patch < 185).astype(np.uint8))[2][1:]
    chars = sorted((x, x + w, y + ch) for x, y, w, ch, _ in stats if 0.4 * h <= ch < h and w < ch)
    if len(chars) != len(match[1]) + len(match[2]) - 1:
        return block
    i = len(match[1])
    bottom = np.median([q[2] for q in chars])
    if any(abs(q[2] - bottom) > 0.12 * h for q in chars):
        return block
    dots = [x for x, y, w, ch, area in stats if chars[i - 1][1] < x < chars[i][0]
            and max(w, ch) < 0.2 * h and area >= 3 and abs(y + ch - bottom) < 0.12 * h]
    if len(dots) == 1 and chars[i][0] - chars[i - 1][1] < 0.65 * h:
        return replace(block, text="".join(match.groups()), text_raw=block.text_raw or block.text)
    return block
