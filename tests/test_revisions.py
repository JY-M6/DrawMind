"""人工修订的持久化、并发、历史与边界验收，不调用真实云服务。"""

import io
import json
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from openpyxl import load_workbook
from werkzeug.serving import make_server

from app import app
from services.task_store import load_snapshot
from test_app import SAMPLE_PNG, isolate_app


def create_task(text="图纸名称：支架\n材料：Q235\n图号：DWG-001"):
    response = app.test_client().post("/api/recognize", data={
        "file": (io.BytesIO(SAMPLE_PNG), "drawing.png"), "demo_text": text,
    })
    assert response.status_code == 200
    return response.get_json()


def field_of(payload, kind="material"):
    return next(field for field in payload["fields"] if field["type"] == kind)


def patch(payload, **changes):
    body = {"result_version": payload["result_version"], "field_id": field_of(payload)["field_id"],
            "review_status": "confirmed", "reason": "对照原图复核"}
    body.update(changes)
    return app.test_client().patch(f"/api/tasks/{payload['job_id']}/fields", json=body)


def test_revision_keeps_original_and_history_and_updates_legacy():
    original = create_task()
    task_id = original["job_id"]
    original_json = (app.config["OUTPUT_FOLDER"] / f"{task_id}.json").read_bytes()
    response = patch(original, value="45钢", value_origin="manual")
    assert response.status_code == 200
    updated = response.get_json()
    assert updated["result_version"] == updated["task"]["result_version"] == 2
    field = field_of(updated)
    assert field["original_value"] == "Q235"
    assert field["value"] == "45钢" and field["raw_text"] == field_of(original)["raw_text"]
    assert field["original_source_block_ids"] == field_of(original)["source_block_ids"]
    assert field["source_block_ids"] == [] and field["evidence_type"] == "manual"
    assert updated["blocks"] == original["blocks"]
    assert updated["result"]["raw_text"] == original["result"]["raw_text"]
    assert updated["result"]["materials"] == ["45钢"]
    assert next(row["value"] for row in updated["result"]["rows"] if row["field"] == "材料") == "45钢"
    assert updated["review_history"][0]["before"]["value"] == "Q235"
    # 初始JSON保持原样，重开连接后仍可读取最新和历史快照。
    assert (app.config["OUTPUT_FOLDER"] / f"{task_id}.json").read_bytes() == original_json
    assert load_snapshot(app.config["OUTPUT_FOLDER"], task_id)["result_version"] == 2
    assert app.test_client().get(f"/api/tasks/{task_id}?result_version=1").get_json() == original
    assert app.test_client().get(f"/api/tasks/{task_id}").get_json() == updated
    completed = subprocess.run(
        [sys.executable, "-X", "utf8", "-c",
         "import sys,json; from services.task_store import load_snapshot; "
         "print(json.dumps(load_snapshot(sys.argv[1],sys.argv[2])))",
         str(app.config["OUTPUT_FOLDER"]), task_id],
        capture_output=True, text=True, encoding="utf-8", timeout=10,
    )
    assert completed.returncode == 0, completed.stderr
    assert json.loads(completed.stdout) == updated


def test_stale_version_rejected_without_overwrite():
    original = create_task()
    assert patch(original, value="45钢").status_code == 200
    conflict = patch(original, value="铝合金")
    assert conflict.status_code == 409
    assert conflict.get_json()["error_code"] == "VERSION_CONFLICT"
    assert conflict.get_json()["current_result_version"] == 2
    saved = app.test_client().get(f"/api/tasks/{original['job_id']}").get_json()
    assert field_of(saved)["value"] == "45钢"
    assert len(saved["review_history"]) == 1


def test_simultaneous_edits_only_one_succeeds():
    original = create_task()
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda value: patch(original, value=value), ["45钢", "铝合金"]))
    assert sorted(response.status_code for response in responses) == [200, 409]
    saved = load_snapshot(app.config["OUTPUT_FOLDER"], original["job_id"])
    assert saved["result_version"] == 2 and len(saved["review_history"]) == 1


def test_missing_field_can_be_filled_and_completeness_recomputed():
    original = create_task("图纸名称：支架")
    assert original["completeness"]["numerator"] == 1
    response = patch(original, value="Q235", value_origin="manual")
    assert response.status_code == 200
    updated = response.get_json()
    assert updated["completeness"]["numerator"] == 2
    assert not any(issue["rule_id"] == "required_field_missing" and "material" in issue["message"] for issue in updated["issues"])


