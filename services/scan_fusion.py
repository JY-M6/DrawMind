"""Expose opt-in tiled scan evidence without letting it change base dimensions or units."""

from services.engineering import parse_engineering_items
from services.explicit_length import is_explicit_compound_length


def _contains(region, block):
    box = region.get("bbox") or {}
    if not all(k in box for k in ("left", "top", "width", "height")):
        return False
    return (
        box["left"] <= block.left and box["top"] <= block.top
        and block.left + block.width <= box["left"] + box["width"]
        and block.top + block.height <= box["top"] + box["height"]
    )


def _touches(region, block):
    box = region.get("bbox") or {}
    if not all(k in box for k in ("left", "top", "width", "height")):
        return False
    return (
        min(box["left"] + box["width"], block.left + block.width) > max(box["left"], block.left)
        and min(box["top"] + box["height"], block.top + block.height) > max(box["top"], block.top)
    )


def append_scan_items(result, blocks, tile_blocks):
    """A distinct unconfirmed candidate for each admissible, original-pixel tile block."""
    regions = result.get("regions") or []
    if (result.get("region_meta") or {}).get("basis") != "image_canvas":
        return []
    views = [a for a in regions if a["type"] == "drawing_area"]
    restricted = [a for a in regions if a["type"] != "drawing_area"]
    def overlaps(a, b):
        width = min(a.left + a.width, b.left + b.width) - max(a.left, b.left)
        height = min(a.top + a.height, b.top + b.height) - max(a.top, b.top)
        if width <= 0 or height <= 0:
            return False
        return width * height > 0.35 * min(a.width * a.height, b.width * b.height)

    seen = [a for a in blocks if a.width > 0 and a.height > 0]
    known = {a.block_id for a in blocks}
    items = result["engineering_items"]
    added = []
    for block in tile_blocks:
        view = next((a for a in views if _contains(a, block)), None)
        if not view or any(_touches(a, block) for a in restricted) or block.block_id in known:
            continue
        if any(overlaps(block, original) for original in seen):
            continue
        if not is_explicit_compound_length(block.text):
            continue
        parsed = parse_engineering_items(
            [block.text],
            [{"allow_bare_number": True, "block_ids": [block.block_id], "confidence": block.confidence}],
        )
        if len(parsed) != 1 or parsed[0].get("unit") != "inch":
            continue
        item = parsed[0]
        item.update(
            item_id=f"scan-{len(added) + 1:03d}",
            region_id=view["region_id"],
            evidence_origin="scan_tile",
            review_status="needs_review",
        )
        seen.append(block)
        known.add(block.block_id)
        view.setdefault("block_ids", []).append(block.block_id)
        items.append(item)
        added.append(block)
    return added
