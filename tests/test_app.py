import base64
import io
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

import app as app_module
from app import app


BROKEN_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8"
    "/x8AAusB9Y9Z17sAAAAASUVORK5CYII="
)
图片缓冲 = io.BytesIO()
Image.new("RGB", (8, 8), "white").save(图片缓冲, format="PNG")
SAMPLE_PNG = 图片缓冲.getvalue()
云图片缓冲 = io.BytesIO()
Image.new("RGB", (15, 15), "white").save(云图片缓冲, format="PNG")
CLOUD_PNG = 云图片缓冲.getvalue()


@pytest.fixture(autouse=True)
def isolate_app(tmp_path, monkeypatch):
    # 隔离存储和凭证，并禁止测试意外访问真实云服务。
    for key, value in {
        "UPLOAD_FOLDER": tmp_path / "uploads",
        "OUTPUT_FOLDER": tmp_path / "outputs",
        "HUAWEI_MODE": "demo",
        "HUAWEI_AK": "",
        "HUAWEI_SK": "",
        "HUAWEI_PROJECT_ID": "",
        "MAX_CONTENT_LENGTH": 12 * 1024 * 1024,
    }.items():
        monkeypatch.setitem(app.config, key, value)

    def 禁止外网(*args, **kwargs):
        raise AssertionError("自动化测试禁止外部网络调用。")

    monkeypatch.setattr("requests.sessions.Session.request", 禁止外网)

DEMO_TEXT = """\
零件号：TEST-2024-001
图纸名称：测试支架
材料：Q235
尺寸：Ø20×50，M6，R3
备注：去毛刺
"""


def test_index_renders():
    client = app.test_client()
    response = client.get("/")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "机械图纸智能理解与校核" in html
    # 支持边界必须写出来，且不得出现未经实测的耗时指标
    assert "不在本期范围" in html
    assert "15 秒" not in html
    # 示例图纸只保留本期范围内的机械零件图
    assert "mechanical_shaft" in html
    assert "electrical_control" not in html
    # 原图证据视图必须挂载，否则页面无法定位证据
    assert "evidence-viewport" in html
    assert "js/evidence.js" in html
    # 产品化细节入口必须存在：校核问题、结果版本身份和图纸库。
    assert "tab-issues" in html
    assert "result-version" in html
    assert "library-button" in html
    assert "library-dialog" in html
    assert "library-page-size" in html
    assert "batch-panel" in html
    assert "batch-export" in html
    assert "batch-clear" in html
    assert "page-alert" in html
    assert "field-search" in html
    assert 'type="file"' in html and "multiple" in html


def test_health():
    client = app.test_client()
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.get_json()["status"] == "ok"


def test_recognize_and_export(tmp_path):
    app.config["UPLOAD_FOLDER"] = tmp_path / "uploads"
    app.config["OUTPUT_FOLDER"] = tmp_path / "outputs"
    app.config["HUAWEI_MODE"] = "demo"
    client = app.test_client()

    response = client.post(
        "/api/recognize",
        data={
            "file": (io.BytesIO(SAMPLE_PNG), "sample.png"),
            "demo_text": DEMO_TEXT,
        },
        content_type="multipart/form-data",
    )
    assert response.status_code == 200

    payload = response.get_json()
    result = payload["result"]
    assert payload["provider"] == "demo"
    assert result["title"] == "测试支架"
    assert "TEST-2024-001" in result["part_numbers"]
    assert "Ø20×50" in result["dimensions"]

    export_response = client.get(f"/api/export/{payload['job_id']}")
    assert export_response.status_code == 200
    assert export_response.data[:2] == b"PK"


@pytest.mark.parametrize("content", [b"not an image", b"", BROKEN_PNG, SAMPLE_PNG[:40]])
def test_invalid_image_rejected_before_provider(content, monkeypatch):
    def 不应构建客户端(config):
        pytest.fail("无效图片不应进入 OCR 客户端。")

    monkeypatch.setattr(app_module, "build_ocr_provider", 不应构建客户端)
    response = app.test_client().post(
        "/api/recognize", data={"file": (io.BytesIO(content), "fake.png")}
    )
    assert response.status_code == 400
    assert not list(app.config["UPLOAD_FOLDER"].glob("*"))
    assert not list(app.config["OUTPUT_FOLDER"].glob("*"))


