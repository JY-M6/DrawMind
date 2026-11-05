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


# ---------- 华为云真实响应契约（2026-11-02 核对官方 API 文档） ----------


def test_real_huawei_response_shape_is_parsed():
    """真实响应是 result.words_block_list + 四点 location + float confidence。"""

    blocks = _parse_ocr_payload(
        {
            "result": {
                "direction": -1.0,
                "words_block_count": 1,
                "words_block_list": [
                    {
                        "words": "Ø32×120",
                        "confidence": 0.9999,
                        "location": [[517, 447], [540, 504], [505, 518], [482, 461]],
                        "char_list": [],
                    }
                ],
            }
        }
    )
    item = blocks[0].to_dict()

    assert item["text"] == "Ø32×120"
    assert item["confidence"] == 0.9999
    assert len(item["polygon"]) == 4
    # 外接矩形：x 482—540，y 447—518
    assert (item["left"], item["top"], item["width"], item["height"]) == (
        482.0,
        447.0,
        58.0,
        71.0,
    )


def test_confidence_in_nested_object_is_not_dropped():
    """旧接口把置信度包在 {"confidence": 0.99, ...} 里，不能静默变成 None。"""

    item = _parse_ocr_payload(
        {"words_result": [{"words": "R5", "confidence": {"confidence": 0.99, "words": ["R5"]}}]}
    )[0].to_dict()

    assert item["confidence"] == 0.99


def test_direction_uncorrected_is_accepted_and_corrected_is_detected():
    from services.ocr_provider import _response_direction

    assert _response_direction({"result": {"direction": -1.0}}) == -1.0
    assert _response_direction({"result": {"direction": 90.0}}) == 90.0
    assert _response_direction({"result": {}}) is None


def test_cloud_error_body_is_reported_with_its_own_reason():
    """400 的 body 是 {error_code, error_msg}，不在 result 里。"""

    from services.ocr_provider import _response_error

    error = _response_error(
        {"error_code": "AIS.0103", "error_msg": "The image size does not meet the requirements."}
    )
    assert error is not None
    assert error["code"] == "AIS.0103"
    assert _response_error({"result": {"words_block_list": []}}) is None


def test_missing_direction_is_not_silently_accepted():
    """响应里没有 direction 时必须拒绝，不能当成「未校正」放行。

    方向未知就无法确认坐标还在原图坐标系里——服务端做了倾斜校正时坐标会
    静默错位，而越界校验未必能发现。这里必须 fail-closed。
    """
    from services.ocr_provider import _response_direction

    assert _response_direction({"result": {}}) is None
    assert _response_direction({"result": {"direction": None}}) is None
    assert _response_direction({"result": {"direction": "abc"}}) is None
    assert _response_direction({}) is None
