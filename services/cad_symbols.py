"""从二维制图字形核对孔标注。字母近似、空格或两个数字连写本身均不足以恢复符号。"""

import re

import cv2
import numpy as np


def _slashed_ring(mask):
    """直径符号须有两侧出头的斜线，且圆环内的两块留白位于斜线两侧。"""
    h, w = mask.shape
    if h < 12 or not 0.64 * h <= w <= 1.2 * h:
        return False
    # CAD 窄体的斜杠出头较陡，不能要求它恰好穿过包围框的角。
    edge = max(2, round(min(h, w) * 0.14))
    corners = mask[-edge:, :edge].any() and mask[:edge, -edge:].any()
    # 圈内斜线与圆相交但不出头，最顶和最底行仍有圆弧，不能据此替换零。
    upright = (w < 0.87 * h and mask[0, round(0.6 * w):].any() and not mask[0, :round(w * 0.54)].any()
               and mask[-1, :round(0.36 * w)].any())
    if not (corners or upright):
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
    return x1 < 0.44 and x2 > 0.56 and x2 - x1 > 0.21 and y2 - y1 > 0.07 and y1 < 0.54 and y2 > 0.49


def _counter_mark(mask):
    """宽 U 形底边横贯全宽，宽 V 形两臂收拢至底部中心。"""
    rows, cols = mask.shape
    if rows < 12 or not 1.55 * rows < cols < 2.45 * rows:
        return ""
    glyph = cv2.resize(mask * 255, (40, 20), interpolation=cv2.INTER_AREA) > 40
    if glyph[:4, :6].sum() < 2 or glyph[:4, -6:].sum() < 2 or glyph[:6, 13:27].any():
        return ""
    if (glyph[-4:].any(axis=0).sum() >= 36 and glyph[:, :5].any(axis=1).sum() >= 17
            and glyph[:, -5:].any(axis=1).sum() >= 17 and not glyph[6:15, 6:34].any()):
        return "⌴"
    if (glyph[-4:, 16:24].sum() >= 3 and not glyph[-5:, :11].any() and not glyph[-5:, 29:].any()
            and glyph[7:14, 7:15].sum() >= 3 and glyph[7:14, 25:33].sum() >= 3):
        return "⌵"
    return ""


def depth_mark(mask):
    """深度符号有顶横、贯穿的中竖和向下收拢的双臂。排除单独的 T、V 和一般箭头。"""
    h, w = mask.shape
    if h < 12 or not 0.72 * h <= w <= 1.25 * h:
        return False
    # 先保留完整笔画，细线在缩小时可能被最近邻跳过，此时再做面积采样。
    if _depth_shape(cv2.resize(mask, (24, 24), interpolation=cv2.INTER_NEAREST)):
        return True
    return _depth_shape(cv2.resize(mask * 255, (24, 24), interpolation=cv2.INTER_AREA) > 36)


def _depth_shape(g):
    return (
        g[:4].any(axis=0).sum() >= 19
        and g[:, 10:14].any(axis=1).sum() >= 20
        and g[12:20, :9].sum() >= 4 and g[12:20, 15:].sum() >= 4
        and g[5:10, :8].sum() + g[5:10, 16:].sum() <= 6
        and not g[-3:, :6].any() and not g[-3:, -6:].any()
    )


def _glyphs(patch, pad, height, cutoff=150):
    ink = (patch < cutoff).astype(np.uint8)
    # 尺寸线可能与圆环或箭头端点相接。仅抹去贯穿整行的长线，再检查完整字形。
    width = max(24, round(2.2 * height))
    lines = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((1, width), np.uint8), borderType=cv2.BORDER_CONSTANT, borderValue=0)
    ink[lines != 0] = 0
    _, labels, stats, _ = cv2.connectedComponentsWithStats(ink)
    for index, (x, y, w, h, _) in enumerate(stats[1:], 1):
        if not 0.3 * height <= h <= 1.16 * height or w > 2.55 * h:
            continue
        mask = (labels[y:y + h, x:x + w] == index).astype(np.uint8)
        mark = ("Ø" if _slashed_ring(mask) else "↧" if depth_mark(mask) else _counter_mark(mask))
        yield int(x - pad), int(w), int(h), mark


_NUM = r"\d+(?:[.,]\d+)?"
_PREFIX = re.compile(r"^([1-9]\d{0,2})\s*([-×xX])\s*(?=[ØDQPのO@]|\d)")
_STEM = re.compile(rf"(?:M{_NUM}(?:\s*[-×]\s*(?:\d+[A-Za-z]|{_NUM}))?|[RØ]{_NUM}|(?:\d+×)?{_NUM}×{_NUM})")
_ANGLE = re.compile(rf"({_NUM})\s*[×Xx]\s*({_NUM})\s*°(?:,\s*(近端|远端))?")
_SYMBOL = re.compile(r"^[ØDQPのO@]\s*")


