"""本地公差与低对比线图回归，人工构造的像素与固定读数不作实测精度。"""

import pytest
from PIL import Image, ImageDraw

from services.ocr_model import restore_contrast
from services.ocr_provider import OCRBlock
from services.vertical_ocr import needs_turn, replacements


def test_sparse_gray_sheet_restores_contrast_without_modifying_source():
    page = Image.new("RGB", (320, 220), "lightgray")
    ImageDraw.Draw(page).line((25, 60, 230, 60), fill=(110, 110, 110), width=2)
    out = restore_contrast(page)
    assert out.mode == page.mode and out.size == page.size
    assert out.getpixel((40, 60)) == (0, 0, 0)
    assert out.getpixel((40, 70)) == (255, 255, 255)
    assert page.getpixel((40, 60)) == (110, 110, 110)


@pytest.mark.parametrize("shade, ink, width", [(255, 0, 1), (232, 214, 4), (232, 120, 80), (150, 33, 2)])
def test_no_contrast_change_for_normal_flat_dense_and_dark_pages(shade, ink, width):
    page = Image.new("L", (200, 200), shade)
    ImageDraw.Draw(page).line((5, 100, 190, 100), fill=ink, width=width)
    assert restore_contrast(page) is page


def test_turn_hint_requires_nearby_digit_and_symmetric_replacement_is_guarded():
    a = OCRBlock("50.", 210, 210, 40, 40, 0.84, "a")
    b = OCRBlock("7", 208, 253, 39, 40, 0.97, "b")
    assert needs_turn([a, b], 800, 600)
    assert not needs_turn([a], 800, 600)
    b.left = 320
    assert not needs_turn([a, b], 800, 600)
    sym = OCRBlock("86 ±0.05", 202, 155, 54, 150, 0.96, "rot")
    assert list(replacements([a.to_dict()], [sym], {"a"}, 800, 600, []))
    assert not list(replacements([a.to_dict()], [sym], set(), 800, 600, []))
    sym.confidence = 0.72
    assert not list(replacements([a.to_dict()], [sym], {"a"}, 800, 600, []))


@pytest.mark.parametrize("vertical", [True, False])
def test_separate_deviations_need_three_unique_boxes(vertical):
    pytest.importorskip("cv2")
    from services.stacked_dimensions import stacked

    def block(key, text, x, y, w):
        coords = (y, 600 - x - w, 40, w) if vertical else (x, y, w, 40)
        return OCRBlock(text, *coords, 0.95, key)

    base = block("size", "6.0", 120, 150, 70)
    upper = block("top", "/+0.1)", 198, 110, 88)
    lower = block("low", "0.0", 214, 150, 66)

    def read(*rows):
        return list(stacked(None, rows, vertical=vertical))

    assert read(base, upper, lower)[0][0] == "6.0 +0.1/0.0"
    assert not read(base, upper)
    assert not read(base, upper, lower, block("other", "7.0", 108, 150, 80))
    assert not read(base, upper, block("far", "0.0", 330, 150, 66))
    assert not read(base, upper, block("unsigned", "0.2", 214, 150, 66))
    assert not read(base, block("negative", "-0.3", 198, 110, 88), lower)


def test_vertical_touching_pair_preserves_original_bounds():
    cv2 = pytest.importorskip("cv2")
    import numpy as np
    from services.guided_sizes import touching_pair

    page = np.full((400, 600), 255, np.uint8)
    for x in (161, 181):
        cv2.rectangle(page, (x, 100), (x + 15, 130), 0, 2)
    page[115, 176:182] = 0
    page[138:140, 125:245] = 0
    box = (94, 398, 136, 444)

    def read(second):
        votes = iter(("88", "8", second))
        return touching_pair(np.rot90(page), box, "8", 0.74, lambda crop: (next(votes), 0.99))

    assert read("8") == ("88", box, 0.99)
    assert not read("6")
    page[138:140] = 255
    assert not read("8")


