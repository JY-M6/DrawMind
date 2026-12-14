"""把转正后的候选映回原图。只补视图区内有完整结构的竖排标注。"""

import re

from services.textnorm import normalize_line

BEND = re.compile(
    r"(?:Up|Down)\s*(?P<angle>\d{1,3})\s*[°。]\s*R\s*(?P<radius>\d+(?:[.,]\d+)?)", re.I
)
DIMENSION = re.compile(r"(?:[ØR]\s*)?\d{1,5}(?:[.,]\d{1,3})?(?:\s*°|\s*\*{1,2})?")


def needs_turn(blocks, width, height):
    """先看视图内部是否有纵向文字或折弯标注，避免没有竖排线索时重跑整页。"""
    # 被拆成「50.」与「7」时，两块都可能接近方形。只在同列有邻字时补扫。
    for b in blocks:
        if (0.05 * width < b.left < 0.95 * width and 0.05 * height < b.top < 0.9 * height
                and b.height >= 18 and re.fullmatch(r"\d{1,3}[.,]", b.text)
                and any(re.fullmatch(r"\d{1,2}", a.text) and abs(a.left - b.left) < 0.4 * b.width
                        and 0.65 * b.height < a.top - b.top < 1.65 * b.height for a in blocks)):
            return True
    return any(
        0.04 * width < b.left < 0.96 * width and 0.045 * height < b.top < 0.91 * height
        and ((b.height > 1.2 * b.width > 0 and b.height >= 30 and re.search(r"\d", b.text))
             or BEND.fullmatch(b.text)) for b in blocks
    )


def turn_back(lines, height):
    # 模型使用图像边界坐标，顺时针旋转后 (x', y') = (原高 - y, x)。
    return [([[y, height - x] for x, y in box], text, score) for box, text, score in lines]


def _overlap(a, b):
    x, y, r, d = a
    l, t, right, bottom = b
    area = max(0, min(r, right) - max(l, x)) * max(0, min(d, bottom) - max(y, t))
    small = min((r - x) * (d - y), (right - l) * (bottom - t))
    return area / small if small > 0 else 0


def replacements(blocks, turned, view_ids, width, height, excluded, *, split_ids=()):
    """不覆盖标题栏、辅助表和横向主行。复核时优先保留完整折弯行和有明确符号的长串。"""
    occupied = []
    for b in blocks:
        box = b["left"], b["top"], b["left"] + b["width"], b["top"] + b["height"]
        occupied.append((b, box))
    seen = []
    for b in sorted(turned, key=lambda block: -block.height):
        l, u, r, d = box = (b.left, b.top, b.left + b.width, b.top + b.height)
        if not (0.035 * width < l < r < 0.974 * width and 0.035 * height < u < d < 0.963 * height):
            continue
        if b.width <= 0 or b.height < 0.80 * b.width or any(_overlap(box, q) > 0.3 for q in (*seen, *excluded)):
            continue
        text = normalize_line(b.text)
        bend = BEND.fullmatch(text)
        symmetric = re.fullmatch(r"(?:[ØR]\s*)?\d{1,5}(?:[.,]\d{1,3})?\s*±\s*\d+[.,]\d{1,4}", text)
        if symmetric and ((b.confidence or 0) < 0.92 or b.height < 2.3 * b.width):
            continue
        threshold = 0.75 if bend or text.startswith("Ø") else 0.88
        if (b.confidence or 0) < threshold or (
            not bend and not symmetric and b.block_id not in split_ids and (not DIMENSION.fullmatch(text) or re.fullmatch(r"0\d+|\d|\d{5,}", text))
        ):
            continue
        neighbours = [o for o, bounds in occupied if _overlap(box, bounds) > 0.38]
        if symmetric and any("±" in o["text"] or o["height"] > 0.72 * b.height for o in neighbours):
            continue
        if b.block_id in split_ids and neighbours:
            continue
        # 竖排短数的外框接近方形，原方向有时只读出其中一位且框较宽。
        fragment = (len(neighbours) == 1 and (b.confidence or 0) >= 0.985
                    and re.fullmatch(r"[1-9]\d{0,2}(?:[.,]\d{1,3})?", text)
                    and re.fullmatch(r"\d", neighbours[0]["text"])
                    and neighbours[0]["text"] in text and neighbours[0]["height"] < 0.77 * b.height
                    and neighbours[0]["width"] < 1.25 * b.width)
        if b.height < 1.07 * b.width and not fragment:
            continue
        if any(o["block_id"] not in view_ids or (not fragment and o["width"] > 1.6 * o["height"]) for o in neighbours):
            continue
        if len(neighbours) == 1:
            same = neighbours[0]
            prior = same["text"]
            if prior == text or (BEND.fullmatch(prior) and (not bend or "." in prior)):
                continue
            if (not bend and DIMENSION.fullmatch(prior) and len(prior) >= len(text)
                    and same["height"] > 1.55 * same["width"] and (same["confidence"] or 0) >= b.confidence):
                continue
        seen.append(box)
        yield b, [o["block_id"] for o in neighbours]
