"""在原图局部复核有疑点的 OCR 块。只给工程条目补充证据，不改云原文和标题字段。"""

from __future__ import annotations

import io
import re

import cv2
import numpy as np
from PIL import Image

from services.general_tolerances import HEADER, LIMIT, below_header
from services.ocr_model import MAX_PIXELS, recognizer, rgb_on_white
from services.ocr_provider import OCRBlock

# 只处理印刷线图，限制整页连通域内存和单次请求的推理次数。
MAX_CROPS = 64
STACK = re.compile(r"[.Xx×]{2,}")
FRAGMENT = re.compile(r"(?:\d{1,3}|[\u4e00-\u9fff]|∞\.?)")
NUMBER = re.compile(r"\d{1,5}(?:\.\d{1,3})?")
POSSIBLE_DIAMETER = re.compile(r"(?P<prefix>\d{1,3}\s*[xX×]\s*)?0(?=\d|\.\d)")
BROKEN_LIMIT = re.compile(r"\d+\.\d+\.\d+")
DEPTH = re.compile(r"(?P<head>.*(?:Ø\d+(?:\.\d+)?|TAPPED HOLE))\s*V(?P<value>\d+\.\d+)$", re.IGNORECASE)


def _box(b):
    x, y = int(b["left"]), int(b["top"])
    return x, y, x + int(b["width"]), y + int(b["height"])


def _bounds(parts):
    x, y = parts[:, :2].min(axis=0)
    r, d = (parts[:, :2] + parts[:, 2:4]).max(axis=0)
    return int(x), int(y), int(r), int(d)


def _inside(parts, box):
    left, top, right, bottom = box
    x, y, w, h, _ = parts.T
    return parts[(x >= left) & (y >= top) & (x + w <= right) & (y + h <= bottom)]


def _bend_indices(blocks):
    """折弯表中与 Up/Down 同行且在它左侧的编号。不能只按表格行数推断。"""
    if not any(re.fullmatch(r"BEND TABLE|折弯表", b["text"], re.IGNORECASE) for b in blocks):
        return set()
    codes = set()
    for row in blocks:
        if not re.fullmatch(r"UP|DOWN|向上|向下", row["text"], re.IGNORECASE):
            continue
        candidates = [
            b["text"]
            for b in blocks
            if re.fullmatch(r"[1-9]", b["text"])
            and 0 < row["left"] - b["left"] < 7 * row["height"]
            and abs(b["top"] - row["top"]) < 0.4 * row["height"]
        ]
        if len(candidates) == 1:
            codes.add(candidates[0])
    return codes if len(codes) >= 2 else set()


