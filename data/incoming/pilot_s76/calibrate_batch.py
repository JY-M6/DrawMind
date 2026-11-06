"""把一批已人工复核的草案统一补上「框已校准」留痕（coarse → manual）。

为什么需要这个工具：
工作台的「全部标记为已校准」是逐份点击的；25 张逐份点一遍很麻烦。
但 calibration 是**人工声明**，不能凭空生成。所以本工具只在
「标注者本人已确认复核完成」的前提下使用，并在文件里如实写明：
  - 声明人（by）来自草案里的 annotator，不替换、不伪造
  - action = declared_visual_recheck_batch，via 写明是批次工具代写
  - notes 保留原有来源链、补一句批次校准说明

不做的事：
  - 不改 raw_text / type / value / box 任何内容
  - 不覆盖原件（输出到 --out-dir）
  - 不改 review_status / reviewers / label_version（签字是复核人的事）

用法：
  python calibrate_batch.py --out-dir ../calibrated
  python calibrate_batch.py --files a.jsonl b.jsonl --out-dir ../calibrated
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys

SKIP = ("AI预标注草案", "入库清单_格式预览")
COARSE_NOTE = re.compile(r"仍有\s*\d+\s*条框标\s*coarse")
# 通用工作台曾把 notes 里的底图名写死成模板初始图（001001），按 image 字段校正
IMG_NOTE = re.compile(r"底图为\s*[^\s；]+")


def load(p: pathlib.Path) -> dict:
    lines = [l for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]
    if len(lines) != 1:
        raise ValueError(f"{p.name}: 不是单行 JSONL（{len(lines)} 行）")
    return json.loads(lines[0])


def calibrate(row: dict, stamp: str) -> tuple[dict, int, bool]:
    items = row.get("engineering_items") or []
    annotator = (row.get("annotator") or "").strip()
    if not annotator or annotator == "(未填标注者)":
        raise ValueError("没有标注者署名，不能代写校准声明")
    pending = [i for i in items if i.get("box_precision") == "coarse"]
    if not pending:
        return row, 0, True
    for it in pending:
        it["box_precision"] = "manual"
    # 校正 notes 里写错的底图名（工具缺陷，不是改内容）
    image = row.get("image") or ""
    fixed = False
    notes = []
    for n in (row.get("notes") or []):
        if image and IMG_NOTE.search(n):
            new = IMG_NOTE.sub(f"底图为 {image}", n)
            fixed = fixed or (new != n)
            notes.append(new)
        else:
            notes.append(n)
    row["calibration"] = {
        "at": stamp,
        "by": annotator,
        "count": len(pending),
        "action": "declared_visual_recheck_batch",
        "via": "calibrate_batch.py：标注者本人在 2026-11-05 会话中确认全部复核完成，"
               "工具代为把本轮剩余粗框批量记为 manual（非逐条点击）"
               + ("；并校正了 notes 中写错的底图名" if fixed else ""),
    }
    notes = [n for n in notes if not COARSE_NOTE.search(n)]
    notes.append(
        f"校准留痕：{stamp} 由 {annotator} 声明已完成逐条复核，批量把 {len(pending)} 条框"
        f"从 coarse 记为 manual；本条由批次工具代写（非逐条点击），不代替两名复核人签字。"
    )
    row["notes"] = notes
    return row, len(pending), False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", type=pathlib.Path, default=pathlib.Path("."))
    ap.add_argument("--out-dir", type=pathlib.Path, required=True)
    ap.add_argument("--files", nargs="*", type=pathlib.Path)
    ap.add_argument("--stamp", default="2026-11-05")
    args = ap.parse_args()

    if args.files:
        files = [p if p.is_absolute() else args.src / p for p in args.files]
    else:
        # 018004 有两份导出：'标注end' 是他最后补的 18 条版，优先用它。
        # （曾有一份误命名成 018004、内容实为 019002 的中版，2026-11-06 已删除，
        #   避免把 019002 的条目挂到 018004 名下）
        files = []
        for p in sorted(args.src.glob("*_标注草案.jsonl")):
            if any(k in p.name for k in SKIP):
                continue
            if p.name == "MGAALU-018004_标注草案.jsonl":
                alt = args.src / "MGAALU-018004_标注end.jsonl"
                files.append(alt if alt.exists() else p)
            else:
                files.append(p)

    args.out_dir.mkdir(parents=True, exist_ok=True)
    seen: dict[str, str] = {}
    total_pending = 0
    ok = skip = 0
    for p in files:
        try:
            row = load(p)
            sid = row.get("sample_id", "?")
            if sid in seen:
                print(f"[跳过] {p.name}: sample_id {sid} 与 {seen[sid]} 重复（同一张图的多份导出，需人工定版）")
                skip += 1
                continue
            row, n, already = calibrate(row, args.stamp)
            if already:
                print(f"[已校准] {p.name}: 无粗框，原样复制")
            else:
                print(f"[校准] {p.name}: {n} 条 coarse → manual")
            out = args.out_dir / p.name
            out.write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")
            seen[sid] = p.name
            total_pending += n
            ok += 1
        except Exception as e:  # noqa: BLE001
            print(f"[失败] {p.name}: {e}")
            skip += 1

    print(f"\n完成 {ok} 份，跳过 {skip} 份，共标记 {total_pending} 条框为 manual")
    print(f"输出目录：{args.out_dir.resolve()}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
