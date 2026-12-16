"""Explicit quarter-turn working images and original-pixel evidence."""

from dataclasses import dataclass, replace
from io import BytesIO
from math import isfinite

from PIL import Image

from services.ocr_provider import OCRBlock


@dataclass(frozen=True)
class PageRotation:
    width: int
    height: int
    clockwise: int

    def __post_init__(self):
        if any(type(n) is not int or n <= 0 for n in (self.width, self.height)):
            raise ValueError("Invalid source dimensions")
        if type(self.clockwise) is not int or self.clockwise not in (0, 90, 180, 270):
            raise ValueError("Expected clockwise degrees: 0, 90, 180 or 270")

    @property
    def working_size(self):
        return (self.height, self.width) if self.clockwise in (90, 270) else (self.width, self.height)

    def original_point(self, x, y):
        w, h = self.working_size
        if not all(type(n) in (int, float) and isfinite(n) for n in (x, y)):
            raise ValueError("Non-finite or non-numeric point")
        if not (0 <= x <= w and 0 <= y <= h):
            raise ValueError("Point outside working image")
        if self.clockwise == 90:
            return y, self.height - x
        if self.clockwise == 180:
            return self.width - x, self.height - y
        if self.clockwise == 270:
            return self.width - y, x
        return x, y

    def original_polygon(self, polygon):
        if not isinstance(polygon, (list, tuple)) or len(polygon) != 4:
            raise ValueError("Expected four evidence points")
        try:
            points = [self.original_point(p["x"], p["y"]) for p in polygon]
        except (KeyError, TypeError) as exc:
            raise ValueError("Invalid evidence points") from exc
        # Require a convex, nondegenerate ordered quadrilateral.
        turns = []
        for i, (x, y) in enumerate(points):
            u, v = points[(i + 1) % 4]
            a, b = points[(i + 2) % 4]
            turns.append((u - x) * (b - v) - (v - y) * (a - u))
        if not (all(t > 0 for t in turns) or all(t < 0 for t in turns)):
            raise ValueError("Degenerate or unordered evidence polygon")
        return [{"x": x, "y": y} for x, y in points]

    def original_bbox(self, box):
        x, y, w, h = (box.get(k) for k in ("left", "top", "width", "height"))
        if not all(type(n) in (int, float) and isfinite(n) for n in (x, y, w, h)) or w <= 0 or h <= 0:
            raise ValueError("Invalid evidence rectangle")
        return _bounds(self.original_polygon([
            {"x": a, "y": b} for a, b in ((x, y), (x+w, y), (x+w, y+h), (x, y+h))
        ]))

    def original_block(self, block: OCRBlock) -> OCRBlock:
        """Keep text and identity; a malformed supplied polygon does not fall back to its rectangle."""
        if block.polygon is not None:
            polygon = self.original_polygon(block.polygon)
            box = _bounds(polygon)
        else:
            polygon = None
            box = self.original_bbox({k:getattr(block, k) for k in ("left", "top", "width", "height")})
        return replace(block, polygon=polygon, **box)


def _bounds(polygon):
    xs, ys = [p["x"] for p in polygon], [p["y"] for p in polygon]
    return dict(left=min(xs), top=min(ys), width=max(xs)-min(xs), height=max(ys)-min(ys))


def working_png(source_bytes: bytes, clockwise: int) -> tuple[bytes, PageRotation]:
    """Return a lossless RGB working copy and transform. Never modify or auto-orient the source."""
    with Image.open(BytesIO(source_bytes)) as source:
        if source.getexif().get(274, 1) != 1 or getattr(source, "n_frames", 1) != 1:
            raise ValueError("Ambiguous image orientation or frame")
        rotation = PageRotation(*source.size, clockwise)
        turn = {90: Image.Transpose.ROTATE_270, 180: Image.Transpose.ROTATE_180,
                270: Image.Transpose.ROTATE_90}.get(clockwise)
        with source.convert("RGBA") as rgba, Image.new("RGB", source.size, "white") as rgb:
            rgb.paste(rgba, mask=rgba.getchannel("A"))
            rgb.info.clear()
            with BytesIO() as out:
                if turn is None:
                    rgb.save(out, "PNG")
                else:
                    with rgb.transpose(turn) as rotated:
                        rotated.save(out, "PNG")
                return out.getvalue(), rotation