def _bend_leader(gray, digit):
    """折弯引线贴近字底并偏向一侧，另一种编号贴近两条实线夹一条虚线的折弯带。"""
    x, y, w, h, _ = map(int, digit)
    if w > h:
        gray, x, y, w, h = gray.T, y, x, h, w
    if h < 10 or x < 3 * h or x + w + 3 * h > gray.shape[1]:
        return False
    strip = gray[y + h : y + 2 * h + 2, x - 3 * h : x + w + 3 * h] < 180
    if not len(strip):
        return False
    # 短水平段的一端与数字边缘齐平，另一端转向零件。普通贯穿尺寸线不满足。
    for line in strip[: round(0.33 * h)]:
        if not line[3 * h + w // 2]:
            continue
        gaps = np.flatnonzero(~line)
        before, after = gaps[gaps < 3 * h], gaps[gaps >= 3 * h + w]
        if not len(before) or not len(after):
            continue
        left, right = before[-1] + 1, after[0]
        if not 1.25 * h < right - left < 2.5 * h or not line[left:right].all():
            continue
        for fixed, turn in ((left - 3 * h, right), (right - 3 * h - w, left)):
            if abs(fixed) <= 0.18 * h:
                radius = round(0.45 * h)
                joint = strip[:, max(0, turn - radius) : turn + radius]
                if joint.any(axis=1).sum() >= 0.35 * h:
                    return True
    counts = strip.sum(axis=1)
    lines = np.flatnonzero(counts > 5 * h)
    if len(lines) >= 2 and lines[-1] - lines[0] > 0.35 * h:
        middle = counts[lines[0] + 2 : lines[-1] - 1]
        return bool(((middle > 2 * h) & (middle < 5 * h)).any())
    return False


def _vertical(parts, box):
    """从原框内的横躺字形出发，沿同一列找连续数字和小数点。"""
    left, top, right, bottom = box
    w, h = right - left, bottom - top
    nearby = _inside(parts, (left - 4, top - 3 * w, right + 4, bottom + 3 * w))
    x, y, cw, ch, _ = nearby.T
    glyphs = nearby[(cw >= max(8, 0.34 * w)) & (cw <= w + 3) & (ch >= cw * 0.27) & (ch <= cw * 0.85)]
    seeds = _inside(glyphs, (left - 2, top - 2, right + 2, bottom + 2))
    if not len(seeds):
        return None
    cx, _, size, _, _ = seeds[0]
    group = sorted(
        (p for p in glyphs if abs(p[0] - cx) <= size * 0.16 and abs(p[2] - size) <= size * 0.16),
        key=lambda p: p[1],
    )
    start = end = next(i for i, p in enumerate(group) if p[1] == seeds[0, 1])
    while start and group[start][1] - sum(group[start - 1][[1, 3]]) <= 0.7 * size:
        start -= 1
    while end + 1 < len(group) and group[end + 1][1] - sum(group[end][[1, 3]]) <= 0.7 * size:
        end += 1
    run = np.asarray(group[start : end + 1])
    if not 2 <= len(run) <= 8:
        return None
    x, y, r, d = _bounds(run)
    if d - y < 1.1 * (r - x) or d - y < 0.6 * h:
        return None
    return (x, y, r, d), len(run)


def _slashed_ring(mask):
    """直径符号须有两侧出头的斜线，且圆环内的两块留白位于斜线两侧。"""
    h, w = mask.shape
    if h < 12 or not 0.8 * h <= w <= 1.2 * h:
        return False
    edge = max(2, round(min(h, w) * 0.14))
    if not (mask[-edge:, :edge].any() and mask[:edge, -edge:].any()):
        return False
    contours, hierarchy = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    if hierarchy is None:
        return False
    holes = []
    for contour, info in zip(contours, hierarchy[0]):
        if info[3] < 0:
            continue
        m = cv2.moments(contour)
        if m["m00"] >= 0.07 * w * h:
            holes.append((m["m10"] / m["m00"] / (w - 1), m["m01"] / m["m00"] / (h - 1)))
    if len(holes) != 2:
        return False
    (x1, y1), (x2, y2) = sorted(holes)
    return x1 < 0.44 and y1 < 0.44 and x2 > 0.56 and y2 > 0.56


class LocalReview:
    """每张图独立维护复识块，原始 b 编号全部保留。"""

    def __init__(self, data, blocks, *, geometry_only=False):
        self.read = None if geometry_only else recognizer()
        self.original = {b.block_id: b for b in blocks}
        self.extra = []
        self.remaining = MAX_CROPS
        with Image.open(io.BytesIO(data)) as image:
            if image.width * image.height > MAX_PIXELS:
                raise ValueError("超出局部复识像素限制")
            if "A" in image.getbands() or "transparency" in image.info:
                image = rgb_on_white(image)
            self.gray = np.asarray(image.convert("L"))
        # 在矢量转位图、白底黑字的图上区分孤立字形与长线。复杂扫描页不做硬过滤。
        binary = (self.gray < 150).astype(np.uint8)
        self.active = binary.mean() <= 0.12 and (self.gray > 245).mean() >= 0.8
        if not self.active:
            return
        _, _, stats, _ = cv2.connectedComponentsWithStats(binary)
        self.parts = stats[1:]
        self.active = len(self.parts) <= 30000

    def _agree(self, crop, *, label=False):
        if self.read is None or self.remaining <= 0:
            return "", 0
        self.remaining -= 1
        votes = []
        # 精度列的点很小，过宽的白边会使点在缩放中消失。
        margins = (0.1, 0.15, 0.2, 0.3) if label else (0.1, 0.2, 0.3, 0.4)
        for pad in sorted({max(1, round(crop.shape[0] * m)) for m in margins}):
            text, score = self.read(crop, pad)
            if label:
                text = text.upper().replace("×", "X")
            if score >= (0.6 if label else 0.95):
                votes.append((text, score))
        if len(votes) < 2 or len({text for text, _ in votes}) != 1:
            return "", 0
        return votes[0][0], round(min(score for _, score in votes), 4)

    def _labels(self, b, limits):
        """云端把多行精度读成一列乘号时，按右侧偏差框切行，逐行重新读图。"""
        l, u, r, d = _box(b)
        rows = []
        for value in limits:
            x, y, _, bottom = _box(value)
            mid = (y + bottom) / 2
            if not (u <= mid <= d and 0 <= x - r <= 4 * (bottom - y)):
                continue
            span = (bottom - y) * 0.55
            parts = _inside(self.parts, (l, mid - span, r, mid + span))
            if not len(parts):
                continue
            _, top, _, end = _bounds(parts)
            if end - top < 8:
                continue
            text, score = self._agree(self.gray[top:end, l:r], label=True)
            if not re.fullmatch(r"X|\.[X]{1,5}", text):
                continue
            # 小数点必须在字的左下方有独立墨迹，防止 .X 漏点变为 X。
            px, py, pw, ph, _ = parts.T
            small = (ph <= 0.3 * (end - top)) & (pw <= 0.3 * (end - top))
            if small.all():
                continue
            dot = small & (px < px[~small].min()) & (py >= top + 0.65 * (end - top))
            if text.startswith(".") != bool(dot.any()):
                continue
            rows.append((text, (l, min(top, y), r, max(end, bottom)), score))
        if len({row[0] for row in rows}) == len(rows) >= 2:
            return rows
        return []

    def _diameter(self, b):
        match = POSSIBLE_DIAMETER.match(b["text"])
        if not match:
            return None
        l, u, r, d = _box(b)
        h = d - u
        if not 12 <= h <= 200 or r - l < h:
            return None
        # 数量前缀和直径字形按连通域逐个对齐，不搜索整行中任意一个斜圈。
        parts = _inside(self.parts, (l - 2, u - 2, r + 2, d + 2))
        glyphs = sorted(parts[parts[:, 3] >= h * 0.4], key=lambda p: p[0])
        index = len("".join((match["prefix"] or "").split()))
        if len(glyphs) <= index + 1:
            return None
        x, y, w, height, _ = glyphs[index]
        if x - l > (index + 0.6) * h:
            return None
        mask = (self.gray[y:y + height, x:x + w] < 150).astype(np.uint8)
        if not _slashed_ring(mask):
            return None
        text = (match["prefix"] or "") + "Ø" + b["text"][match.end():]
        return self._depth({**b, "text": text}) or (text, (l, u, r, d), None)

    def _leading_dot(self, b):
        """只补有原图墨点、且重读结果仅多一个前导点的数字。"""
        l, u, r, d = _box(b)
        h = d - u
        if not 14 <= h <= 150 or not h < r - l <= 4 * h:
            return None
        parts = _inside(self.parts, (l - h, u - 2, r + 2, d + 2))
        digits = parts[parts[:, 3] >= h * 0.5]
        if len(digits) != len(b["text"]) or digits[:, 0].min() < l - 2:
            return None
        x, y, right, bottom = _bounds(digits)
        size = bottom - y
        px, py, pw, ph, area = parts.T
        dots = parts[
            (px + pw < x) & (x - px < size * 0.55)
            & (abs(py + ph - bottom) <= size * 0.12)
            & (pw >= size * 0.08) & (pw <= size * 0.24)
            & (ph >= size * 0.08) & (ph <= size * 0.24)
            & (area >= 0.55 * pw * ph)
        ]
        if len(dots) != 1:
            return None
        left = int(dots[0, 0])
        # 不从被切成两块的小数中截取小数部分。
        if (self.gray[y:bottom, max(0, left - size // 2):left] < 150).any():
            return None
        value, score = self._agree(self.gray[y:bottom, left:right])
        if value == "." + b["text"]:
            return value, (min(l, left), u, r, d), score
        return None

    def _number(self, b):
        l, u, r, d = _box(b)
        text = b["text"]
        if BROKEN_LIMIT.fullmatch(text):
            parts = _inside(self.parts, (l, u, r, d))
            if len(parts):
                x, y, right, bottom = _bounds(parts)
                value, score = self._agree(self.gray[y:bottom, x:right])
                if re.fullmatch(r"\d+\.\d+±\.\d+", value) and value.replace("±", "1") == text:
                    return value.replace("±", " ±"), (l, u, r, d), score
        if not FRAGMENT.fullmatch(text) or r - l > 140 or d - u > 400:
            return None
        if text.isdigit() and len(text) >= 2:
            dotted = self._leading_dot(b)
            if dotted:
                return dotted
        if text.isdigit() and len(text) >= 2 and (b["confidence"] or 0) >= 0.99:
            return None
        found = _vertical(self.parts, (l, u, r, d))
        if found is None:
            return None
        (x, y, right, bottom), count = found
        if text.isdigit() and count < len(text):
            return None
        value, score = self._agree(np.rot90(self.gray[y:bottom, x:right], -1))
        if not NUMBER.fullmatch(value) or len(value.replace(".", "")) != count or value == text:
            return None
        pad = round((right - x) * 0.2)
        height, width = self.gray.shape
        return (
            value,
            (max(0, x - pad), max(0, y - pad), min(width, right + pad), min(height, bottom + pad)),
            score,
        )

    def _noise(self, b, bend_indices):
        # 单数字不能仅凭数值排除。只过滤与长轮廓连成一体、无完整字形的线段。
        text = b["text"]
        repeated = re.fullmatch(r"(\d)\1{2,}\d?", text)
        if not repeated and not re.fullmatch(r"\d[。]?|[\u4e00-\u9fff]/\d", text):
            return False
        l, u, r, d = _box(b)
        parts = _inside(self.parts, (l - 3, u - 3, r + 3, d + 3))
        if text in bend_indices and len(parts) == 1 and _bend_leader(self.gray, parts[0]):
            return True
        glyphs = sum(
            1
            for _, _, w, h, area in parts
            if max(w, h) >= 0.35 * min(r - l, d - u)
            and min(w, h) >= 0.2 * max(w, h)
            and area < 0.86 * w * h
        )
        if repeated:
            return glyphs < len(text) - 1
        return not glyphs and bool((self.gray[u:d, l:r] < 150).any())

    def _depth(self, b):
        match = DEPTH.fullmatch(b["text"])
        if not match:
            return None
        # 按原图四点的长边方向转正，只检查孔标注尾部的候选符号。
        source = self.original.get(b["block_id"])
        polygon = source.polygon if source else None
        if not polygon:
            l, u, r, d = _box(b)
            polygon = [{"x": x, "y": y} for x, y in ((l, u), (r, u), (r, d), (l, d))]
        pts = np.float32([[p["x"], p["y"]] for p in polygon])
        edges = np.roll(pts, -1, axis=0) - pts
        sizes = np.linalg.norm(edges, axis=1)
        dx, dy = edges[sizes.argmax()]
        angle = np.degrees(np.arctan2(dy, dx))
        angle = (float(angle) + 90) % 180 - 90
        w, h = round(float(sizes.max())), round(float(sizes.min()))
        if h < 12 or w < 3 * h or w > 2048:
            return None
        center = pts.mean(axis=0)
        matrix = cv2.getRotationMatrix2D(tuple(center), angle, 1)
        matrix[:, 2] += np.array([w / 2, h / 2]) - center
        patch = cv2.warpAffine(self.gray, matrix, (w, h), borderValue=255)
        ink = (patch < 155).astype(np.uint8)
        _, labels, stats, _ = cv2.connectedComponentsWithStats(ink)
        for i, (x, y, cw, ch, _) in enumerate(stats[1:], 1):
            if not (
                0.4 * h <= ch <= 0.9 * h
                and 0.72 * ch <= cw <= 1.25 * ch
                and 0.6 * h < w - x - cw < 2.3 * h
                and x > w * 0.45
            ):
                continue
            mask = (labels[y : y + ch, x : x + cw] == i).astype(np.uint8)
            glyph = cv2.resize(mask, (24, 24), interpolation=cv2.INTER_NEAREST)
            if (
                glyph[:4].any(axis=0).sum() >= 19
                and glyph[:, 10:14].any(axis=1).sum() >= 20
                and glyph[12:20, :9].sum() >= 4
                and glyph[12:20, 15:].sum() >= 4
                and glyph[5:10, :8].sum() + glyph[5:10, 16:].sum() <= 3
            ):
                return f"{match['head']} ↧{match['value']}", _box(b), None
        return None

    def apply(self, blocks, eligible, regions, auxiliary_ids=()):
        """返回仅供工程解析的文字块。原 OCR 仍供基础字段与原文查看。"""
        if not self.active:
            return blocks
        result = []
        seen = set()
        bend_indices = _bend_indices([b for b in blocks if b["block_id"] in auxiliary_ids])
        limits = [b for b in blocks if LIMIT.fullmatch(b["text"])]
        headers = [b for b in blocks if HEADER.fullmatch(b["text"]) and b["height"] > 0]
        for b in blocks:
            key = b["block_id"]
            l, u, r, d = _box(b)
            rows = []
            if 0 <= l < r <= self.gray.shape[1] and 0 <= u < d <= self.gray.shape[0]:
                if (
                    STACK.fullmatch(b["text"])
                    and d - u > r - l
                    and any(below_header(h, b) for h in headers)
                ):
                    rows = self._labels(b, limits)
                elif key in eligible:
                    candidate = self._diameter(b) or self._depth(b) or self._number(b)
                    if candidate:
                        rows = [candidate]
                    elif self._noise(b, bend_indices):
                        continue
            if not rows:
                result.append(b)
                continue
            for index, (text, box, confidence) in enumerate(rows):
                if box in seen:
                    continue
                seen.add(box)
                x, y, right, bottom = box
                local_id = f"local-{key}-{index + 1}"
                block = OCRBlock(text, x, y, right - x, bottom - y, confidence, local_id, text)
                self.extra.append(block)
                result.append(block.to_dict())
                for region in regions:
                    if key in region["block_ids"]:
                        region["block_ids"].append(local_id)
                        break
        return result
