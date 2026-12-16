"""版本化工程条目复核：候选不是批准的数据，位置不按相同文本猜测。"""

from collections import Counter
from copy import deepcopy
from math import isfinite
from uuid import uuid4

from services.engineering import parse_engineering_items
from services.ocr_provider import _location_polygon
from services.task_store import RevisionError
from services.textnorm import normalize_line
from services.validator import DEFAULT_LOW_CONFIDENCE, validate_result

REVIEW_VERSION = 1
_SAME_LOCATION = 0.8
_BLOCKING = frozenset({"incomplete_expression", "value_suspected", "tolerance_invalid"})
_LENGTH_TYPES = frozenset({"linear", "diameter", "radius", "chamfer", "tolerance"})
_LENGTH_UNITS = frozenset({"mm", "cm", "m", "inch"})
_SUPPORTED_ITEM_TYPES = frozenset({"linear", "diameter", "radius", "angle", "thread", "roughness", "chamfer"})
_VALUE_KEYS = (
    "type", "raw_text", "quantity", "value", "value_text", "extra_values", "unit",
    "tolerance", "tolerance_grade", "thread", "fit_code", "roughness",
    "limit", "dimension_role", "reference_dimension",
)


def _frame(task):
    width, height = task.get("image_width"), task.get("image_height")
    if (
        task.get("mode") in {"local", "live"}
        and task.get("coordinate_space") == "original_pixels"
        and type(width) is int and type(height) is int and width > 0 and height > 0
    ):
        return width, height
    return None


def _bounds(polygon):
    xs, ys = [p["x"] for p in polygon], [p["y"] for p in polygon]
    return min(xs), min(ys), max(xs), max(ys)


def _intersection(a, b):
    return max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(
        0, min(a[3], b[3]) - max(a[1], b[1])
    )


def _area(box):
    return (box[2] - box[0]) * (box[3] - box[1])


def _same_location(a, b):
    # 只用于要求二次人工定位，不自动合并或重分配条目的原图证据。
    # 同一个长框包含不同小框时不能把两个不同位置误当成一处。
    common = _intersection(a, b)
    return common > 0 and common >= _SAME_LOCATION * max(_area(a), _area(b))


def _within_frame(polygon, frame):
    if not polygon or not frame:
        return False
    width, height = frame
    return all(0 <= p["x"] <= width and 0 <= p["y"] <= height for p in polygon)


def _block_polygon(block, frame):
    if block.get("polygon") is not None:
        polygon = _location_polygon(block["polygon"])
    else:  # 提供方明确给出的像素矩形；不从缺失坐标或文字长度估计。
        try:
            left, top = float(block["left"]), float(block["top"])
            right, bottom = left + float(block["width"]), top + float(block["height"])
        except (KeyError, TypeError, ValueError, OverflowError):
            return None
        if not (left < right and top < bottom):
            return None
        polygon = _location_polygon([(left, top), (right, top), (right, bottom), (left, bottom)])
    return polygon if _within_frame(polygon, frame) else None


def _locations(items, blocks, frame):
    if not frame:
        return {it["item_id"]: {"status": "not_available", "block_ids": []} for it in items}
    block_counts = Counter(b["block_id"] for b in blocks)
    polygons = {
        b["block_id"]: _block_polygon(b, frame) for b in blocks if block_counts[b["block_id"]] == 1
    }
    primary_counts = Counter()
    locations = {}
    positions = []
    for item in items:
        ids = item.get("location_block_ids", item.get("source_block_ids", []))
        valid_ids = [key for key in dict.fromkeys(ids) if polygons.get(key)]
        if not ids or len(valid_ids) != len(set(ids)) or valid_ids[0] != ids[0]:
            locations[item["item_id"]] = {"status": "missing", "block_ids": valid_ids}
            continue
        primary_counts[valid_ids[0]] += 1
        locations[item["item_id"]] = {"status": "located", "block_ids": valid_ids}
        positions.append((_bounds(polygons[valid_ids[0]]), item["item_id"], valid_ids[0]))

    positions.sort()
    for i, (box, key, source) in enumerate(positions):
        if primary_counts[source] > 1:
            locations[key]["status"] = "ambiguous"
        for k in range(i + 1, len(positions)):
            other, other_key, _ = positions[k]
            if other[0] >= box[2]:
                break
            if _same_location(box, other):
                locations[key]["status"] = locations[other_key]["status"] = "ambiguous"
    return locations


