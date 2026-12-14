"""跨块公差配对：尺寸与偏差分处两个 OCR 块时的保守关联。

原则：
- 只在唯一、近距离候选时配对，并标记 needs_review；
- 候选不唯一、跨区域或已有公差时一律不覆盖，交给人工复核；
- 配对结果保留两块来源与原文，评测按“同一工程条目”计。
"""

from __future__ import annotations

import re
from typing import Any

# 只含公差的块，例如 ±0.05、+0.02、-0.01、+0.02/-0.01。
TOLERANCE_ONLY_RE = re.compile(
    r"^\s*(?:±\s*\d+(?:\.\d+)?"
    r"|[+\-]\s*\d+(?:\.\d+)?(?:\s*/\s*[+\-]?\s*\d+(?:\.\d+)?)?)\s*$"
)

SYMMETRIC_RE = re.compile(r"^\s*±\s*(?P<value>\d+(?:\.\d+)?)\s*$")
UPPER_RE = re.compile(r"^\s*\+(?P<value>\d+(?:\.\d+)?)\s*$")
LOWER_RE = re.compile(r"^\s*-(?P<value>\d+(?:\.\d+)?)\s*$")
DEVIATION_RE = re.compile(
    r"^\s*(?P<upper>[+\-]?\d+(?:\.\d+)?)\s*/\s*(?P<lower>[+\-]?\d+(?:\.\d+)?)\s*$"
)

# 距离阈值：暂定值，尚未用验证集标定。
ROW_TOLERANCE = 24.0
HORIZONTAL_GAP = 200.0
NEXT_ROW_GAP = 50.0
COLUMN_TOLERANCE = 120.0
AMBIGUITY_MARGIN = 40.0


def _right(block: dict[str, Any]) -> float:
    return block["left"] + max(block.get("width", 0.0), 0.0)


def _decimal_value(text):
    # 三位及以上的小数只放行 0,xxx，避免把 1,000 一类分组数字解作 1。
    return re.sub(r"(?<![\d,])(0,\d{3,4}|\d+,\d{1,2})(?=\s*(?:/|$))",
                  lambda m: m[0].replace(",", "."), text)


def _parse_tolerance_text(text: str) -> dict[str, Any] | None:
    normalized = _decimal_value(text)
    match = SYMMETRIC_RE.match(normalized)
    if match:
        value = float(match.group("value"))
        return {"kind": "symmetric", "upper": value, "lower": -value, "raw_text": text.strip()}

    match = DEVIATION_RE.match(normalized)
    if match:
        return {
            "kind": "deviation",
            "upper": float(match.group("upper")),
            "lower": float(match.group("lower")),
            "raw_text": text.strip(),
        }

    match = UPPER_RE.match(normalized)
    if match:
        return {
            "kind": "upper_only",
            "upper": float(match.group("value")),
            "lower": None,
            "raw_text": text.strip(),
        }

    match = LOWER_RE.match(normalized)
    if match:
        return {
            "kind": "lower_only",
            "upper": None,
            # 正则只捕获数值，负号由“下偏差”语义补回。
            "lower": -float(match.group("value")),
            "raw_text": text.strip(),
        }
    return None


def _has_position(block: dict[str, Any]) -> bool:
    """越界清零的块没有真实坐标，不能当几何证据。"""

    return any(float(block.get(key) or 0) != 0 for key in ("left", "top", "width", "height"))


def _distance(block: dict[str, Any], item_block: dict[str, Any]) -> float | None:
    if not _has_position(block) or not _has_position(item_block):
        return None
    delta_top = block["top"] - item_block["top"]
    delta_left = block["left"] - item_block["left"]

    # 同一行：水平间隙越小越好（允许轻微重叠）。
    if abs(delta_top) <= ROW_TOLERANCE:
        gap = block["left"] - _right(item_block)
        if -60.0 <= gap <= HORIZONTAL_GAP:
            return abs(gap) + abs(delta_top)
        # 同一行但水平过远时，仍允许按“下一行同列”再判一次。

    # 下一行：同列附近，给予额外惩罚分，避免抢同行候选。
    if 0 < delta_top <= NEXT_ROW_GAP and abs(delta_left) <= COLUMN_TOLERANCE:
        return 100.0 + delta_top + 0.5 * abs(delta_left)
    return None


def _merge_tolerance(
    current: dict[str, Any] | None, incoming: dict[str, Any]
) -> dict[str, Any] | None:
    """合并公差；返回 None 表示冲突，不能静默覆盖。"""

    if current is None:
        return dict(incoming)

    current_kind = current.get("kind")
    incoming_kind = incoming.get("kind")

    if current_kind == "upper_only" and incoming_kind == "lower_only":
        return {
            "kind": "deviation",
            "upper": current.get("upper"),
            "lower": incoming.get("lower"),
            "raw_text": f"{current.get('raw_text', '')}/{incoming.get('raw_text', '')}",
        }
    if current_kind == "lower_only" and incoming_kind == "upper_only":
        return {
            "kind": "deviation",
            "upper": incoming.get("upper"),
            "lower": current.get("lower"),
            "raw_text": f"{incoming.get('raw_text', '')}/{current.get('raw_text', '')}",
        }
    return None