def test_image_extension_must_match_content():
    response = app.test_client().post(
        "/api/recognize", data={"file": (io.BytesIO(SAMPLE_PNG), "fake.jpg")}
    )
    assert response.status_code == 400


@pytest.mark.parametrize("extension, image_format", [
    ("png", "PNG"), ("jpg", "JPEG"), ("jpeg", "JPEG"), ("bmp", "BMP"),
    ("tif", "TIFF"), ("tiff", "TIFF"), ("webp", "WEBP"),
])
def test_supported_images_still_recognized(extension, image_format):
    content = io.BytesIO()
    Image.new("RGB", (8, 8), "white").save(content, format=image_format)
    content.seek(0)
    response = app.test_client().post(
        "/api/recognize", data={"file": (content, "sample." + extension)}
    )
    assert response.status_code == 200
    assert response.get_json()["provider"] == "demo"


def test_excessive_image_pixels_rejected(monkeypatch):
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 40)
    response = app.test_client().post(
        "/api/recognize", data={"file": (io.BytesIO(SAMPLE_PNG), "large.png")}
    )
    assert response.status_code == 400


def test_large_request_rejected(monkeypatch):
    monkeypatch.setitem(app.config, "MAX_CONTENT_LENGTH", 64)
    response = app.test_client().post(
        "/api/recognize", data={"file": (io.BytesIO(SAMPLE_PNG), "sample.png")}
    )
    assert response.status_code == 413


@pytest.mark.parametrize("stage", ["初始化", "OCR", "结构化解析"])
def test_failed_task_saved_without_sensitive_exception(stage, monkeypatch, caplog):
    secret = "测试凭证不得进入日志或响应"

    def 失败(*args, **kwargs):
        raise RuntimeError(secret)

    provider = SimpleNamespace(name="huaweicloud-ocr", recognize=lambda **kwargs: [])
    monkeypatch.setitem(app.config, "HUAWEI_MODE", "sdk")
    if stage == "初始化":
        monkeypatch.setattr(app_module, "build_ocr_provider", 失败)
    else:
        monkeypatch.setattr(app_module, "build_ocr_provider", lambda config: provider)
        if stage == "OCR":
            provider.recognize = 失败
        else:
            monkeypatch.setattr(app_module, "extract_structured", 失败)
    client = app.test_client()
    response = client.post(
        "/api/recognize", data={"file": (io.BytesIO(CLOUD_PNG), "sample.png")}
    )
    assert response.status_code == 502
    payload = response.get_json()
    assert payload["status"] == "failed"
    assert payload["error_code"] == "RECOGNITION_FAILED"
    assert "result" not in payload
    stored = (app.config["OUTPUT_FOLDER"] / (payload["job_id"] + ".json")).read_text(encoding="utf-8")
    assert json.loads(stored)["stage"] == stage
    assert secret not in response.get_data(as_text=True) + stored + caplog.text
    export = client.get("/api/export/" + payload["job_id"])
    assert export.status_code == 409
    assert not list(app.config["OUTPUT_FOLDER"].glob("*.xlsx"))


def test_missing_cloud_config_does_not_fall_back_to_demo(monkeypatch):
    monkeypatch.setitem(app.config, "HUAWEI_MODE", "sdk")
    response = app.test_client().post(
        "/api/recognize", data={"file": (io.BytesIO(CLOUD_PNG), "sample.png")}
    )
    assert response.status_code == 502
    assert response.get_json()["status"] == "failed"
    assert "result" not in response.get_json()


def test_image_metadata_and_raw_response_are_associated(monkeypatch):
    from services.ocr_provider import _parse_ocr_payload

    raw = {"result": {"words_block_list": [{"words": "材料：45钢", "location": [[1, 1], [6, 1], [6, 5], [1, 5]]}]}}
    provider = SimpleNamespace(
        name="huaweicloud-ocr", raw_response=raw,
        recognize=lambda **kwargs: _parse_ocr_payload(raw),
    )
    monkeypatch.setattr(app_module, "build_ocr_provider", lambda config: provider)
    response = app.test_client().post(
        "/api/recognize", data={"file": (io.BytesIO(SAMPLE_PNG), "sample.png")}
    )
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["task"]["image_width"] == payload["task"]["image_height"] == 8
    assert payload["task"]["task_id"] == payload["job_id"]
    # task 一旦存在，前端就不再回填默认值，provider/mode 必须一起下发。
    assert payload["task"]["provider"] == "huaweicloud-ocr"
    assert payload["task"]["mode"] == "live"
    assert "raw_response" not in payload
    raw_file = app.config["OUTPUT_FOLDER"] / (payload["job_id"] + ".ocr.json")
    assert json.loads(raw_file.read_text(encoding="utf-8")) == raw
    assert payload["blocks"][0]["block_id"] == "b001"
    assert len(payload["blocks"][0]["polygon"]) == 4
    ids = {block["block_id"] for block in payload["blocks"]}
    assert all(set(field["source_block_ids"]) <= ids for field in payload["result"]["fields"])


