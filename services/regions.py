"""版面区域划分：标题栏、技术要求区、视图区。

只使用 OCR 块的坐标与标签关键词，不做图像分割，也不猜几何拓扑。
无法确定时返回空列表或 drawing_area，不硬编码固定矩形。
"""

from __future__ import annotations

import re
from typing import Any

TITLE_BLOCK_LABEL_RE = re.compile(
    r"(?:图号|图纸编号|零件号|零件编号|件号|产品编号|材料|材质|比例|数量|"
    r"表面处理|图纸名称|图纸标题|图名|名称|"
    r"TITLE|MATERIAL|SCALE|QTY|PART\s*NO|DWG\s*NO)",
    re.IGNORECASE,
)

TECH_NOTES_ANCHOR_RE = re.compile(
    r"(?:技术要求|技术条件|加工要求|说明|TECHNICAL\s+REQUIREMENTS?)",
    re.IGNORECASE,
)

# 同一行带的纵向容差；标题栏标签与值常相差几个像素。
ROW_TOLERANCE = 18.0
# 技术要求段落的最大行距与左列容差。
NOTE_LINE_GAP = 60.0
NOTE_LEFT_TOLERANCE = 120.0
# 标题栏的先验区域：右下角。取 0.45 / 0.60 是保守范围，仍需标签密度确认。
TITLE_CORNER_X = 0.45
TITLE_CORNER_Y = 0.60


def _right(block: dict[str, Any]) -> float:
    return block["left"] + max(block.get("width", 0.0), 0.0)


def _bottom(block: dict[str, Any]) -> float:
    return block["top"] + max(block.get("height", 0.0), 0.0)


def _bbox(blocks: list[dict[str, Any]]) -> dict[str, float]:
    left = min(block["left"] for block in blocks)
    top = min(block["top"] for block in blocks)
    right = max(_right(block) for block in blocks)
    bottom = max(_bottom(block) for block in blocks)
    return {
        "left": round(left, 2),
        "top": round(top, 2),
        "width": round(right - left, 2),
        "height": round(bottom - top, 2),
    }


def _image_size(text_blocks: list[dict[str, Any]], image_meta: dict[str, Any] | None) -> tuple[float, float]:
    meta = image_meta or {}
    width = float(meta.get("image_width") or 0)
    height = float(meta.get("image_height") or 0)
    if width <= 0:
        width = max(_right(block) for block in text_blocks)
    if height <= 0:
        height = max(_bottom(block) for block in text_blocks)
    return width, height


def _has_position(block: dict[str, Any]) -> bool:
    return any(block.get(key) for key in ("left", "top", "width", "height"))


def detect_regions(
    text_blocks: list[dict[str, Any]],
    image_meta: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """返回区域列表；每块至多属于一个区域。

    区域类型：title_block（标题栏）、technical_notes（技术要求区）、drawing_area（其余）。
    没有任何坐标时返回空列表，调用方应退化为“全图一个区域”。
    """

    usable = [block for block in text_blocks if _has_position(block)]
    if not usable:
        return []

    width, height = _image_size(usable, image_meta)
    assigned: set[str] = set()
    regions: list[dict[str, Any]] = []

    # 1 标题栏：右下角先验 + 至少两组标签命中
    label_blocks = [
        block
        for block in usable
        if block["left"] >= width * TITLE_CORNER_X
        and block["top"] >= height * TITLE_CORNER_Y
        and TITLE_BLOCK_LABEL_RE.search(block["text"])
    ]
    if len(label_blocks) >= 2:
        title_blocks: list[dict[str, Any]] = []
        for label in label_blocks:
            for block in usable:
                if block["block_id"] in assigned:
                    continue
                same_row = abs(block["top"] - label["top"]) <= ROW_TOLERANCE
                if same_row and block["left"] >= label["left"] - 4:
                    title_blocks.append(block)
                    assigned.add(block["block_id"])
        if len(title_blocks) >= 4:
            regions.append(
                {
                    "region_id": "",
                    "type": "title_block",
                    "bbox": _bbox(title_blocks),
                    "block_ids": sorted({block["block_id"] for block in title_blocks}),
                    "method": "corner_prior+label_density",
                    "confidence": "high",
                }
            )
        else:
            assigned.difference_update(block["block_id"] for block in title_blocks)

    # 2 技术要求区：关键词锚点 + 向下连续段落
    for anchor in sorted(usable, key=lambda block: (block["top"], block["left"])):
        if anchor["block_id"] in assigned:
            continue
        if not TECH_NOTES_ANCHOR_RE.search(anchor["text"]):
            continue
        note_blocks = [anchor]
        assigned.add(anchor["block_id"])
        last_top = anchor["top"]
        for block in sorted(usable, key=lambda item: item["top"]):
            if block["block_id"] in assigned:
                continue
            if block["top"] <= last_top:
                continue
            if block["top"] - last_top > NOTE_LINE_GAP:
                break
            if abs(block["left"] - anchor["left"]) > NOTE_LEFT_TOLERANCE:
                continue
            # 进入标题栏标签行即停止，避免把右下标题栏并进技术要求。
            if TITLE_BLOCK_LABEL_RE.search(block["text"]) and "备注" not in block["text"]:
                break
            note_blocks.append(block)
            assigned.add(block["block_id"])
            last_top = block["top"]
        regions.append(
            {
                "region_id": "",
                "type": "technical_notes",
                "bbox": _bbox(note_blocks),
                "block_ids": sorted({block["block_id"] for block in note_blocks}),
                "method": "keyword_anchor+line_gap",
                "confidence": "high" if len(note_blocks) > 1 else "medium",
            }
        )

    # 3 其余块归入视图区；坐标全为 0 的块不参与区域判定
    drawing_blocks = [block for block in usable if block["block_id"] not in assigned]
    if drawing_blocks:
        regions.append(
            {
                "region_id": "",
                "type": "drawing_area",
                "bbox": _bbox(drawing_blocks),
                "block_ids": sorted({block["block_id"] for block in drawing_blocks}),
                "method": "residual",
                "confidence": "medium",
            }
        )

    regions.sort(key=lambda region: (region["bbox"]["top"], region["bbox"]["left"]))
    for index, region in enumerate(regions, start=1):
        region["region_id"] = f"R{index}"
    return regions


def region_of_blocks(regions: list[dict[str, Any]]) -> dict[str, str]:
    """块ID → 区域ID 的映射，供字段与条目标注来源区域。"""

    mapping: dict[str, str] = {}
    for region in regions:
        for block_id in region["block_ids"]:
            mapping[block_id] = region["region_id"]
    return mapping
