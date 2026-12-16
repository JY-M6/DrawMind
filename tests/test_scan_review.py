from io import BytesIO
import sys
from types import ModuleType

from openpyxl import load_workbook
from PIL import Image

import app as web
from services.ocr_provider import OCRBlock
from services.page_ocr import LocalPageOCRProvider
from services.scan_fusion import append_scan_items


def png():
    data = BytesIO()
    Image.new("RGB", (600, 400), "white").save(data, "PNG")
    data.seek(0)
    return data


def block(key, text, left, top, width=42, height=15, confidence=0.99):
    polygon = [{"x": x, "y": y} for x, y in ((left, top), (left+width, top),
                                                (left+width, top+height), (left, top+height))]
    return OCRBlock(text, left, top, width, height, confidence, key, text, polygon)


def result():
    return {
        "default_length_unit": "mm",
        "region_meta": {"basis": "image_canvas"},
        "regions": [
            {"type": "drawing_area", "region_id": "R1", "block_ids": [],
             "bbox": {"left": 0, "top": 0, "width": 600, "height": 400}},
            {"type": "title_block", "region_id": "R2", "block_ids": [],
             "bbox": {"left": 410, "top": 280, "width": 160, "height": 100}},
        ],
        "engineering_items": [{"item_id": "E01", "value": 7, "unit": "mm"}],
    }


def test_candidate_has_original_anchor_is_distinct_and_keeps_primary_units():
    d = result()
    primary = [block("raw", "100", 65, 65)]
    tiles = [block("scan-b1", "5′-2″", 72, 67),  # overlaps primary
             block("scan-b2", "5′-2″", 160, 120),
             block("scan-b3", "5′-2″", 350, 160),
             block("scan-b4", "5′-2″", 420, 320),  # title
             block("scan-b5", "1-2\"", 212, 240)]  # unsupported fragment
    accepted = append_scan_items(d, primary, tiles)
    assert [b.block_id for b in accepted] == ["scan-b2", "scan-b3"]
    assert d["default_length_unit"] == "mm" and d["engineering_items"][0]["value"] == 7
    assert [(a["value"], a["unit"], a["review_status"]) for a in d["engineering_items"][1:]] == [
        (62, "inch", "needs_review"), (62, "inch", "needs_review"),
    ]
    assert [a["source_block_ids"] for a in d["engineering_items"][1:]] == [["scan-b2"], ["scan-b3"]]


def test_provider_leaves_primary_state_on_optional_failure(monkeypatch):
    raw = [[[[50, 60], [90, 60], [90, 77], [50, 77]], "40", 0.98]]
    monkeypatch.setattr("services.page_ocr.engine", lambda: (lambda *_a, **_kw: (raw, [1, 0, 1])))
    monkeypatch.setattr("services.page_ocr.needs_turn", lambda *_: False)
    monkeypatch.setattr("services.page_ocr.version", lambda _package: "mocked-ocr")
    def fail(*a, **kw):
        raise RuntimeError("fault injected")
    monkeypatch.setattr("services.page_ocr.scan_tiles", fail)
    primary = LocalPageOCRProvider().recognize(png().getvalue())
    enhanced = LocalPageOCRProvider(scan_review=True)
    actual = enhanced.recognize(png().getvalue())
    assert primary[0].to_dict() == actual[0].to_dict()
    assert enhanced.scan_review_meta == {"status": "unavailable"} and not enhanced.scan_candidates


def configured(monkeypatch, tmp_path, mode):
    monkeypatch.setitem(web.app.config, "TESTING", True)
    monkeypatch.setitem(web.app.config, "HUAWEI_MODE", mode)
    monkeypatch.setitem(web.app.config, "UPLOAD_FOLDER", tmp_path/"uploads")
    monkeypatch.setitem(web.app.config, "OUTPUT_FOLDER", tmp_path/"outputs")
    return web.app.test_client()


