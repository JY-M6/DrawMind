"""批量草案的客观体检：只报可复算的事实，不把它写成准确率。"""
from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "batch"
POOL = json.loads((HERE / "candidate_pool.json").read_text(encoding="utf-8"))
MANIFEST = json.loads((OUT / "manifest.json").read_text(encoding="utf-8"))
REGIONS = {"title_block", "technical_notes", "drawing_area"}
TYPES = {"linear", "diameter", "tolerance"}

problems: list[str] = []
stats = {"files": 0, "items": 0, "obs": 0, "tol_rows": 0, "no_part": [], "no_scale": []}

for m in MANIFEST["items"]:
    part = m["part_number"]
    p = OUT / "drafts" / f"{part}.jsonl"
    if not p.exists():
        problems.append(f"{part}: 缺草案文件"); continue
    lines = [x for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]
    if len(lines) != 1:
        problems.append(f"{part}: JSONL 不是单行（{len(lines)} 行）")
    row = json.loads(lines[0])
    stats["files"] += 1
    items, obs = row["engineering_items"], row["extra_observations"]
    stats["items"] += len(items)
    stats["obs"] += len(obs)
    if row["fields"]["part_number"]["value"] != part:
        problems.append(f"{part}: part_number={row['fields']['part_number']['value']!r} 与文件名不符")
    if not row["fields"]["part_number"]["value"]:
        stats["no_part"].append(part)
    if not row["fields"]["scale"]["value"]:
        stats["no_scale"].append(part)
    for k in ("drawing_number", "title", "material"):
        if row["fields"][k]["value"] is not None:
            problems.append(f"{part}: {k} 不该自动代填，实际 {row['fields'][k]['value']!r}")
    tol = [i for i in items if i["type"] == "tolerance"]
    stats["tol_rows"] += len(tol)
    if len(tol) != 4:
        problems.append(f"{part}: 公差表应 4 行，实际 {len(tol)}")
    for i, it in enumerate(items, 1):
        tag = f"{part} 条目{i} {it['raw_text']!r}"
        if not it["raw_text"].strip():
            problems.append(f"{tag}: 缺原文")
        b = it["box"]
        if not (len(b) == 4 and all(isinstance(v, (int, float)) for v in b)
                and b[0] < b[2] and b[1] < b[3] and all(0 <= v <= 1 for v in b)):
            problems.append(f"{tag}: 框非法 {b}")
        if it["type"] not in TYPES:
            problems.append(f"{tag}: type={it['type']!r}")
        if it["region"] not in REGIONS:
            problems.append(f"{tag}: region={it['region']!r}")
        if it["box_precision"] != "coarse":
            problems.append(f"{tag}: 未经人工校准却标了 {it['box_precision']}")
        if it["review_status"] != "unreviewed" or row["label_version"] != 0:
            problems.append(f"{tag}: 草案身份被改写")
    for o in obs:
        b = o["box"]
        if not (len(b) == 4 and b[0] < b[2] and b[1] < b[3] and all(0 <= v <= 1 for v in b)):
            problems.append(f"{part} 观察 {o['raw_text']!r}: 框非法")
    if row["annotation_source"] != "agent_textlayer_draft":
        problems.append(f"{part}: 来源标记错误 {row['annotation_source']!r}")
    if not (OUT / "img" / f"{part}.png").exists():
        problems.append(f"{part}: 缺底图")

print("批量草案体检")
print("-" * 62)
print(f"草案 {stats['files']} 份 · 工程条目 {stats['items']} 条（其中公差表行 {stats['tol_rows']}）"
      f" · 其它文字观察 {stats['obs']} 条")
print(f"缺零件号 {len(stats['no_part'])} 份、缺比例 {len(stats['no_scale'])} 份")
if stats["no_part"]: print("  缺零件号:", stats["no_part"])
if stats["no_scale"]: print("  缺比例:", stats["no_scale"])
print(f"结构问题 {len(problems)} 项")
for p in problems[:40]:
    print("  [问题]", p)
if len(problems) > 40:
    print(f"  …另有 {len(problems)-40} 项")
print("-" * 62)
print("结论：", "PASS（结构与口径自检通过）" if not problems else "FAIL")
print("限定：这是机器草案自检，不是人工复核、不是真值、不是识别准确率。")
raise SystemExit(0 if not problems else 1)