def label_axes(polygon, *, vertical=None, min_aspect=1.65):
    """将四点框投影到文字长边和法线；竖排尺寸按自下而上阅读。"""
    pts = np.float32([[p["x"], p["y"]] for p in polygon])
    if pts.shape != (4, 2) or not np.isfinite(pts).all():
        return None
    edges = np.roll(pts, -1, axis=0) - pts
    sizes = np.linalg.norm(edges, axis=1)
    w, h = round(float(sizes.max())), round(float(sizes.min()))
    if not 12 <= h <= 180 or w < min_aspect * h or w > min(2048, 22 * h):
        return None
    dx, dy = edges[sizes.argmax()] / sizes.max()
    if vertical is not None and (abs(dy) > abs(dx)) != vertical:
        return None
    if (dy > 0 if vertical else dx < 0 or (dx == 0 and dy > 0)):
        dx, dy = -dx, -dy
    axes = np.array([[dx, dy], [-dy, dx]])
    return pts.mean(axis=0), axes, w, h


def strip(gray, geometry, pad=0):
    center, axes, w, h = geometry
    offset = np.array([w / 2 + pad, h / 2]) - axes @ center
    return cv2.warpAffine(gray, np.column_stack((axes, offset)), (w + pad, h), borderValue=255)


def _label_patch(gray, polygon):
    """按原始四点的长边旋转短标签。返回的裁片仅供验字，证据仍绑定原图。"""
    geometry = label_axes(polygon)
    return strip(gray, geometry) if geometry else None


_METRIC = re.compile(
    r"(?:、?([1-9]\d{0,2})\s*([-×xX]|xX)\s*)?(M\s*\d[\d., HhVTv√↧-]{0,26}?)(完全贯穿|贯穿)?"
)
_METRIC_STEM = re.compile(rf"M\s*({_NUM})(?:\s*-\s*(\d{{1,2}}[Hh]))?")


def _metric_text(text, glyphs):
    """箭头两侧各自验证字符数。没有箭头时仅整理明确写出的贯穿螺纹。"""
    match = _METRIC.fullmatch(text)
    if not match:
        return None
    qty, cross, main, through = match.groups()
    arrows = [j for j, g in enumerate(glyphs) if g[3] == "↧"]
    if len(arrows) > 1 or (not arrows and not through and not qty):
        return None
    stem = main.rstrip()
    before = glyphs
    tail = through or ""
    if arrows:
        offset = arrows[0]
        before = glyphs[:offset]
        after = glyphs[offset + 1:]
        if not after or any(g[3] for g in after):
            return None
        if not through:
            digits = [i for i, c in enumerate(stem) if c.isdigit()]
            if len(after) >= len(digits):
                return None
            cut = digits[-len(after)]
            stem, tail = stem[:cut], stem[cut:]
            if not re.fullmatch(_NUM, tail):
                return None
        stem = re.sub(r"[VvT√↧]\s*$", "", stem.rstrip()).rstrip()
        tail = "↧" + tail
    base = _METRIC_STEM.fullmatch(stem)
    if not base:
        return None
    required = sum(c.isalnum() for c in stem) + (len(qty) + int(cross != "-") if qty else 0)
    if (len(before) < required or (arrows and len(before) != required)
            or any(g[3] for g in before[:required])):
        return None
    prefix = ""
    if cross == "-":
        # 短横低于最小字高，不计作数字。必须有箭头，不能仅凭连写推断孔深。
        if not arrows:
            return None
        prefix = qty + "-"
    elif qty:
        last, times, letter = before[len(qty) - 1:len(qty) + 2]
        gap = min(times[0] - last[0] - last[1], letter[0] - times[0] - times[1])
        prefix = qty + ("X " if cross == "X" else " x " if gap > 0.26 * letter[2] else "x")
    suffix = " - " + base[2] if base[2] else ""
    return f"{prefix}M{base[1]}{suffix} {tail}".rstrip()


def thread_callout(gray, box, text, polygon):
    """以原图旋转框复核带数量或公差带的螺纹，如 2 x M3 ↧7.5。"""
    if not polygon or not _METRIC.fullmatch(text):
        return None
    patch = _label_patch(gray, polygon)
    if patch is None:
        return None
    glyphs = sorted(_glyphs(patch, 0, patch.shape[0]))
    value = _metric_text(text, glyphs)
    if value is None and (re.match(r"\d+\s*-\s*M", text) or text.endswith("贯穿") or any(g[3] == "↧" for g in glyphs)):
        value = _metric_text(text, sorted(_glyphs(patch, 0, patch.shape[0], cutoff=185)))
    if value and value != text:
        return value, box, None
    return None


