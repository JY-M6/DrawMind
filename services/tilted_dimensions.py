"""在白底视图的空白区域找斜排短标注。字形数量与标点不一致时只保留原检测。"""

import math
import re

import cv2
import numpy as np


def _rows(parts, occupied, width, height):
    """相近字高的两字确定基线，沿线扩至整串。已覆盖的字形也参与判断，避免补出半个数字。"""
    x, y, w, h, area = parts.T
    cx, cy = x + w / 2, y + h / 2
    size = np.maximum(w, h)
    letters = (
        (size >= 14) & (size <= min(90, max(33, min(width, height) * 0.032)))
        & (np.minimum(w, h) > 0.23 * size) & (area >= 0.076 * size * size) & (area < 0.8 * w * h)
        & (x > width * 0.045) & (y > height * 0.045) & (x + w < width * 0.955) & (y + h < height * 0.95)
    )
    if not 2 <= letters.sum() <= 1700:
        return
    covered = np.zeros(len(x), bool)
    for l, u, r, d in occupied:
        covered |= (cx > l) & (cy > u) & (cx < r) & (cy < d)
    for i in np.flatnonzero(letters & ~covered):
        dx, dy = cx - cx[i], cy - cy[i]
        dist = np.hypot(dx, dy)
        next_chars = np.flatnonzero(
            letters & ~covered & (dx > 0.18 * size[i]) & (abs(dy) > 0.14 * size[i])
            & (dist < 1.1 * size[i]) & (dist > 0.31 * size[i])
            & (size > 0.61 * size[i]) & (size < 1.56 * size[i])
        )
        if len(next_chars) > 4:
            continue
        for j in next_chars:
            scale = (size[i] + size[j]) / 2
            c, s = dx[j] / dist[j], dy[j] / dist[j]
            along, across = dx * c + dy * s, dy * c - dx * s
            near = np.flatnonzero(
                letters & (abs(along) < 5 * scale) & (abs(across) < 0.29 * scale)
                & (size > 0.58 * scale) & (size < 1.56 * scale)
            )
            ordered = near[along[near].argsort()]
            start = int(np.flatnonzero(ordered == i)[0])
            if start > 0 and along[ordered[start - 1]] > -1.22 * scale:
                continue
            end = start + 1
            while end < len(ordered) and along[ordered[end]] - along[ordered[end - 1]] < 1.17 * scale:
                end += 1
            row = ordered[start:end]
            if (not 2 <= len(row) <= 5 or row[1] != j or covered[row].any()
                    or (np.diff(along[row]) < 0.26 * scale).any()):
                continue
            # 用首尾中心重新估计方向，按同一坐标系区分基线上的小数点和右上角的度号。
            last = row[-1]
            angle = math.degrees(math.atan2(dy[last], dx[last]))
            if not 11 <= abs(angle) <= 78:
                continue
            c, s = dx[last] / dist[last], dy[last] / dist[last]
            along, across = dx * c + dy * s, dy * c - dx * s
            scale = float(np.median(size[row]))
            small = np.flatnonzero(
                (size < 0.58 * scale) & (size > 0.07 * scale) & (area >= 4)
                & (across > -0.66 * scale) & (across < 0.85 * scale)
                & (along > -0.4 * scale) & (along < along[last] + 1.55 * scale)
            )
            dots = [k for k in small if 0 < along[k] < along[last] and across[k] > 0.15 * scale]
            upper = [k for k in small if along[k] > along[last] and across[k] < -0.04 * scale]
            if len(dots) > 1 or len(upper) > 1 or any(covered[k] for k in dots + upper):
                continue
            decimal = int(sum(along[row] < along[dots[0]])) if dots else None
            yield list(row) + dots, decimal, upper, angle, scale


def _degree(mask):
    h, w = mask.shape
    if min(h, w) < 5 or not 0.65 * h < w < 1.42 * h or not 0.22 < mask.mean() < 0.76:
        return False
    contours, tree = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    return tree is not None and sum(
        row[3] >= 0 and cv2.contourArea(c) > h * w * 0.1 for c, row in zip(contours, tree[0])
    ) == 1


def _rotate(patch, angle):
    h, w = patch.shape
    matrix = cv2.getRotationMatrix2D((0, 0), angle, 1)
    corners = np.array([[0, 0], [w, 0], [0, h], [w, h]]) @ matrix[:, :2].T
    matrix[:, 2] = 2 - corners.min(axis=0)
    size = tuple(map(int, np.ptp(corners, axis=0) + 4))
    image = cv2.warpAffine(patch, matrix, size, borderValue=255)
    l, u, w, h = cv2.boundingRect((image < 222).astype(np.uint8))
    return image[u:u + h, l:l + w]


def _matches(text, count, decimal, degree):
    """即使多个裁切都读成 17，若图中还有逗号也不能把 1,7 当作 17。"""
    if not re.fullmatch(r"[RC]?(?:[1-9]\d{0,3}|0)(?:[.,]\d{1,2})?", text):
        return False
    match = re.search(r"[.,]", text)
    if (match.start() if match else None) != decimal or len(text) != count + int(bool(match)):
        return False
    if degree:
        return text[0].isdigit() and 0 < float(text.replace(",", ".")) <= 360
    return True


def missed_tilted(gray, labels, parts, occupied, agree):
    """旋正局部连通域后复读。去除无关长线，不修改原图与整页识别证据。"""
    if len(parts) > 10000:
        return
    height, width = gray.shape
    for ids, decimal, upper, angle, size in _rows(parts, occupied, width, height):
        if upper:
            k = upper[0]
            x, y, w, h, _ = parts[k]
            if not _degree((labels[y:y + h, x:x + w] == k + 1).astype(np.uint8)):
                continue
        glyphs = parts[ids + upper]
        l, u = map(int, glyphs[:, :2].min(axis=0))
        r, d = map(int, (glyphs[:, :2] + glyphs[:, 2:4]).max(axis=0))
        if any(x < (l + r) / 2 < right and y < (u + d) / 2 < bottom for x, y, right, bottom in occupied):
            continue
        mask = np.isin(labels[u:d, l:r], np.array(ids) + 1)
        crop = _rotate(np.where(mask, gray[u:d, l:r], 255).astype(np.uint8), angle)
        h, w = crop.shape
        if not (0.69 * size < h < 1.48 * size and 0.60 * h < w < 7 * h):
            continue
        value, score = agree(crop)
        if score < 0.95 or not _matches(value, len(ids) - int(decimal is not None), decimal, bool(upper)):
            continue
        pad = round(0.25 * h)
        yield value + ("°" if upper else ""), (
            max(0, l - pad), max(0, u - pad), min(width, r + pad), min(height, d + pad)
        ), score