def test_scan_profile_rejects_nonlocal_and_unknown_before_upload(monkeypatch, tmp_path):
    client = configured(monkeypatch, tmp_path, "demo")
    for profile, error in [("scan", "OCR_PROFILE_LOCAL_ONLY"), ("unsafe", "OCR_PROFILE_INVALID")]:
        response = client.post("/api/recognize", data={"file": (png(), "fixture.png"), "ocr_profile": profile})
        assert response.status_code == 400 and response.get_json()["error_code"] == error
    assert "scan-profile" not in client.get("/").get_data(as_text=True)
    assert not (tmp_path/"uploads").exists()


def test_local_scan_route_review_requires_explicit_transcription_and_excel_versions(monkeypatch, tmp_path):
    client = configured(monkeypatch, tmp_path, "local")
    visible = [block("a", "40 mm", 60, 70), block("b", "30 mm", 510, 330)]
    tile = block("scan-b1", "5′2″", 170, 170)
    class Fixed:
        name = "rapidocr-ppocrv4"
        scan_candidates = [tile]
        scan_review_meta = {"status": "completed"}
        def recognize(self, **kwargs):
            return visible
    profiles = []
    def provider(config):
        profiles.append(config.get("DRAWMIND_OCR_PROFILE"))
        return Fixed()
    class Review:
        active = False
        def __init__(self, *args, **kwargs):
            pass
    monkeypatch.setattr(web, "build_ocr_provider", provider)
    mock_refine = ModuleType("services.local_ocr")
    mock_refine.LocalReview = Review
    monkeypatch.setitem(sys.modules, "services.local_ocr", mock_refine)
    monkeypatch.setattr("services.ocr_model.recognizer", lambda: None)
    actual_extract = web.extract_structured
    monkeypatch.setattr(web, "extract_structured",
                        lambda *a, **kw: actual_extract(*a, **{**kw, "local_review": None}))
    assert 'id="scan-profile"' in client.get("/").get_data(as_text=True)
    standard_response = client.post("/api/recognize", data={"file": (png(), "fixture.png")})
    assert standard_response.status_code == 200, standard_response.get_data(as_text=True)
    standard = standard_response.get_json()
    assert all(b["block_id"] != tile.block_id for b in standard["blocks"])
    r = client.post("/api/recognize",data={"file": (png(), "fixture.png"), "ocr_profile": "scan"})
    assert r.status_code == 200, r.get_data(as_text=True)
    d = r.get_json()
    assert d["task"]["ocr_profile"] == "scan" and profiles == [None, "scan"]
    assert d["result"]["scan_review"]["queued_for_review"] == 1
    item = next(x for x in d["engineering_items"] if x.get("evidence_origin") == "scan_tile")
    assert item["review_status"] == "needs_review" and not d["confirmed_engineering_items"]
    route = f"/api/tasks/{d['job_id']}/engineering-items"
    data = {"result_version":1, "item_id":item["item_id"], "reason":"复核原图"}
    refuse = client.patch(route, json={**data, "action":"confirm"})
    assert refuse.status_code == 400
    assert refuse.get_json()["error_code"] == "SCAN_EVIDENCE_TRANSCRIPTION_REQUIRED"
    region = {"polygon": tile.polygon, "image_width":600, "image_height":400}
    fix = {**data, "action":"correct", "expression":"5′2″", "region":region}
    verified = client.patch(route, json=fix)
    assert verified.status_code == 200, verified.get_data(as_text=True)
    assert verified.get_json()["confirmed_engineering_items"][0]["value"] == 62
    assert client.patch(route, json=fix).status_code == 409
    for version,new in [(1,False),(2,True)]:
        out = client.get(f"/api/export/{d['job_id']}?result_version={version}")
        assert out.status_code == 200 and out.headers["X-Result-Version"] == str(version)
        wb = load_workbook(BytesIO(out.data),read_only=True)
        try: assert bool(wb["结构化结果"]["D2"].value) == new
        finally: wb.close()