def test_out_of_bounds_rect_is_cleared_but_valid_rect_kept(monkeypatch):
    from services.ocr_provider import OCRBlock

    provider = SimpleNamespace(
        name="huaweicloud-ocr",
        recognize=lambda **kwargs: [
            OCRBlock(text="越界", left=1, top=1, width=100, height=100, block_id="b001"),
            OCRBlock(text="合法", left=1, top=1, width=2, height=2, block_id="b002"),
        ],
    )
    monkeypatch.setattr(app_module, "build_ocr_provider", lambda config: provider)
    response = app.test_client().post(
        "/api/recognize", data={"file": (io.BytesIO(SAMPLE_PNG), "sample.png")}
    )

    assert response.status_code == 200
    blocks = {block["block_id"]: block for block in response.get_json()["blocks"]}
    assert blocks["b001"]["left"] == blocks["b001"]["width"] == 0
    assert blocks["b001"]["polygon"] is None
    # 合法矩形输入仍需保留，不能因为校验把有效坐标一起清掉。
    assert blocks["b002"]["left"] == 1 and blocks["b002"]["width"] == 2


def assert_page_consumes(payload, mode, quads):
    # Node只执行源码函数及DOM桩，不访问浏览器或云服务；缺少Node时明确失败。
    completed = subprocess.run(
        ["node", str(Path(__file__).parent / "browser" / "api-consumer.cjs")],
        input=json.dumps({"payload": payload, "mode": mode, "quads": quads}),
        text=True, encoding="utf-8", capture_output=True,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr


@pytest.mark.parametrize("provider_name,mode", [("demo", "demo"), ("huaweicloud-ocr", "live")])
def test_provider_mode_reaches_page(monkeypatch, provider_name, mode):
    from services.ocr_provider import _parse_ocr_payload

    blocks = _parse_ocr_payload({"words_result": [{"words": "R5"}]})
    provider = SimpleNamespace(name=provider_name, recognize=lambda **kwargs: blocks)
    monkeypatch.setattr(app_module, "build_ocr_provider", lambda config: provider)
    response = app.test_client().post(
        "/api/recognize", data={"file": (io.BytesIO(SAMPLE_PNG), "sample.png")}
    )
    assert response.status_code == 200
    assert_page_consumes(response.get_json(), mode, [0])


@pytest.mark.parametrize("location,expected", [
    ([[1, 1], [5, 5], [5, 5], [8, 2]], 0),
    ([[1, 1], [2, 2], [3, 3], [4, 4]], 0),
    ([[float("nan"), 1], [5, 1], [5, 5], [1, 5]], 0),
    ([[1, 1], [9, 1], [9, 5], [1, 5]], 0),
    ({"left": 1, "top": 1, "width": 8, "height": 4}, 0),
    ({"left": -1, "top": 1, "width": 4, "height": 4}, 0),
    ({"left": 1, "top": 1, "width": -4, "height": 4}, 0),
    ({"left": float("nan"), "top": 1, "width": 4, "height": 4}, 0),
    ([float("nan"), 1, 5, 5], 0),
    ({"left": 1, "top": 1, "width": 4, "height": 4}, 4),
    ([1, 1, 5, 5], 4),
    ([[1, 1], [5, 1], [5, 5], [1, 5]], 4),
])
def test_coordinates_cannot_draw_invalid_fallback(monkeypatch, location, expected):
    from services.ocr_provider import _parse_ocr_payload

    blocks = _parse_ocr_payload({"words_result": [{"words": "R5", "location": location}]})
    provider = SimpleNamespace(name="huaweicloud-ocr", recognize=lambda **kwargs: blocks)
    monkeypatch.setattr(app_module, "build_ocr_provider", lambda config: provider)
    response = app.test_client().post(
        "/api/recognize", data={"file": (io.BytesIO(SAMPLE_PNG), "sample.png")}
    )
    assert response.status_code == 200
    payload = response.get_json()
    if not expected:
        block = payload["blocks"][0]
        assert block["polygon"] is None
        assert [block[key] for key in ("left", "top", "width", "height")] == [0, 0, 0, 0]
    assert_page_consumes(payload, "live", [expected])


# ---------- 区域划分：上传所得真实原图尺寸必须贯通到 HTTP 响应 ----------

def _png(width: int, height: int) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), "white").save(buffer, format="PNG")
    return buffer.getvalue()