def _read_depth(text, glyphs, height, *, counter=False):
    arrows = [(x, w) for x, w, _, mark in glyphs if mark == "↧" and x > 0]
    if len(arrows) != 1:
        return None
    x, w = arrows[0]
    tail = [a for a in glyphs if a[0] >= x + w and a[2] >= 0.36 * height]
    if not 1 <= len(tail) <= 6 or any(a[3] for a in tail):
        return None
    digits = [j for j, c in enumerate(text) if c.isdigit()]
    if len(digits) <= len(tail):
        return None
    # 按箭头右边的完整数字个数定位分界。禁止靠小数位数猜测两段长度。
    cut = digits[-len(tail)]
    value = text[cut:]
    head = re.sub(r"[VT√↧]\s*$", "", text[:cut].rstrip()).rstrip()
    head = re.sub(r"(?<=\d)\s*×\s*(?=\d)", "×", head)
    if not re.fullmatch(_NUM, value) or not (_STEM.fullmatch(head) or (counter and re.fullmatch(_NUM, head))):
        return None
    if text[cut - 1] not in " VT√↧":
        # 数字连写时，任一侧缺笔或黏连都会使分界错一位。数量前缀在直径符号之前。
        left = next((a + b for a, b, _, m in glyphs if m == "Ø" and a < x), 0)
        before = [g for g in glyphs if left <= g[0] < x and g[2] >= 0.36 * height and not g[3]]
        required = sum(c.isalnum() or c == "×" for c in head.removeprefix("Ø"))
        if len(before) != required:
            return None
    head = re.sub(r"^(M[\d.,]+)\s*-\s*(\d+[A-Za-z])$", r"\1 - \2", head)
    return head + " ↧" + value


def callout(gray, box, text):
    """只读短标注。按数量前缀定位圆环，按圆环、深度箭头的顺序分段。"""
    l, u, r, d = box
    vertical = d - u > r - l
    height, width = sorted((d - u, r - l))
    if not (0 <= l < r <= gray.shape[1] and 0 <= u < d <= gray.shape[0]):
        return None
    if not 15 <= height <= 180 or not 1.16 * height < width <= min(2048, 19 * height):
        return None
    suffix = re.fullmatch(rf"([ØQD]?{_NUM})\s*(?:Cant\.\s*([1-9]\d{{0,2}})|(pasa))", text, re.I)
    if suffix:
        text = suffix[1]
    if not (re.search(r"\d", text) and re.fullmatch(r"[\d.,°×xX* MHRØDQPのO@VT√↧完全贯穿近远端-]{1,40}", text)):
        return None
    # 左边预留沉孔符号的位置。竖排先按阅读方向转正。
    extra = round(0.12 * height)
    if vertical:
        pad = min(2 * height, gray.shape[0] - d)
        patch = np.rot90(gray[u:d + pad, max(0, l - extra):r + extra], -1)
    else:
        pad = min(2 * height, l)
        patch = gray[max(0, u - extra):d + extra, l - pad:r]
    glyphs = sorted(_glyphs(patch, pad, height))
    if (suffix or text.startswith(("Q", "D"))) and not any(g[3] == "Ø" for g in glyphs):
        glyphs = sorted(_glyphs(patch, pad, height, cutoff=185))
    rings = [(x, w) for x, w, _, mark in glyphs if mark == "Ø" and -0.3 * height < x < width - 0.45 * height]
    if suffix:
        if text.startswith("Ø") or (len(rings) == 1 and rings[0][0] < 0.4 * height):
            label = f"Cant. {suffix[2]}" if suffix[2] else suffix[3]
            return f"Ø{_SYMBOL.sub('', text)} {label}", box, None
        return None
    if not rings and re.fullmatch(_NUM, text):
        # 直径符号可能恰好在检测框外。只接收紧挨首位、字高接近的单个斜圈。
        left = [x for x, w, h, m in glyphs if m == "Ø" and -1.2 * height < x <= -0.3 * height
                and -0.16 * height <= x + w < 0.24 * height and h >= 0.62 * height]
        if len(left) == 1 and not any(m in ("↧", "⌴", "⌵") for _, _, _, m in glyphs):
            delta = left[0]
            box = (l, u, r, d - delta) if vertical else (l + delta, u, r, d)
            return "Ø" + text, box, None
    if len(rings) > 1:
        return None
    prefix, body = "", text
    if rings:
        xx, ww = rings[0]
        if match := _PREFIX.match(body):
            # 前缀和真实字形须一致，防止把另一处尺寸的圆环移到本行。
            if not 0.7 * height < xx < (len(match[1]) + 2) * height:
                return None
            prefix = match[1] + ("-" if match[2] == "-" else " x ")
            body = body[match.end():]
        elif xx > 0.65 * height and not any(m in ("⌵", "⌴") for _, _, _, m in glyphs):
            return None
        # OCR 把直径读成前导零时，交给逐字对齐逻辑，不能在零前面直接加直径。
        if body.startswith("0"):
            return None
        body = _SYMBOL.sub("", body)
        if not re.match(r"^\d", body):
            return None
        body = "Ø" + body
    marks = [(x, m) for x, w, _, m in glyphs if m in ("⌵", "⌴") and x < 0.4 * height
             and (0 <= rings[0][0] - x - w < height if rings else 0 <= -x - w < height)]
    mark = marks[0][1] if len(marks) == 1 else ""
    if mark == "⌵" and rings and (angle := _ANGLE.fullmatch(body[1:])):
        body = f"⌵ Ø{angle[1]}×{angle[2]}°" + (", " + angle[3] if angle[3] else "")
    elif depth := _read_depth(body, glyphs, height, counter=mark == "⌴"):
        body = ("⌴ " if mark == "⌴" else "") + depth
    elif any(m == "↧" for _, _, _, m in glyphs):
        return None
    elif rings and re.fullmatch(rf"Ø{_NUM}(?:\s*(?:完全)?贯穿|\s*\*{{1,2}})?", body):
        body = re.sub(r"\s*((?:完全)?贯穿)$", r" \1", body).replace(" *", "*")
    else:
        return None
    if prefix + body == text:
        return None
    if mark:
        delta = min(marks[0][0], 0)
        box = (l, u, r, d - delta) if vertical else (l + delta, u, r, d)
    return prefix + body, box, None


