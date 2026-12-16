import pytest

from services.engineering import parse_engineering_items
from services.item_review import _expression
from services.textnorm import normalize_line


def parse(*lines, allow=True):
    return parse_engineering_items(
        list(lines), [{"allow_bare_number": allow, "block_ids": [f"b{i}"]}
                      for i in range(len(lines))]
    )


@pytest.mark.parametrize("line,value,unit", [
    ("""5'-2" """, 62, "inch"),
    ("5′2″", 62, "inch"),
    ("""26'-8 1/2" """, 320.5, "inch"),
    ("26′−8½″", 320.5, "inch"),
    ("1′-⅞″", 12.875, "inch"),
    ('3/8"', 0.375, "inch"),
    ('24"', 24, "inch"),
    ("9.25 M.", 9.25, "m"),
    ("9,25 m", 9.25, "m"),
    ("2.5cm", 2.5, "cm"),
])
def test_explicit_length_is_one_item_and_preserves_evidence(line, value, unit):
    item, = parse(line)
    assert (item["value"], item["unit"]) == (value, unit)
    assert item["raw_text"] == normalize_line(line)
    assert item["source_block_ids"] == ["b0"]
    reviewed = _expression(line)
    assert (reviewed["value"], reviewed["unit"]) == (value, unit)


@pytest.mark.parametrize("line", [
    '1-2"', "1′-2", '5′-12"', '5′-2 3/2"', '5′-2 1/0"',
    '5′-2" = 1′-0"', """3/4" = 1'-0" """, '-2"', '5′--2"',
])
def test_ambiguous_quoted_fragment_never_becomes_bare_dimensions(line):
    assert parse(line) == []


def test_drawing_scope_and_distinct_occurrences():
    assert parse("5′-2″", "9.25 M.", allow=False) == []
    first, second = parse("5′-2″", "5′-2″")
    assert first["source_block_ids"] == ["b0"]
    assert second["source_block_ids"] == ["b1"]
    assert first["item_id"] != second["item_id"]


def test_document_keeps_explicit_units_over_sheet_default():
    from services.extractor import parse_document

    def block(key, text, x, y):
        return dict(block_id=key, text=text, left=x, top=y, width=80, height=24, confidence=.99)

    result = parse_document(
        [block("note", "ALL DIMENSIONS IN MM", 100, 600),
         block("a", "5′-2″", 250, 220), block("b", "9.25 M.", 500, 220)],
        image_meta={"image_width": 1000, "image_height": 800},
    )
    assert result["default_length_unit"] == "mm"
    assert [(it["value"], it["unit"], it["source_block_ids"]) for it in result["engineering_items"]] == [
        (62, "inch", ["a"]), (9.25, "m", ["b"]),
    ]
