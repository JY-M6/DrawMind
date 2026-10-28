from services.ocr_provider import _parse_ocr_payload


def test_rotated_polygon_and_ids_preserved():
    blocks = _parse_ocr_payload({"result": {"words_block_list": [
        {"words": ""},
        {"words": "材料45钢", "location": [[20, 40], [10, 20], [40, 10], [50, 30]]},
    ]}})
    item = blocks[0].to_dict()
    assert item["block_id"] == "b002"
    assert item["text_raw"] == "材料45钢"
    assert item["polygon"] == [{"x": 40.0, "y": 10.0}, {"x": 50.0, "y": 30.0}, {"x": 20.0, "y": 40.0}, {"x": 10.0, "y": 20.0}]
    assert item["confidence"] is None


def test_missing_coordinates_and_bad_confidence_are_not_invented():
    item = _parse_ocr_payload({"words_result": [{"words": "R5", "confidence": float("nan")} ]})[0].to_dict()
    assert item["polygon"] is None
    assert item["confidence"] is None


def test_invalid_polygon_is_not_a_real_quad():
    item = _parse_ocr_payload({"words_result": [{"words": "R5", "location": [[1, 1]] * 4}]})[0].to_dict()
    assert item["polygon"] is None
