"""斜圈恢复须有同一原图标注内的完整字形证据。"""

import pytest


def _poly(rect):
    x, y, r, d = rect
    return [{"x": i, "y": j} for i, j in ((x, y), (r, y), (r, d), (x, d))]


def _paint(kind):
    cv2 = pytest.importorskip("cv2")
    import numpy as np

    gray = np.full((200, 410), 255, dtype=np.uint8)
    cv2.putText(gray, "4X", (28, 82), cv2.FONT_HERSHEY_SIMPLEX, 1.24, 0, 2, cv2.LINE_8)
    cv2.putText(gray, ".28", (135, 82), cv2.FONT_HERSHEY_SIMPLEX, 1.24, 0, 2, cv2.LINE_8)
    ink = 175 if kind == "pale" else 0
    if kind in {"ring", "complete", "broken", "pale", "adjacent"}:
        cv2.circle(gray, (108, 68), 14, ink, 2)
    if kind in {"slash", "complete", "broken", "pale", "adjacent"}:
        cv2.line(gray, (96, 85), (119, 51), 0, 2)
    if kind == "broken":
        gray[55:81, 90:100] = 255  # 切开左侧圆弧，斜线和其余字符仍完整
    if kind == "adjacent":
        cv2.circle(gray, (212, 68), 14, 0, 2)
        cv2.line(gray, (200, 85), (223, 51), 0, 2)
    x, y, w, h = cv2.boundingRect((gray < 240).astype(np.uint8))
    rect = (x - 2, y - 2, x + w + 2, y + h + 2)
    return gray, rect


def test_exact_internal_ring_and_no_numeric_change():
    gray, rect = _paint("complete")
    from services.cad_symbols import recover_repeated_diameter

    assert recover_repeated_diameter(gray, rect, "4X .28", _poly(rect)) == ("4X Ø.28", rect, None)
    assert recover_repeated_diameter(gray, rect, "4X Ø.28", _poly(rect)) is None
    assert recover_repeated_diameter(gray, rect, "4X .280", _poly(rect)) is None
    assert recover_repeated_diameter(gray, rect, "14X .28", _poly(rect)) is None
    assert recover_repeated_diameter(gray, rect, "4X .28", None) is None


@pytest.mark.parametrize("kind", ["plain", "ring", "slash", "broken", "pale", "adjacent"])
def test_broken_or_non_unique_symbols_are_not_taken(kind):
    gray, rect = _paint(kind)
    from services.cad_symbols import recover_repeated_diameter

    assert recover_repeated_diameter(gray, rect, "4X .28", _poly(rect)) is None


def test_do_not_use_neighbor_polygon_or_padding():
    gray, rect = _paint("complete")
    from services.cad_symbols import recover_repeated_diameter

    x, y, r, d = rect
    partial = (126, y, r, d)
    assert recover_repeated_diameter(gray, partial, "4X .28", _poly(partial)) is None
    assert recover_repeated_diameter(gray, partial, "4X .28", _poly(rect)) is None
    assert recover_repeated_diameter(gray, rect, "4X .28", _poly((x - 12, y, r, d))) is None
