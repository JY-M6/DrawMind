"""工程复核闭环：真实 Flask 路由、固定 OCR 响应、SQLite 版本及十表 Excel。"""

from io import BytesIO

import pytest
from openpyxl import load_workbook
from PIL import Image

import app as web
from services.engineering import parse_engineering_items
from services.ocr_provider import OCRBlock

WIDTH, HEIGHT = 600, 400


def region(left, top, right, bottom, *, width=WIDTH):
    return {
        "polygon": [{"x": x, "y": y} for x, y in ((left, top), (right, top), (right, bottom), (left, bottom))],
        "image_width": width, "image_height": HEIGHT,
    }


def block(key, text, left, top, width=36, score=0.98):
    return OCRBlock(text, left, top, width, 14, score, key, text)


class FixedOCR:
    include_units = True
    name = "huaweicloud-ocr"

    def recognize(self, **_):
        return [
            block("left", "Ø10", 75, 80),
            block("right", "Ø10", 375, 80),
            block("double", "Ø12 / R4", 100, 150, 72, 0.84),
            block("second", "Ø14", 300, 155),
            block("overlay", "Ø14", 301, 156),
            block("unknown", "Ø8", 0, 0, 0, None),
            block("partial", "Ø21±", 290, 230),
            block("conflicting", "3-Ø15 Cant. 5 pasantes", 140, 250, 150),
            *([block("units", "UNITS: MM", 420, 350, 100)] if self.include_units else []),
        ]


@pytest.fixture
def client(tmp_path, monkeypatch):
    for k, v in {
        "TESTING": True, "HUAWEI_MODE": "demo",
        "UPLOAD_FOLDER": tmp_path / "uploads", "OUTPUT_FOLDER": tmp_path / "outputs",
    }.items():
        monkeypatch.setitem(web.app.config, k, v)
    return web.app.test_client()


def start(client, monkeypatch=None):
    if monkeypatch is not None:
        monkeypatch.setattr(web, "build_ocr_provider", lambda _: FixedOCR())
    image = BytesIO()
    Image.new("RGB", (WIDTH, HEIGHT), "white").save(image, "PNG")
    image.seek(0)
    response = client.post("/api/recognize", data={"file": (image, "review.png")})
    assert response.status_code == 200, response.get_json()
    return response.get_json()


def item_for(doc, key):
    return next(item for item in doc["engineering_items"] if item["source_block_ids"] == [key])


def patch(client, doc, action, item=None, **extra):
    body = {"action": action, "result_version": doc["result_version"], "reason": "对照原图逐项复核", **extra}
    if item is not None:
        body["item_id"] = item["item_id"]
    return client.patch(f"/api/tasks/{doc['job_id']}/engineering-items", json=body)


def ok(response):
    assert response.status_code == 200, response.get_json()
    return response.get_json()


def fail(response, code, status=400):
    assert response.status_code == status, response.get_json()
    assert response.get_json()["error_code"] == code


def workbook(client, doc):
    version = doc["result_version"]
    response = client.get(f"/api/export/{doc['job_id']}?result_version={version}")
    assert response.status_code == 200
    assert response.headers["X-Result-Version"] == str(version)
    book = load_workbook(BytesIO(response.data), read_only=True)
    try:
        assert len(book.sheetnames) == 10
        overview = list(book["结构化结果"].values)
        candidates = list(book["工程条目"].values)
        rowdicts = [dict(zip(candidates[0], row)) for row in candidates[1:] if row[0]]
        history = list(book["复核记录"].values)
        return overview[0][3], overview[1][3], rowdicts, history
    finally:
        book.close()


