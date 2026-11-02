"""云调用之前拒绝越界输入，边界计算不用创建巨幅图像。"""
import io
from types import SimpleNamespace

import pytest
from PIL import Image

import app as app_module
from app import app
from services.cloud_input import cloud_image_error
from services.ocr_provider import OCRBlock
from test_app import isolate_app, SAMPLE_PNG


@pytest.mark.parametrize("width,height,size,valid", [
    (15, 15, 1, True), (14, 15, 1, False), (15, 14, 1, False),
    (30000, 15, 1, True), (30001, 15, 1, False),
    (16000, 10000, 1, True), (16001, 10000, 1, False),
    (15, 15, 7_500_000, True), (15, 15, 7_500_001, False),
])
def test_cloud_dimensions_and_encoded_length(width, height, size, valid):
    assert (cloud_image_error(width, height, size) is None) == valid


@pytest.mark.parametrize("mode", ["sdk", "huawei", "huaweicloud", "cloud"])
def test_tiny_image_rejected_before_provider_and_storage(monkeypatch, mode):
    monkeypatch.setitem(app.config, "HUAWEI_MODE", mode)
    def 不应构建(config):
        pytest.fail("云输入无效时不应构建SDK或调用OCR")
    monkeypatch.setattr(app_module, "build_ocr_provider", 不应构建)
    response = app.test_client().post("/api/recognize", data={"file": (io.BytesIO(SAMPLE_PNG), "tiny.png")})
    assert response.status_code == 400 and response.get_json()["error_code"] == "CLOUD_IMAGE_INVALID"
    assert not list(app.config["UPLOAD_FOLDER"].glob("*"))
    assert not list(app.config["OUTPUT_FOLDER"].glob("*"))


@pytest.mark.parametrize("size,expected", [(7_500_000, 200), (7_500_001, 400)])
def test_real_upload_base64_boundary_without_cloud(monkeypatch, size, expected):
    image = io.BytesIO()
    Image.new("RGB", (15, 15), "white").save(image, format="PNG")
    content = image.getvalue() + b"\0" * (size - len(image.getvalue()))
    monkeypatch.setitem(app.config, "HUAWEI_MODE", "sdk")
    calls = []
    def 构建(config):
        calls.append(True)
        return SimpleNamespace(name="huaweicloud-ocr", recognize=lambda **kwargs: [OCRBlock(text="材料：45钢")])
    monkeypatch.setattr(app_module, "build_ocr_provider", 构建)
    response = app.test_client().post("/api/recognize", data={"file": (io.BytesIO(content), "boundary.png")})
    assert response.status_code == expected
    assert bool(calls) == (expected == 200)
    if expected == 400:
        assert response.get_json()["error_code"] == "CLOUD_IMAGE_INVALID"
        assert not list(app.config["UPLOAD_FOLDER"].glob("*"))
