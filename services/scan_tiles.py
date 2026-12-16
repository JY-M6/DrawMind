"""Optional, additive OCR evidence from four overlapping original-pixel crops."""

from itertools import islice, product
from math import isfinite

from PIL import Image


def _quad(points, width, height):
    try:
        if len(points) != 4 or any(len(point) != 2 for point in points):
            return None
        quad = [(float(x), float(y)) for x, y in points]
    except (TypeError, ValueError, OverflowError):
        return None
    if not all(0 <= x <= width and 0 <= y <= height for x, y in quad):
        return None
    turns = []
    for i, (x, y) in enumerate(quad):
        u, v = quad[(i + 1) % 4]
        a, b = quad[(i + 2) % 4]
        turns.append((u - x) * (b - v) - (v - y) * (a - u))
    if not (all(t > 0 for t in turns) or all(t < 0 for t in turns)):
        return None
    return quad


def _rect(quad):
    xs, ys = zip(*quad)
    return min(xs), min(ys), max(xs), max(ys)


def _overlaps(a, b):
    x, y, r, s = a
    u, v, p, q = b
    intersection = max(0, min(r, p)-max(x, u)) * max(0, min(s, q)-max(y, v))
    return intersection > 0.35 * min((r-x)*(s-y), (p-u)*(q-v))


def scan_tiles(page, model, base_lines, *, accept_text):
    """Return (additions, counters); lines are RapidOCR (quad, text, confidence) triples.

    The injected model takes one resized PIL image and returns (lines, timings).
    The caller owns model locking and decides whether tiled OCR is appropriate.
    Capture only admissible new evidence: never merge or replace base evidence.
    """
    w, h = page.size
    stats = dict(tiles=0, inspected=0, accepted=0, rejected=0)
    if min(w, h) < 32 or w*h > 12_000_000 or max(w, h) > 12*min(w, h):
        return [], stats

    seen = []
    for row in base_lines if base_lines is not None else ():
        if not isinstance(row, (list, tuple)) or len(row) != 3:
            continue
        points = row[0]
        quad = _quad(points, w, h)
        if quad:
            seen.append(_rect(quad))

    xs = ((0, (3*w+4)//5), (2*w//5, w))
    ys = ((0, (3*h+4)//5), (2*h//5, h))
    additions = []
    for iy, ix in product(range(2), repeat=2):
        l, r = xs[ix]
        t, b = ys[iy]
        cw, ch = r-l, b-t
        factor = min(1.5, 3100/max(cw, ch))
        tw, th = max(1, round(cw*factor)), max(1, round(ch*factor))
        with page.crop((l, t, r, b)) as crop:
            with crop.resize((tw, th), Image.Resampling.LANCZOS) as tile:
                rows, _ = model(tile)
        stats["tiles"] += 1
        for row in islice(iter(rows if rows is not None else ()), 1024):
            stats["inspected"] += 1
            if not isinstance(row, (list, tuple)) or len(row) != 3:
                continue
            points, text, confidence = row
            if not isinstance(text, str) or not 0 < len(text) <= 128 or len(text.splitlines()) != 1:
                continue
            try:
                if isinstance(confidence, (bool, str, bytes)):
                    continue
                confidence = float(confidence)
            except (TypeError, ValueError, OverflowError):
                continue
            if not isfinite(confidence) or not 0 <= confidence <= 1:
                continue
            quad = _quad(points, tw, th)
            if not quad:
                continue
            quad = [(l + x*cw/tw, t + y*ch/th) for x, y in quad]
            box = _rect(quad)
            x, y, x2, y2 = box
            # Ignore clipped evidence, including at the physical page boundary.
            if min(x-l, y-t, r-x2, b-y2) < 3:
                continue
            if (int(x+x2 >= w), int(y+y2 >= h)) != (ix, iy):
                continue
            if not accept_text(text) or any(_overlaps(box, other) for other in seen):
                continue
            additions.append((quad, text, confidence))
            seen.append(box)
    stats["accepted"] = len(additions)
    stats["rejected"] = stats["inspected"] - stats["accepted"]
    return additions, stats
