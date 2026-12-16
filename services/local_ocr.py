"""在原图局部复核有疑点的 OCR 块。保留 OCR 原文，整页本地模式可补充标题栏候选。"""

from __future__ import annotations

import io
import re

import cv2
import numpy as np
from PIL import Image

from services.cad_symbols import _counter_mark, _slashed_ring, bend_tokens, callout, depth_mark, extended_drill, recover_hole, thread_callout, title_text
from services.cad_symbols import decimal_separator, degree_tolerance, framed_deviation, recover_repeated_diameter
from services.dimension_scan import missed_decimals, missed_numbers, reference_stars, split_decimals
from services.general_tolerances import HEADER, LIMIT, below_header
from services.guided_sizes import guided_sizes, spaced_decimal, split_sizes, touching_pair
from services.hole_marks import callout_groups
from services.ocr_model import DIGIT_PATH, MAX_PIXELS, digit_reader, recognizer, restore_contrast, rgb_on_white
from services.ocr_provider import OCRBlock
from services.stacked_dimensions import inclined_limits, stacked
from services.textnorm import normalize_line
from services.tilted_dimensions import missed_tilted
from services.vertical_ocr import BEND, _overlap, replacements

# 只处理印刷线图，限制整页连通域内存和单次请求的推理次数。
MAX_CROPS = 64
STACK = re.compile(r"[.Xx×]{2,}")
FRAGMENT = re.compile(r"(?:\d{1,3}|[\u4e00-\u9fff]|∞\.?)")
NUMBER = re.compile(r"\d{1,5}(?:\.\d{1,3})?")
POSSIBLE_DIAMETER = re.compile(r"(?P<prefix>\d{1,3}\s*[xX×]\s*)?0(?=\d|\.\d)")
BROKEN_LIMIT = re.compile(r"\d+\.\d+\.\d+")
DEPTH = re.compile(
    r'(?P<head>.*(?:Ø\d+(?:\.\d+)?|TAPPED HOLE|THREAD|"[A-Z]"\s+Drill))?\s*'
    r'[VT]\s*(?P<value>\d*\.\d+)', re.IGNORECASE,
)
COUNTER_LINE = re.compile(
    r"J?(?P<value>[0Ø]?\d+(?:\.\d+)?)(?P<tail>\s*(?:[VT↧]\d*\.\d+|×\s*\d+(?:\.\d+)?°))?"
)
LEADER = re.compile(r"(?:(?:\d+\s*[X×]\s*)?[RØ]?\d+\.\d+\s*-|-\s*\d+\.\d+)")


def _box(b):
    x, y = int(b["left"]), int(b["top"])
    return x, y, x + int(b["width"]), y + int(b["height"])


def _bounds(parts):
    x, y = parts[:, :2].min(axis=0)
    r, d = (parts[:, :2] + parts[:, 2:4]).max(axis=0)
    return int(x), int(y), int(r), int(d)


def _include(view, block):
    """补充来源框时同步扩大视图边界，保留原检测块的范围。"""
    view["block_ids"].append(block.block_id)
    bounds = view["bbox"]
    x, y = bounds["left"], bounds["top"]
    right, bottom = x + bounds["width"], y + bounds["height"]
    left, top = min(block.left, x), min(block.top, y)
    view["bbox"] = {
        "left": left, "top": top,
        "width": max(block.left + block.width, right) - left,
        "height": max(block.top + block.height, bottom) - top,
    }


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


def _vertical(parts, box, *, compact=False):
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
    narrow = compact and len(run) == 2 and np.all(run[:, 3] < 0.6 * run[:, 2])
    if d - y < (0.76 if narrow else 1.1) * (r - x) or d - y < (0.48 if narrow else 0.6) * h:
        return None
    return (x, y, r, d), len(run)


