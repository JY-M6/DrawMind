from copy import deepcopy

import pytest
from PIL import Image

from services.scan_tiles import scan_tiles


def quad(x, y, w, h):
    return [(x,y), (x+w,y), (x+w,y+h), (x,y+h)]


def fixture(page, cases):
    iterator = iter(cases)
    def model(tile):
        ox, oy, cw, ch, rows = next(iterator)
        tw, th = tile.size
        assert max(tile.size) <= 3100
        return [([( (x-ox)*tw/cw, (y-oy)*th/ch) for x,y in points],
                 text, score) for points,text,score in rows], None
    return model


def test_original_coordinates_quadrant_and_deduplication():
    page = Image.new("L", (101, 103))
    a = (quad(20,20,10,6), "8ft", .99)
    repeated = (quad(67,67,10,6), "8ft", .96)
    shared = (quad(51,26,5,6), "7ft", .94)
    base = [(quad(12,31,15,9), "base", .99)]
    rows = [(0,0,61,62,[a, a, shared, (quad(14,32,8,6),"bad",.98)]),
            (40,0,61,62,[shared]), (0,41,61,62,[]), (40,41,61,62,[repeated])]
    snapshot = deepcopy(base)
    additions, stats = scan_tiles(page, fixture(page, rows), base, accept_text=lambda _: True)
    assert [a[1] for a in additions] == ["8ft", "7ft", "8ft"]
    for record, expected in zip(additions, [a, shared, repeated]):
        for point, target in zip(record[0], expected[0]):
            assert point == pytest.approx(target)
    assert base == snapshot
    assert stats == dict(tiles=4, inspected=6, accepted=3, rejected=3)


def test_reject_clipped_malformed_and_predicate_failure():
    page = Image.new("L", (100,100))
    a = quad(20,20,10,6)
    rows = [(0,0,60,60,[(a,"ambiguous",.9), (a,"good",float("nan")),
             (a,"good",1.001), (quad(1,20,10,6),"good",.9),
             ([a[0],a[2],a[1],a[3]],"good",.9), (a,"a"*129,.9)]),
            (40,0,60,60,[]), (0,40,60,60,[]), (40,40,60,60,[])]
    result, stats = scan_tiles(page, fixture(page, rows), [], accept_text=lambda s:s=="good")
    assert result == [] and stats["rejected"] == 6


def test_reject_unbounded_input_before_model():
    with Image.new("L", (4000,3100)) as page:
        def unexpected(_):
            pytest.fail("out-of-bounds image must not invoke OCR")
        result, stats = scan_tiles(page, unexpected, [], accept_text=lambda _:True)
        assert result == [] and stats["tiles"] == 0