def initialize_item_review(payload):
    result = payload["result"]
    items = result.get("engineering_items", [])
    frame = _frame(payload["task"])
    locations = _locations(items, payload.get("blocks", []), frame)
    issue_flags = {}
    for issue in result.get("issues", []):
        if issue.get("item_id") and issue.get("severity") in {"needs_review", "failed"}:
            issue_flags.setdefault(issue["item_id"], []).append(issue["rule_id"])
    for item in items:
        kind = item["item_id"]
        location = locations[kind]
        flags = list(issue_flags.get(kind, []))
        if item.get("review_status") == "needs_review":
            flags.append("ocr_candidate_requires_review")
        try:
            confidence = float(item["ocr_confidence"])
        except (KeyError, ValueError, TypeError, OverflowError):
            confidence = None
        if confidence is None or not isfinite(confidence) or not 0 <= confidence <= 1:
            flags.append("confidence_missing")
        elif confidence < DEFAULT_LOW_CONFIDENCE:
            flags.append("low_confidence")
        if location["status"] != "located":
            flags.append("location_" + location["status"])
        if item.get("callout_conflict"):
            flags.append("quantity_conflict")
        if item.get("evidence_origin") == "scan_tile":
            flags.append("scan_tile_needs_transcription")
        if item.get("incomplete_tail"):
            flags.append("incomplete_expression")
        if _requires_length_unit(item) and item.get("unit") not in _LENGTH_UNITS:
            flags.append("length_unit_required")
        item["location"] = location
        item["review_flags"] = list(dict.fromkeys(flags))
        item["review_status"] = "needs_review" if flags else "unreviewed"
    result["dimensions_role"] = "ocr_candidates"
    refresh_item_review(payload)


def refresh_item_review(payload):
    result = payload["result"]
    items = result.get("engineering_items", [])
    approved = []
    excluded = 0
    available = bool(_frame(payload["task"]))
    for item in items:
        decision = item.get("item_review")
        if not available or not decision:
            continue
        if item["review_status"] == "not_applicable":
            excluded += 1
        elif item["review_status"] == "confirmed":
            value = decision["confirmed_value"]
            approved.append({
                "item_id": item["item_id"], **deepcopy(value),
                "evidence": deepcopy(decision["evidence"]), "reason": decision["reason"],
                "value_origin": decision["value_origin"],
            })
    result["confirmed_engineering_items"] = approved
    result["engineering_review"] = {
        "version": REVIEW_VERSION,
        "available": available,
        "pending_count": len(items) - len(approved) - excluded,
        "confirmed_count": len(approved),
        "excluded_count": excluded,
        "coverage": "not_signed_off",
    }


def validate_item_patch(body):
    allowed = {"result_version", "item_id", "action", "reason", "expression", "region"}
    if not isinstance(body, dict) or set(body) - allowed:
        raise RevisionError("INVALID_ITEM_PATCH", "请求必须为工程条目复核 JSON 对象。")
    version = body.get("result_version")
    if type(version) is not int or not 1 <= version < 2**31:
        raise RevisionError("INVALID_VERSION", "result_version 必须为正整数。")
    reason = body.get("reason")
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 1000:
        raise RevisionError("INVALID_REASON", "请提供不超过 1000 字的人工复核原因。")
    action = body.get("action")
    if action not in ("confirm", "correct", "add", "reject", "reopen"):
        raise RevisionError("INVALID_ITEM_ACTION", "不支持的工程条目复核动作。")
    key = body.get("item_id")
    if action == "add":
        if "item_id" in body:
            raise RevisionError("INVALID_ITEM_PATCH", "补记条目由服务器分配编号。")
    elif not isinstance(key, str) or not 1 <= len(key) <= 80:
        raise RevisionError("INVALID_ITEM", "请提供有效的 item_id。")
    if action in {"correct", "add"}:
        text = body.get("expression")
        if not isinstance(text, str) or not text.strip() or len(text) > 256 or "\n" in text or "\r" in text:
            raise RevisionError("INVALID_ITEM_TEXT", "请填写一条不超过 256 字的工程原文。")
        if "region" not in body:
            raise RevisionError("ITEM_REGION_REQUIRED", "修订或补记必须在原图上框选单条标注。")
    elif "expression" in body or (action in {"reject", "reopen"} and "region" in body):
        raise RevisionError("INVALID_ITEM_PATCH", "该动作不能填写新文本或区域。")


