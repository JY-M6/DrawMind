"""用真实 /api/recognize 响应验证前端可消费的字段，避免只测手写契约桩。

对应用户评审意见：启用 result.fields 后，工程条目与旧键补充字段不能丢。
"""

import io
import re

import pytest
from PIL import Image

from app import app


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setitem(app.config, "UPLOAD_FOLDER", tmp_path / "uploads")
    monkeypatch.setitem(app.config, "OUTPUT_FOLDER", tmp_path / "outputs")
    monkeypatch.setitem(app.config, "HUAWEI_MODE", "demo")
    return app.test_client()


def _png() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), "white").save(buffer, format="PNG")
    return buffer.getvalue()


def test_real_response_supports_contract_consumption(client):
    text = (
        "零件号：JX-2024-001\n"
        "图纸名称：传动轴\n"
        "材料：45钢\n"
        "尺寸：4-Φ10，M8×1.25-6H，Ra3.2\n"
        "技术要求\n"
        "1. 未注圆角R2。"
    )
    response = client.post(
        "/api/recognize",
        data={"file": (io.BytesIO(_png()), "sample.png"), "demo_text": text},
        content_type="multipart/form-data",
    )

    assert response.status_code == 200
    payload = response.get_json()
    result = payload["result"]

    # 与前端 adaptDocument 同一兜底规则；#8 合并后会直接使用真实 block_id。
    block_ids = [
        block.get("block_id") or f"b{index + 1:03d}"
        for index, block in enumerate(payload["blocks"])
    ]
    assert block_ids and all(block_ids)
    # task 一旦存在，前端就不再回填默认值，模式字段必须随 task 下发；
    # 本分支尚未包含 T05 的 task 结构，存在时才校验。
    task = payload.get("task")
    if task:
        assert task["provider"] == "demo"
        assert task["mode"] == "demo"

    fields = result["fields"]
    items = result["engineering_items"]
    assert fields and items

    # 与前端 toBlockId 同一归一：真实 block_id 优先，找不到时才把 block-N 当索引。
    def to_block_id(raw: str) -> str:
        raw = str(raw or "")
        if raw in block_ids:
            return raw
        match = re.fullmatch(r"block-(\d+)", raw)
        if match:
            index = int(match.group(1))
            if 0 <= index < len(block_ids):
                return block_ids[index]
        return raw

    # 前端把基础字段与工程条目合成一份字段清单，来源必须都能落到 blocks。
    for entry in [*fields, *items]:
        assert {to_block_id(item) for item in entry["source_block_ids"]} <= set(block_ids)
        assert entry["review_status"] in {
            "unreviewed",
            "needs_review",
            "confirmed",
            "not_applicable",
        }

    assert any(item["type"] == "diameter" and item["quantity"] == 4 for item in items)
    assert any(
        item["type"] == "thread" and item["thread"]["tolerance_class"] == "6H"
        for item in items
    )
    assert any(item["type"] == "roughness" for item in items)

    # 旧键仍保留，前端补充字段时不能把工程信息丢掉。
    assert "4-Ø10" in result["dimensions"]
    assert result["remarks"]