def test_unchecked_values_are_candidates_and_locations_are_not_guessed(client, monkeypatch):
    doc = start(client, monkeypatch)
    left, right = [item_for(doc, key) for key in ("left", "right")]
    assert left["raw_text"] == right["raw_text"] == "Ø10"
    assert left["location"] == {"status": "located", "block_ids": ["left"]}
    assert right["location"] == {"status": "located", "block_ids": ["right"]}
    shared = [i for i in doc["engineering_items"] if "double" in i["source_block_ids"]]
    assert len(shared) == 2
    for item in [*shared, item_for(doc, "second"), item_for(doc, "overlay")]:
        assert item["review_status"] == "needs_review"
        assert item["location"]["status"] == "ambiguous"
    unknown = item_for(doc, "unknown")
    assert set(unknown["review_flags"]) >= {"confidence_missing", "location_missing"}
    assert "low_confidence" in shared[0]["review_flags"]
    assert doc["result"]["dimensions_role"] == "ocr_candidates"
    assert doc["confirmed_engineering_items"] == doc["result"]["confirmed_engineering_items"] == []
    assert doc["engineering_review"]["pending_count"] == len(doc["engineering_items"])
    assert doc["engineering_review"]["coverage"] == "not_signed_off"
    column, summary, rows, _ = workbook(client, doc)
    assert "仅人工确认" in column and summary is None
    assert {row["原文"] for row in rows} >= {"Ø10", "Ø8"}
    assert all(row["人工确认原文"] is None for row in rows)


def test_same_value_distinct_locations_and_version_pin(client, monkeypatch):
    v1 = start(client, monkeypatch)
    left, right = [item_for(v1, key) for key in ("left", "right")]
    v2 = ok(patch(client, v1, "confirm", left))
    assert v2["result_version"] == 2
    fail(patch(client, v1, "confirm", right), "VERSION_CONFLICT", 409)
    v3 = ok(patch(client, v2, "confirm", right))
    approved = v3["confirmed_engineering_items"]
    assert [it["raw_text"] for it in approved] == ["Ø10", "Ø10"]
    assert [it["evidence"]["block_ids"] for it in approved] == [["left"], ["right"]]
    assert approved[0]["unit_evidence"] == {"kind": "drawing_default", "source_block_ids": ["units"]}
    assert v3["blocks"] == v1["blocks"]
    assert ok(client.get(f"/api/tasks/{v1['job_id']}?result_version=1")) == v1
    assert workbook(client, v1)[1] is None
    assert workbook(client, v2)[1] == "Ø10"
    _, summary, rows, history = workbook(client, v3)
    assert summary == "Ø10；Ø10"
    assert [r["人工确认原文"] for r in rows if r["人工确认原文"]] == ["Ø10", "Ø10"]
    assert [r["target"] for r in v3["review_history"]] == ["engineering_item", "engineering_item"]
    assert {"目标", "动作"}.issubset(history[0])


def test_ambiguous_location_and_duplicate_rejection(client, monkeypatch):
    doc = start(client, monkeypatch)
    first = item_for(doc, "second")
    second = item_for(doc, "overlay")
    fail(patch(client, doc, "confirm", first), "ITEM_REGION_REQUIRED")
    fail(patch(client, doc, "confirm", first, region=region(70, 75, 125, 100)), "ITEM_REGION_MISMATCH")
    fail(patch(client, doc, "confirm", first, region=region(290, 150, 345, 175, width=1)), "INVALID_ITEM_REGION")
    fail(patch(client, doc, "confirm", first, region=region(0, 0, WIDTH, HEIGHT)), "INVALID_ITEM_REGION")
    picked = region(295, 150, 342, 175)
    v2 = ok(patch(client, doc, "confirm", first, region=picked))
    assert v2["confirmed_engineering_items"][0]["evidence"]["kind"] == "manual_region"
    assert v2["confirmed_engineering_items"][0]["evidence"]["polygons"][0] == picked["polygon"]
    fail(patch(client, v2, "confirm", second, region=picked), "DUPLICATE_ITEM_LOCATION")
    v3 = ok(patch(client, v2, "reject", second))
    assert v3["engineering_review"]["excluded_count"] == 1
    assert v3["engineering_review"]["coverage"] == "not_signed_off"
    v4 = ok(patch(client, v3, "reopen", first))
    assert v4["confirmed_engineering_items"] == []
    assert item_for(v4, "second")["review_status"] == "needs_review"
    assert v4["review_history"][-1]["before"]["item_review"]["confirmed_value"]["raw_text"] == "Ø14"


