"""校验人工标注草案，并给出「离真值 / 离数据集还差什么」的清单。

用法：
    python check_submission.py 标注草案.jsonl
    python check_submission.py "C:/Users/.../Downloads/标注草案.jsonl"

做四件事：
  1. 本地结构自检（原文、框、标注者、标题栏字段）
  2. 调项目工具 tools/annotation_draft.py 的 check / gate（真值层）
  3. 生成入库格式清单（dataset_seal 契约）并调 dataset_intake.py check（数据集层）
  4. 输出中文结论与下一步命令

注意：本脚本不代替人工复核，也不签发真值。

2026-11-05 起：标注工作台已在**导出时**内建同样的结构校验，并直接显示完整报告，
人工标注流程不再需要运行本脚本；本脚本仅保留作命令行交叉复核 / 开发自测。
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]   # pilot_s76 -> incoming -> data -> 仓库根
PY = sys.executable
FIELD_KEYS = ("drawing_number", "part_number", "title", "material", "scale")
REGIONS = ("title_block", "technical_notes", "drawing_area")


def run(args: list[str]) -> tuple[int, str]:
    p = subprocess.run([PY] + [str(a) for a in args], capture_output=True,
                       text=True, encoding="utf-8", errors="replace", cwd=str(ROOT))
    return p.returncode, (p.stdout + p.stderr).strip()


def main() -> int:
    if len(sys.argv) < 2:
        print("用法：python check_submission.py <标注草案.jsonl>")
        return 2
    src = Path(sys.argv[1]).expanduser()
    if not src.is_absolute():
        src = (Path.cwd() / src).resolve()
    if not src.exists():
        print(f"找不到文件：{src}")
        return 2

    raw = src.read_text(encoding="utf-8").strip()
    try:
        # 兼容单行 JSONL 与 pretty-print 单对象
        rows = [json.loads(line) for line in raw.splitlines() if line.strip()]
        if len(rows) == 1 and isinstance(rows[0], dict):
            row = rows[0]
        else:
            try:
                row = json.loads(raw)
            except json.JSONDecodeError:
                print("文件不是合法的 JSONL（每行一个完整 JSON 对象）。")
                return 2
    except json.JSONDecodeError as error:
        print(f"JSON 解析失败：{error}")
        return 2

    print("=" * 68)
    print("人工标注草案校验 · System76 MGAALU-001001")
    print("=" * 68)
    print(f"文件：{src}")

    problems: list[str] = []
    notes: list[str] = []
    items = row.get("engineering_items") or []
    fields = row.get("fields") or {}

    annotator = str(row.get("annotator") or "")
    if not annotator or annotator == "(未填标注者)":
        problems.append("没填标注者名字（annotator），复核时无法判断谁不能复核自己")
    if row.get("annotation_source") != "human_draft":
        notes.append(f"annotation_source={row.get('annotation_source')!r}，预期 human_draft")
    if not items:
        problems.append("没有任何工程条目")

    for i, it in enumerate(items, 1):
        if not isinstance(it, dict):
            problems.append(f"条目 {i} 不是对象"); continue
        if not str(it.get("raw_text") or "").strip():
            problems.append(f"条目 {i} 缺 raw_text（原文必须逐字抄录）")
        box = it.get("box")
        if not (isinstance(box, list) and len(box) == 4
                and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in box)
                and box[0] < box[2] and box[1] < box[3]
                and all(0 <= v <= 1 for v in box)):
            problems.append(f"条目 {i} 的 box 不是合法归一化框：{box!r}")
        if it.get("uncertain") and not str(it.get("uncertain_reason") or it.get("note") or "").strip():
            problems.append(f"条目 {i} 标了 uncertain 却没写原因")
        if it.get("region") and it["region"] not in REGIONS:
            problems.append(f"条目 {i} 的 region={it['region']!r} 不在 {REGIONS}")

    for key in FIELD_KEYS:
        if key not in fields:
            problems.append(f"标题栏字段 {key} 缺失（图上没有也要显式标 absent）")
        elif not str(fields[key].get("status") or "").strip():
            problems.append(f"标题栏字段 {key} 没填 status")

    print(f"\n【1】本地结构自检：条目 {len(items)} 条，标题栏字段 {len(fields)} 个")
    if problems:
        for p in problems:
            print(f"  [阻塞] {p}")
    else:
        print("  通过：原文、框、标注者、字段状态齐全。")
    for n in notes:
        print(f"  [提醒] {n}")
    unc = [i for i, it in enumerate(items, 1) if isinstance(it, dict) and it.get("uncertain")]
    if unc:
        print(f"  [提醒] 条目 {unc} 标了 uncertain：annotation_draft.py promote 会拒绝给带 uncertain 的草案签字，")
        print("         复核人须逐条定夺（确认原文后取消勾选，或按 annotation.md 记为不可判定并计入分母另行处理）。")

    # 把草案规整成单行 JSONL，交给项目工具
    tmp = Path(tempfile.mkdtemp(prefix="drawmind_submission_"))
    normalized = tmp / "draft.jsonl"
    normalized.write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")

    print("\n【2】真值层：tools/annotation_draft.py")
    for label, sub in (("check（结构）", "check"), ("gate（能不能当真值）", "gate")):
        code, out = run(["tools/annotation_draft.py", sub, "--draft", normalized])
        print(f"  -- {label}：退出码 {code}")
        for line in out.splitlines():
            if line.strip().startswith(("[阻断]", "[提醒]", "共 ", "草案结构", "1 个样本已通过")):
                print("     " + line.strip()[:150])

    # 入库格式转换（解决 annotation.md 对象 fields 与 dataset_seal 列表 fields 的口径差异）
    intake_row = dict(row)
    intake_row["fields"] = [
        {"type": k,
         "value": fields.get(k, {}).get("value"),
         # dataset_seal 的 FIELD_STATUSES 不含 "present"：有值且 status 留空即表示 present
         "status": "" if fields.get(k, {}).get("status") == "present" else fields.get(k, {}).get("status", "")}
        for k in FIELD_KEYS if k in fields
    ]
    intake_row["engineering_items"] = [
        {**it, "region": it.get("region") if it.get("region") in REGIONS else "drawing_area"}
        for it in items
    ]
    intake_row["label_version"] = 1  # 仅格式预览；未签字前不可用于入库
    intake_row["box_space"] = "normalized"
    intake_row["source"] = row.get("source") or "System76 / Thelio Mega R1 production drawings (2020)"
    intake_row["license"] = row.get("license") or "CC BY-SA 4.0"
    intake_row["kind"] = "real"
    intake_row["group"] = row.get("group") or "s76-thelio-mega-r1"
    intake_row["split"] = "dev"

    probe = tmp / "intake"
    probe.mkdir()
    sample_img = next(
        (
            p
            for p in (
                HERE / "sample_2400.png",
                HERE.parent / "truth" / "img" / "MGAALU-001001.png",
                HERE.parent / "screen" / "batch" / "img" / "MGAALU-001001.png",
            )
            if p.exists()
        ),
        None,
    )
    assert sample_img is not None, "缺少核验底图（truth/img/MGAALU-001001.png 或 sample_2400.png）"
    shutil.copy2(sample_img, probe / "sample_2400.png")
    intake_ann = probe / "annotations.jsonl"
    intake_ann.write_text(json.dumps(intake_row, ensure_ascii=False) + "\n", encoding="utf-8")
    intake_out = HERE / "入库清单_格式预览.jsonl"
    intake_out.write_text(json.dumps(intake_row, ensure_ascii=False) + "\n", encoding="utf-8")

    intake_tool = ROOT / ".tmp_intake_for_submission.py"
    pulled = subprocess.run(
        ["git", "show", "origin/codex/b-dataset-intake:tools/dataset_intake.py"],
        capture_output=True, text=True, encoding="utf-8", cwd=str(ROOT))
    if pulled.returncode == 0:
        intake_tool.write_text(pulled.stdout, encoding="utf-8")
        print("\n【3】数据集层：tools/dataset_intake.py check")
        for label, extra in (("--target 20", []), ("--require-test", ["--require-test"])):
            code, out = run([intake_tool, "check", "--root", probe,
                             "--annotations", intake_ann, "--target", "20"] + extra)
            concl = [l.strip() for l in out.splitlines() if l.strip().startswith("结论：")]
            print(f"  -- {label}：退出码 {code}  {' '.join(concl)}")
            for line in out.splitlines():
                s = line.strip()
                if s.startswith(("- 样本数", "- 没有 test split", "- ")) and ("split" in s or "样本数" in s or "未进清单" in s):
                    print("     " + s[:150])
        intake_tool.unlink(missing_ok=True)
    else:
        print("\n【3】跳过：取不到 #37 的 dataset_intake.py（请 git fetch origin）")
    print(f"  -- 已生成入库格式预览：{intake_out.name}（fields 转列表、status 口径已转换；未签字前不要用于入库）")

    print("\n" + "=" * 68)
    print("结论")
    print("=" * 68)
    if problems:
        print(f"草案还有 {len(problems)} 项结构问题，先回工作台改完再导出。")
    else:
        print("结构合格。但这份文件仍是 human_draft：review_status=unreviewed、签字 0 人、")
        print("label_version=0 —— gate 会照常阻断，这是设计如此，不是出错。")
    print("\n下一步（按 docs/annotation.md 三人交叉复核）：")
    print("  1. 另找两名与你不同的复核人 B、C，回看原图逐条核对原文与框、定夺 uncertain 项")
    print("  2. 签发真值：")
    print("     python tools/annotation_draft.py promote --draft 标注草案.jsonl \\")
    print("       --reviewer B --reviewer C --out 真值.jsonl")
    print("  3. 验证：python tools/annotation_draft.py gate --draft 真值.jsonl")
    print("  4. 单张图仍不是数据集：还需 20 张规模 + 第二个独立来源才能划 test split")
    print("\n提示：progress / 草案都可以从工作台「导入进度 / 草案」接着改。")
    shutil.rmtree(tmp, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
