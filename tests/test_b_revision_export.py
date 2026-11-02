"""B新规则经Flask接口、A修订快照与Excel消费的回归；提供方为离线模拟。"""
import io
import json
from types import SimpleNamespace

import pytest
from PIL import Image
from openpyxl import load_workbook

import app as app_module
from app import app
from services.ocr_provider import _parse_ocr_payload
from test_app import isolate_app


def upload(monkeypatch, expression):
    entries = []
    for text, x, y in [(expression, 100, 100), ("图纸名称：支架", 700, 800), ("材料：Q235", 700, 850)]:
        entries.append({"words": text, "location": [[x, y], [x+180, y], [x+180, y+20], [x, y+20]], "confidence": 0.99})
    raw = {"words_result": entries}
    provider = SimpleNamespace(name="huaweicloud-ocr", recognize=lambda **kwargs: _parse_ocr_payload(raw))
    monkeypatch.setattr(app_module, "build_ocr_provider", lambda config: provider)
    image = io.BytesIO()
    Image.new("RGB", (1000, 1000), "white").save(image, format="PNG")
    image.seek(0)
    response = app.test_client().post("/api/recognize", data={"file": (image, "drawing.png")})
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["result"]["region_meta"]["basis"] == "image_canvas"
    return payload


@pytest.mark.parametrize("expression,rule,severity", [
    ("M10×3", "thread_pitch_suspected", "needs_review"),
    ("Ra150", "roughness_out_of_range", "needs_review"),
    ("Ra2.5", "roughness_not_preferred", "info"),
    ("Ø50±0", "tolerance_zero", "needs_review"),
])
def test_mechanical_issue_survives_material_revision_and_export(monkeypatch, expression, rule, severity):
    original = upload(monkeypatch, expression)
    issue = next(i for i in original["issues"] if i["rule_id"] == rule)
    assert issue["severity"] == severity
    ids = {b["block_id"] for b in original["blocks"]}
    items = original["result"]["engineering_items"]
    assert items and all(set(item["source_block_ids"]) <= ids for item in items)
    assert issue["item_id"] in {item["item_id"] for item in items}
    material = next(f for f in original["fields"] if f["type"] == "material")
    response = app.test_client().patch(f"/api/tasks/{original['job_id']}/fields", json={
        "result_version": 1, "field_id": material["field_id"], "value": "45钢",
        "value_origin": "manual", "review_status": "confirmed", "reason": "B规则整合验收",
    })
    assert response.status_code == 200
    updated = response.get_json()
    assert updated["result"]["engineering_items"] == items
    for key in ("regions", "region_meta", "tolerance_pairs"):
        assert updated["result"][key] == original["result"][key]
    for version, payload in [(1, original), (2, updated)]:
        issue = next(i for i in payload["issues"] if i["rule_id"] == rule)
        assert issue["severity"] == severity
        response = app.test_client().get(f"/api/export/{original['job_id']}?result_version={version}")
        assert response.status_code == 200
        book = load_workbook(io.BytesIO(response.data))
        values = list(book["校核问题"].values)
        rows = [dict(zip(values[0], row)) for row in values[1:]]
        exported = next(row for row in rows if row["规则ID"] == rule)
        assert exported["严重程度"] == severity and exported["结果版本"] == version
        assert exported["工程条目ID"] == issue["item_id"]
        values = list(book["工程条目"].values)
        rows = [dict(zip(values[0], row)) for row in values[1:]]
        for item in items:
            row = next(row for row in rows if row["条目ID"] == item["item_id"])
            assert json.loads(row["来源块"]) == item["source_block_ids"]
        book.close()


@pytest.mark.parametrize("expression", ["M10×1.5", "M10×1.25", "Ra3.2", "Ø50 H7"])
def test_valid_mechanical_examples_are_not_flagged(monkeypatch, expression):
    payload = upload(monkeypatch, expression)
    unwanted = {"thread_pitch_suspected", "roughness_out_of_range", "fit_code_invalid", "tolerance_zero"}
    assert not unwanted.intersection(issue["rule_id"] for issue in payload["issues"])
