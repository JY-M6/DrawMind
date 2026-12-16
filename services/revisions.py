"""人工复核只修改当前值，保留OCR原值与原始来源。"""

from copy import deepcopy
from datetime import datetime, timezone
from uuid import uuid4

from services.extractor import FIELD_TYPE_LABELS
from services.item_review import apply_item_patch, initialize_item_review, refresh_item_review
from services.ocr_provider import _location_polygon
from services.task_store import RevisionError
from services.validator import compute_completeness, validate_result


def prepare_task(payload, *, enable_item_review=False):
    if payload.get("status") == "failed":
        return payload
    result = payload["result"]
    # 最早的Demo记录只有rows，没有可修订字段；保持只读以兼容旧导出。
    if "fields" not in result:
        return payload
    fields = result["fields"]
    # 缺失基础字段也须有稳定ID，页面才能对它进行补录或声明不适用。
    for field_type, label in FIELD_TYPE_LABELS.items():
        if not any(field["type"] == field_type for field in fields):
            fields.append({
                "field_id": f"F{len(fields) + 1:02d}", "type": field_type, "type_label": label,
                "value": None, "raw_text": "", "source_block_ids": [], "ocr_confidence": None,
                "value_origin": "ocr", "review_status": "needs_review", "region_id": None,
            })
    for field in fields:
        field.setdefault("original_value", deepcopy(field["value"]))
        field.setdefault("original_source_block_ids", list(field["source_block_ids"]))
        field.setdefault("evidence_type", "ocr_block" if field["source_block_ids"] else "unresolved")
    task = payload.setdefault("task", {"task_id": payload["job_id"]})
    task.setdefault("provider", payload["provider"])
    task.setdefault("mode", {"demo": "demo", "rapidocr-ppocrv4": "local"}.get(task["provider"], "live"))
    task.update({
        "result_version": 1, "attempt_id": payload["job_id"],
        "schema_version": result["schema_version"], "rule_version": result["rule_version"],
    })
    payload["status"] = "completed"
    payload["result_version"] = 1
    if enable_item_review and "engineering_review" not in result:
        initialize_item_review(payload)
    return expose_result(payload)


def expose_result(payload):
    # 保留旧result，同时给C提供同一快照的顶层结构；不维护两套独立字段。
    for key in ("fields", "issues", "completeness", "engineering_items",
                "engineering_review", "confirmed_engineering_items"):
        if key in payload["result"]:
            payload[key] = payload["result"][key]
    return payload


def validate_patch(body):
    allowed = {"result_version", "field_id", "review_status", "value", "value_origin", "reason", "manual_region"}
    if not isinstance(body, dict) or set(body) - allowed:
        raise RevisionError("INVALID_PATCH", "请求必须为JSON对象，且只能包含约定的修订字段。")
    version = body.get("result_version")
    if type(version) is not int or not 1 <= version < 2**31:
        raise RevisionError("INVALID_VERSION", "result_version必须为正整数。")
    reason = body.get("reason")
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 1000:
        raise RevisionError("INVALID_REASON", "请提供不超过1000字的修订原因。")
    if "manual_region" in body:
        if set(body) - {"result_version", "reason", "manual_region"}:
            raise RevisionError("INVALID_PATCH", "框选区域与字段修订须分别提交。")
        return
    if not isinstance(body.get("field_id"), str) or not body["field_id"]:
        raise RevisionError("INVALID_FIELD", "请提供field_id。")
    status = body.get("review_status")
    if not isinstance(status, str) or status not in {"confirmed", "needs_review", "unreviewed", "not_applicable"}:
        raise RevisionError("INVALID_STATUS", "review_status不在支持范围内。")
    if "value" in body and (not isinstance(body["value"], str) or not body["value"].strip() or len(body["value"]) > 4096):
        raise RevisionError("INVALID_VALUE", "人工值须为1至4096字的非空文本。")
    if body.get("value_origin", "manual") != "manual":
        raise RevisionError("INVALID_ORIGIN", "客户端不能将人工修订伪装为OCR结果。")
    if body["review_status"] == "not_applicable" and "value" in body:
        raise RevisionError("INVALID_PATCH", "不适用与填写新值不能同时提交。")


