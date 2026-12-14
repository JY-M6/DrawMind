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
        pad = round(0.29 * crop.shape[0])
        yield text, (max(0, l - pad), max(0, u - pad), min(width, r + pad), min(height, d + pad)), score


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
