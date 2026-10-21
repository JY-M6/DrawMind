"""结果契约 v1 的机检用例。

标准库实现，pytest 会收集；随 CI 一起跑，保证四类样例不会在后续修改中走形。
约定文档见 docs/contracts/结果契约_v1.md。
"""
from __future__ import annotations

import json
from pathlib import Path

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "contract"

STATUS = {"created", "recognizing", "parsing", "completed", "failed"}
REVIEW_STATUS = {"unreviewed", "needs_review", "confirmed", "not_applicable"}
SEVERITY = {"failed", "needs_review", "info"}
VALUE_ORIGIN = {"ocr", "manual"}
UNIT_SOURCE = {"explicit", "global_convention", "unknown", "not_applicable"}
EVIDENCE_TYPE = {"ocr_block", "manual", "unresolved", "none"}
MODE = {"live", "replay", "demo"}


def load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def assert_quad(polygon: object) -> None:
    assert isinstance(polygon, list), "polygon 必须是数组"
    assert len(polygon) == 4, "polygon 必须是 4 个点"
    for point in polygon:
        assert set(point) == {"x", "y"}, "每个点只能是 {x, y}"
        assert isinstance(point["x"], (int, float)), "x 必须是数字"
        assert isinstance(point["y"], (int, float)), "y 必须是数字"


def assert_result_shape(doc: dict) -> None:
    for key in ("task", "image", "blocks", "fields", "issues"):
        assert key in doc, f"缺少 {key}"

    task = doc["task"]
    for key in ("task_id", "status", "provider", "mode", "schema_version",
                "rule_version", "result_version", "image_width", "image_height"):
        assert key in task, f"task 缺少 {key}"
    assert task["status"] in STATUS
    assert task["mode"] in MODE
    assert isinstance(task["result_version"], int) and task["result_version"] >= 1
    assert isinstance(task["schema_version"], str) and task["schema_version"]
    assert isinstance(task["rule_version"], str) and task["rule_version"]
    assert task["image_width"] > 0 and task["image_height"] > 0

    width, height = task["image_width"], task["image_height"]
    block_ids = set()
    for block in doc["blocks"]:
        for key in ("block_id", "text_raw", "text_normalized", "polygon", "confidence"):
            assert key in block, f"block 缺少 {key}"
        assert block["block_id"] not in block_ids, "block_id 必须唯一"
        block_ids.add(block["block_id"])
        assert_quad(block["polygon"])
        for point in block["polygon"]:
            assert 0 <= point["x"] <= width, "polygon 的 x 超出原图范围"
            assert 0 <= point["y"] <= height, "polygon 的 y 超出原图范围"
        if block["confidence"] is not None:
            assert 0.0 <= float(block["confidence"]) <= 1.0, "confidence 必须在 0~1"

    field_ids = set()
    for field in doc["fields"]:
        for key in ("field_id", "type", "raw_text", "value", "source_block_ids",
                    "review_status", "value_origin", "unit_source", "evidence_type"):
            assert key in field, f"field 缺少 {key}"
        assert field["field_id"] not in field_ids, "field_id 必须唯一"
        field_ids.add(field["field_id"])
        assert field["review_status"] in REVIEW_STATUS
        assert field["value_origin"] in VALUE_ORIGIN
        assert field["unit_source"] in UNIT_SOURCE
        assert field["evidence_type"] in EVIDENCE_TYPE
        assert isinstance(field["source_block_ids"], list)
        unknown = set(field["source_block_ids"]) - block_ids
        assert not unknown, f"字段引用了不存在的文字块：{sorted(unknown)}"
        if field.get("ocr_confidence") is not None:
            assert 0.0 <= float(field["ocr_confidence"]) <= 1.0

    for issue in doc["issues"]:
        for key in ("issue_id", "rule_id", "severity", "source_block_ids", "message"):
            assert key in issue, f"issue 缺少 {key}"
        assert issue["severity"] in SEVERITY
        unknown = set(issue["source_block_ids"]) - block_ids
        assert not unknown, f"校核项引用了不存在的文字块：{sorted(unknown)}"
        if issue.get("field_id"):
            assert issue["field_id"] in field_ids, "校核项引用了不存在的字段"


def test_normal_result_shape():
    doc = load("normal.json")
    assert_result_shape(doc)
    assert doc["task"]["status"] == "completed"
    assert doc["task"]["mode"] == "live"
    assert doc["fields"][0]["source_block_ids"] == ["b001", "b002"]


def test_needs_review_shape():
    doc = load("needs_review.json")
    assert_result_shape(doc)
    low = [b for b in doc["blocks"] if b["confidence"] is None]
    assert low, "待复核样例必须包含一个 confidence 为 null 的文字块"
    assert any(f["review_status"] == "needs_review" for f in doc["fields"])
    assert any(i["rule_id"] == "R-CONF-MISSING" for i in doc["issues"])


def test_failed_shape():
    doc = load("failed.json")
    assert doc["http_status"] == 502
    assert doc["task"]["status"] == "failed"
    assert doc["task"]["retryable"] is True
    assert doc["task"]["message"], "失败必须带中文 message"
    assert doc["task"]["error_code"], "失败必须带 error_code"
    assert doc["blocks"] == [] and doc["fields"] == []


def test_conflict_shape():
    doc = load("conflict.json")
    assert doc["http_status"] == 409
    assert doc["error_code"] == "VERSION_CONFLICT"
    assert isinstance(doc["attempted_result_version"], int)
    assert isinstance(doc["current_result_version"], int)
    assert doc["current_result_version"] > doc["attempted_result_version"]


def test_versions_are_distinct_concepts():
    """schema/rule/result 三类版本必须同时存在且语义不同，不能只留一个。"""
    task = load("normal.json")["task"]
    assert task["schema_version"] != task["rule_version"]
    assert isinstance(task["result_version"], int)
    assert task["attempt_id"], "必须记录 attempt_id 以区分重试"


def test_all_fixtures_are_valid_json():
    for name in ("normal.json", "needs_review.json", "failed.json", "conflict.json"):
        assert isinstance(load(name), dict)