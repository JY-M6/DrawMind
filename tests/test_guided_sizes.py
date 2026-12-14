"""尺寸线旁漏框、竖排残字和粘连数字的几何回归。读数为固定输入，不计入实测。"""

import pytest

from services.ocr_provider import OCRBlock
from services.vertical_ocr import replacements


def test_rotated_fragment_requires_strong_unique_text_and_view():
    b = OCRBlock("51", 300, 300, 43, 41, 0.995, "rot")
    old = OCRBlock("5", 303, 320, 35, 19, 0.99, "view").to_dict()

    def found(blocks, excluded=()):
        return list(replacements(blocks, [b], {"view"}, 800, 600, excluded))

    assert found([old]) == [(b, ["view"])]
    assert not found([{**old, "text": "8"}])
    assert not found([{**old, "text": "51"}])
    assert not found([{**old, "block_id": "title"}])
    assert not found([old, {**old, "text": "1"}])
    assert not found([old], [(300, 300, 350, 350)])
    assert not found([])


@pytest.fixture
def sheet():
    pytest.importorskip("cv2")
    import numpy as np

    return np.full((400, 640), 255, dtype=np.uint8)


def _small(page):
    import cv2

    cv2.putText(page, "8", (201, 166), cv2.FONT_HERSHEY_SIMPLEX, 1, 0, 2)
    page[174:176, 160:275] = 0
    page[95:222, 196:198] = 0


@pytest.mark.parametrize("vertical", [False, True])
def test_small_size_by_guide_and_overlap_guard(sheet, vertical):
    import numpy as np
    from services.guided_sizes import guided_sizes

    _small(sheet)
    if vertical:
        sheet = np.rot90(sheet)
    rows = list(guided_sizes(sheet, [], lambda crop: ("8", 0.998)))
    assert len(rows) == 1
    text, (l, u, r, d), score = rows[0]
    x, y = (155, 640 - 210) if vertical else (210, 155)
    assert l <= x <= r and u <= y <= d and text == "8"
    assert not list(guided_sizes(sheet, [(l, u, r, d)], lambda crop: pytest.fail("不应覆盖已有框")))
    assert not list(guided_sizes(sheet, [], lambda crop: ("8", 0.83)))


def test_guide_does_not_allow_clipped_decimal_or_missing_baseline(sheet):
    from services.guided_sizes import guided_sizes

    _small(sheet)
    sheet[163:167, 199:202] = 0
    assert not list(guided_sizes(sheet, [], lambda crop: ("8", 0.999)))
    sheet[163:167, 199:202] = 255
    sheet[174:176] = 255
    assert not list(guided_sizes(sheet, [], lambda crop: ("8", 0.999)))


def _joined(sheet):
    poly = [{"x": x, "y": y} for x, y in [(100, 80), (256, 80), (256, 130), (100, 130)]]
    for x in (108, 127, 215, 230):
        sheet[88:119, x:x + 10] = 0
    return OCRBlock("9614", 100, 80, 156, 50, 0.99, "raw", "9614", poly)


def test_split_needs_divider_and_reconstruction(sheet):
    from services.guided_sizes import split_sizes

    b = _joined(sheet)

    def verify(second):
        words = iter(["96", second])
        return split_sizes(sheet, b, lambda crop: (next(words), 0.999))

    assert not verify("14")
    sheet[103:130, 169:171] = 0
    result = verify("14")
    assert [r[0] for r in result] == ["96", "14"]
    assert result[0][1][2] < result[1][1][0]
    assert not verify("17")
    # 孔深符号上横与中竖都可见，不能仅凭两组数字的间距拆开。
    sheet[92:94, 154:187] = 0
    sheet[93:122, 169:171] = 0
    assert not verify("14")


def test_short_divider_must_not_join_eight_and_five(sheet):
    import cv2
    from services.guided_sizes import guided_sizes

    for x, digit in [(201, "8"), (229, "5")]:
        cv2.putText(sheet, digit, (x, 166), cv2.FONT_HERSHEY_SIMPLEX, 1, 0, 2)
    sheet[174:176, 160:275] = 0
    read = lambda crop: ("85", 0.999)
    assert list(guided_sizes(sheet, [], read))
    sheet[155:222, 224:226] = 0
    assert not list(guided_sizes(sheet, [], read))


@pytest.mark.parametrize("vertical", [False, True])
def test_decimal_split_preserves_reading_direction_and_dot(sheet, vertical):
    import numpy as np
    from services.guided_sizes import split_sizes

    _joined(sheet)
    sheet[103:130, 169:171] = 0
    sheet[88:119, 245:255] = 0
    sheet[88:119, 260:270] = 0
    sheet[115:119, 121:125] = 0
    corners = [(100, 80), (282, 80), (282, 130), (100, 130)]
    if vertical:
        sheet = np.rot90(sheet)
        corners = [(y, 640 - x) for x, y in corners]
    poly = [{"x": x, "y": y} for x, y in corners]
    x, y = zip(*corners)
    b = OCRBlock("9.61413", min(x), min(y), max(x)-min(x), max(y)-min(y), 0.99, "raw", "9.61413", poly)
    words = iter(["9.6", "1413"])
    rows = split_sizes(sheet, b, lambda crop: (next(words), 0.999))
    assert [r[0] for r in rows] == ["9.6", "1413"]
    assert rows[0][1][1] > rows[1][1][3] if vertical else rows[0][1][2] < rows[1][1][0]