def test_not_applicable_excluded_from_denominator_and_restorable():
    original = create_task("图纸名称：支架")
    response = patch(original, review_status="not_applicable", value_origin="manual")
    assert response.status_code == 200
    updated = response.get_json()
    assert updated["completeness"]["denominator"] == 2
    assert "material" not in updated["completeness"]["applicable_fields"]
    restored = patch(updated, value="Q235").get_json()
    assert restored["completeness"]["denominator"] == 3
    assert restored["completeness"]["numerator"] == 2


@pytest.mark.parametrize("change", [
    {"result_version": True}, {"result_version": "1"}, {"result_version": 0},
    {"reason": ""}, {"reason": []}, {"raw_text": "篡改"},
    {"review_status": "fake"}, {"value": None}, {"value": []}, {"value": " "},
    {"value": "x" * 4097}, {"value_origin": "ocr"}, {"review_status": "not_applicable", "value": "45钢"},
])
def test_invalid_patch_has_no_new_version(change):
    original = create_task()
    assert patch(original, **change).status_code == 400
    assert load_snapshot(app.config["OUTPUT_FOLDER"], original["job_id"])["result_version"] == 1


@pytest.mark.parametrize("status", [[], {}, None, 1])
def test_non_string_review_status_returns_json_without_new_version(status):
    original = create_task()
    response = patch(original, review_status=status)
    assert response.status_code == 400
    assert response.is_json
    assert response.get_json() == {
        "error_code": "INVALID_STATUS",
        "message": "review_status不在支持范围内。",
        "error": "review_status不在支持范围内。",
    }
    assert load_snapshot(app.config["OUTPUT_FOLDER"], original["job_id"]) == original
    assert load_snapshot(app.config["OUTPUT_FOLDER"], original["job_id"], 2) is None


def test_unknown_field_empty_confirmation_and_missing_task():
    original = create_task("图纸名称：支架")
    assert patch(original).get_json()["error_code"] == "EMPTY_FIELD"
    assert patch(original, field_id="not-a-field").status_code == 404
    assert app.test_client().patch("/api/tasks/../../escape/fields", json={}).status_code == 404
    assert app.test_client().get("/api/tasks/invalid").status_code == 400
    assert app.test_client().get("/api/tasks/" + "0" * 32).status_code == 404
    assert app.test_client().get(f"/api/tasks/{original['job_id']}?result_version=99").status_code == 404


@pytest.mark.parametrize("region", [
    {"polygon": [[1, 1], [7, 1], [7, 7], [1, 7]], "image_width": 8, "image_height": 8},
    {"polygon": [[1, 1], [9, 1], [9, 7], [1, 7]], "image_width": 8, "image_height": 8},
    {"polygon": [[1, 1]] * 4, "image_width": 8, "image_height": 8},
    {"polygon": [[1, 1], [7, 1], [7, 7], [1, 7]], "image_width": 80, "image_height": 8},
])
def test_manual_region_is_recorded_without_claiming_reparse(region):
    original = create_task()
    response = app.test_client().patch(f"/api/tasks/{original['job_id']}/fields", json={
        "result_version": 1, "manual_region": region, "reason": "人工指定区域，待算法再解析",
    })
    if region["image_width"] == 8 and region["polygon"][1] == [7, 1]:
        assert response.status_code == 200
        assert response.get_json()["manual_regions"][0]["status"] == "recorded_not_processed"
        assert response.get_json()["result_version"] == 2
    else:
        assert response.status_code == 400
        assert load_snapshot(app.config["OUTPUT_FOLDER"], original["job_id"])["result_version"] == 1


def test_failed_and_legacy_task_behaviour():
    original = create_task()
    task_id = original["job_id"]
    # 删除测试专属数据库以模拟仅有旧JSON的历史任务，首次修订须原子补存v1。
    (app.config["OUTPUT_FOLDER"] / "tasks.sqlite3").unlink()
    legacy = json.loads((app.config["OUTPUT_FOLDER"] / f"{task_id}.json").read_text(encoding="utf-8"))
    legacy.pop("task")
    (app.config["OUTPUT_FOLDER"] / f"{task_id}.json").write_text(json.dumps(legacy), encoding="utf-8")
    assert patch(original, value="45钢").status_code == 200
    assert load_snapshot(app.config["OUTPUT_FOLDER"], task_id, 1)["result_version"] == 1
    failure_id = "f" * 32
    (app.config["OUTPUT_FOLDER"] / f"{failure_id}.json").write_text(json.dumps({"job_id": failure_id, "status": "failed"}), encoding="utf-8")
    response = app.test_client().patch(f"/api/tasks/{failure_id}/fields", json={
        "result_version": 1, "field_id": "F01", "review_status": "confirmed", "reason": "核验",
    })
    assert response.status_code == 409 and response.get_json()["error_code"] == "JOB_FAILED"


