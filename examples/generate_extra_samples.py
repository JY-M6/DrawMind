# -*- coding: utf-8 -*-
"""生成两张补充示例图纸（盘盖 / 支架）及对应的文字标注坐标。

与 generate_test_drawing.ps1 保持同一套坐标约定：1700×1200 原图像素，
标注 JSON 供前端在演示模式下定位证据（schema 与 mechanical_shaft.boxes.json 一致）。

运行：python examples/generate_extra_samples.py
输出：static/samples/cover_plate.png / .boxes.json
      static/samples/bracket.png / .boxes.json
"""
from __future__ import annotations

import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "static" / "samples"
W, H = 1700, 1200
INK = (24, 28, 34)
GREY = (110, 118, 128)
BLUE = (32, 78, 128)

FONT_REG = "C:/Windows/Fonts/msyh.ttc"
FONT_BOLD = "C:/Windows/Fonts/simhei.ttf"


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(FONT_BOLD if bold else FONT_REG, size)


def draw_frame(d: ImageDraw.ImageDraw) -> None:
    d.rectangle((34, 34, W - 35, H - 35), outline=INK, width=3)
    d.rectangle((48, 48, W - 49, H - 49), outline=GREY, width=1)


def draw_centerline(d: ImageDraw.ImageDraw, x0: int, y0: int, x1: int, y1: int) -> None:
    step, on, x = 14, True, x0
    while x < x1:
        seg = step if on else 5
        d.line((x, y0, min(x + seg, x1), y0), fill=GREY, width=1)
        x += seg
        on = not on
    step, on, y = 14, True, y0
    while y < y1:
        seg = step if on else 5
        d.line((x0, y, x0, min(y + seg, y1)), fill=GREY, width=1)
        y += seg
        on = not on


def draw_title_block(d: ImageDraw.ImageDraw, labels: list[tuple[str, str]]) -> list[dict]:
    x0, y0, x1, y1 = 980, 860, 1630, 1120
    d.rectangle((x0, y0, x1, y1), outline=INK, width=2)
    rows = 5
    step = (y1 - y0) // rows
    for i in range(1, rows):
        d.line((x0, y0 + i * step, x1, y0 + i * step), fill=INK, width=1)
    d.line((1280, y0, 1280, y1), fill=INK, width=1)
    items = []
    for i, (label, value) in enumerate(labels[:rows]):
        y = y0 + i * step + 10
        d.text((1002, y), label, font=font(20, True), fill=GREY)
        d.text((1300, y - 2), value, font=font(22), fill=INK)
        items.append({"text": label, "x": 1002, "y": y, "size": 20, "bold": True,
                      "fill": GREY, "region": "region_titleblock"})
        items.append({"text": value, "x": 1300, "y": y - 2, "size": 22,
                      "region": "region_titleblock"})
    return items


def draw_cover_plate(d: ImageDraw.ImageDraw) -> None:
    cx, cy, r = 460, 520, 250
    d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=INK, width=3)
    d.ellipse((cx - 90, cy - 90, cx + 90, cy + 90), outline=INK, width=3)
    for dx, dy in ((0, -170), (170, 0), (0, 170), (-170, 0)):
        d.ellipse((cx + dx - 24, cy + dy - 24, cx + dx + 24, cy + dy + 24), outline=INK, width=2)
    draw_centerline(d, cx - 300, cy, cx + 300, cy)
    draw_centerline(d, cx, cy - 300, cx, cy + 300)


def draw_bracket(d: ImageDraw.ImageDraw) -> None:
    d.rectangle((300, 330, 760, 430), outline=INK, width=3)
    d.rectangle((300, 430, 410, 800), outline=INK, width=3)
    for cx, cy in ((360, 700), (700, 380)):
        d.ellipse((cx - 22, cy - 22, cx + 22, cy + 22), outline=INK, width=2)
    draw_centerline(d, 260, 700, 460, 700)
    draw_centerline(d, 700, 320, 700, 440)


