"""版面区域划分：标题栏、技术要求区、视图区。

只使用 OCR 块的坐标与标签关键词，不做图像分割，也不猜几何拓扑。
无法确定时返回空列表或 drawing_area，不硬编码固定矩形。
"""

from __future__ import annotations

import re
from typing import Any

from services.annotation_zones import signature_panel

TITLE_BLOCK_LABEL_RE = re.compile(
    r"(?:图号|图纸编号|零件号|零件编号|件号|产品编号|材料|材质|比例|数量|阶段标记|图样标记|"
    r"表面处理|图纸名称|图纸标题|图名|名称|日期|标题|"
    r"TITLE|MATERIAL|SCALE|QTY|PART\s*(?:NO\.?|NUM(?:BER)?)|DWG\s*(?:NO\.?|NUM(?:BER)?)|"
    r"DRAWING\s*(?:NO\.?|NUM(?:BER)?)|TOLERANCES?|DRAWN(?:\s+BY)?|APPROVED|SHEET|REV(?:\.|ISION)?|DATE)",
    re.IGNORECASE,
)

TECH_NOTES_ANCHOR_RE = re.compile(
    r"(?:技术要求|技术条件|加工要求|说明|TECHNICAL\s+REQUIREMENTS?)",
    re.IGNORECASE,
)

# 同一行带的纵向容差与上下格单元格容差；标题栏标签与值常同行或上下分行排版。
ROW_TOLERANCE = 18.0
NEXT_CELL_GAP = 48.0
COLUMN_TOLERANCE = 60.0
# 技术要求段落的最大行距与左列容差。
NOTE_LINE_GAP = 60.0
NOTE_LEFT_TOLERANCE = 120.0
# 标题栏的先验区域：右下角。取 0.45 / 0.60 是保守范围，仍需标签密度确认。
TITLE_CORNER_X = 0.45
TITLE_CORNER_Y = 0.60

# 区域类型到页面上显示的名称；C 侧按 name 渲染，缺 name 会退化成 region_id。
REGION_NAMES = {
    "title_block": "标题栏",
    "technical_notes": "技术要求区",
    "drawing_area": "视图区",
}

# 区域判定的依据。只有 image_canvas 能使用依赖原图比例的右下角先验。
REGION_BASIS_IMAGE = "image_canvas"
REGION_BASIS_KEYWORD_ONLY = "keyword_only"
REGION_BASIS_NOT_APPLICABLE = "not_applicable"

ORIGINAL_PIXELS = "original_pixels"


def _right(block: dict[str, Any]) -> float:
    return block["left"] + max(block.get("width", 0.0), 0.0)


def _bottom(block: dict[str, Any]) -> float:
    return block["top"] + max(block.get("height", 0.0), 0.0)


def _detail_scale(label, blocks):
    """剖面或放大图下的局部比例不能把右侧同排尺寸拉进标题栏。"""
    if not re.match(r"^(?:SCALE\b|比例)", label["text"], re.I):
        return False
    return any(
        re.fullmatch(r"(?:DETAIL|SECTION|VIEW|局部放大图|剖视图)\s*[A-Z0-9]+(?:\s*-\s*[A-Z0-9]+)?",
                     b["text"], re.I)
        and 0 < label["top"] - b["top"] <= 2.2 * max(label["height"], b["height"])
        and abs(label["left"] + _right(label) - b["left"] - _right(b)) <= max(label["width"], b["width"])
        for b in blocks
    )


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


def _canvas(image_meta: dict[str, Any] | None) -> tuple[float, float, bool]:
    """返回 (宽, 高, 是否拿到真实原图尺寸)。

    不拿 OCR 文本包围盒冒充原图边界：文字最多只覆盖有内容的区域，
    用它当画布会让右下角先验随“这次识别到多远”漂移，同一张图换次识别就换区域。
    """

    meta = image_meta or {}
    try:
        width = float(meta.get("image_width") or 0)
        height = float(meta.get("image_height") or 0)
    except (TypeError, ValueError):
        return 0.0, 0.0, False
    if width > 0 and height > 0:
        return width, height, True
    return 0.0, 0.0, False


def _has_position(block: dict[str, Any]) -> bool:
    return any(block.get(key) for key in ("left", "top", "width", "height"))


