"""逐表核对版本、人工来源、证据与原始OCR，不依赖云服务。"""
import io
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

from openpyxl import load_workbook

from app import app
import app as app_module
from services.ocr_provider import _parse_ocr_payload
from test_app import SAMPLE_PNG
from test_app import isolate_app
from test_revisions import create_task, field_of, patch


def rows(sheet):
    values = list(sheet.values)
    return [dict(zip(values[0], row)) for row in values[1:]]


def test_all_sheets_are_from_selected_version():
    original = create_task()
    updated = patch(original, value="45钢", value_origin="manual").get_json()
    expected_sheets = {"结构化结果", "字段明细", "OCR原文", "字段复核", "校核问题",
                       "OCR证据", "工程条目", "复核记录", "人工区域", "任务信息"}
    for version, payload in [(1, original), (2, updated)]:
        response = app.test_client().get(f"/api/export/{original['job_id']}?result_version={version}")
        assert response.status_code == 200
        workbook = load_workbook(io.BytesIO(response.data))
        assert set(workbook.sheetnames) == expected_sheets
        for sheet in workbook:
            assert sheet.freeze_panes == "A2" and sheet.auto_filter.ref
            for row in rows(sheet):
                assert row["任务编号"] == original["job_id"]
                assert row["结果版本"] == version
                assert row["结构版本"] == payload["task"]["schema_version"]
                assert row["规则版本"] == payload["task"]["rule_version"]
                assert row["运行模式"] == "demo"
        exported = next(row for row in rows(workbook["字段复核"]) if row["字段类型"] == "material")
        field = field_of(payload)
        assert exported["当前值"] == field["value"]
        assert exported["OCR原值"] == "Q235"
        assert exported["OCR原文"] == field_of(original)["raw_text"]
        assert exported["当前值来源"] == field["value_origin"]
        assert json.loads(exported["当前来源块"]) == field["source_block_ids"]
        assert len([row for row in rows(workbook["复核记录"]) if row["修订至版本"]]) == version - 1
        assert [row["文本"] for row in rows(workbook["OCR原文"])] == original["result"]["lines"]
        workbook.close()


def test_issues_and_blocks_match_response_with_missing_confidence():
    original = create_task("图纸名称：支架")
    response = app.test_client().get(f"/api/export/{original['job_id']}?result_version=1")
    workbook = load_workbook(io.BytesIO(response.data))
    assert {row["问题ID"] for row in rows(workbook["校核问题"])} == {i["issue_id"] for i in original["issues"]}
    fields = {row["字段ID"]: row for row in rows(workbook["字段复核"])}
    for field in original["fields"]:
        assert fields[field["field_id"]]["OCR置信度"] == field["ocr_confidence"]
    blocks = rows(workbook["OCR证据"])
    assert len(blocks) == len(original["blocks"])
    for exported, block in zip(blocks, original["blocks"]):
        assert exported["块ID"] == block["block_id"]
        assert exported["OCR原文"] == block["text_raw"]
        assert exported["真实四点"] == block["polygon"] is None
    workbook.close()


def test_region_and_review_content_are_preserved_as_text():
    original = create_task()
    response = app.test_client().patch(f"/api/tasks/{original['job_id']}/fields", json={
        "result_version": 1, "reason": "=1+1", "manual_region": {
            "polygon": [[1, 1], [7, 1], [7, 7], [1, 7]], "image_width": 8,
            "image_height": 8, "note": "=2+2",
        },
    })
    assert response.status_code == 200
    exported = app.test_client().get(f"/api/export/{original['job_id']}?result_version=2")
    workbook = load_workbook(io.BytesIO(exported.data), data_only=False)
    region = rows(workbook["人工区域"])[0]
    assert region["处理状态"] == "recorded_not_processed"
    assert len(json.loads(region["原图四点"])) == 4
    assert region["备注"] == "=2+2"
    history = rows(workbook["复核记录"])[0]
    assert history["原因"] == "=1+1"
    for sheet in workbook:
        assert all(cell.data_type != "f" for row in sheet for cell in row)
    workbook.close()


def test_cloud_quads_and_engineering_objects_are_preserved(monkeypatch):
    raw = {"words_result": [{"words": text, "location": [[1, 1], [7, 1], [7, 7], [1, 7]]}
                            for text in ["材料：Q235", "尺寸：M8×1.25-6H", "尺寸：Ø50 +0.02/-0.01"]]}
    provider = SimpleNamespace(name="huaweicloud-ocr", recognize=lambda **kwargs: _parse_ocr_payload(raw))
    monkeypatch.setattr(app_module, "build_ocr_provider", lambda config: provider)
    response = app.test_client().post("/api/recognize", data={"file": (io.BytesIO(SAMPLE_PNG), "sample.png")})
    assert response.status_code == 200
    payload = response.get_json()
    exported = app.test_client().get(f"/api/export/{payload['job_id']}?result_version=1")
    workbook = load_workbook(io.BytesIO(exported.data))
    for block, row in zip(payload["blocks"], rows(workbook["OCR证据"])):
        assert json.loads(row["真实四点"]) == block["polygon"]
        assert row["OCR置信度"] is None
        assert row["运行模式"] == "live"
    items = payload["result"]["engineering_items"]
    assert items
    for item, row in zip(items, rows(workbook["工程条目"])):
        for label, key in [("公差", "tolerance"), ("螺纹", "thread"), ("来源块", "source_block_ids")]:
            value = json.loads(row[label]) if row[label] is not None else None
            assert value == item.get(key)
    workbook.close()


def test_page_download_handler_binds_displayed_version():
    result = subprocess.run(["node", str(Path(__file__).parent / "browser/export-version.cjs")],
                            capture_output=True, text=True, encoding="utf-8", timeout=10)
    assert result.returncode == 0, result.stdout + result.stderr