def build_blocks(d: ImageDraw.ImageDraw, items: list[dict], region: str) -> list[dict]:
    blocks = []
    for i, item in enumerate(items):
        text, x, y, size = item["text"], item["x"], item["y"], item["size"]
        f = font(size, item.get("bold", False))
        d.text((x, y), text, font=f, fill=item.get("fill", INK))
        bbox = d.textbbox((x, y), text, font=f)
        pad = 2
        l, t, r, b = bbox[0] - pad, bbox[1] - pad, bbox[2] + pad, bbox[3] + pad
        blocks.append({
            "region_id": item.get("region", region),
            "text": text,
            "polygon": [{"x": l, "y": t}, {"x": r, "y": t}, {"x": r, "y": b}, {"x": l, "y": b}],
            "left": l, "top": t, "width": r - l, "height": b - t,
        })
    return blocks


def make(variant: str) -> None:
    img = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(img)
    draw_frame(d)

    if variant == "cover_plate":
        draw_cover_plate(d)
        title_items = draw_title_block(d, [("零件号", "FG-2024-018"), ("图纸名称", "端盖"), ("材料", "HT200"),
                                           ("数量", "1"), ("表面处理", "发黑")])
        title, dims = "端盖", ["Ø500", "Ø180", "4-Ø20", "R10", "Ra3.2"]
        tech = ["技术要求", "1. 未注圆角 R3。", "2. 未注公差按 GB/T 1804-m 执行。", "3. 去毛刺。"]
        note = "备注：配合面不得有划伤。"
    else:
        draw_bracket(d)
        title_items = draw_title_block(d, [("零件号", "ZJ-2024-007"), ("图纸名称", "安装支架"), ("材料", "Q235"),
                                           ("数量", "2"), ("表面处理", "镀锌")])
        title, dims = "安装支架", ["80×60", "M8", "C2", "Ra3.2"]
        tech = ["技术要求", "1. 未注倒角 C1。", "2. 未注公差按 GB/T 1804-m 执行。", "3. 焊接后校平。"]
        note = "备注：孔位对称。"

    items = [
        {"text": title, "x": 72, "y": 80, "size": 38, "bold": True},
        {"text": "机械零件工程图 / MECHANICAL DRAWING", "x": 72, "y": 134, "size": 22, "fill": BLUE},
        {"text": tech[0], "x": 72, "y": 880, "size": 26, "bold": True, "fill": BLUE},
        {"text": tech[1], "x": 92, "y": 924, "size": 22},
        {"text": tech[2], "x": 92, "y": 962, "size": 22},
        {"text": tech[3], "x": 92, "y": 1000, "size": 22},
        {"text": note, "x": 92, "y": 1044, "size": 22, "fill": (140, 40, 40)},
    ]
    # 尺寸标注文字，放在图形旁的空白处
    positions = [(900, 250), (900, 300), (900, 350), (900, 400), (900, 450)]
    for text, (x, y) in zip(dims, positions):
        items.append({"text": text, "x": x, "y": y, "size": 24, "fill": (150, 40, 40)})

    items.extend(title_items)
    blocks = build_blocks(d, items, "region_view")

    stem = "cover_plate" if variant == "cover_plate" else "bracket"
    img.save(OUT / f"{stem}.png")
    payload = {
        "schema": "drawmind.demo-annotation/1",
        "note": "合成示例图纸的文字标注坐标，由 examples/generate_extra_samples.py 与图片同时生成；仅用于演示与联调，不是 OCR 输出",
        "source_image": f"{stem}.png",
        "image_width": W,
        "image_height": H,
        "confidence": None,
        "blocks": blocks,
    }
    (OUT / f"{stem}.boxes.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{stem}: {len(blocks)} boxes")


if __name__ == "__main__":
    make("cover_plate")
    make("bracket")