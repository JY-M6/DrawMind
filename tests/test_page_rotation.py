from io import BytesIO

import pytest
from PIL import Image

from services.ocr_provider import OCRBlock
from services.page_rotation import PageRotation, working_png


@pytest.mark.parametrize("turn,working_corner,expected", [
    (0, (0, 0), (0, 0)), (90, (0, 0), (0, 5)),
    (180, (0, 0), (8, 5)), (270, (0, 0), (8, 0)),
])
def test_real_pixels_and_evidence_boundaries(turn, working_corner, expected):
    out = BytesIO()
    with Image.new("RGBA", (8, 5)) as source:
        source.putpixel((0, 0), (211, 20, 5, 255))
        source.save(out, "PNG")
    uploaded = out.getvalue()
    data, transform = working_png(uploaded, turn)
    assert transform.original_point(*working_corner) == expected
    with Image.open(BytesIO(data)) as work:
        assert work.mode == "RGB"
        assert work.size == transform.working_size
        red = next((x,y) for y in range(work.height) for x in range(work.width)
                   if work.getpixel((x,y)) == (211,20,5))
        assert transform.original_point(red[0]+.5, red[1]+.5) == (.5,.5)
        assert work.getpixel(((red[0]+2)%work.width, red[1])) == (255,255,255)
    assert out.getvalue() == uploaded


@pytest.mark.parametrize("turn", [0,90,180,270])
def test_round_trip_rectangles_and_equal_text(turn):
    f = PageRotation(11, 6, turn)
    inverse = PageRotation(*f.working_size, (-turn)%360)
    for x,y in ((0,0), f.working_size, (.25, 1.75)):
        assert inverse.original_point(*f.original_point(x,y)) == (x,y)
    block_a = OCRBlock("25", 0, 0, 2, 1, .99, "a")
    block_b = OCRBlock("25", 0, 2, 2, 1, .99, "b")
    a,b = map(f.original_block, (block_a, block_b))
    assert (a.left,a.top) != (b.left,b.top)
    assert inverse.original_block(a) == block_a
    assert inverse.original_block(b) == block_b


def test_polygon_and_bad_input():
    r = PageRotation(11, 6, 90)
    polygon = [dict(x=x,y=y) for x,y in [(1,2),(4,2),(5,5),(2,5)]]
    block = OCRBlock("25", 100, 200, 3, 4, .9, "one", polygon=polygon)
    a = r.original_block(block)
    assert (a.left,a.top,a.width,a.height) == (2,1,3,4)
    assert a.block_id == "one" and a.confidence == .9 and block.polygon == polygon
    for box in (dict(left=-.0001,top=2,width=2,height=2),
                dict(left=0,top=0,width=0,height=3),
                dict(left=float("nan"),top=0,width=2,height=3)):
        with pytest.raises(ValueError):
            r.original_bbox(box)
    block.polygon = []
    with pytest.raises(ValueError):
        r.original_block(block)
    with pytest.raises(ValueError):
        PageRotation(8, 5, 89)
