"""局部复识负例、固定响应 HTTP 链路。全程离线，基础环境无推理依赖时跳过图像用例。"""

import io
import json
from types import SimpleNamespace

import pytest
from openpyxl import load_workbook
from PIL import Image, ImageDraw
from test_app import isolate_app  # noqa: F401  自动隔离存储并禁止外网

import app as app_module
import serve
from services import ocr_model
from services.ocr_provider import OCRBlock

app = app_module.app


def image_data():
    image = Image.new("L", (600, 400), 255)
    draw = ImageDraw.Draw(image)
    # 两个横躺的独立字形，复识按顺时针转正。
    for y in (103, 119):
        draw.ellipse((105, y, 124, y + 13), outline=0, width=2)
    draw.line((95, 170, 180, 170), fill=0, width=2)
    draw.text((220, 90), "5", fill=0, font_size=24)
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


@pytest.fixture
def local(monkeypatch):
    pytest.importorskip("cv2")
    from services import local_ocr

    monkeypatch.setattr(ocr_model, "recognizer", lambda: None)
    monkeypatch.setattr(local_ocr, "recognizer", lambda: lambda crop, pad: ("98", 0.996))
    return local_ocr


def test_model_digest_failure():
    with pytest.raises(ValueError, match="摘要"):
        ocr_model.check_weights(b"broken")


def test_offline_page_keeps_raw_and_local_boxes(local, tmp_path):
    from tools.eval_local_page import recognize

    image = tmp_path / "page.png"
    image.write_bytes(image_data())
    raw = [[[[100, 100], [130, 100], [130, 136], [100, 136]], "88", 0.80]]
    original, payload = recognize(image, lambda path: (raw, None))
    assert original == raw and payload["task"]["mode"] == "replay"
    assert [b["text"] for b in payload["blocks"]] == ["88", "98"]
    item, = payload["result"]["engineering_items"]
    assert item["source_block_ids"] == ["local-b0-1"]
    assert item["review_status"] == "needs_review"


def test_missing_model_fails_before_billing(monkeypatch):
    monkeypatch.setitem(app.config, "HUAWEI_MODE", "sdk")
    monkeypatch.setitem(app.config, "DRAWMIND_OCR_REFINE", True)

    def missing():
        raise FileNotFoundError("本地路径不应返回")

    monkeypatch.setattr(ocr_model, "recognizer", missing)
    monkeypatch.setattr(app_module, "build_ocr_provider", lambda config: pytest.fail("不应调用云"))
    assert any("局部复识" in msg for msg in serve.configuration_errors(app.config, "127.0.0.1"))
    response = app.test_client().post("/api/recognize", data={"file": (io.BytesIO(image_data()), "a.png")})
    assert response.status_code == 502 and "本地路径" not in response.get_data(as_text=True)


def test_demo_does_not_load_model(monkeypatch):
    monkeypatch.setitem(app.config, "DRAWMIND_OCR_REFINE", True)
    monkeypatch.setattr(ocr_model, "recognizer", lambda: pytest.fail("演示不应加载复识模型"))
    response = app.test_client().post("/api/recognize", data={"file": (io.BytesIO(image_data()), "a.png")})
    assert response.status_code == 200 and response.json["provider"] == "demo"


def test_review_keeps_original_and_exports_local_evidence(local, monkeypatch):
    monkeypatch.setitem(app.config, "HUAWEI_MODE", "sdk")
    monkeypatch.setitem(app.config, "DRAWMIND_OCR_REFINE", True)
    original = [
        OCRBlock("88", 100, 100, 30, 36, 0.8, "b001", "88"),
        OCRBlock("1", 115, 157, 20, 25, 0.8, "b002", "1"),
        OCRBlock("5", 218, 90, 19, 26, 0.99, "b003", "5"),
    ]
    provider = SimpleNamespace(
        name="huaweicloud-ocr", recognize=lambda **kw: original, raw_response={"固定响应": "88"}
    )
    monkeypatch.setattr(app_module, "build_ocr_provider", lambda config: provider)
    client = app.test_client()
    data = client.post("/api/recognize", data={"file": (io.BytesIO(image_data()), "a.png")}).json
    assert data["provider"] == data["task"]["provider"] == "huaweicloud-ocr+ppocrv4"
    assert [i["raw_text"] for i in data["engineering_items"]] == ["98", "5"]
    corrected = data["engineering_items"][0]
    (key,) = corrected["source_block_ids"]
    assert key == "local-b001-1" and corrected["review_status"] == "needs_review"
    blocks = {b["block_id"]: b for b in data["blocks"]}
    assert blocks[key]["region_id"] == corrected["region_id"]
    assert blocks["b001"]["text"] == "88" and blocks["b002"]["text"] == "1"
    job_id = data["job_id"]
    path = app.config["OUTPUT_FOLDER"] / f"{job_id}.ocr.json"
    assert json.loads(path.read_text(encoding="utf8")) == provider.raw_response
    excel = client.get(f"/api/export/{job_id}?result_version=1")
    book = load_workbook(io.BytesIO(excel.data))
    assert book["工程条目"]["C2"].value == "98"
    assert key in book["工程条目"]["J2"].value
    assert key in [r[0] for r in book["OCR证据"].values]
    assert book["结构化结果"]["L2"].value == data["provider"]


def test_no_truncation_or_override_on_conflict(local):
    block = OCRBlock("477", 100, 100, 30, 36, 0.7, "b1")
    review = local.LocalReview(image_data(), [block])
    assert review._number(block.to_dict()) is None
    block.text, block.confidence = "88", 0.9999
    assert review._number(block.to_dict()) is None
    block.confidence = 0.7
    review.read = lambda crop, pad: ("98" if pad == 2 else "89", 0.999)
    assert review._number(block.to_dict()) is None
    review.read = lambda crop, pad: ("98", 0.86)
    assert review._number(block.to_dict()) is None


