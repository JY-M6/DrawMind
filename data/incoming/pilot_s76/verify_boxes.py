"""程序化校验：标注草案里的框是否覆盖目标文字行（不是靠肉眼看叠加图）。

方法：对 3200px 底图做二值化，剔除贯穿的表格线与轮廓线，按行投影找出文字行的
归一化 y 区间；再算每条框对该区间的覆盖率。只验纵向，横向与字符边界仍需人工。

用法：
    python verify_boxes.py                       # 默认校验 AI预标注草案.jsonl
    python verify_boxes.py 某份导出.jsonl        # 直接校验指定文件（含人工导出的草案）
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
IMG = HERE / "sample_3200.png"
DRAFT = HERE / "AI预标注草案.jsonl"

# 各区域的搜索窗 (x1,y1,x2,y2)，以及是否为公差表（需剔除表格线）
WINDOWS = {
    "174": (0.26, 0.13, 0.35, 0.20, False),
    "Ø19.5": (0.12, 0.30, 0.22, 0.39, False),
    "477": (0.40, 0.45, 0.47, 0.57, False),
    # 公差表表头经人工复核不计独立条目，已移到 extra_observations，不再参与框校验
    "X ±1.0": (0.47, 0.895, 0.567, 0.918, True),
    ".X ±.50": (0.47, 0.915, 0.567, 0.934, True),
    ".XX ±.15": (0.47, 0.932, 0.567, 0.950, True),
    "ANGLE ±2.0": (0.47, 0.946, 0.567, 0.970, True),
}


def text_y_span(gray: np.ndarray, W: int, H: int, win: tuple, drop_lines: bool) -> tuple[float, float] | None:
    a, b, c, d, lines = win
    x1, x2, y1, y2 = int(a*W), int(c*W), int(b*H), int(d*H)
    g = gray[y1:y2, x1:x2] < 140
    h, w = g.shape
    # 所有区域都要剔除贯穿的线条：公差表线、尺寸线、零件轮廓。
    # 第一版只对公差表去线，导致 477 把整条竖向尺寸线当成「文字行」，误报 FAIL。
    threshold = 0.55 if lines else 0.60
    row = g.sum(axis=1).astype(float)
    col = g.sum(axis=0).astype(float)
    row[row > threshold*w] = 0
    col[col > threshold*h] = 0
    g = g.copy()
    for i in np.where(row == 0)[0]:
        g[i, :] = False
    for j in np.where(col == 0)[0]:
        g[:, j] = False
    ys = np.where(g.sum(axis=1) >= 2)[0]
    if not len(ys):
        return None
    return (y1 + int(ys.min())) / H, (y1 + int(ys.max()) + 1) / H


def main() -> int:
    draft = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else DRAFT
    gray = np.array(Image.open(IMG).convert("L"))
    H, W = gray.shape
    row = json.loads(draft.read_text(encoding="utf-8").splitlines()[0])
    print("校验文件：" + str(draft))
    print("框 vs 实测文字行（归一化 y）覆盖率")
    print("-" * 66)
    ok = True
    for it in row["engineering_items"]:
        text = it["raw_text"]
        if text not in WINDOWS:
            print(f"  {text[:38]:40} 无预设搜索窗，跳过（需人工核对）")
            continue
        span = text_y_span(gray, W, H, WINDOWS[text], WINDOWS[text][4])
        if span is None:
            print(f"  {text[:38]:40} 文字行未检出")
            ok = False
            continue
        a, b = span
        y1, y2 = it["box"][1], it["box"][3]
        cov = max(0.0, min(b, y2) - max(a, y1)) / (b - a)
        flag = "OK" if cov >= 0.75 else "不足"
        if cov < 0.75:
            ok = False
        print(f"  {text[:38]:40} 文字 y=[{a:.4f},{b:.4f}]  框 y=[{y1:.4f},{y2:.4f}]  覆盖 {cov:.0%}  {flag}")
    print("-" * 66)
    print("结论：", "PASS（纵向覆盖均达标）" if ok else "FAIL")
    print("限定：只验纵向覆盖；横向边界、字符级精度与 IoU 仍需人工回看原图校准。")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
