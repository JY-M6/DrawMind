import base64
import io

from app import app


SAMPLE_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8"
    "/x8AAusB9Y9Z17sAAAAASUVORK5CYII="
)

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