def test_correct_and_add_do_not_overwrite_ocr_or_create_partial_values(client, monkeypatch):
    doc = start(client, monkeypatch)
    conflict, partial = [item_for(doc, key) for key in ("conflicting", "partial")]
    assert conflict["quantity"] is None and "quantity_conflict" in conflict["review_flags"]
    fail(patch(client, doc, "confirm", conflict), "ITEM_CORRECTION_REQUIRED")
    fail(patch(client, doc, "confirm", partial), "ITEM_CORRECTION_REQUIRED")
    anchor = region(280, 222, 342, 251)
    fail(patch(client, doc, "correct", partial, expression="Ø21+0.02/"), "ITEM_REGION_REQUIRED")
    fail(patch(client, doc, "correct", partial, expression="Ø21±", region=anchor), "UNSUPPORTED_ITEM_EXPRESSION")
    fail(patch(client, doc, "correct", partial, expression="Ø21 200", region=anchor), "UNSUPPORTED_ITEM_EXPRESSION")
    fail(patch(client, doc, "correct", partial, expression="Ø21 +0.01/+0.02", region=anchor), "UNSUPPORTED_ITEM_EXPRESSION")
    v2 = ok(patch(client, doc, "correct", partial, expression="Ø21±0.05 mm", region=anchor))
    assert item_for(v2, "partial")["raw_text"] == "Ø21±"
    value = v2["confirmed_engineering_items"][0]
    assert value["raw_text"] == "Ø21±0.05 mm" and value["unit"] == "mm"
    assert value["tolerance"]["lower"] == -0.05 and value["value_origin"] == "manual"
    fail(patch(client, v2, "confirm", partial), "ITEM_CORRECTION_REQUIRED")
    v3 = ok(patch(client, v2, "add", expression="Ø9 mm Cant. 5 pasantes", region=region(410, 280, 565, 301)))
    new = v3["confirmed_engineering_items"][1]
    assert new["item_id"].startswith("M-")
    assert (new["quantity"], new["value"], new["value_origin"]) == (5, 9, "manual")
    assert v3["result"]["dimensions"] == doc["result"]["dimensions"]
    _, summary, rows, _ = workbook(client, v3)
    assert summary == "Ø21±0.05 mm；Ø9 mm Cant. 5 pasantes"
    assert next(row for row in rows if row["条目ID"] == partial["item_id"])["原文"] == "Ø21±"
    assert next(row for row in rows if row["条目ID"] == new["item_id"])["原文"] is None


def test_demo_and_invalid_patches_do_not_create_verified_output(client):
    doc = start(client)
    assert doc["engineering_review"]["available"] is False
    item = doc["engineering_items"][0]
    fail(patch(client, doc, "confirm", item, region=region(20, 20, 60, 50)), "ITEM_REVIEW_UNAVAILABLE", 422)
    fail(patch(client, doc, "confirm", item, confirmed_value="Ø10"), "INVALID_ITEM_PATCH")
    fail(patch(client, doc, ["confirm"], item), "INVALID_ITEM_ACTION")
    assert workbook(client, doc)[1] is None
    assert ok(client.get(f"/api/tasks/{doc['job_id']}")) == doc


@pytest.mark.parametrize("label", ["7×30°均布", "6x60°均分", "8X 45°均布"])
def test_explicit_angle_spacing_count_never_becomes_length(label):
    items = parse_engineering_items([label], [{"allow_bare_number": True}])
    assert len(items) == 1 and items[0]["type"] == "angle"
    assert items[0]["quantity"] == int(label[0])
    assert items[0]["raw_text"].endswith(("均布", "均分"))


@pytest.mark.parametrize("suffix", ["pasantes", "pasante", "(pasante)", "(pasantes)"])
def test_hole_note_preserves_quantity_and_through_suffix(suffix):
    label = f"Ø11 Cant. 7 {suffix}"
    (item,) = parse_engineering_items([label], [{"allow_bare_number": True}])
    assert (item["type"], item["quantity"], item["raw_text"]) == ("diameter", 7, label)