def test_regions_use_uploaded_image_size_in_http_response(monkeypatch):
    """维护者复现：块在 x=300/400、y=700/750，1700×1200 原图里不在右下角。

    旧实现拿文字包围盒当画布，这些块会被判成 title_block；修好后走真实尺寸，
    必须落在 drawing_area，字段复核状态也随之是 needs_review。
    """
    from services.ocr_provider import OCRBlock

    blocks = [
        OCRBlock(text="名称", left=300, top=700, width=80, height=24, block_id="b001"),
        OCRBlock(text="轴", left=400, top=700, width=40, height=24, block_id="b002"),
        OCRBlock(text="材料", left=300, top=750, width=80, height=24, block_id="b003"),
        OCRBlock(text="45钢", left=400, top=750, width=64, height=24, block_id="b004"),
    ]
    provider = SimpleNamespace(name="huaweicloud-ocr", recognize=lambda **kwargs: blocks)
    monkeypatch.setattr(app_module, "build_ocr_provider", lambda config: provider)

    response = app.test_client().post(
        "/api/recognize", data={"file": (io.BytesIO(_png(1700, 1200)), "drawing.png")}
    )

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["task"]["image_width"] == 1700
    assert payload["task"]["image_height"] == 1200
    meta = payload["result"]["region_meta"]
    assert meta["basis"] == "image_canvas"
    assert meta["degraded"] is False
    assert meta["image_width"] == 1700 and meta["image_height"] == 1200
    assert [region["type"] for region in payload["result"]["regions"]] == ["drawing_area"]
    assert {field["review_status"] for field in payload["result"]["fields"]} == {"needs_review"}
    # C 的检查器按文字块读 region_id，不能只给字段和条目。
    region_id = payload["result"]["regions"][0]["region_id"]
    assert [block["region_id"] for block in payload["blocks"]] == [region_id] * 4


def test_demo_coordinates_do_not_produce_regions():
    # 演示坐标是占位值，给真实图尺寸也不能当成区域证据，页面显示“—”更诚实。
    response = app.test_client().post(
        "/api/recognize",
        data={"file": (io.BytesIO(SAMPLE_PNG), "sample.png"), "demo_text": DEMO_TEXT},
    )

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["provider"] == "demo"
    assert payload["result"]["regions"] == []
    meta = payload["result"]["region_meta"]
    assert meta["basis"] == "not_applicable"
    assert meta["degraded"] is True
    assert all(block["region_id"] is None for block in payload["blocks"])


def test_demo_coordinate_space_is_consistent_and_pairing_skipped():
    response = app.test_client().post(
        "/api/recognize",
        data={
            "file": (io.BytesIO(SAMPLE_PNG), "sample.png"),
            "demo_text": "尺寸：Ø50\n+0.02",
        },
    )

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["provider"] == "demo"
    assert payload["task"]["coordinate_space"] == "demo_placeholder"
    assert payload["result"]["region_meta"]["coordinate_space"] == "demo_placeholder"
    # 占位坐标不能配出跨块公差。
    assert payload["result"]["tolerance_pairs"]["pairs"] == []
    assert payload["result"]["tolerance_pairs"]["degraded"] is True


def test_prepared_missing_fields_carry_region_id():
    from services.extractor import build_blocks, parse_document
    from services.revisions import prepare_task

    result = parse_document(build_blocks(["零件号：X", "材料：45钢"]), filename="x.png")
    payload = prepare_task(
        {"job_id": "job-1", "status": "done", "result": result, "provider": "demo"}
    )

    assert all("region_id" in field for field in payload["result"]["fields"])
