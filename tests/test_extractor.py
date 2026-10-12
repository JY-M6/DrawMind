from services.extractor import build_blocks, extract_structured, normalize_engineering_text


def demo_blocks():
    lines = [
        "零件号：JX-2024-001",
        "图纸名称：传动轴组件",
        "材料：45钢",
        "尺寸：Ø32×120，M8×1.25，R5，120±0.05 mm",
        "技术要求",
        "1. 未注圆角R2。",
        "备注：装配时注意方向标记。",
        "DWG-2024-001-A",
    ]
    return build_blocks(lines)


def test_demo_pipeline_extracts_fields():
    result = extract_structured(demo_blocks(), "demo.png")

    assert result["title"] == "传动轴组件"
    assert "JX-2024-001" in result["part_numbers"]
    assert "DWG-2024-001-A" in result["part_numbers"]
    assert "Ø32×120" in result["dimensions"]
    assert "M8×1.25" in result["dimensions"]
    assert result["materials"] == ["45钢"]
    assert "1. 未注圆角R2。" in result["remarks"]
    assert "装配时注意方向标记。" in result["remarks"]


def test_normalizes_engineering_symbols():
    value = normalize_engineering_text("Φ２０ x ３０ 120±0.05")
    assert "Ø20×30" in value


def test_coordinate_sorting_rebuilds_reading_order():
    blocks = [
        {"text": "第二行", "left": 10, "top": 100},
        {"text": "第一行右", "left": 100, "top": 20},
        {"text": "第一行左", "left": 10, "top": 22},
    ]
    result = extract_structured(blocks, "order.png")
    assert result["lines"] == ["第一行左 第一行右", "第二行"]


def test_huawei_ocr_v1_words_block_list_is_parsed():
    from services.ocr_provider import _parse_ocr_payload

    payload = {
        "result": {
            "words_block_list": [
                {
                    "words": "尺寸：20×30",
                    "location": [[10, 20], [110, 20], [110, 40], [10, 40]],
                    "confidence": 0.98,
                }
            ]
        }
    }
    blocks = _parse_ocr_payload(payload)
    assert len(blocks) == 1
    assert blocks[0].text == "尺寸：20×30"
    assert blocks[0].left == 10
    assert blocks[0].top == 20
    assert blocks[0].width == 100
    assert blocks[0].height == 20
    assert blocks[0].confidence == 0.98


def test_electrical_extra_fields_are_extracted():
    lines = [
        "设备编号：EL-2024-018",
        "图纸名称：电机启停控制回路",
        "额定电压：AC220V",
        "导线规格：BV2.5 mm2",
        "功能：正反转控制",
        "备注：必须可靠接地。",
    ]
    result = extract_structured(build_blocks(lines), "electrical.png")
    assert result["title"] == "电机启停控制回路"
    assert "EL-2024-018" in result["part_numbers"]
    assert result["voltage"] == "AC220V"
    assert result["wire_spec"] == "BV2.5 mm2"
    assert result["function"] == "正反转控制"