def test_concurrent_same_version_exports_are_independent(client, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    doc = start(client, monkeypatch)
    v2 = ok(patch(client, doc, "confirm", item_for(doc, "left")))

    def download(_):
        with web.app.test_client() as requester:
            column, summary, items, _ = workbook(requester, v2)
            assert "仅人工确认" in column and summary == "Ø10"
            assert sum(row["人工确认原文"] is not None for row in items) == 1

    with ThreadPoolExecutor(max_workers=4) as workers:
        list(workers.map(download, range(8)))


def test_legacy_json_fallback_does_not_grant_item_review(client, monkeypatch):
    import json

    legacy = start(client, monkeypatch)
    oid = "d" * 32
    legacy["job_id"] = legacy["task"]["task_id"] = oid
    for key in ("engineering_review", "confirmed_engineering_items"):
        del legacy[key]
        del legacy["result"][key]
    web._json_path(oid).write_text(json.dumps(legacy), encoding="utf-8")
    migrated = ok(client.get(f"/api/tasks/{oid}"))
    assert "confirmed_engineering_items" not in migrated
    fail(patch(client, migrated, "confirm", item_for(migrated, "left")), "ITEM_REVIEW_UNAVAILABLE", 422)
    assert workbook(client, migrated)[1] is None



@pytest.mark.parametrize("conflicting", [False, True])
def test_unknown_units_cannot_reach_confirmed_versions(client, monkeypatch, conflicting):
    class NoAuthority(FixedOCR):
        include_units = conflicting

        def recognize(self, **kwargs):
            blocks = super().recognize(**kwargs)
            if conflicting:
                blocks.append(block("inch", "ALL DIMENSIONS IN INCHES", 150, 350, 200))
            return blocks

    monkeypatch.setattr(web, "build_ocr_provider", lambda _: NoAuthority())
    doc = start(client)
    item = item_for(doc, "left")
    assert item["unit"] is None and "length_unit_required" in item["review_flags"]
    assert item["review_status"] == "needs_review"
    fail(patch(client, doc, "confirm", item), "ITEM_LENGTH_UNIT_REQUIRED")
    anchor = region(70, 74, 117, 99)
    fail(patch(client, doc, "correct", item, expression="Ø10", region=anchor), "ITEM_LENGTH_UNIT_REQUIRED")
    fail(patch(client, doc, "add", expression="R2", region=anchor), "ITEM_LENGTH_UNIT_REQUIRED")
    assert ok(client.get(f"/api/tasks/{doc['job_id']}")) == doc
    assert workbook(client, doc)[1] is None
    revised = ok(patch(client, doc, "correct", item, expression="Ø10 mm", region=anchor))
    assert revised["confirmed_engineering_items"][0]["unit_evidence"] == {"kind": "manual_expression"}
    assert workbook(client, revised)[1] == "Ø10 mm"
    assert workbook(client, doc)[1] is None


def test_export_with_zero_pending_remains_review_only(client, monkeypatch):
    class OneOCR(FixedOCR):
        def recognize(self, **kwargs):
            return [block("left", "\u00d810 mm", 75, 80, 80)]

    monkeypatch.setattr(web, "build_ocr_provider", lambda _: OneOCR())
    v1 = start(client)
    item, = v1["engineering_items"]
    v2 = ok(patch(client, v1, "confirm", item))
    assert v2["engineering_review"]["pending_count"] == 0
    assert v2["engineering_review"]["coverage"] == "not_signed_off"

    for version, expected in ((v1, None), (v2, item["raw_text"])):
        n = version["result_version"]
        r = client.get(f"/api/export/{version['job_id']}?result_version={n}")
        assert r.status_code == 200
        assert r.headers["X-DrawMind-Artifact"] == "review_artifact_only"
        assert r.headers["X-Result-Version"] == str(n)
        assert f"_v{n}.xlsx" in r.headers["Content-Disposition"]
        book = load_workbook(BytesIO(r.data))
        try:
            assert len(book.worksheets) == 10
            for sheet in book.worksheets:
                headers = [cell.value for cell in sheet[1]]
                for row in sheet.iter_rows(min_row=2, values_only=True):
                    assert row[headers.index("artifact_kind")] == "review_artifact_only"
                    assert row[headers.index("drawing_coverage")] == "not_signed_off"
            summary = book.active
            assert summary["D2"].value == expected
            assert summary["D1"].comment and summary.cell(2, summary.max_column).value
        finally:
            book.close()
        url = f"/api/tasks/{version['job_id']}?result_version={n}"
        assert ok(client.get(url)) == version


def test_legacy_workbook_has_no_release_authority():
    from services.excel_exporter import export_excel_stream

    book = load_workbook(export_excel_stream({"dimensions": ["42"]}))
    try:
        assert book.active["D2"].value == "42"
        for sheet in book.worksheets:
            headers = [cell.value for cell in sheet[1]]
            assert sheet.cell(2, headers.index("artifact_kind") + 1).value == "review_artifact_only"
            assert sheet.cell(2, headers.index("drawing_coverage") + 1).value == "not_signed_off"
    finally:
        book.close()


@pytest.mark.parametrize("line", [
    "Min 3.3% (1 in 30)", "Max 8% (1 in 12)", "1 in 20", "1.5 in 36",
    "Fill slope 1V:1.5H", "Fill slope 2 H : 1 V", "9 %", "25％",
    "1in20 max.slope", "1in12max.slope", "1in8 minimumgradient",
    "SLOPE: 1in18", "minimum gradient1in25", "1in16SLOPE.",
])
def test_dimensionless_grade_is_not_an_inch_or_length_annotation(line):
    assert not parse_engineering_items([line], [{"allow_bare_number": True, "block_ids": ["x"]}])


def test_standalone_inch_label_and_real_geometry_after_route_grade_are_kept():
    rows = parse_engineering_items([
        "1 in", "Grade 1 in 30; Ø12 mm", "Min 3.3% (1 in 30); Ø12 mm",
        "1in18min.slope; Ø12 mm", "SLOPE:1in18; Ø12 mm",
    ], [{"allow_bare_number": True, "block_ids": ["x"]}] * 5)
    assert [(q["raw_text"],q["unit"]) for q in rows] == [
        ("1 in","inch"), ("Ø12 mm","mm"), ("Ø12 mm","mm"),
        ("Ø12 mm","mm"), ("Ø12 mm","mm"),
    ]


@pytest.mark.parametrize("line", ["1 in 12 mm", "Slope: 1 in 12 mm"])
def test_explicit_dimension_unit_on_second_value_is_not_a_grade_denominator(line):
    rows = parse_engineering_items([line], [{"allow_bare_number": True, "block_ids": ["x"]}])
    assert any(row["value"] == 12 and row["unit"] == "mm" for row in rows)


def test_recognition_keeps_grade_evidence_out_of_confirmable_engineering_items(client, monkeypatch):
    class GradeOCR(FixedOCR):
        name = "fixture-ocr"

        def recognize(self, **_):
            return [block("rise", "Min 3.3% (1 in 30)", 70, 115, 150),
                    block("run", "1V:1.5H", 90, 200, 75),
                    block("compact", "1in22max.slope", 90, 265, 115),
                    block("neighbor", "Ø12 in", 330, 220, 68)]

    monkeypatch.setattr(web, "build_ocr_provider", lambda _: GradeOCR())
    v1 = start(client)
    assert {q["text_raw"] for q in v1["blocks"]} >= {"Min 3.3% (1 in 30)","1V:1.5H","1in22max.slope"}
    assert {q["source_block_ids"][0] for q in v1["engineering_items"]} == {"neighbor"}
    a = item_for(v1,"neighbor")
    v2 = ok(patch(client,v1,"confirm",a))
    assert len(v2["confirmed_engineering_items"]) == 1
    assert v2["confirmed_engineering_items"][0]["unit"] == "inch"
    assert workbook(client,v1)[1] is None
    assert workbook(client,v2)[1] == "Ø12 in"