def test_zero_location_and_non_drawing_are_untouched(local):
    blocks = [OCRBlock("88", block_id="b1"), OCRBlock("88", 100, 100, 30, 36, 0.8, "b2")]
    review = local.LocalReview(image_data(), blocks)
    rows = [b.to_dict() for b in blocks]
    assert review.apply(rows, {"b1"}, []) == rows
    assert not review.extra


def test_plain_v_is_not_depth(local):
    block = OCRBlock(
        "Ø9.0 V1.0",
        90,
        95,
        160,
        40,
        0.9,
        "b1",
        polygon=[{"x": x, "y": y} for x, y in [(90, 95), (250, 95), (250, 135), (90, 135)]],
    )
    review = local.LocalReview(image_data(), [block])
    assert review._depth(block.to_dict()) is None


@pytest.mark.parametrize("mark", ["直径", "圆圈", "八字", "反斜杠", "圈内斜杠"])
def test_diameter_requires_protruding_slash_and_two_holes(local, mark):
    image = Image.new("L", (400, 240), 255)
    draw = ImageDraw.Draw(image)
    draw.ellipse((103, 103, 129, 129), outline=0, width=3)
    if mark == "直径":
        draw.line((102, 130, 130, 102), fill=0, width=3)
    elif mark == "圈内斜杠":
        draw.line((107, 125, 125, 107), fill=0, width=3)
    elif mark == "八字":
        draw.line((103, 116, 129, 116), fill=0, width=3)
    elif mark == "反斜杠":
        draw.line((102, 102, 130, 130), fill=0, width=3)
    draw.rectangle((140, 104, 143, 129), fill=0)
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    block = OCRBlock("01.5", 99, 99, 78, 36, 0.999, "b1")
    review = local.LocalReview(buf.getvalue(), [block])
    result = review.apply([block.to_dict()], {"b1"}, [])
    assert result[0]["text"] == ("Ø1.5" if mark == "直径" else "01.5")
    assert block.text == "01.5"
    assert review.apply([block.to_dict()], set(), []) == [block.to_dict()]


@pytest.mark.parametrize("dot,previous,vote,expected", [
    (True, False, ".300", ".300"),
    (False, False, ".300", "300"),
    (True, True, ".300", "300"),
    (True, False, ".800", "300"),
])
def test_leading_dot_requires_ink_and_same_digits(local, dot, previous, vote, expected):
    image = Image.new("L", (400, 240), 255)
    draw = ImageDraw.Draw(image)
    for x in (110, 132, 154):
        draw.ellipse((x, 103, x + 16, 130), outline=0, width=3)
    if dot:
        draw.rectangle((100, 127, 103, 130), fill=0)
    if previous:
        draw.rectangle((90, 104, 94, 130), fill=0)
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    block = OCRBlock("300", 102, 96, 74, 40, 0.999, "b1")
    review = local.LocalReview(buf.getvalue(), [block])
    review.read = lambda crop, pad: (vote, 0.999)
    assert review.apply([block.to_dict()], {"b1"}, [])[0]["text"] == expected


def test_bend_id_requires_matching_table_and_elbow_not_a_dimension_line(local):
    image = Image.new("L", (600, 400), 255)
    draw = ImageDraw.Draw(image)
    draw.ellipse((105, 103, 117, 123), outline=0, width=2)
    draw.line([(105, 128), (139, 128), (145, 143)], fill=0, width=2)
    digit = OCRBlock("2", 100, 100, 23, 28, 0.999, "b1").to_dict()
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    review = local.LocalReview(buf.getvalue(), [])
    assert not review._noise(digit, set())
    assert not review._noise(digit, {"1", "3"})
    assert review._noise(digit, {"1", "2"})
    draw.line((20, 128, 250, 128), fill=0, width=2)
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    assert not local.LocalReview(buf.getvalue(), [])._noise(digit, {"1", "2"})


def test_stacked_labels_need_visible_decimal_and_independent_votes(local):
    image = Image.new("L", (600, 400), 255)
    draw = ImageDraw.Draw(image)
    for y in (100, 135):
        draw.line((105, y, 120, y + 20), fill=0, width=2)
        draw.line((120, y, 105, y + 20), fill=0, width=2)
    draw.rectangle((99, 153, 101, 155), fill=0)
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    review = local.LocalReview(buf.getvalue(), [])
    stack = OCRBlock("××", 95, 96, 35, 65).to_dict()
    rows = [OCRBlock("±1", 155, y, 40, 25).to_dict() for y in (98, 133)]
    review.read = lambda crop, pad: ("X", 0.98)
    assert not review._labels(stack, rows)
    review.read = lambda crop, pad: (".X" if crop[:, :7].min() == 0 else "X", 0.98)
    assert [row[0] for row in review._labels(stack, rows)] == ["X", ".X"]


@pytest.mark.skipif(not ocr_model.MODEL_PATH.is_file(), reason="需先准备可选的本地 PP-OCRv4 权重")
def test_real_model_reads_independent_digits():
    pytest.importorskip("onnxruntime")
    pytest.importorskip("cv2")
    import numpy as np

    image = Image.new("L", (85, 34), 255)
    ImageDraw.Draw(image).text((3, 0), "23.7", fill=0, font_size=28)
    assert ocr_model.recognizer()(np.asarray(image), 2)[0] == "23.7"