class LocalReview:
    """每张图独立维护复识块，原始 b 编号全部保留。"""

    def __init__(self, data, blocks, *, geometry_only=False, discover=False, turned=()):
        self.discover = discover
        self.turned = turned
        self.read = None if geometry_only else recognizer()
        self.original = {b.block_id: b for b in blocks}
        self.extra = []
        self.sources = {}
        self.remaining = MAX_CROPS
        self.page_parts = None
        self.turn_splits = {}
        with Image.open(io.BytesIO(data)) as image:
            if image.width * image.height > MAX_PIXELS:
                raise ValueError("超出局部复识像素限制")
            if "A" in image.getbands() or "transparency" in image.info:
                image = rgb_on_white(image)
            gray = image.convert("L")
            self.gray = np.asarray(restore_contrast(gray) if discover else gray)
        # 在矢量转位图、白底黑字的图上区分孤立字形与长线。复杂扫描页不做硬过滤。
        binary = (self.gray < 150).astype(np.uint8)
        self.active = binary.mean() <= 0.12 and (self.gray > 245).mean() >= 0.8
        if not self.active:
            return
        _, _, stats, _ = cv2.connectedComponentsWithStats(binary)
        self.parts = stats[1:]
        self.active = len(self.parts) <= 30000

    def _digits(self, crop):
        if self.remaining <= 0:
            return "", 0
        self.remaining -= 1
        read = digit_reader()
        first, second = [read(crop, round(len(crop) * m)) for m in (0.15, 0.3)]
        if first[0] != second[0]:
            return "", 0
        return first[0], min(first[1], second[1])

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

    def cell_text(self, b):
        if not self.active or not self.discover:
            return b["text"]
        return title_text(self.gray, _box(b), b["text"], self._agree)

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

    def _round_sizes(self, b):
        """核查截断的直径、可疑小数点或合在一起的两处直径。严禁靠数值大小移点。"""
        text = b["text"]
        match = re.fullmatch(
            r"(?P<prefix>\d+\s*[xX×]\s*)?(?P<mark>Ø\s*)?(?P<number>\.?\d+(?:[.,]\d+)?)"
            r"(?:[ØQ]\s*(?P<other>\d+(?:[.,]\d+)?))?(?P<stars>\*{0,2})", text,
        )
        if not match or not self.read:
            return []
        l, u, r, d = _box(b)
        h = d - u
        if not 14 <= h <= 160 or not 1.05 * h < r - l < 10 * h:
            return []
        numbers = [match["number"]]
        if match["other"]:
            if match["prefix"] or match["stars"]:
                return []
            numbers.append(match["other"])
        near = _inside(self.parts, (l - 0.8 * h, u - 4, r + 3, d + 4))
        chars = sorted((g for g in near if g[3] > 0.38 * h), key=lambda g: g[0])
        rings = [j for j, (x, y, w, ch, _) in enumerate(chars)
                 if _slashed_ring((self.gray[y:y + ch, x:x + w] < 150).astype(np.uint8))]
        if len(rings) != len(numbers) or (not match["prefix"] and rings[0] != 0):
            return []
        if match["prefix"] and rings[0] != len(re.sub(r"\s", "", match["prefix"])):
            return []
        changes = []
        for i, pos in enumerate(rings):
            x, y, w, ch, _ = map(int, chars[pos])
            digits = chars[pos + 1:(rings[i + 1] if i + 1 < len(rings) else len(chars))]
            number = numbers[i]
            if not digits or len(digits) != sum(c.isdigit() for c in number):
                return []
            left, top, right, bottom = _bounds(np.asarray(digits))
            if not 0 <= left - x - w < 0.75 * ch or right > r + 3:
                return []
            if i and x - changes[-1][1][2] < 0.6 * ch:
                return []
            # 首位小数点消失会造成数量级错误。须有完整斜圈、整段空白和两次不同范围的读数。
            if number.startswith("."):
                gap = self.gray[top:bottom + 2, x + w:left]
                if not gap.size or gap.min() < 220 or not re.fullmatch(r"\.[1-9]\d{1,3}", number):
                    return []
                full, full_score = self._agree(self.gray[top:bottom, x + w + 1:right])
                if full != number[1:] or full_score < 0.98:
                    return []
            elif len(rings) == 1 and match["mark"]:
                if not number.isdigit() or len(number) < 2:
                    return []
            elif len(rings) == 1 and (x >= l - 2 or match["prefix"]):
                return []
            value, confidence = self._agree(self.gray[top:bottom, left:right])
            if not re.fullmatch(r"[1-9]\d*(?:[.,]\d+)?", value) or confidence < 0.97:
                return []
            if re.sub(r"[.,]", "", number) != re.sub(r"[.,]", "", value):
                return []
            if number.startswith("."):
                if value != number[1:]:
                    return []
            elif number.isdigit() and (not value.isdigit() or len(rings) == 1 and match["mark"]):
                # 斜体逗号可能伸到数字的外接框内，以相邻两字的中心夹住且贴近基线为准。
                mark = re.search(r"[.,]", value)
                dots = [a + sw / 2 for a, btm, sw, sh, _ in near if left < a < right
                        and 0.04 * ch < sh < 0.25 * ch and 0.04 * ch < sw < 0.25 * ch
                        and abs(btm + sh - bottom) <= 0.2 * ch]
                if not mark or len(dots) != 1:
                    return []
                a, b = digits[mark.start() - 1:mark.start() + 1]
                if not a[0] + a[2] / 2 < dots[0] < b[0] + b[2] / 2:
                    return []
            elif number.replace(",", ".") != value.replace(",", "."):
                return []
            prefix = (match["prefix"] or "").strip()
            if prefix:
                prefix = re.sub(r"\s*[×xX]$", " x ", prefix)
            out = prefix + "Ø" + value + match["stars"]
            bounds = (min(l, x), u, r, d) if len(rings) == 1 else (x, u, right, d)
            changes.append((out, bounds, confidence))
        return changes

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
        text = re.sub(r" DrilI\)", " Drill)", text)
        text = re.sub(r" Drill\)(?=THRU\b)", " Drill) ", text)
        return self._depth({**b, "text": text}) or (text, (l, u, r, d), None)

    def _counter(self, b):
        match = COUNTER_LINE.fullmatch(b["text"])
        if not match:
            return None
        l, u, r, d = _box(b)
        h = d - u
        if not 12 <= h <= 160 or r - l < 1.5 * h:
            return None
        parts = _inside(self.parts, (l - 2 * h, u - 2, r + 2, d + 2))
        glyphs = sorted(parts[parts[:, 3] >= 0.45 * h], key=lambda g: g[0])
        for i, (x, y, w, ch, _) in enumerate(glyphs[:-1]):
            if not (x <= l + 0.35 * h and 1.55 * ch < w < 2.45 * ch):
                continue
            xx, yy, ww, hh, _ = glyphs[i + 1]
            if not 0 <= xx - x - w <= h * 0.55 or xx < l - 2:
                continue
            mark = _counter_mark((self.gray[y:y + ch, x:x + w] < 150).astype(np.uint8))
            tail = (match["tail"] or "").strip()
            if not mark or (mark == "⌵") != tail.endswith("°"):
                continue
            value = match["value"]
            ring = _slashed_ring((self.gray[yy:yy + hh, xx:xx + ww] < 150).astype(np.uint8))
            if ring and re.match(r"[0Ø](?=\d)", value):
                value = "Ø" + value[1:]
            elif mark == "⌴" or value.startswith(("0", "Ø")):
                continue
            text = mark + (" " if ring else "") + value
            if tail.startswith(("V", "T")):
                depth = self._depth({**b, "text": value + " " + tail})
                if not depth:
                    continue
                text = mark + " " + depth[0]
            elif tail:
                text += (" " if tail.startswith("↧") else "") + tail
            return text, (min(l, int(x)), u, r, d), None
        return None

    def _leader(self, b):
        """只移除与图线相接的首尾横杠，孤立的负号仍按原文交给公差解析。"""
        arrow = re.fullmatch(r"1\s+(\d+\.\d+)\s*→", b["text"])
        if arrow:
            l, u, r, d = _box(b)
            parts = _inside(self.parts, (l, u, r, d))
            if len(parts) == len(arrow[1]) and _bounds(parts)[0] > l + d - u:
                x, y, right, bottom = _bounds(parts)
                value, score = self._agree(self.gray[y:bottom, x:right])
                if value == arrow[1] and (self.gray[u:d, l] < 150).any():
                    return value, (x, y, right, bottom), score
        if not LEADER.fullmatch(b["text"]):
            return None
        l, u, r, d = _box(b)
        h = d - u
        if h < 12 or r - l < h:
            return None
        leading = b["text"].startswith("-")
        x = l if leading else r
        if x < h or x + h > self.gray.shape[1]:
            return None
        strip = self.gray[u:d, x - h:x + h] < 150
        if leading:
            strip = strip[:, ::-1]
        # 横线越过识别框并延伸至外部，或在框内与贯穿字高的尺寸界线相交。
        for line in strip[round(h * 0.3):round(h * 0.68)]:
            if line[round(h * 0.88):round(h * 1.25)].all():
                break
        else:
            inner = self.gray[u:d, l:min(r, l + round(h * 1.5))] < 150
            if (not leading or inner.all(axis=0).sum() == 0
                    or inner[round(h * 0.4):round(h * 0.65)].sum(axis=1).max() < h):
                return None
        text = b["text"].strip("- ")
        return self._diameter({**b, "text": text}) or (text, (l, u, r, d), None)

    def _inch_thread(self, b):
        """识别以一位上下分数开头的英制螺纹。不能仅凭牙数推测分母。"""
        match = re.fullmatch(r'(\d)("\s*-\s*\d+\s+Thread)', b["text"], re.I)
        if not match:
            return None
        l, u, r, d = _box(b)
        h = d - u
        parts = _inside(self.parts, (l - 2, u - 3, l + 0.42 * h, d + 3))
        if h < 26 or len(parts) != 3:
            return None
        top, line, bottom = sorted(parts, key=lambda g: g[1])
        x, y, w, ch, _ = line
        if not (0.3 * h < w and 0 < ch < 0.14 * h and 0.34 * h < y - u < 0.66 * h):
            return None
        values, scores = [], []
        for xx, yy, ww, hh, _ in (top, bottom):
            if not (0.3 * h < hh < 0.55 * h and abs(2 * xx + ww - 2 * x - w) < 0.35 * w):
                return None
            value, score = self._agree(self.gray[yy:yy + hh, xx:xx + ww])
            if not re.fullmatch(r"[1-9]", value):
                return None
            values.append(value)
            scores.append(score)
        if values[0] != match[1] or values[0] >= values[1]:
            return None
        return "/".join(values) + match[2], (l, u, r, d), min(scores)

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
        repeated = re.fullmatch(r"(\d+[Xx])(\.\d+)", text)
        if repeated:
            parts = sorted(_inside(self.parts, (l, u, r, d)), key=lambda g: g[0])
            if len(parts) == len(text):
                idx = len(repeated[1])
                prev, dot = parts[idx - 1], parts[idx]
                if dot[0] - prev[0] - prev[2] >= 0.35 * (d - u) and dot[3] < 0.25 * (d - u):
                    return " ".join(repeated.groups()), (l, u, r, d), None
        if BROKEN_LIMIT.fullmatch(text):
            parts = _inside(self.parts, (l, u, r, d))
            if len(parts):
                x, y, right, bottom = _bounds(parts)
                value, score = self._agree(self.gray[y:bottom, x:right])
                if re.fullmatch(r"\d+\.\d+±\.\d+", value) and value.replace("±", "1") == text:
                    return value.replace("±", " ±"), (l, u, r, d), score
        if not FRAGMENT.fullmatch(text) or r - l > 140 or d - u > 400:
            return None
        if self.discover and self.remaining >= 3:
            pair = touching_pair(self.gray, (l, u, r, d), text, b.get("confidence"), self._agree,
                                 digits=self._digits if DIGIT_PATH.is_file() else None)
            if pair:
                return pair
        if text.isdigit() and len(text) >= 2:
            dotted = self._leading_dot(b)
            if dotted:
                return dotted
        if text.isdigit() and len(text) >= 2 and (b["confidence"] or 0) >= 0.99:
            return None
        found = _vertical(self.parts, (l, u, r, d))
        compact = found is None and len(text) == 1 and text.isdigit() and self.page_parts is not None
        if compact:
            found = _vertical(self.page_parts, (l, u, r, d), compact=True)
        if found is None:
            return None
        (x, y, right, bottom), count = found
        if compact and (count != 2 or not (l - 3 <= x < right <= r + 3 and u - 3 <= y < bottom <= d + 3)):
            return None
        if text.isdigit() and count < len(text):
            return None
        value, score = self._agree(np.rot90(self.gray[y:bottom, x:right], -1))
        if compact and (score < 0.985 or text not in value or not value.isdigit()):
            return None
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
        standalone = not match["head"]
        if h < 12 or w < (1.7 if standalone else 3) * h or w > 2048:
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
                and 0.6 * h < w - x - cw < 2.8 * h
                and (x < 0.4 * h if standalone else x > w * 0.4)
            ):
                continue
            mask = (labels[y : y + ch, x : x + cw] == i).astype(np.uint8)
            if depth_mark(mask):
                head = match["head"].rstrip() + " " if match["head"] else ""
                return f"{head}↧{match['value']}", _box(b), None
        return None

    def apply(self, blocks, eligible, regions, auxiliary_ids=(), *, columns=()):
        """返回仅供工程解析的文字块。原 OCR 仍供基础字段与原文查看。"""
        if not self.active:
            return blocks
        # 浅色细字会在深色阈值下断开。连通域只用于定位，推理仍读取原图。
        labels = dense_parts = None
        if self.discover and self.read is not None:
            bright = (self.gray < 215).astype(np.uint8)
            density = bright.mean()
            if density < 0.16:
                _, labels, stats, _ = cv2.connectedComponentsWithStats(bright)
                if len(stats) <= 10001:
                    if density < 0.12:
                        self.page_parts = stats[1:]
                    else:
                        dense_parts = stats[1:]
            del bright
        columns = list(columns)
        merged_limits = []
        if self.discover:
            blocks, merged_limits = self._stacked_rows(blocks, regions, auxiliary_ids, columns, labels)
        if self.turned:
            blocks, eligible = self._turned_rows(blocks, eligible, regions, auxiliary_ids, columns)
        self.references = self.discover and any(
            re.search(r"\*+\s*(?:Reference\s*dimensions?|Dimensions?\s*provided|参考尺寸)", b["text"], re.I)
            for b in blocks
        )
        result = merged_limits
        seen = set()
        bend_indices = _bend_indices([b for b in blocks if b["block_id"] in auxiliary_ids])
        limits = [b for b in blocks if LIMIT.fullmatch(b["text"])]
        headers = [b for b in blocks if HEADER.fullmatch(b["text"]) and b["height"] > 0]
        changes, notes, paired = {}, {}, {}
        repeated_holes = set()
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
                    source = self.original.get(key)
                    if key in self.turn_splits:
                        changes[key] = self.turn_splits[key]
                        continue
                    if self.discover and (rows := bend_tokens(self.gray, (l, u, r, d), b["text"], b.get("confidence"))):
                        changes[key] = rows
                        continue
                    if self.discover and (rows := self._round_sizes(b)):
                        changes[key] = rows
                        continue
                    candidate = None
                    if self.discover:
                        if framed_deviation(self.gray, (l, u, r, d), b["text"]):
                            changes[key] = []
                            continue
                        candidate = decimal_separator(self.gray, (l, u, r, d), b["text"])
                        candidate = candidate or degree_tolerance(self.gray, (l, u, r, d), b["text"])
                        candidate = candidate or extended_drill(self.gray, (l, u, r, d), b["text"])
                        candidate = candidate or thread_callout(self.gray, (l, u, r, d), b["text"], source.polygon if source else None)
                        if not candidate and source:
                            candidate = recover_repeated_diameter(self.gray, (l, u, r, d), b["text"], source.polygon)
                            if candidate:
                                repeated_holes.add(key)
                        candidate = candidate or callout(self.gray, (l, u, r, d), b["text"])
                        if not candidate and source:
                            candidate = recover_hole(self.gray, (l, u, r, d), b["text"], source.polygon, self._agree)
                    candidate = candidate or self._counter(b) or self._leader(b) or self._diameter(b) or self._depth(b)
                    if not candidate and self.discover and source and (rows := split_sizes(self.gray, source, self._agree)):
                        changes[key] = rows
                        continue
                    if candidate is None:
                        candidate = self._notation(b)
                    notes[key] = candidate or (b["text"], _box(b), b.get("confidence"))
                    # 分行的符号先留作候选。找不到唯一主行时不替换原文。
                    if candidate and candidate[0].startswith(("⌴", "⌵", "↧")):
                        # 明确写有近端或远端的独立锥孔本身就是一条完整标注。
                        if candidate[0].startswith("⌵") and candidate[0].endswith(("近端", "远端")):
                            changes[key] = [candidate]
                        continue
                    candidate = candidate or self._inch_thread(b) or self._number(b)
                    if self.references:
                        value, box, score = candidate or (b["text"], _box(b), b.get("confidence"))
                        if match := re.fullmatch(r"(\d+(?:[.,]\d+)?)([*#米]{0,2})", value):
                            count = sum(c.isdigit() for c in value)
                            stars, extended = reference_stars(self.gray, box, count, vertical=box[3] - box[1] > box[2] - box[0])
                            if len(stars) > match[2].count("*"):
                                candidate = (match[1] + stars, extended, score)
                    if candidate:
                        rows = [candidate]
                    elif BROKEN_LIMIT.fullmatch(b["text"]):
                        rows = split_decimals(self.gray, _inside(self.parts, _box(b)), b["text"], self._agree)
                    elif self._noise(b, bend_indices):
                        changes[key] = []
                        continue
            if rows:
                changes[key] = rows
        for group, merged in callout_groups(notes):
            changes[group[0]] = [merged]
            paired[group[0]] = group
            for key in group[1:]:
                changes[key] = []
        for b in blocks:
            key = b["block_id"]
            if key not in changes:
                result.append(b)
                continue
            for index, (text, box, confidence) in enumerate(changes[key]):
                if box in seen:
                    continue
                seen.add(box)
                x, y, right, bottom = box
                local_id = f"local-{key}-{index + 1}"
                # 本轮仅补回圈符时保持原始四点，不放大或移到邻居。
                polygon = self.original[key].polygon if key in repeated_holes and key not in paired else None
                block = OCRBlock(text, x, y, right - x, bottom - y, confidence, local_id, text, polygon)
                self.extra.append(block)
                if key in paired:
                    self.sources[local_id] = paired[key]
                elif key in repeated_holes:
                    self.sources[local_id] = [key]
                result.append(block.to_dict())
                for region in regions:
                    if key in region["block_ids"]:
                        if region.get("bbox"):
                            _include(region, block)
                        else:
                            region["block_ids"].append(local_id)
                        break
        if self.discover and self.remaining:
            self._discover(blocks, regions, auxiliary_ids, result, columns, labels, dense_parts)
        return result

    def _notation(self, b):
        """对有工程符号的复识行统一空格。原 OCR 不改，星号脚注不能当作乘号丢掉。"""
        text = b["text"]
        if re.fullmatch(r"\d+[.,]\s*\d+(?:\s*\*){0,2}", text):
            text = text.replace(" ", "")
        if match := re.fullmatch(r"(M[\d.,]+(?:×[\d.,]+)?)\s*([内外]螺纹|完全贯穿)", text):
            text = " ".join(match.groups())
        if match := re.fullmatch(r"(M[\d.,]+)\s*-\s*(\d+[GH])\s*(完全贯穿)", text):
            text = f"{match[1]} - {match[2]} {match[3]}"
        if re.fullmatch(r"R\d+(?:[.,]\d+)? max\.(?:\s*\*){1,2}", text, re.I):
            text = re.sub(r"\s+(?=\*)", "", text)
        if self.references and re.fullmatch(r"[sS]\d+[.,]\d+\s*\*{1,2}", text):
            text = text.lower().replace(" ", "")
        # 仅当图上已经写出等分数和角度且两者相乘为整周时，拆开连读的螺纹和角度。
        if m := re.fullmatch(r"([2-9]|[1-9]\d)-M(\d{2,6})°(均分|均布)", text):
            count, digits, suffix = m.groups()
            for j in range(1, len(digits)):
                angle = digits[j:]
                if not angle.startswith("0") and int(count) * int(angle) == 360:
                    text = f"{count}-M{digits[:j]} {angle}°{suffix}"
                    break
        if m := re.fullmatch(r"(\d+[.,]\d+)X\s*45°", text):
            text = m[1] + "×45°"
        if m := BEND.fullmatch(text):
            text = f"{m['angle']}° R {m['radius']}"
        if re.fullmatch(r"(?:\d+\s*[xX×-]\s*)?Ø\s*\d+(?:[.,]\s*\d+)?(?:\s*\*){0,2}", text):
            text = re.sub(r"Ø\s+", "Ø", text)
            text = re.sub(r"(?<=\d)\s*x\s*(?=Ø)", " x ", text)
            text = re.sub(r"(?<=\d)([.,])\s+(?=\d)", r"\1", text)
        if re.fullmatch(r"Ø\s*\d+(?:[.,]\d+)?\s+[Hh]\d{1,2}\s+[+-]\d+[.,]\d+", text):
            text = re.sub(r"Ø\s+", "Ø", text)
        if re.fullmatch(r"(?:[ØR])?\d+(?:[.,]\d+)?(?:\s*\*){1,2}", text):
            text = text.replace(" ", "")
        return (text, _box(b), None) if text != b["text"] else None

    def _stacked_rows(self, blocks, regions, auxiliary_ids, columns, labels):
        """先在各自阅读方向完成公差配对，再处理整页转正时可能重复的框。"""
        view = next((r for r in regions if r["type"] == "drawing_area"), None)
        if not view:
            return blocks, []
        height, width = self.gray.shape
        excluded = [_box(r["bbox"]) for r in regions if r is not view and r.get("bbox")]
        allowed = (set(view["block_ids"]) - set(auxiliary_ids)) & {b["block_id"] for b in blocks}
        raw = [b for key, b in self.original.items() if key in allowed]
        primaries = [(b["block_id"], _box(b)) for b in blocks]
        suppressed, merged = set(), []

        def options():
            for vertical, rows in ((False, raw), (True, self.turned)):
                for row in stacked(self.gray, rows, vertical=vertical):
                    yield vertical, row
            if self.remaining and self.page_parts is not None:
                for row in inclined_limits(self.gray, labels, self.page_parts, list(self.original.values()),
                                           allowed, excluded + columns, self._agree):
                    yield False, row

        for vertical, (text, box, refs) in options():
            if not vertical and any(b.block_id in suppressed for b in refs):
                continue
            l, u, r, d = box
            if not (0 <= l < r <= width and 0 <= u < d <= height):
                continue
            if any(_overlap(box, rect) > 0.25 for rect in excluded + columns):
                continue
            if vertical:
                old = [key for key, q in primaries if _overlap(box, q) > 0.48]
                if any(key not in allowed for key in old):
                    continue
                evidence = []
                for b in refs:
                    key = "local-turn-" + b.block_id
                    part = OCRBlock(normalize_line(b.text), b.left, b.top, b.width, b.height, b.confidence,
                                    key, b.text_raw, b.polygon)
                    self.extra.append(part)
                    evidence.append(key)
                    _include(view, part)
            else:
                old = evidence = [b.block_id for b in refs]
            key = f"local-stack-{len(merged) + 1}"
            block = OCRBlock(text, l, u, r - l, d - u, None, key, text)
            self.extra.append(block)
            self.sources[key] = evidence
            _include(view, block)
            merged.append(block.to_dict())
            suppressed.update(old)
            columns.append(box)
        return [b for b in blocks if b["block_id"] not in suppressed], merged

    def _turned_rows(self, blocks, eligible, regions, auxiliary_ids, columns):
        view = next((r for r in regions if r["type"] == "drawing_area"), None)
        if not view:
            return blocks, eligible
        height, width = self.gray.shape
        excluded = list(columns) + [_box(r["bbox"]) for r in regions if r is not view and r.get("bbox")]
        if not any(r["type"] == "title_block" for r in regions):
            excluded.append((0.45 * width, 0.6 * height, width, height))
        view_ids = set(view["block_ids"]) - set(auxiliary_ids)
        suppressed, extras = set(), []
        split = {}
        if self.discover:
            for b in self.turned:
                if (b.confidence or 0) >= 0.95 and (rows := split_sizes(self.gray, b, self._agree)):
                    split[b.block_id] = rows
        turned = [spaced_decimal(self.gray, b) for b in self.turned] if self.discover else self.turned
        for b, old in replacements(blocks, turned, view_ids, width, height, excluded, split_ids=split):
            key = "local-turn-" + b.block_id
            block = OCRBlock(normalize_line(b.text), b.left, b.top, b.width, b.height, b.confidence,
                             key, b.text_raw, b.polygon)
            self.extra.append(block)
            extras.append(block.to_dict())
            if b.block_id in split:
                self.turn_splits[key] = split[b.block_id]
            suppressed.update(old)
            _include(view, block)
        return [b for b in blocks if b["block_id"] not in suppressed] + extras, set(eligible) | {
            b["block_id"] for b in extras
        }

    def _discover(self, blocks, regions, auxiliary_ids, result, columns, labels, dense_parts=None):
        view = next((reg for reg in regions if reg["type"] == "drawing_area"), None)
        if not view:
            return
        used = list(columns) + [_box(b) for b in blocks] + [_box(b.to_dict()) for b in self.extra]
        used.extend(_box(r["bbox"]) for r in regions if r is not view and r.get("bbox"))
        height, width = self.gray.shape
        if not any(r["type"] == "title_block" for r in regions):
            used.append((0.45 * width, 0.6 * height, width, height))
        auxiliary = [_box(b) for b in blocks if b["block_id"] in auxiliary_ids]
        if auxiliary:
            l, t, r, d = zip(*auxiliary)
            used.append((min(l), min(t), max(r), max(d)))

        def candidates():
            if dense_parts is not None:
                yield from missed_tilted(self.gray, labels, dense_parts, used, self._agree, angles_only=True)
            yield from missed_decimals(self.gray, self.parts, used, self._agree)
            if self.page_parts is not None:
                yield from missed_numbers(self.gray, self.page_parts, used, self._agree, references=self.references)
                if self.remaining and not self.references:
                    yield from guided_sizes(self.gray, used, self._agree)
                if self.remaining:
                    yield from missed_tilted(self.gray, labels, self.page_parts, used, self._agree)

        for i, (text, box, confidence) in enumerate(candidates(), 1):
            l, u, r, d = box
            local_id = f"local-page-{i}"
            block = OCRBlock(text, l, u, r - l, d - u, confidence, local_id, text)
            self.extra.append(block)
            used.append(box)
            result.append(block.to_dict())
            _include(view, block)
            if not self.remaining:
                break

    def confirm_dimensions(self, items, regions):
        """用包含字间留白的原图复读短尺寸。只补同值证据，不替换首轮文本或四点。"""
        if self.page_parts is None or self.read is None or not self.remaining:
            return
        view = next((region for region in regions if region["type"] == "drawing_area"), None)
        if not view:
            return
        lookup = {**self.original, **{b.block_id: b for b in self.extra}}
        for item in items:
            if not self.remaining:
                break
            refs = item["source_block_ids"]
            if item.get("region_id") != view["region_id"] or len(refs) != 1:
                continue
            b = lookup.get(refs[0])
            if not b or item["raw_text"] != b.text or not re.fullmatch(r"[CR]?\d{1,4}(?:[.,]\d{1,2})?", b.text):
                continue
            candidate = self._context_crop(b, lookup.values())
            if not candidate:
                continue
            box, crop, height = candidate
            self.remaining -= 1
            votes = [self.read(crop, pad) for pad in (0, round(0.1 * height))]
            if any(s != b.text and c >= 0.95 for s, c in votes):
                item["review_status"] = "needs_review"
                continue
            if not all(s == b.text and c >= 0.95 for s, c in votes):
                continue
            l, u, r, d = box
            key = "local-check-" + b.block_id
            score = round(min(c for _, c in votes), 4)
            verified = OCRBlock(b.text, l, u, r - l, d - u, score, key, b.text)
            self.extra.append(verified)
            refs.append(key)
            _include(view, verified)

    def _context_crop(self, block, others):
        """以字高确定复读范围。避开相邻标注，保留可能被紧框截去的标点和符号。"""
        height, width = self.gray.shape
        l, u, r, d = _box(block.to_dict())
        if not (0 <= l < r <= width and 0 <= u < d <= height) or min(r - l, d - u) < 14:
            return None
        vertical = d - u > 1.11 * (r - l) and len(block.text) > 1
        size = r - l if vertical else d - u
        if size > 140 or max(d - u, r - l) > 8 * size:
            return None
        near = _inside(self.page_parts, (l - 3, u - 3, r + 3, d + 3))
        extent, across = (near[:, 2], near[:, 3]) if vertical else (near[:, 3], near[:, 2])
        chars = near[(extent >= 0.4 * size) & (extent <= 1.1 * size) & (across < 1.2 * size)]
        if len(chars) != len(re.sub(r"[.,]", "", block.text)):
            return None
        x, y, right, bottom = _bounds(chars)
        char_height = right - x if vertical else bottom - y
        if char_height < 14:
            return None
        margin = round(0.42 * char_height)
        a, b = max(0, min(l, x - margin)), max(0, min(u, y - margin))
        c, e = min(width, max(r, right + margin)), min(height, max(d, bottom + margin))
        # 已留足上下文时避免重复复读并新增几乎相同的证据块。
        if (c - a) * (e - b) < 1.25 * (r - l) * (d - u):
            return None
        if any(o.block_id != block.block_id and a < o.left + o.width / 2 < c
               and b < o.top + o.height / 2 < e for o in others):
            return None
        crop = self.gray[b:e, a:c]
        return (a, b, c, e), (np.rot90(crop, -1) if vertical else crop), char_height
