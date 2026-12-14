"""分行孔标注的几何配对。仅接收原文或已有字形证据的标记。"""

import re


_PATH = r"(?:\d+\s*[-X×]\s*)?Ø\s*(?:\.\d+|\d+(?:[.,]\d+)?)"
THROUGH = re.compile(rf"{_PATH}\s*(?:THRU|(?:完全)?贯穿|通孔)", re.I)
BLIND = re.compile(rf"{_PATH}\s*↧\s*\d+(?:[.,]\d+)?", re.I)
SINK_HEAD = re.compile(rf"(?:{THROUGH.pattern}|{BLIND.pattern})", re.I)
SLOT_HEAD = re.compile(r"\d+(?:×\d+(?:[.,]\d+)?){2}\s*↧\d+(?:[.,]\d+)?")
_EFFECTIVE = re.compile(r"\(有效\s*[≥≤]\s*\d+(?:[.,]\d+)?\)")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
DRILL = re.compile(
    rf'(?:⌴\s*)?{_PATH}(?:\s*\(\s*(?:No\.\s*\d+|"[A-Z]")\s*Drill\s*\))?'
    r'|(?:M\d+(?:\.\d+)?(?:\s*[x×]\s*\d+(?:\.\d+)?)?|#?\d+\s*-\s*\d+\s+UN[CF])'
    r'\s+(?:TAPPED HOLE|THREAD)|"[A-Z]"\s+Drill', re.I,
)
DEPTH_LINE = re.compile(r"↧\s*(?:\d+(?:[.,]\d+)?|\.\d+)")


def _adjacent(a, b):
    x, y, r, d = a
    l, t, right, bottom = b
    h, other = d - y, bottom - t
    if h < 10 or not 0.65 * h <= other <= 1.5 * h or not -0.2 * h <= t - d <= 0.6 * h:
        return False
    overlap = min(r, right) - max(x, l)
    aligned = min(abs(l - x), abs(right - r), abs(l + right - x - r) / 2)
    return overlap >= 0.55 * min(r - x, right - l) and aligned <= 0.55 * h


def callout_groups(rows):
    """只返回双向唯一且左右边或中心对齐的组，最多包含孔、沉孔、深度三行。"""
    links, incoming = {}, {}
    heads = (SINK_HEAD, DRILL, SLOT_HEAD, _NUMBER)
    holes = [(k, s, box) for k, (s, box, _) in rows.items() if any(p.fullmatch(s) for p in heads)]
    for key, (text, box, _) in rows.items():
        if DEPTH_LINE.fullmatch(text):
            pattern = DRILL
        elif _EFFECTIVE.fullmatch(text):
            pattern = _NUMBER
        elif text.startswith("⌵") and text.endswith("°"):
            pattern = SINK_HEAD
        elif text.startswith("⌴") and re.match(r"⌴\s*\d", text):
            pattern = SLOT_HEAD
        elif text.startswith(("⌴", "⌵")):
            pattern = THROUGH
        else:
            continue
        for first, head, bounds in holes:
            if pattern.fullmatch(head) and _adjacent(bounds, box):
                links.setdefault(first, []).append(key)
                incoming.setdefault(key, []).append(first)
    pairs = {head: tails[0] for head, tails in links.items() if len(tails) == len(incoming[tails[0]]) == 1}
    for key in pairs:
        if key in pairs.values() or rows[key][0].startswith("⌴"):
            continue
        group = [key, pairs[key]]
        if group[-1] in pairs:
            group.append(pairs[group[-1]])
        texts, boxes, _ = zip(*(rows[k] for k in group))
        left, top, right, bottom = zip(*boxes)
        sep = "" if _EFFECTIVE.fullmatch(texts[-1]) else " "
        yield group, (sep.join(texts), (min(left), min(top), max(right), max(bottom)), None)