def test_inclined_limits_require_visible_zero_and_no_depth_tail(monkeypatch):
    cv2 = pytest.importorskip("cv2")
    import numpy as np
    from services import tilted_dimensions
    from services.stacked_dimensions import inclined_limits

    # 固定为已经旋正的坐标，只隔离验证识别后的几何约束。
    page = np.full((250, 410), 255, np.uint8)
    for x in [203, 226, 259, 277]:
        page[55:80, x:x + 10] = 0
    page[77:80, 248:251] = 0
    cv2.circle(page, (133, 106), 12, 0, 2)
    cv2.line(page, (123, 122), (143, 90), 0, 2)
    for x in [154, 172, 221]:
        page[94:119, x:x + 11] = 0

    def detect(zero="0"):
        _, labels, stats, _ = cv2.connectedComponentsWithStats((page < 215).astype(np.uint8))
        parts = stats[1:]
        ids = sorted(np.flatnonzero(parts[:, 1] < 83), key=lambda i: (parts[i, 3] < 6, parts[i, 0]))
        monkeypatch.setattr(tilted_dimensions, "_rows", lambda *a: [(ids, 2, [], 0, 25)])
        reads = iter(["+0.01", "32", zero])
        return list(inclined_limits(page, labels, parts, [], set(), [], lambda crop: (next(reads), 0.99)))

    assert detect()[0][0] == "Ø32 +0.01/0"
    assert not detect("8")
    cv2.line(page, (283, 92), (315, 92), 0, 2)
    for end in [(299, 92), (285, 108), (313, 108)]:
        cv2.line(page, (299, 124), end, 0, 2)
    assert not detect()
    page[:, 280:] = 255
    page[94:119, 221:232] = 255
    assert not detect()


def test_letter_o_needs_a_hole_and_consistent_numeric_reread(monkeypatch):
    pytest.importorskip("cv2")
    import numpy as np
    from services import cad_symbols

    gray = np.zeros((180, 640), np.uint8)
    box = (100, 60, 550, 110)
    poly = [{"x": x, "y": y} for x, y in [(100, 60), (550, 60), (550, 110), (100, 110)]]
    marks = [(-48, 37, 52, "Ø")] + [(i * 36 + 2, 20, 42, "") for i in range(10)]
    monkeypatch.setattr(cad_symbols, "_glyphs", lambda *a, **kw: marks)

    def recover(text, value="2.50", score=0.99):
        return cad_symbols.recover_hole(gray, box, text, poly, lambda crop: (value, score))

    assert recover("2.5O THRU ALL")[0] == "Ø2.50 THRU ALL"
    assert not recover("2.5O THRU ALL", "2.58")
    assert not recover("2.5O THRU ALL", score=0.7)
    assert not recover("DWG-2.5O")
    marks.pop(0)
    assert not recover("2.5O THRU ALL")
    marks.extend([(376, 20, 42, "")] * 4)
    assert recover("M3xO.5 - 6H THRU ALL", "0.5")[0] == "M3x0.5 - 6H THRU ALL"
    assert not recover("M3xO.5 - 6H THRU ALL", "0.8")


def test_countersink_requires_both_marks_in_order(monkeypatch):
    pytest.importorskip("cv2")
    import numpy as np
    from services import cad_symbols

    page = np.full((200, 680), 255, np.uint8)
    poly = [{"x": x, "y": y} for x, y in [(240, 60), (590, 60), (590, 110), (240, 110)]]
    marks = [(-180, 92, 44, "⌵"), (-52, 42, 50, "Ø")]
    monkeypatch.setattr(cad_symbols, "_glyphs", lambda *a, **kw: marks)

    def recover():
        return cad_symbols.recover_hole(page, (240, 60, 590, 110), "9.40×90.00°", poly, None)

    assert recover()[:2] == ("⌵ Ø9.40×90.00°", (60, 60, 590, 110))
    assert not cad_symbols.recover_hole(page, (240, 60, 590, 110), "011.0×90°", poly, None)
    assert cad_symbols.recover_hole(page, (240, 60, 590, 110), "0.5×90°", poly, None)
    marks.pop(0)
    assert not recover()