def _manual_polygon(region, frame):
    if not isinstance(region, dict) or set(region) != {"polygon", "image_width", "image_height"}:
        raise RevisionError("INVALID_ITEM_REGION", "请使用原图像素坐标框选。")
    width, height = frame
    if (
        type(region["image_width"]) is not int or type(region["image_height"]) is not int
        or (region["image_width"], region["image_height"]) != frame
    ):
        raise RevisionError("INVALID_ITEM_REGION", "框选坐标必须与该任务原图宽高一致。")
    points = region["polygon"]
    if not isinstance(points, list) or len(points) != 4 or any(
        not isinstance(p, dict) or set(p) != {"x", "y"}
        or type(p["x"]) not in (int, float) or type(p["y"]) not in (int, float)
        or not (0 <= p["x"] <= width and 0 <= p["y"] <= height)
        for p in points
    ):
        raise RevisionError("INVALID_ITEM_REGION", "标注框必须是原图内的有效四点。")
    polygon = _location_polygon(points)
    if not polygon:
        raise RevisionError("INVALID_ITEM_REGION", "标注框不能重合、共线或退化。")
    bounds = _bounds(polygon)
    if min(bounds[2] - bounds[0], bounds[3] - bounds[1]) < 2 or _area(bounds) > width * height / 4:
        raise RevisionError("INVALID_ITEM_REGION", "请缩小范围，只框选一处标注和必要的附注。")
    return polygon


def _pick_value(item):
    return {k: deepcopy(item[k]) for k in _VALUE_KEYS if k in item}


def _all_values_finite(value):
    if isinstance(value, dict):
        return all(_all_values_finite(v) for v in value.values())
    if isinstance(value, list):
        return all(_all_values_finite(v) for v in value)
    return not isinstance(value, float) or isfinite(value)


def _expression(text):
    line = normalize_line(text)
    parsed = parse_engineering_items([line], [{"allow_bare_number": True}])
    if len(parsed) != 1 or "".join(parsed[0]["raw_text"].split()) != "".join(line.split()):
        raise RevisionError("UNSUPPORTED_ITEM_EXPRESSION", "该文本不能完整解析为一条标注，请保留待复核。")
    item = parsed[0]
    if item["type"] == "angle" and item["unit"] is None:
        item["unit"] = "deg"
    if item.get("callout_conflict") or item.get("incomplete_tail") or item.get("quantity") == 0:
        raise RevisionError("UNSUPPORTED_ITEM_EXPRESSION", "标注残缺或有冲突，请回看原图，不能补猜。")
    if not _all_values_finite(item):
        raise RevisionError("UNSUPPORTED_ITEM_EXPRESSION", "标注包含不可用的数值。")
    # 复用现有机械写法校验；缺少标题栏或 OCR 分数不是人工输入的语法错误。
    item["source_block_ids"] = ["manual"]
    problems = validate_result({"engineering_items": [item]})
    if any(p["item_id"] == item["item_id"] and p["severity"] in {"needs_review", "failed"} for p in problems):
        raise RevisionError("UNSUPPORTED_ITEM_EXPRESSION", "标注未通过结构校核，请核对原图或保留待复核。")
    return _pick_value(item)


def _make_anchor(item, body, blocks, frame):
    location = item.get("location", {}) if item else {}
    ids = location.get("block_ids", [])
    by_id = {b["block_id"]: b for b in blocks}
    polygons = [_block_polygon(by_id[key], frame) if key in by_id else None for key in ids]
    if "region" in body:
        polygon = _manual_polygon(body["region"], frame)
        if polygons and polygons[0] and not _intersection(_bounds(polygon), _bounds(polygons[0])):
            raise RevisionError("ITEM_REGION_MISMATCH", "框选与这条候选的原位置不相交。若是另一处标注，请先排除旧候选，再补记。")
        return {"kind": "manual_region", "coordinate_space": "original_pixels", "polygons": [polygon]}
    if location.get("status") != "located" or not polygons or any(p is None for p in polygons):
        raise RevisionError("ITEM_REGION_REQUIRED", "位置不唯一或证据缺失，请在原图上框选这条标注。")
    return {"kind": "ocr_location", "coordinate_space": "original_pixels", "polygons": polygons, "block_ids": ids}


def _guard_duplicate(item_id, value, anchor, items):
    # 多块的附注不作为另一个位置，只对照每项的主定位框。
    box = _bounds(anchor["polygons"][0])
    text_key = "".join(normalize_line(value["raw_text"]).split()).casefold()
    for item in items:
        if item["item_id"] == item_id or item["review_status"] != "confirmed":
            continue
        decision = item.get("item_review") or {}
        if not decision.get("confirmed_value") or not decision.get("evidence"):
            continue
        other = _bounds(decision["evidence"]["polygons"][0])
        existing_text = decision["confirmed_value"]["raw_text"]
        same_text = text_key == "".join(normalize_line(existing_text).split()).casefold()
        if _same_location(box, other) or (
            same_text and _intersection(box, other) >= _SAME_LOCATION * min(_area(box), _area(other))
        ):
            raise RevisionError("DUPLICATE_ITEM_LOCATION", "这处原图位置已有确认条目。请复核其位置，不能把同一处重复计入。")


