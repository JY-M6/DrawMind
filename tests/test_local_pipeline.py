"""本地整页模式与真实路由的契约测试。这里用固定模型输出，不作识别效果证据。"""

from io import BytesIO
import json

import pytest
from PIL import Image
from test_app import isolate_app  # noqa: F401  自动隔离存储并禁止外网

from app import app
from services import ocr_model, page_ocr
from services.ocr_provider import build_ocr_provider
from tools.eval_local_pipeline import check_payload, check_workbook, check_revision, summarize
import serve


def picture(size=(512, 300), orientation=1):
    stream = BytesIO()
    exif = Image.Exif()
    exif[274] = orientation
    Image.new("RGBA", size, (0, 0, 0, 0)).save(stream, "PNG", exif=exif)
    stream.seek(0)
    return stream


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setitem(app.config, "HUAWEI_MODE", "local")
    return app.test_client()


@pytest.mark.parametrize(("size", "orientation", "error"), [
    ((384, 31), 1, "LOCAL_IMAGE_INVALID"),
    ((800, 60), 1, "LOCAL_IMAGE_INVALID"),
    ((4001, 3000), 1, "LOCAL_IMAGE_INVALID"),
    ((256, 256), 6, "EXIF_ORIENTATION_UNSUPPORTED"),
])
def test_reject_before_recording(client, tmp_path, size, orientation, error):
    response = client.post("/api/recognize", data={"file": (picture(size, orientation), "draw.png")})
    assert response.status_code == 400
    assert response.json["error_code"] == error
    assert not list(tmp_path.rglob("*.png")) and not list(tmp_path.rglob("*.json"))


def test_config_does_not_fall_back_to_demo(client, monkeypatch):
    def missing():
        raise RuntimeError("不应回显内部细节")

    monkeypatch.setattr(page_ocr, "engine", missing)
    assert build_ocr_provider(app.config).name == "rapidocr-ppocrv4"
    errors = serve.configuration_errors(app.config, "127.0.0.1")
    assert len(errors) == 1 and "requirements-local.txt" in errors[0] and "不应回显" not in errors[0]
    assert "本地识别" in client.get("/").get_data(as_text=True)
    assert client.get("/api/health").json["ocr_mode"] == "local"


def test_page_blocks_keep_raw_and_do_not_invent_coordinates():
    points = [[10, 15], [90, 11], [90, 40], [10, 44]]
    rows = page_ocr.page_blocks([[points, "  R6  ", 0.98], [[], " ", 0.99], [[], "M6", 0.87]])
    assert [b.block_id for b in rows] == ["b001", "b003"]
    assert (rows[0].left, rows[0].top, rows[0].width, rows[0].height) == (10, 11, 80, 33)
    assert rows[0].text == "R6" and rows[0].text_raw == "  R6  "
    assert rows[1].polygon is None and rows[1].width == rows[1].height == 0


def test_missing_text_is_a_failure(client, monkeypatch):
    pytest.importorskip("cv2")
    monkeypatch.setattr(ocr_model, "recognizer", lambda: None)
    monkeypatch.setattr(page_ocr, "version", lambda name: "fixed")
    monkeypatch.setattr(page_ocr, "engine", lambda: lambda image, **kwargs: (None, None))
    res = client.post("/api/recognize", data={"file": (picture(), "empty.png"), "demo_text": "M8"})
    assert res.status_code == 502 and res.json["status"] == "failed"
    assert client.get("/api/drawings").json["total"] == 0