def _title_words(compact, stats):
    """按字间隙补回大写名称的空格。允许一个双字连通域，字数不符时不改写。"""
    if not re.fullmatch(r"[A-Z0-9]{5,40}", compact):
        return None
    wide = 0
    positions = []
    for x, y, w, h in stats:
        if w <= 1.25 * h:
            positions.append((x, w, h))
        elif 1.55 * h < w < 2.1 * h and not wide:
            wide += 1
            positions.extend(((x, w // 2, h), (x + w // 2, w - w // 2, h)))
        else:
            return None
    if len(positions) != len(compact):
        return None
    cuts = [
        j for j, ((x, w, h), (a, _, k)) in enumerate(zip(positions, positions[1:]), 1)
        if a - x - w >= 0.36 * max(h, k)
    ]
    ends = [0, *cuts, len(compact)]
    if not cuts or min(b - a for a, b in zip(ends, ends[1:])) < 2:
        return None
    return " ".join(compact[a:b] for a, b in zip(ends, ends[1:]))


def title_text(gray, box, text, agree):
    """标题栏的比例、词间空格和短名称复读。只产生待复核候选。"""
    l, u, r, d = box
    if not (0 <= l < r <= gray.shape[1] and 0 <= u < d <= gray.shape[0]
            and 12 <= d - u <= 180 and r - l <= min(2048, 36 * (d - u))):
        return text
    patch = gray[max(0, u - 3):d + 3, max(0, l - 2):r + 2]
    _, labels, stats, _ = cv2.connectedComponentsWithStats((patch < 150).astype(np.uint8))
    glyphs = sorted((int(x), int(y), int(w), int(h), i) for i, (x, y, w, h, _) in enumerate(stats[1:], 1)
                    if h >= 0.43 * (d - u) and w <= 1.25 * h)
    if not glyphs:
        return text
    compact = text.replace(" ", "")
    if match := re.fullmatch(r"(\d+)([:.])(\d+(?:\.\d+)?)", compact):
        left, sep, right = match.groups()
        if len(glyphs) != len(left) + len(right.replace(".", "")):
            return text
        x, y, w, h, _ = glyphs[len(left) - 1]
        after = glyphs[len(left)][0]
        dots = [(a + c / 2, b + e / 2) for a, b, c, e, _ in stats[1:]
                if x + 0.6 * w <= a and a + c <= after and 1 < c <= 0.22 * h and 1 < e <= 0.22 * h]
        if sep == ".":
            if (len(dots) != 2 or abs(dots[1][0] - dots[0][0]) > 0.2 * h
                    or not 0.22 * h < abs(dots[1][1] - dots[0][1]) < 0.75 * h):
                return text
            sep = ":"
        if left == "7":
            # 分离斜体首字与冒号的下点，避免将其一并送进分类器。
            x, y, w, h, i = glyphs[0]
            if w < 0.5 * h:
                mask = labels[y:y + h, x:x + w] == i
                value, score = agree(np.where(mask, patch[y:y + h, x:x + w], 255).astype(np.uint8))
                if value == "1" and score >= 0.96:
                    left = value
        return left + sep + right
    if compact.isupper():
        components = sorted(
            (int(x), int(y), int(w), int(h)) for x, y, w, h, _ in stats[1:] if h >= 0.43 * (d - u)
        )
        if spaced := _title_words(compact, components):
            return spaced
    if not re.fullmatch(r"[A-Za-z]{4,24}", text) or len(glyphs) != len(text):
        return text
    x = glyphs[0][0]
    top = min(a[1] for a in glyphs)
    end = max(a[0] + a[2] for a in glyphs)
    bottom = max(a[1] + a[3] for a in glyphs)
    if len(text) <= 8:
        value, score = agree(patch[top:bottom, x:end])
        if (re.fullmatch(r"[A-Za-z]+", value) and len(value) == len(text) and score >= 0.95
                and sum(i != j for i, j in zip(value, text)) == 1):
            text = value
    cuts = [j for j in range(2, len(text) - 1)
            if glyphs[j][0] - glyphs[j - 1][0] - glyphs[j - 1][2] >= 0.36 * (bottom - top)]
    if len(cuts) == 1:
        text = text[:cuts[0]] + " " + text[cuts[0]:]
    return text


_BEND = re.compile(
    r"(Up|Down)\s*(\d{1,3})\s*([°。]?)\s*R\s*(\d+(?:[.,]\d+)?)", re.I
)


def bend_tokens(gray, box, text, confidence):
    """折弯行按角度与 R 两侧的字间隙拆框。字形数量不符时保留整行。"""
    match = _BEND.fullmatch(text)
    if not match:
        return []
    l, u, r, d = box
    vertical = d - u > r - l
    patch = gray[u:d, l:r]
    if vertical:
        patch = np.rot90(patch, -1)
    h, w = patch.shape
    if not 12 <= h <= 160 or not 2.8 * h < w < 16 * h:
        return []
    _, _, stats, _ = cv2.connectedComponentsWithStats((patch < 165).astype(np.uint8))
    chars = sorted((int(x), int(y), int(x + a), int(y + b)) for x, y, a, b, _ in stats[1:]
                   if 0.34 * h < b <= h and 0.08 * h < a < 1.1 * h)
    label, angle, degree, radius = match.groups()
    digits = re.sub(r"[.,]", "", radius)
    first = len(label)
    letter = first + len(angle)
    if len(chars) != letter + 1 + len(digits):
        return []
    start = (chars[first - 1][2] + chars[first][0]) // 2
    prev, head = chars[letter - 1][2], chars[letter][0]
    if not (0.14 * w < start < prev < head < w and head - prev >= 0.24 * h):
        return []
    small = [(x, y, a, b) for x, y, a, b, _ in stats[1:] if 1 < a < 0.35 * h and 1 < b < 0.35 * h]
    rings = [int(x + a) for x, y, a, b in small if prev <= x and x + a < head
             and y < 0.39 * h and 0.10 * h < a and 0.10 * h < b]
    if not degree and len(rings) != 1:
        return []
    split = ((rings[0] if len(rings) == 1 else prev) + head) // 2
    if digits == radius and len(digits) >= 2:
        # 小数点须位于相邻数字的基线。斜体字的点可能处在前一字的外接框内。
        places = [
            j for j in range(1, len(digits)) for x, y, a, b in small
            if chars[letter + j][2] - 0.22 * h <= x and x + a <= chars[letter + j + 1][0]
            and abs(y + b - chars[letter + j][3]) < 0.08 * h
            and 0.04 * h < a < 0.19 * h and 0.04 * h < b < 0.19 * h
        ]
        if len(places) == 1:
            radius = digits[:places[0]] + "." + digits[places[0]:]

    def span(a, b):
        return (l, d - b, r, d - a) if vertical else (l + a, u, l + b, d)

    return [(angle + "°", span(start, split), confidence), ("R " + radius, span(split, w), confidence)]


def _read_segment(patch, parts, pad, agree):
    """仅复读符号之间的数字。保留字底小数点，拒绝缺字、噪声或不一致读数。"""
    if not 1 <= len(parts) <= 6 or any(mark for _, _, _, mark in parts):
        return None
    x = parts[0][0] + pad
    end = parts[-1][0] + pad + parts[-1][1]
    crop = patch[:, x:end]
    rows = np.flatnonzero((crop < 180).any(axis=1))
    if not rows.size:
        return None
    text, score = agree(crop[rows[0]:rows[-1] + 1])
    if score >= 0.97 and re.fullmatch(_NUM, text) and sum(c.isdigit() for c in text) == len(parts):
        return text
    return None


def _through_zero(gray, box, text, geometry, agree):
    """通孔数字中的 O 只由整段复读纠正，不替换料号、数量或公差等级。"""
    bore = re.fullmatch(r"(?:(\d{1,3})\s*[x×X]\s*)?Ø?([\dO]+[.,][\dO]+)\s+(THRU(?:\s+ALL)?)", text)
    thread = re.fullmatch(r"(M\d+[x×X])([\dO]+[.,][\dO]+)(\s*-\s*\d+H\s+THRU(?:\s+ALL)?)", text)
    if not (bore or thread):
        return None
    prefix, number, suffix = (bore or thread).groups()
    center, axes, width, h = geometry
    if abs(axes[0, 1]) > 0.15 or number.count("O") != 1:
        return None
    pad = 2 * h
    # 检测框可能截断斜圈的上下出头，给两端各留少量高度。
    patch = strip(gray, (center, axes, width, round(h * 1.32)), pad)
    glyphs = sorted(_glyphs(patch, pad, round(h * 1.16), 202))
    start = 0
    if thread:
        glyphs = [g for g in glyphs if g[0] >= -0.12 * h]
        if any(g[3] for g in glyphs):
            return None
        start = len(prefix)
    else:
        rings = [i for i, g in enumerate(glyphs) if g[3] == "Ø"]
        if len(rings) != 1 or any(g[3] not in ("", "Ø") for g in glyphs):
            return None
        i = rings[0]
        x, w, _, _ = glyphs[i]
        start = i + 1
        if start == len(glyphs) or not -0.1 * h <= glyphs[start][0] - x - w <= 0.8 * h:
            return None
        if prefix:
            if len([g for g in glyphs[:i] if g[0] >= -0.12 * h]) != len(prefix) + 1:
                return None
        elif not -1.65 * h < x < 0.5 * h:
            return None
        l, u, r, d = box
        box = (max(0, l + min(0, x)), u, r, d)
    end = start + len(number) - 1
    if len(glyphs) != end + sum(c.isalnum() for c in suffix):
        return None
    value = _read_segment(patch, glyphs[start:end], pad, agree)
    if value != number.replace("O", "0"):
        return None
    if thread:
        return prefix + value + suffix, box, None
    return (prefix + " x " if prefix else "") + "Ø" + value + " " + suffix, box, None


_REPEATED_NOMINAL = re.compile(
    r"([1-9]\d{0,2})\s*[×Xx]\s*((?:\d{1,6}(?:[.,]\d{1,6})?|\.\d{1,6}))"
)


def recover_repeated_diameter(gray, box, text, polygon):
    """两种阈值下，数量符号与标称值间都须存在同一个完整斜圈。"""
    match = _REPEATED_NOMINAL.fullmatch(text)
    if not match or not polygon:
        return None
    left, top, right, bottom = box
    if not (0 <= left < right <= gray.shape[1] and 0 <= top < bottom <= gray.shape[0]):
        return None
    try:
        xs, ys = [p["x"] for p in polygon], [p["y"] for p in polygon]
        extents = min(xs), min(ys), max(xs), max(ys)
    except (TypeError, ValueError, KeyError):
        return None
    if (not all(0 <= x <= gray.shape[1] for x in xs)
            or not all(0 <= y <= gray.shape[0] for y in ys)
            or any(abs(a - b) > 2 for a, b in zip(extents, box))):
        return None
    geom = label_axes(polygon, vertical=bottom - top > right - left, min_aspect=1.5)
    if geom is None:
        return None
    _, _, _, h = geom
    # 不加外围 padding，避免借用相邻尺寸的直径符号。
    patch = strip(gray, geom)
    count, value = match.groups()
    ring_index = len(count) + 1  # 每个数量数字、一个乘号，再到斜圈。
    expected = ring_index + 1 + sum(char.isdigit() for char in value)
    rings = []
    for cutoff in (150, 202):
        glyphs = sorted(_glyphs(patch, 0, h, cutoff=cutoff))
        if (len(glyphs) != expected
                or [(i, mark) for i, (_, _, _, mark) in enumerate(glyphs) if mark] != [(ring_index, "Ø")]):
            return None
        if any(not -0.1 * h <= b[0] - a[0] - a[1] <= 0.75 * h for a, b in zip(glyphs, glyphs[1:])):
            return None
        rings.append(glyphs[ring_index])
    if any(abs(a - b) > 0.15 * h for a, b in zip(rings[0][:3], rings[1][:3])):
        return None
    # 只恢复可见标记，保留已读数字。几何复核不伪造模型置信度。
    return f"{count}X Ø{value}", box, None


def recover_hole(gray, box, text, polygon, agree):
    """整页识别遗漏斜圈或沉孔副行时，按原图字形复核。"""
    if not polygon:
        return None
    through = re.fullmatch(rf"[ØQD]?\s*({_NUM})\s*THRU\s*(ALL)?", text, re.I)
    numbered = re.fullmatch(rf"(\d{{1,3}})\s*-\s*[ØQ@D]?\s*({_NUM})", text)
    damaged = re.fullmatch(r"[ØQOD]?[\d.,]{1,8}[QODVT]?", text)
    limited = re.fullmatch(
        rf"(Ø?{_NUM}|M{_NUM}(?:[x×]{_NUM})?(?:\s*-\s*\d+[Hh])?)\s*[TV↧]\s*({_NUM})\s+((?:min|max)\.)",
        text, re.I,
    )
    zero = "O" in text and "THRU" in text
    # 斜圈误读为前导零时交给原有逐字复核，避免得到 Ø011.0。允许合法的 0.5。
    sink = None if re.match(r"0\d", text) else _ANGLE.fullmatch(text)
    if not (through or numbered or damaged or limited or zero or sink):
        return None
    geometry = label_axes(polygon, vertical=box[3] - box[1] > box[2] - box[0], min_aspect=1.5)
    if geometry is None:
        return None
    if zero:
        return _through_zero(gray, box, text, geometry, agree)
    _, axes, width, h = geometry
    pad = (4 if sink else 2) * h
    patch = strip(gray, geometry, pad)
    # 浅灰细线在默认阈值下可能断开，斜圈仍须有两个封闭留白区。
    glyphs = sorted(_glyphs(patch, pad, h, cutoff=202))
    marks = [(i, g[3]) for i, g in enumerate(glyphs) if g[3]]
    l, u, r, d = box
    if sink:
        if [tag for _, tag in marks] != ["⌵", "Ø"] or abs(axes[0, 1]) > 0.1:
            return None
        first, ring = marks[0][0], marks[1][0]
        x, w, _, _ = glyphs[first]
        if ring != first + 1 or not 0 <= glyphs[ring][0] - x - w <= h or glyphs[ring][0] > 0.45 * h:
            return None
        return "⌵ Ø" + text, (max(0, l + min(0, x)), u, r, d), None
    if limited:
        stem, depth, limit = limited.groups()
        metric = stem.upper().startswith("M")
        if [m for _, m in marks] != (["↧"] if metric else ["Ø", "↧"]):
            return None
        arrow = marks[-1][0]
        start = 0 if metric else marks[0][0] + 1
        required = sum(c.isalnum() or c == "×" for c in stem.lstrip("Ø"))
        if arrow - start != required or len(glyphs) - arrow - 1 != sum(c.isdigit() for c in depth) + 3:
            return None
        if not metric:
            x, w, _, _ = glyphs[start - 1]
            if not -1.3 * h < x < 0.5 * h or glyphs[start][0] - x - w > 0.8 * h:
                return None
            stem = "Ø" + stem.lstrip("Ø")
            box = (max(0, l + min(0, x)), u, r, d)
        return f"{stem} ↧{depth} {limit}", box, None
    plain = re.fullmatch(_NUM, text)
    if len(marks) == 1 and marks[0][1] == "Ø" and (through or numbered or plain):
        i = marks[0][0]
        x, w, _, _ = glyphs[i]
        tail = glyphs[i + 1:]
        if not tail or not -0.1 * h <= tail[0][0] - x - w <= 0.75 * h:
            return None
        if plain:
            if i != 0 or not -1.2 * h < x < 0.45 * h or len(tail) != sum(c.isdigit() for c in text):
                return None
            value = "Ø" + text
        elif through:
            if not -1.2 * h < x < 0.5 * h or x + w < -0.15 * h:
                return None
            suffix = "THRU ALL" if through[2] else "THRU"
            if len(tail) != sum(c.isalnum() for c in through[1] + suffix):
                return None
            value = "Ø" + through[1] + " " + suffix
        else:
            before = [g for g in glyphs[:i] if g[0] >= -0.1 * h]
            if len(before) != len(numbered[1]) or len(tail) != sum(c.isdigit() for c in numbered[2]):
                return None
            value = numbered[1] + "-Ø" + numbered[2]
        if x < 0:
            dx, dy = np.rint(axes[0] * x).astype(int)
            box = (max(0, l + min(0, int(dx))), u, r, min(gray.shape[0], d + max(0, int(dy))))
        return value, box, None
    if not damaged or [m for _, m in marks] != ["⌴", "Ø", "↧"] or abs(axes[0, 1]) > 0.1:
        return None
    first, ring, arrow = (i for i, _ in marks)
    x, w, _, _ = glyphs[first]
    if ring != first + 1 or not 0 <= glyphs[ring][0] - x - w < h:
        return None
    diameter = _read_segment(patch, glyphs[ring + 1:arrow], pad, agree)
    if not diameter or not text.lstrip("ØQOD").startswith(diameter):
        return None
    depth = _read_segment(patch, glyphs[arrow + 1:], pad, agree)
    if depth and re.sub(r"\D", "", text) in (re.sub(r"\D", "", diameter), re.sub(r"\D", "", diameter + depth)):
        return f"⌴ Ø{diameter} ↧{depth}", (max(0, l + min(x, 0)), u, r, d), None
    return None


def extended_drill(gray, box, text):
    """符号可能落在文字框左侧，按数字、乘号、箭头的实际顺序核对。"""
    thru = re.fullmatch(r"(?:(\d{1,3})×)?(" + _NUM + r")(\s+[Hh]\d+/[GgHh]\d+)?(\s+THRU(?: ALL)?)", text, re.I)
    depth = re.fullmatch(r"(M\d+(?:×\d+[.,]\d+)?(?: - \d+H)?|" + _NUM + r")\s+T\s+(" + _NUM + r")", text)
    if not (thru or depth) or (thru and re.match(r"0\d", thru[2])):
        return None
    l, u, r, d = box
    h = d - u
    if not 16 <= h <= 150 or r - l < 3 * h:
        return None
    pad = min(l, round(1.6 * h))
    top, bottom = max(0, u - h // 4), min(len(gray), d + h // 4)
    glyphs = sorted(_glyphs(gray[top:bottom, l-pad:r], pad, round(1.25 * h), 170))
    if not glyphs:
        return None
    if thru or not depth[1].startswith("M"):
        index = len(thru[1]) + 1 if thru and thru[1] else 0
        if len(glyphs) <= index + 1 or glyphs[index][3] != "Ø":
            return None
        x, w, _, _ = glyphs[index]
        if x < -1.4 * h or not 0 <= glyphs[index+1][0] - x - w <= .8 * h:
            return None
        # 首位数字与直径符号重叠时，留给原有的替换路径，避免多出一位。
        if index == 0 and x >= 0:
            return None
        l += min(0, x)
    if thru:
        prefix = f"{thru[1]} x " if thru[1] else ""
        value = prefix + "Ø" + thru[2] + (thru[3] or "") + thru[4]
    else:
        arrows = [i for i, g in enumerate(glyphs) if g[3] == "↧"]
        count = sum(c.isdigit() for c in depth[2])
        if arrows != [len(glyphs) - count - 1] or arrows[0] < 2:
            return None
        stem = depth[1] if depth[1].startswith("M") else "Ø" + depth[1]
        value = f"{stem} ↧{depth[2]}"
    return value, (l, top, r, bottom), None


def framed_deviation(gray, box, text):
    """公差值左右有格线，上下边横跨左侧方形符号格。单个基本尺寸方框不排除。"""
    if not re.fullmatch(r"0[.,]\d{1,4}", text):
        return False
    l, u, r, d = box
    h, w = d - u, r - l
    if not (14 <= h <= 160 and 1.2*h < w < 5*h and l >= 3*h and u >= h):
        return False
    ink = gray[u-h:d+h, l-3*h:r+h] < 150
    columns = np.flatnonzero(ink[h:2*h].mean(axis=0) > .94) - 3*h
    left = columns[(columns < 0) & (columns > -.65*h)]
    right = columns[(columns >= w) & (columns < w + .65*h)]
    if not left.size or not right.size:
        return False
    x = int(left[0])
    for border in columns[(columns < x - 1.12*h) & (columns > x - 2*h)]:
        cell = int(x - border)
        lines = np.flatnonzero(ink[:, 3*h+border:3*h+right[-1]].mean(axis=1) > .96)
        if not len(lines) or lines[0] >= h or lines[-1] < 2*h:
            continue
        if abs(lines[-1] - lines[0] - cell) > .1*cell:
            continue
        margin = round(.12*cell)
        symbol = ink[lines[0]+margin:lines[-1]-margin, 3*h+border+margin:3*h+x-margin]
        if .015 < symbol.mean() < .5:
            return True
    return False


def decimal_separator(gray, box, text):
    """仅在两位数字之间有独立的低位标点时修复误读的撇号、重复标点。"""
    m = re.fullmatch(r"(Ø?\d)(?:'|\.,)(\d(?:×\d{1,2}°)?)", text)
    if not m:
        return None
    l, u, r, d = box
    h = d - u
    stats = cv2.connectedComponentsWithStats((gray[u:d, l:r] < 170).astype(np.uint8))[2][1:]
    letters = sorted((x, x+w) for x, y, w, ph, _ in stats if ph > .56*h)
    idx = len(m[1])
    if len(letters) <= idx:
        return None
    marks = [x for x, y, w, ph, _ in stats if letters[idx-1][1] <= x < letters[idx][0]
             and y > .6*h and .07*h < w < .23*h and .07*h < ph < .27*h]
    if len(marks) == 1:
        return m[1] + "," + m[2], box, None


def degree_tolerance(gray, box, text):
    """只有公差数字右上角也存在与主度号等大的空心圈，才将误读的百分号改回度号。"""
    m = re.fullmatch(r"(\d{1,3}(?:[.,]\d+)?°)\s*\(±(\d+(?:[.,]\d+)?)%\)", text)
    if not m:
        return None
    from services.tilted_dimensions import _degree

    l, u, r, d = box
    h, w = d - u, r - l
    _, labels, stats, _ = cv2.connectedComponentsWithStats((gray[u:d, l:r] < 170).astype(np.uint8))
    rings = sorted((x, ph) for i, (x, y, pw, ph, _) in enumerate(stats[1:], 1)
                   if .14*h < ph < .46*h and y < .52*h
                   and _degree((labels[y:y+ph, x:x+pw] == i).astype(np.uint8)))
    if (len(rings) == 2 and .12*w < rings[0][0] < .5*w and rings[1][0] > .7*w
            and .8 < rings[1][1] / rings[0][1] < 1.25):
        return f"{m[1]} (±{m[2]}°)", box, None
