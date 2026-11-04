"""图纸库查询验收：使用隔离快照和真实路由，不调用云服务。"""
import io
from copy import deepcopy

import pytest

from app import app
from services.task_store import create_snapshot
from test_app import SAMPLE_PNG, isolate_app


def snapshot(number, name, material, date="2026-11-02 12:00:00", version=1, status="completed"):
    task_id = f"{number:032x}"
    payload = {"job_id": task_id, "status": status, "result_version": version,
               "task": {"task_id": task_id, "result_version": version, "provider": "demo", "mode": "demo"},
               "result": {"created_at": date, "fields": [
                   {"type": kind, "value": value, "review_status": "confirmed"}
                   for kind, value in (("drawing_number", f"DWG-{number}"), ("title", name), ("material", material))]}}
    create_snapshot(app.config["OUTPUT_FOLDER"], payload)
    return payload


def query(**params):
    response = app.test_client().get("/api/drawings", query_string=params)
    assert response.status_code == 200
    return response.get_json()


def test_empty_database_is_empty_without_creating_storage():
    assert query() == {"items": [], "total": 0, "page": 1, "page_size": 20}
    assert not app.config["OUTPUT_FOLDER"].exists()


def test_combined_filters_case_whitespace_and_literal_symbols():
    snapshot(1, "支架 A_%'", "Q235")
    snapshot(2, "支架 B", "Q235")
    snapshot(3, "支架 A_%'", "45钢")
    result = query(drawing_number=" dwg-1 ", name=" a_%' ", material=" q235 ")
    assert result["total"] == 1 and result["items"][0]["task_id"] == f"{1:032x}"
    assert query(name="' OR 1=1 --")["total"] == 0


def test_stable_pages_order_and_out_of_range():
    snapshot(3, "三", "Q235")
    snapshot(1, "一", "Q235")
    snapshot(2, "二", "Q235", date="2026-11-03 12:00:00")
    ids = [query(page=page, page_size=1)["items"][0]["task_id"] for page in (1, 2, 3)]
    assert ids == [f"{n:032x}" for n in (2, 1, 3)]
    assert query(page=4, page_size=1) == {"items": [], "total": 3, "page": 4, "page_size": 1}


def test_latest_snapshot_only_and_failed_latest_not_falling_back():
    original = snapshot(1, "旧名称", "旧材料")
    updated = deepcopy(original)
    updated["task"]["result_version"] = updated["result_version"] = 2
    updated["result"]["fields"][1]["value"] = "新名称"
    updated["result"]["fields"][2]["value"] = "新材料"
    create_snapshot(app.config["OUTPUT_FOLDER"], updated)
    assert query(name="旧名称")["total"] == query(material="旧材料")["total"] == 0
    assert query(material="新材料")["items"][0]["result_version"] == 2
    updated["task"]["result_version"] = updated["result_version"] = 3
    updated["status"] = "failed"
    create_snapshot(app.config["OUTPUT_FOLDER"], updated)
    assert query()["total"] == 0


def test_missing_and_not_applicable_values_do_not_fall_back_to_legacy():
    payload = snapshot(1, None, "Q235")
    payload["task"]["result_version"] = payload["result_version"] = 2
    payload["result"]["fields"][2]["review_status"] = "not_applicable"
    payload["result"].update({"title": "旧名称", "materials": ["旧材料"]})
    create_snapshot(app.config["OUTPUT_FOLDER"], payload)
    item = query()["items"][0]
    assert item["name"] is None and item["material"] is None
    assert query(material="Q235")["total"] == 0


@pytest.mark.parametrize("params", [{"page": x} for x in ("0", "-1", "1.5", "", "１", "99999999999")]
                         + [{"page_size": x} for x in ("0", "101", "abc", "-1")])
def test_invalid_pagination(params):
    response = app.test_client().get("/api/drawings", query_string=params)
    assert response.status_code == 400
    assert response.get_json()["error_code"] == "INVALID_PAGINATION"


def test_actual_recognition_revision_and_historical_read_keep_same_version():
    client = app.test_client()
    response = client.post("/api/recognize", data={"file": (io.BytesIO(SAMPLE_PNG), "drawing.png"),
                                                "demo_text": "图号：DWG-001\n图纸名称：支架\n材料：Q235"})
    assert response.status_code == 200
    original = response.get_json()
    field = next(field for field in original["fields"] if field["type"] == "material")
    response = client.patch(f"/api/tasks/{original['job_id']}/fields", json={
        "result_version": 1, "field_id": field["field_id"], "review_status": "confirmed",
        "value": "45钢", "value_origin": "manual", "reason": "查询验收复核"})
    assert response.status_code == 200
    item = query(material="45钢")["items"][0]
    assert item["task_id"] == original["job_id"] and item["result_version"] == 2
    assert query(material="Q235")["total"] == 0
    saved = client.get(f"/api/tasks/{item['task_id']}?result_version={item['result_version']}").get_json()
    assert next(field for field in saved["fields"] if field["type"] == "material")["value"] == item["material"]
    assert client.get(f"/api/export/{item['task_id']}?result_version=2").status_code == 200
    assert client.get(f"/api/tasks/{item['task_id']}?result_version=1").get_json() == original