def _requires_length_unit(value):
    kind = value.get("type")
    return kind in _LENGTH_TYPES and not (kind == "tolerance" and value.get("unit") == "deg")


def _require_length_unit(value, *, explicit_value=None, result=None):
    if not _requires_length_unit(value):
        return
    unit = value.get("unit")
    if unit in _LENGTH_UNITS:
        if result is None:
            value["unit_evidence"] = {"kind": "manual_expression"}
            return
        if explicit_value and explicit_value.get("unit") == unit:
            value["unit_evidence"] = {"kind": "callout"}
            return
        declaration = result.get("default_length_unit_evidence") or {}
        if (declaration.get("status") == "declared" and declaration.get("unit") == unit
                and declaration.get("source_block_ids")):
            value["unit_evidence"] = {
                "kind": "drawing_default", "source_block_ids": list(declaration["source_block_ids"]),
            }
            return
    raise RevisionError(
        "ITEM_LENGTH_UNIT_REQUIRED",
        "缺少可核对的长度单位。请对照原图修订并写明支持的单位；无法确认时保留待复核。",
    )


def apply_item_patch(payload, body):
    result, task = payload["result"], payload["task"]
    frame = _frame(task)
    if not frame or (result.get("engineering_review") or {}).get("version") != REVIEW_VERSION:
        raise RevisionError("ITEM_REVIEW_UNAVAILABLE", "该历史或演示任务不能作工程条目确认，请以真实识别模式重新载入原图。", 422)
    items = result["engineering_items"]
    action = body["action"]
    reason = body["reason"].strip()
    item = next((it for it in items if it["item_id"] == body.get("item_id")), None)
    if action != "add" and item is None:
        raise RevisionError("ITEM_NOT_FOUND", "找不到工程条目。", 404)
    before = deepcopy(item)
    if action == "reopen":
        item.pop("item_review", None)
        item["review_status"] = "needs_review"
    elif action == "reject":
        item["item_review"] = {"reason": reason, "action": action, "value_origin": "manual"}
        item["review_status"] = "not_applicable"
    else:
        if action == "confirm":
            # 确认的是原候选。已经录入的人工修订不能靠一次确认静默退回 OCR 值。
            previous = item.get("item_review") or {}
            if item.get("value_origin") == "manual" or previous.get("action") in {"correct", "add"}:
                raise RevisionError("ITEM_CORRECTION_REQUIRED", "请保存完整的人工修订文本，不能切回原 OCR 值。")
            if item.get("evidence_origin") == "scan_tile":
                raise RevisionError("SCAN_EVIDENCE_TRANSCRIPTION_REQUIRED", "扫描补读不能原样确认，请在原图框选后复录完整尺寸。")
            if (
                not item.get("raw_text") or item.get("quantity") == 0 or
                _BLOCKING.intersection(item.get("review_flags", [])) or item.get("callout_conflict")
                or item.get("incomplete_tail") or not _all_values_finite(item)
            ):
                raise RevisionError("ITEM_CORRECTION_REQUIRED", "候选残缺或冲突，不能原样确认。请核对原图再修订。")
            explicit_value = None
            if item.get("type") in _SUPPORTED_ITEM_TYPES:
                explicit_value = _expression(item["raw_text"])
            elif item.get("type") != "tolerance" or not item.get("tolerance"):
                raise RevisionError("UNSUPPORTED_ITEM_EXPRESSION", "该条目无法完整确认，请核对原图和支持的标注类型。")
            value = _pick_value(item)
            _require_length_unit(value, explicit_value=explicit_value, result=result)
        else:
            value = _expression(body["expression"])
            _require_length_unit(value)
        anchor = _make_anchor(item, body, payload.get("blocks", []), frame)
        key = item["item_id"] if item else "M-" + uuid4().hex
        _guard_duplicate(key, value, anchor, items)
        if item is None:
            item = {
                "item_id": key, "type": value["type"], "raw_text": "", "value": None,
                "value_origin": "manual", "source_block_ids": [], "ocr_confidence": None,
                "location": {"status": "manual", "block_ids": []}, "review_flags": [],
            }
            items.append(item)
        item["item_review"] = {
            "action": action, "reason": reason, "confirmed_value": value, "evidence": anchor,
            "value_origin": "ocr" if action == "confirm" else "manual",
        }
        item["review_status"] = "confirmed"
    return before, deepcopy(item)