def pair_cross_block_tolerances(
    items: list[dict[str, Any]],
    text_blocks: list[dict[str, Any]],
    region_of: dict[str, str] | None = None,
) -> dict[str, Any]:
    """原地把孤立的公差块并入最近的尺寸条目，并返回配对记录。

    返回：
      pairs     —— 已配对：[{item_id, block_id, tolerance, distance}]
      unpaired  —— 未配对：[{block_id, text, reason}]
      conflicts —— 冲突：[{item_id, block_id, text}]
      dangling_item_ids —— 孤块自身被误解析成的独立条目，调用方应移除
    """

    region_of = region_of or {}
    block_by_id = {block["block_id"]: block for block in text_blocks}
    # 只有已跨块关联的多来源条目才算“覆盖”；公差块自身常被解析成
    # 单来源的 linear 条目，不能因此漏掉它。
    covered = {
        block_id
        for item in items
        if len(item.get("source_block_ids", [])) > 1
        for block_id in item.get("source_block_ids", [])
    }

    pairs: list[dict[str, Any]] = []
    unpaired: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []
    dangling_item_ids: list[str] = []

    tolerance_blocks = [
        block
        for block in text_blocks
        if block["block_id"] not in covered
        and TOLERANCE_ONLY_RE.fullmatch(_decimal_value(str(block.get("text", ""))))
    ]

    for block in tolerance_blocks:
        if not _has_position(block):
            unpaired.append(
                {
                    "block_id": block["block_id"],
                    "text": block["text"],
                    "reason": "no_position",
                }
            )
            continue
        # 该孤块自身若被解析成条目（例如 +0.02 变成 linear 0.02），标记为待移除。
        for item in items:
            if item.get("source_block_ids") == [block["block_id"]] and item.get("type") in (
                "linear",
                "diameter",
            ):
                dangling_item_ids.append(item["item_id"])

        candidates: list[tuple[float, dict[str, Any]]] = []
        for item in items:
            if item.get("type") not in ("diameter", "linear"):
                continue
            if item.get("item_id") in dangling_item_ids:
                continue
            item_region = item.get("region_id") or region_of.get(
                next(iter(item.get("source_block_ids", [])), "")
            )
            if item_region and region_of.get(block["block_id"]) not in (None, item_region):
                continue
            anchors = [
                block_by_id[block_id]
                for block_id in item.get("source_block_ids", [])
                if block_id in block_by_id and _has_position(block_by_id[block_id])
            ]
            for anchor in anchors:
                distance = _distance(block, anchor)
                if distance is not None:
                    candidates.append((distance, item))
                    break

        if not candidates:
            unpaired.append(
                {
                    "block_id": block["block_id"],
                    "text": block["text"],
                    "reason": "no_candidate",
                }
            )
            continue

        candidates.sort(key=lambda pair: pair[0])
        best_distance, best_item = candidates[0]
        if len(candidates) > 1 and candidates[1][0] - best_distance < AMBIGUITY_MARGIN:
            unpaired.append(
                {
                    "block_id": block["block_id"],
                    "text": block["text"],
                    "reason": "ambiguous",
                }
            )
            continue

        incoming = _parse_tolerance_text(block["text"])
        if incoming is None:
            unpaired.append(
                {
                    "block_id": block["block_id"],
                    "text": block["text"],
                    "reason": "unparsed",
                }
            )
            continue

        merged = _merge_tolerance(best_item.get("tolerance"), incoming)
        if merged is None:
            # 条目和问题面板必须同一状态：冲突项自身也要标待复核。
            best_item["review_status"] = "needs_review"
            conflicts.append(
                {
                    "item_id": best_item["item_id"],
                    "block_id": block["block_id"],
                    "text": block["text"],
                }
            )
            continue

        merged["relation"] = "cross_block"
        merged["candidate_block_id"] = block["block_id"]
        merged["distance"] = round(best_distance, 1)
        best_item["tolerance"] = merged
        best_item["source_block_ids"] = [
            *best_item.get("source_block_ids", []),
            block["block_id"],
        ]
        best_item["raw_text"] = f"{best_item.get('raw_text', '')} {block['text'].strip()}".strip()
        # 跨块关联只是几何邻近证据，必须人工确认。
        best_item["review_status"] = "needs_review"
        pairs.append(
            {
                "item_id": best_item["item_id"],
                "block_id": block["block_id"],
                "tolerance": dict(merged),
                "distance": round(best_distance, 1),
            }
        )

    return {
        "pairs": pairs,
        "unpaired": unpaired,
        "conflicts": conflicts,
        "dangling_item_ids": dangling_item_ids,
    }