def _downgrade(confidence: str) -> str:
    return {"high": "medium", "medium": "low"}.get(confidence, "low")


def analyze_regions(
    text_blocks: list[dict[str, Any]],
    image_meta: dict[str, Any] | None = None,
    coordinate_space: str = ORIGINAL_PIXELS,
) -> dict[str, Any]:
    """划分区域并说明判定依据，返回 {"regions": [...], "meta": {...}}。

    退化处理：缺原图尺寸时不做右下角先验（该先验依赖原图比例）；
    演示坐标是占位值、不对应上传图时整块区域结果不参与复核。
    两种情况都在 meta.degraded 里写明，不把文本边界当作原图边界。
    """

    width, height, has_canvas = _canvas(image_meta)
    meta: dict[str, Any] = {
        "coordinate_space": coordinate_space,
        "image_width": width or None,
        "image_height": height or None,
        "basis": REGION_BASIS_IMAGE,
        "degraded": False,
        "degraded_reason": None,
    }

    if coordinate_space != ORIGINAL_PIXELS:
        meta.update(
            basis=REGION_BASIS_NOT_APPLICABLE,
            degraded=True,
            degraded_reason="演示坐标是占位值，不对应上传图，区域结果不参与复核",
        )
    elif not has_canvas:
        meta.update(
            basis=REGION_BASIS_KEYWORD_ONLY,
            degraded=True,
            degraded_reason="缺少原图宽高，跳过右下角标题栏先验",
        )

    usable = [block for block in text_blocks if _has_position(block)]
    if not usable:
        meta["degraded"] = True
        meta["degraded_reason"] = meta["degraded_reason"] or "文字块没有可用坐标"
        return {"regions": [], "meta": meta}

    # 坐标本身不是本图坐标时不划分区域：任何区域结论都会指到错误的位置。
    if meta["basis"] == REGION_BASIS_NOT_APPLICABLE:
        return {"regions": [], "meta": meta}

    assigned: set[str] = set()
    regions: list[dict[str, Any]] = []

    # 1 标题栏：右下角先验 + 至少两组标签命中。只有真实画布才允许这一步。
    label_blocks = [
        block
        for block in usable
        if meta["basis"] == REGION_BASIS_IMAGE
        and block["left"] >= width * TITLE_CORNER_X
        and block["top"] >= height * TITLE_CORNER_Y
        and TITLE_BLOCK_LABEL_RE.search(block["text"])
        and not _detail_scale(block, usable)
    ]
    panel = signature_panel(usable, meta) if meta["basis"] == REGION_BASIS_IMAGE else []
    if panel:
        assigned.update(b["block_id"] for b in panel)
        regions.append({
            "region_id": "", "type": "title_block", "name": REGION_NAMES["title_block"],
            "bbox": _bbox(panel), "block_ids": sorted(assigned),
            "method": "signature_row+plan", "confidence": "high",
        })
    elif len(label_blocks) >= 2:
        min_label_left = min(label["left"] for label in label_blocks) - 4
        title_blocks: list[dict[str, Any]] = []
        for label in label_blocks:
            for block in usable:
                if block["block_id"] in assigned:
                    continue
                center_gap = abs(
                    (block["top"] + block["height"] / 2)
                    - (label["top"] + label["height"] / 2)
                )
                same_row = center_gap <= max(
                    ROW_TOLERANCE, max(block["height"], label["height"]) / 2
                )
                delta_top = block["top"] - label["top"]
                h_overlap = min(_right(block), _right(label)) > max(block["left"], label["left"])
                below_cell = (
                    0 < delta_top <= max(NEXT_CELL_GAP, label["height"] * 2.0)
                    and block["left"] >= min_label_left
                    and (h_overlap or abs(block["left"] - label["left"]) <= COLUMN_TOLERANCE)
                )
                # 贴近图框最底边/最右边的孤立图幅分区索引（如 5..8）不并入标题栏值格。
                is_outer_zone_tick = (
                    re.fullmatch(r"\d{1,2}", block["text"].strip()) is not None
                    and (block["top"] >= height * 0.96 or block["left"] >= width * 0.96)
                    and not same_row
                )
                if ((same_row and block["left"] >= label["left"] - 4) or below_cell) and not is_outer_zone_tick:
                    title_blocks.append(block)
                    assigned.add(block["block_id"])
        if title_blocks:
            min_label_top = min(label["top"] for label in label_blocks) - ROW_TOLERANCE
            max_label_bottom = max(_bottom(label) for label in label_blocks)
            changed = True
            while changed:
                changed = False
                for block in usable:
                    if block["block_id"] in assigned:
                        continue
                    if (
                        block["left"] < min_label_left
                        or block["top"] < min_label_top
                        or block["top"] > max_label_bottom + 140.0
                    ):
                        continue
                    if (
                        re.fullmatch(r"\d{1,2}", block["text"].strip()) is not None
                        and (block["top"] >= height * 0.96 or block["left"] >= width * 0.96)
                    ):
                        continue
                    for anchor in list(title_blocks):
                        center_gap = abs(
                            (block["top"] + block["height"] / 2)
                            - (anchor["top"] + anchor["height"] / 2)
                        )
                        same_row_anchor = center_gap <= max(
                            ROW_TOLERANCE, max(block["height"], anchor["height"]) / 2
                        ) and (
                            _right(block) >= anchor["left"] - 120.0
                            and block["left"] <= _right(anchor) + 260.0
                        )
                        below_anchor = (
                            block["top"] > anchor["top"]
                            and -4.0 <= block["top"] - _bottom(anchor) <= 36.0
                            and (
                                min(_right(block), _right(anchor))
                                > max(block["left"], anchor["left"])
                                or abs(block["left"] - anchor["left"]) <= COLUMN_TOLERANCE
                            )
                        )
                        if same_row_anchor or below_anchor:
                            title_blocks.append(block)
                            assigned.add(block["block_id"])
                            changed = True
                            break
            regions.append(
                {
                    "region_id": "",
                    "type": "title_block",
                    "name": REGION_NAMES["title_block"],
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
        note_confidence = "high" if len(note_blocks) > 1 else "medium"
        if meta["basis"] != REGION_BASIS_IMAGE:
            note_confidence = _downgrade(note_confidence)
        regions.append(
            {
                "region_id": "",
                "type": "technical_notes",
                "name": REGION_NAMES["technical_notes"],
                "bbox": _bbox(note_blocks),
                "block_ids": sorted({block["block_id"] for block in note_blocks}),
                "method": "keyword_anchor+line_gap",
                "confidence": note_confidence,
            }
        )

    # 3 其余块归入视图区；坐标全为 0 的块不参与区域判定
    drawing_blocks = [block for block in usable if block["block_id"] not in assigned]
    if drawing_blocks:
        drawing_confidence = (
            "medium" if meta["basis"] == REGION_BASIS_IMAGE else "low"
        )
        regions.append(
            {
                "region_id": "",
                "type": "drawing_area",
                "name": REGION_NAMES["drawing_area"],
                "bbox": _bbox(drawing_blocks),
                "block_ids": sorted({block["block_id"] for block in drawing_blocks}),
                "method": "residual",
                "confidence": drawing_confidence,
            }
        )

    regions.sort(key=lambda region: (region["bbox"]["top"], region["bbox"]["left"]))
    for index, region in enumerate(regions, start=1):
        region["region_id"] = f"R{index}"
    return {"regions": regions, "meta": meta}


def detect_regions(
    text_blocks: list[dict[str, Any]],
    image_meta: dict[str, Any] | None = None,
    coordinate_space: str = ORIGINAL_PIXELS,
) -> list[dict[str, Any]]:
    """返回区域列表；每块至多属于一个区域。

    区域类型：title_block（标题栏）、technical_notes（技术要求区）、drawing_area（其余）。
    没有任何坐标时返回空列表，调用方应退化为“全图一个区域”。
    需要判定依据或退化标记时用 analyze_regions。
    """

    return analyze_regions(text_blocks, image_meta, coordinate_space)["regions"]


def region_of_blocks(regions: list[dict[str, Any]]) -> dict[str, str]:
    """块ID → 区域ID 的映射，供字段与条目标注来源区域。"""

    mapping: dict[str, str] = {}
    for region in regions:
        for block_id in region["block_ids"]:
            mapping[block_id] = region["region_id"]
    return mapping