@pytest.mark.parametrize("with_field", [True, False])
def test_page_snapshot_export_and_revision(client, monkeypatch, tmp_path, with_field):
    pytest.importorskip("cv2")
    from services import local_ocr

    def detect(page, **kwargs):
        assert page.mode == "RGB" and page.getpixel((0, 0)) == (255, 255, 255)
        rows = [[[[50, 80], [175, 80], [175, 106], [50, 106]], "Ø18", 0.97]]
        if with_field:
            rows.append([[[340, 250], [480, 250], [480, 275], [340, 275]], "材料: Q235", 0.93])
        return rows, [1, 2, 3]

    monkeypatch.setattr(page_ocr, "version", lambda name: "fixed")
    monkeypatch.setattr(page_ocr, "engine", lambda: detect)
    monkeypatch.setattr(ocr_model, "recognizer", lambda: None)
    monkeypatch.setattr(local_ocr, "recognizer", lambda: None)
    assert serve.configuration_errors(app.config, "127.0.0.1") == []
    assert local_ocr.LocalReview(picture().getvalue(), []).gray.min() == 255
    response = client.post("/api/recognize", data={"file": (picture(), "test.png"), "demo_text": "R999"})
    assert response.status_code == 200
    body = response.json
    task = body["job_id"]
    assert check_payload(body)["engineering_items"] == 1
    assert "R999" not in response.get_data(as_text=True)
    raw = json.loads((tmp_path / "outputs" / f"{task}.ocr.json").read_bytes())
    assert raw["mode"] == "local" and raw["seconds"]["recognize"] == 3
    assert client.get(f"/api/tasks/{task}?result_version=1").json == body
    check_workbook(client.get(f"/api/export/{task}?result_version=1").data, body)
    assert client.get("/api/drawings").json["items"][0]["mode"] == "local"
    (tmp_path / "outputs" / "page-001.json").write_bytes(response.data)

    def request(method, url, **kwargs):
        res = client.open(url, method=method, **kwargs)
        from requests import Response
        result = Response()
        result.headers.update(res.headers)
        result.status_code = res.status_code
        result._content = res.data
        return result

    row = {"id": "page-001", "job_id": task}
    check_revision(request, tmp_path, row)
    assert row["revision_checked"] and row["revision_http"]["conflict"] == 409
    if not with_field:
        latest = client.get(f"/api/tasks/{task}").json
        assert latest["fields"] and all(f["value"] is None for f in latest["fields"])
        assert all(f["evidence_type"] == "unresolved" for f in latest["fields"])


def test_latency_ignores_failures_and_uses_nearest_rank():
    keys = ("total", "recognize", "task", "export")
    rows = [{"status": "ok", "ms": dict.fromkeys(keys, n)} for n in range(1, 21)]
    rows.append({"status": "failed", "ms": {"total": 1000}})
    assert summarize(rows)["total"] == {"median": 10.5, "p95": 19, "max": 20}


def test_turn_only_when_needed_and_clear_state_between_pages(monkeypatch):
    sideways = [[80, 60], [105, 60], [105, 164], [80, 164]]
    horizontal = [[136, 80], [240, 80], [240, 105], [136, 105]]
    direct = [[110, 80], [170, 80], [170, 100], [110, 100]]
    calls = []
    data = iter([[sideways, "1 3", 0.87], [horizontal, "130", 0.99], [direct, "M5", 0.99]])

    def fake(image, **params):
        calls.append((image.size, params["box_thresh"], params["unclip_ratio"]))
        return [next(data)], [0.1, 0.2, 0.3]

    monkeypatch.setattr(page_ocr, "version", lambda name: "fixed")
    monkeypatch.setattr(page_ocr, "engine", lambda: fake)
    provider = page_ocr.LocalPageOCRProvider()
    page = picture().getvalue()
    assert provider.recognize(page)[0].text == "1 3"
    block, = provider.turned
    assert (block.text, block.left, block.top, block.width, block.height) == ("130", 80, 60, 25, 104)
    assert provider.raw_response["lines"][0][0] == sideways
    assert provider.raw_response["clockwise_90"]["lines"][0][0] == horizontal
    assert provider.recognize(page)[0].text == "M5"
    assert not provider.turned and "clockwise_90" not in provider.raw_response
    assert calls == [((512, 300), 0.5, 1.6), ((300, 512), 0.35, 1.85), ((512, 300), 0.5, 1.6)]
