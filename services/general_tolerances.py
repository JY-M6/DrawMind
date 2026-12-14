"""读取有表头的未注公差表。没有精度标签时不根据行次、数值或常见模板补猜。"""

import re
from collections import Counter

HEADER = re.compile(r"(?:TOLERANCES?|GENERAL TOLERANCES?|未注公差|一般公差)[:：]?", re.IGNORECASE)
LABEL = re.compile(r"(?:X|X?\.X{1,5}|ANGLE|ANGULAR|角度)", re.IGNORECASE)
LIMIT = re.compile(r"±\s*(\d+(?:\.\d+)?|\.\d+)")
ROW = re.compile(rf"({LABEL.pattern})\s*({LIMIT.pattern})", re.IGNORECASE)


def below_header(header, block):
    """只看表头下方相邻的窄列，距离随文字高度缩放。"""
    scale = max(header["height"], block["height"])
    return (
        0 < block["top"] - header["top"] <= 10 * scale
        and header["left"] - scale <= block["left"] <= header["left"] + header["width"] + 3 * scale
    )


def _same_row(label, value):
    scale = max(label["height"], value["height"])
    dy = value["top"] + value["height"] / 2 - label["top"] - label["height"] / 2
    gap = value["left"] - label["left"] - label["width"]
    return abs(dy) < 0.45 * scale and -0.5 * scale <= gap <= 4 * scale


def table_items(blocks, unit):
    """返回已读出的行和须隔离的表内块。缺标签时也不能把偏差挂到附近的尺寸上。"""
    positioned = [b for b in blocks if b["height"] > 0 and b["width"] > 0]
    headers = [b for b in positioned if HEADER.fullmatch(b["text"])]
    indices = {b["block_id"]: i for i, b in enumerate(blocks)}
    result = []
    reserved = set()
    for header in headers:
        cells = [b for b in positioned if below_header(header, b)]
        limits = [b for b in cells if LIMIT.fullmatch(b["text"])]
        rows = []
        for cell in cells:
            match = ROW.fullmatch(cell["text"])
            if match:
                rows.append((match[1], match[3], [cell]))
            elif LABEL.fullmatch(cell["text"]):
                values = [b for b in limits if _same_row(cell, b)]
                if len(values) == 1:
                    rows.append((cell["text"], LIMIT.fullmatch(values[0]["text"])[1], [cell, values[0]]))

        # 单独的 ANGLE 说明、折弯表列名不足以建立一般公差表。
        if not (
            len(rows) >= 2 or any(b["text"].upper().startswith("UNLESS OTHERWISE SPECIFIED") for b in cells)
        ):
            continue
        reserved.update(
            b["block_id"] for b in cells if LIMIT.fullmatch(b["text"]) or ROW.fullmatch(b["text"])
        )
        labels = Counter(label.upper() for label, _, _ in rows)
        uses = Counter(b["block_id"] for _, _, sources in rows for b in sources)
        for label, number, sources in rows:
            ids = [b["block_id"] for b in sources]
            if labels[label.upper()] != 1 or any(uses[key] != 1 for key in ids):
                continue
            if any(sum(below_header(h, b) for h in headers) != 1 for b in sources):
                continue
            angular = label.upper() in {"ANGLE", "ANGULAR", "角度"}
            value = float(number)
            result.append(
                {
                    "type": "tolerance",
                    "raw_text": f"{label} ±{number}",
                    "raw_line": " ".join(b["text"] for b in sources),
                    "line_index": indices[ids[0]],
                    "quantity": None,
                    "value": value,
                    "value_text": number,
                    "extra_values": [],
                    "unit": "deg" if angular else unit,
                    "tolerance": {
                        "kind": "symmetric",
                        "upper": value,
                        "lower": -value,
                        "raw_text": f"±{number}",
                    },
                    "tolerance_grade": None,
                    "incomplete_tail": False,
                    "thread": None,
                    "fit_code": None,
                    "source_block_ids": ids,
                    "ocr_confidence": min(
                        (b["confidence"] for b in sources if b["confidence"] is not None), default=None
                    ),
                    "value_origin": "ocr_adjacent_block" if len(ids) > 1 else "ocr",
                    "review_status": "needs_review",
                }
            )
    return result, reserved
