import pytest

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


@pytest.mark.parametrize(
    "location",
    [
        [[1, 1], [5, 5], [5, 5], [8, 2]],  # 重复点
        [[1, 1], [2, 2], [3, 3], [4, 4]],  # 共线
        [[1, 1], [5, 1], [5, 5], [float("nan"), 2]],  # 非有限
    ],
)
def test_invalid_quad_does_not_fall_back_to_rect(location):
    item = _parse_ocr_payload(
        {"words_result": [{"words": "R5", "location": location}]}
    )[0].to_dict()

    # 四点被判非法时，矩形必须一并清零，否则前端会用矩形补出假证据。
    assert item["polygon"] is None
    assert item["left"] == item["top"] == item["width"] == item["height"] == 0.0


def test_valid_rect_location_is_kept_without_polygon():
    item = _parse_ocr_payload(
        {"words_result": [{"words": "R5", "location": [10, 20, 40, 50]}]}
    )[0].to_dict()

    assert item["polygon"] is None
    assert (item["left"], item["top"], item["width"], item["height"]) == (
        10.0,
        20.0,
        30.0,
        30.0,
    )
