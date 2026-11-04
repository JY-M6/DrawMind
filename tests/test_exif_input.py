"""非默认EXIF方向须在云调用前拒绝，避免显示与证据坐标错位。"""
import io
from types import SimpleNamespace

import pytest
from PIL import Image

import app as app_module
from app import app
from services.ocr_provider import OCRBlock
from test_app import isolate_app


def jpeg(orientation, size=(40, 60)):
    output = io.BytesIO()
    image = Image.new("RGB", size, "white")
    exif = Image.Exif()
    if orientation is not None:
        exif[274] = orientation
    image.save(output, format="JPEG", exif=exif)
    output.seek(0)
    return output


@pytest.mark.parametrize("orientation", range(2, 9))
def test_cloud_rejects_rotated_or_mirrored_exif_before_provider(monkeypatch, orientation):
    monkeypatch.setitem(app.config, "HUAWEI_MODE", "sdk")
    def 不应构建(config):
        pytest.fail("方向尚未归一化的图片不应进入SDK")
    monkeypatch.setattr(app_module, "build_ocr_provider", 不应构建)
    response = app.test_client().post("/api/recognize", data={"file": (jpeg(orientation), "phone.jpg")})
    assert response.status_code == 400
    assert response.get_json()["error_code"] == "EXIF_ORIENTATION_UNSUPPORTED"
    assert "job_id" not in response.get_json()
    assert not list(app.config["UPLOAD_FOLDER"].glob("*"))
    assert not list(app.config["OUTPUT_FOLDER"].glob("*"))


@pytest.mark.parametrize("mode", ["sdk", "huawei", "huaweicloud", "cloud", " SDK "])
def test_exif_check_applies_to_all_cloud_aliases(monkeypatch, mode):
    monkeypatch.setitem(app.config, "HUAWEI_MODE", mode)
    response = app.test_client().post("/api/recognize", data={"file": (jpeg(6), "phone.jpg")})
    assert response.status_code == 400
    assert response.get_json()["error_code"] == "EXIF_ORIENTATION_UNSUPPORTED"


@pytest.mark.parametrize("orientation", [None, 1])
def test_default_orientation_reaches_simulated_cloud(monkeypatch, orientation):
    monkeypatch.setitem(app.config, "HUAWEI_MODE", "sdk")
    provider = SimpleNamespace(name="huaweicloud-ocr", recognize=lambda **kwargs: [OCRBlock(text="材料：45钢")])
    monkeypatch.setattr(app_module, "build_ocr_provider", lambda config: provider)
    response = app.test_client().post("/api/recognize", data={"file": (jpeg(orientation), "normal.jpg")})
    assert response.status_code == 200
    assert response.get_json()["task"]["image_width"] == 40
    assert response.get_json()["task"]["image_height"] == 60
    assert response.get_json()["task"]["mode"] == "live"
    assert response.get_json()["task"]["coordinate_space"] == "original_pixels"


def test_demo_placeholder_still_accepts_exif_without_claiming_real_coordinates():
    response = app.test_client().post("/api/recognize", data={"file": (jpeg(6), "demo.jpg")})
    assert response.status_code == 200
    assert response.get_json()["provider"] == "demo"
    assert response.get_json()["result"]["region_meta"]["coordinate_space"] == "demo_placeholder"
    assert response.get_json()["task"]["coordinate_space"] == "demo_placeholder"


@pytest.mark.parametrize("orientation", [None, 1, 6])
def test_size_guard_remains_before_exif_and_provider(monkeypatch, orientation):
    monkeypatch.setitem(app.config, "HUAWEI_MODE", "sdk")
    monkeypatch.setattr(app_module, "build_ocr_provider", lambda config: pytest.fail("无效尺寸不应构建SDK"))
    response = app.test_client().post("/api/recognize", data={"file": (jpeg(orientation, (14, 60)), "tiny.jpg")})
    assert response.status_code == 400
    assert response.get_json()["error_code"] == "CLOUD_IMAGE_INVALID"
    assert not list(app.config["UPLOAD_FOLDER"].glob("*"))
    assert not list(app.config["OUTPUT_FOLDER"].glob("*"))


def test_default_exif_keeps_original_bounds_check(monkeypatch):
    monkeypatch.setitem(app.config, "HUAWEI_MODE", "sdk")
    provider = SimpleNamespace(name="huaweicloud-ocr", recognize=lambda **kwargs: [OCRBlock(
        text="材料：45钢", polygon=[{"x": 0, "y": 0}, {"x": 41, "y": 0},
                                  {"x": 41, "y": 10}, {"x": 0, "y": 10}])])
    monkeypatch.setattr(app_module, "build_ocr_provider", lambda config: provider)
    response = app.test_client().post("/api/recognize", data={"file": (jpeg(1), "normal.jpg")})
    assert response.status_code == 200
    assert response.get_json()["blocks"][0]["polygon"] is None