def _record_region(payload, region):
    if not isinstance(region, dict) or set(region) - {"polygon", "image_width", "image_height", "note"}:
        raise RevisionError("INVALID_REGION", "人工区域结构无效。")
    task = payload["task"]
    if (type(region.get("image_width")) is not int or type(region.get("image_height")) is not int
            or region["image_width"] != task.get("image_width")
            or region["image_height"] != task.get("image_height")):
        raise RevisionError("INVALID_REGION", "人工区域尺寸必须与任务原图一致。")
    polygon = _location_polygon(region.get("polygon"))
    if not polygon or any(not (0 <= p["x"] <= region["image_width"] and 0 <= p["y"] <= region["image_height"]) for p in polygon):
        raise RevisionError("INVALID_REGION", "人工区域必须为原图范围内的有效四点。")
    note = region.get("note", "")
    if not isinstance(note, str) or len(note) > 1000:
        raise RevisionError("INVALID_REGION", "区域备注须为不超过1000字的文本。")
    saved = {"region_id": uuid4().hex, "polygon": polygon, "coordinate_space": "original_pixels",
             "image_width": region["image_width"], "image_height": region["image_height"],
             "note": note, "status": "recorded_not_processed"}
    payload.setdefault("manual_regions", []).append(saved)
    return saved


def _refresh_legacy(result, field_type):
    active = [f for f in result["fields"] if f["review_status"] != "not_applicable" and f.get("value")]
    if field_type in {"part_number", "drawing_number"}:
        result["part_numbers"] = list(dict.fromkeys(f["value"] for f in active if f["type"] in {"part_number", "drawing_number"}))
        row_label, value = "零件号", "；".join(result["part_numbers"])
    elif field_type == "material":
        result["materials"] = list(dict.fromkeys(f["value"] for f in active if f["type"] == "material"))
        row_label, value = "材料", "；".join(result["materials"])
    elif field_type == "title":
        result["title"] = next((f["value"] for f in active if f["type"] == "title"), "")
        row_label, value = "标题", result["title"]
    else:
        return
    for row in result["rows"]:
        if row["field"] == row_label:
            row["value"] = value or "未识别"


def apply_patch(payload, body):
    result = payload["result"]
    before = None
    if "manual_region" in body:
        changed = _record_region(payload, body["manual_region"])
    else:
        field = next((f for f in result["fields"] if f["field_id"] == body["field_id"]), None)
        if field is None:
            raise RevisionError("FIELD_NOT_FOUND", "找不到可修订的基础字段。", 404)
        before = deepcopy(field)
        if "value" in body:
            field.update(value=body["value"].strip(), value_origin="manual", evidence_type="manual", source_block_ids=[])
        if body["review_status"] == "not_applicable":
            field.update(value_origin="manual", evidence_type="manual", source_block_ids=[])
        if body["review_status"] == "confirmed" and not field.get("value"):
            raise RevisionError("EMPTY_FIELD", "空字段不能直接确认，请先补录或声明不适用。")
        field["review_status"] = body["review_status"]
        field["review_reason"] = body["reason"].strip()
        _refresh_legacy(result, field["type"])
        changed = deepcopy(field)
    result["issues"] = validate_result(result)
    result["completeness"] = compute_completeness(result["fields"])
    payload.setdefault("review_history", []).append({
        "result_version": payload["task"]["result_version"] + 1,
        "reason": body["reason"].strip(), "created_at": datetime.now(timezone.utc).isoformat(),
        "before": before, "after": changed,
    })
    return expose_result(payload)



def apply_engineering_patch(payload, body):
    before, after = apply_item_patch(payload, body)
    refresh_item_review(payload)
    payload.setdefault("review_history", []).append({
        "result_version": payload["task"]["result_version"] + 1,
        "reason": body["reason"].strip(), "created_at": datetime.now(timezone.utc).isoformat(),
        "target": "engineering_item", "action": body["action"], "before": before, "after": after,
    })
    return expose_result(payload)