def test_c_review_functions_use_real_http():
    original = create_task()
    server = make_server("127.0.0.1", 0, app)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        completed = subprocess.run(
            ["node", str(Path(__file__).parent / "browser/review-http.cjs")],
            input=json.dumps({"payload": original, "origin": f"http://127.0.0.1:{server.server_port}"}),
            text=True, encoding="utf-8", capture_output=True, timeout=20,
        )
        assert completed.returncode == 0, completed.stdout + completed.stderr
        assert len(json.loads(completed.stdout)["requests"]) == 3
        saved = load_snapshot(app.config["OUTPUT_FOLDER"], original["job_id"])
        assert saved["result_version"] == 3
        assert field_of(saved)["value"] == "45钢"
        assert saved["manual_regions"][0]["status"] == "recorded_not_processed"
    finally:
        server.shutdown()
        worker.join(timeout=5)
        server.server_close()


@pytest.mark.parametrize("version", ["0", "-1", "x", "１", "9" * 20])
def test_invalid_historical_version(version):
    original = create_task()
    response = app.test_client().get(f"/api/tasks/{original['job_id']}", query_string={"result_version": version})
    assert response.status_code == 400


def test_not_applicable_only_excludes_type_if_all_candidates_excluded():
    original = create_task("图纸名称：支架\n材料：Q235\n材料：45钢")
    updated = patch(original, review_status="not_applicable").get_json()
    assert updated["completeness"]["denominator"] == 3
    assert "material" in updated["completeness"]["recognized_fields"]
    assert updated["result"]["materials"] == ["45钢"]


def test_export_uses_selected_snapshot_and_returns_version():
    original = create_task()
    assert patch(original, value="45钢").status_code == 200
    for version, material in [(1, "Q235"), (2, "45钢")]:
        response = app.test_client().get(f"/api/export/{original['job_id']}?result_version={version}")
        assert response.status_code == 200
        assert response.headers["X-Result-Version"] == str(version)
        workbook = load_workbook(io.BytesIO(response.data))
        sheet = workbook["结构化结果"]
        column = next(cell.column for cell in sheet[1] if cell.value == "材料")
        assert sheet.cell(2, column).value == material
        workbook.close()
    assert app.test_client().get(f"/api/export/{original['job_id']}?result_version=99").status_code == 404
    assert app.test_client().get(f"/api/export/{original['job_id']}?result_version=bad").status_code == 400


def test_early_demo_without_structured_fields_is_read_only():
    task_id = "e" * 32
    old = {"job_id": task_id, "provider": "demo", "result": {"rows": []}, "blocks": []}
    app.config["OUTPUT_FOLDER"].mkdir(parents=True)
    (app.config["OUTPUT_FOLDER"] / f"{task_id}.json").write_text(json.dumps(old), encoding="utf-8")
    assert app.test_client().get(f"/api/tasks/{task_id}").get_json() == old
    response = app.test_client().patch(f"/api/tasks/{task_id}/fields", json={
        "result_version": 1, "field_id": "F01", "review_status": "confirmed", "reason": "核验",
    })
    assert response.status_code == 409
    assert response.get_json()["error_code"] == "TASK_REPROCESS_REQUIRED"


def test_manual_text_is_not_exported_as_formula():
    original = create_task()
    assert patch(original, value="=1+1").status_code == 200
    response = app.test_client().get(f"/api/export/{original['job_id']}?result_version=2")
    workbook = load_workbook(io.BytesIO(response.data), data_only=False)
    sheet = workbook["结构化结果"]
    column = next(cell.column for cell in sheet[1] if cell.value == "材料")
    assert sheet.cell(2, column).value == "=1+1"
    assert sheet.cell(2, column).data_type == "s"
    workbook.close()
