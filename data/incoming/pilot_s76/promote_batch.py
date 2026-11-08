"""批量把已校准草案 promote 成真值（必须由两名真实复核人签字）。

只做一件事：对每份草案调用 tools/annotation_draft.py promote，
把 reviewers / label_version / review_status 按契约写好，再逐份跑 gate 复验。

硬性约束（不满足就停，不猜、不代签）：
  - 至少两名 reviewer，且都必须与 annotator 不同（promote 自己会拒绝自复核）
  - reviewer 名不能是占位符（probe/dummy/placeholder/test 之类）
  - 任一份失败就整批不发布：先签到暂存目录、逐份过 gate，全批通过才写正式目录，
    不会留下「第一份已签字、第二份失败」的半批真值
  - 正式目录已有同名文件时默认拒绝覆盖，确认要覆盖加 --force

用法：
  python promote_batch.py --reviewer 张三 --reviewer 李四              # 只打印命令（默认）
  python promote_batch.py --reviewer 张三 --reviewer 李四 --commit     # 真正签发
  python promote_batch.py --reviewer 张三 --reviewer 李四 --commit --out-dir ../truth
  python promote_batch.py ... --commit --force                        # 覆盖已存在的真值
  python promote_batch.py ... --commit --scope-file ../review_scope_batch1.json
      # 只签发名单里的零件号，避免把没复核过的图一起签成真值
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parents[3]
TOOL = REPO / "tools" / "annotation_draft.py"
# 前缀匹配，避免 probe_B / test-1 / dummy2 这类漏网；纯字母 b/c/a/x 也拦
PLACEHOLDER = re.compile(
    r"^(probe|dummy|placeholder|fake|mock|sample|example|test|tmp|temp|todo|xxx|foo|bar)"
    r"([-_ .]?\w*)?$|^[abcx]$", re.I)


def _promote_cmd(draft: pathlib.Path, out: pathlib.Path, reviewers: list[str]) -> list[str]:
    cmd = [sys.executable, str(TOOL), "promote", "--draft", str(draft)]
    for r in reviewers:
        cmd += ["--reviewer", r]
    return cmd + ["--out", str(out)]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", type=pathlib.Path,
                    default=REPO / "data" / "incoming" / "calibrated")
    ap.add_argument("--out-dir", type=pathlib.Path,
                    default=REPO / "data" / "incoming" / "truth")
    ap.add_argument("--reviewer", action="append", required=True,
                    help="复核人标识；至少两个，且与标注者不同")
    ap.add_argument("--commit", action="store_true",
                    help="真正写盘。默认只打印命令（dry-run），防止误签出假真值")
    ap.add_argument("--force", action="store_true",
                    help="正式目录已有同名文件时覆盖（默认拒绝）")
    ap.add_argument("--scope-file", type=pathlib.Path,
                    help="只签发名单内的零件号/文件名（JSON 字符串数组），防止签出未复核的图")
    args = ap.parse_args()

    reviewers = [r.strip() for r in args.reviewer if r.strip()]
    if len(set(reviewers)) < 2:
        print("拒绝：需要两名不同的复核人")
        return 2
    bad = [r for r in reviewers if PLACEHOLDER.match(r)]
    if bad:
        print(f"拒绝：{bad} 看起来是占位符，签字必须是真实的人")
        return 2

    files = sorted(args.src.glob("*.jsonl"))
    if args.scope_file:
        wanted = json.loads(args.scope_file.read_text(encoding="utf-8"))
        if not isinstance(wanted, list) or not all(isinstance(x, str) for x in wanted):
            print("拒绝：--scope-file 必须是 JSON 字符串数组")
            return 2

        def keys_of(f: pathlib.Path) -> set[str]:
            return {f.name, f.stem, f.name.split("_")[0]}

        kept = [f for f in files if keys_of(f) & set(wanted)]
        missing = [x for x in wanted if not any(x in keys_of(f) for f in kept)]
        if missing:
            print(f"拒绝：名单里的 {missing} 在 {args.src} 找不到，不肯猜")
            return 2
        files = kept
        print(f"签发范围：{len(files)} 份（名单 {args.scope_file.name}）")
    if not files:
        print(f"没有找到草案：{args.src}")
        return 2

    annotators = set()
    for f in files:
        row = json.loads(f.read_text(encoding="utf-8").strip())
        annotators.add(row.get("annotator", ""))
    clash = annotators & set(reviewers)
    if clash:
        print(f"拒绝：复核人 {sorted(clash)} 就是标注者本人，promote 不接受自复核")
        return 2
    print(f"标注者：{sorted(annotators)}｜复核人：{reviewers}｜草案：{len(files)} 份")

    if not args.commit:
        for f in files:
            print("  " + " ".join(_promote_cmd(f, args.out_dir / f.name, reviewers)))
        print("\n（未加 --commit，只打印命令，未写任何文件）")
        return 0

    existing = [f.name for f in files if (args.out_dir / f.name).exists()]
    if existing and not args.force:
        print(f"拒绝：正式目录已有 {len(existing)} 份同名真值"
              f"（{', '.join(existing[:3])}{'…' if len(existing) > 3 else ''}），"
              f"确认覆盖请加 --force")
        return 2

    # 先签到暂存目录再逐份过 gate：任何一份失败都整批不发布，
    # 正式目录在整个过程中不被写入，避免留下半批「已签字」真值。
    args.out_dir.parent.mkdir(parents=True, exist_ok=True)
    staging = pathlib.Path(tempfile.mkdtemp(prefix=".promote_stage_",
                                            dir=str(args.out_dir.parent)))
    staged: list[pathlib.Path] = []
    failed: list[tuple[str, list[str]]] = []
    try:
        for f in files:
            tmp = staging / f.name
            p = subprocess.run(_promote_cmd(f, tmp, reviewers),
                               capture_output=True, text=True)
            if p.returncode != 0:
                failed.append((f.name, (p.stderr or p.stdout).strip().splitlines()[-1:]))
                print(f"[失败] {f.name}: {(p.stderr or p.stdout).strip()[:120]}")
                continue
            g = subprocess.run([sys.executable, str(TOOL), "gate", "--draft", str(tmp)],
                               capture_output=True, text=True)
            if g.returncode != 0:
                failed.append((f.name, g.stderr.strip().splitlines()[:2]))
                print(f"[gate 未过] {f.name}")
                continue
            staged.append(tmp)
            print(f"[通过] {f.name}")

        if failed:
            print(f"\n{len(failed)} 份失败，整批不发布；{args.out_dir} 未写入任何文件：")
            for n, why in failed[:8]:
                print("  -", n, why)
            return 1

        args.out_dir.mkdir(parents=True, exist_ok=True)
        published: list[pathlib.Path] = []
        backups: dict[pathlib.Path, pathlib.Path] = {}
        try:
            for tmp in staged:
                target = args.out_dir / tmp.name
                # 同名目录会让 os.replace 抛 WinError 5；此时前几份已经发布，
                # 所以发布阶段也必须能整体回滚，不能只靠「全批 gate 通过」。
                if target.is_dir():
                    raise OSError(f"{target} 是目录，不能当真值文件覆盖")
                if target.exists():
                    backup = staging / (tmp.name + ".bak")
                    os.replace(target, backup)
                    backups[target] = backup
                os.replace(tmp, target)
                published.append(target)
        except OSError as error:
            # 回滚到发布前的状态：删掉本轮新写入的，恢复被覆盖的旧真值
            for target in published:
                target.unlink(missing_ok=True)
            for target, backup in backups.items():
                os.replace(backup, target)
            print(f"\n发布阶段失败，已回滚，正式目录保持原样：{error}", file=sys.stderr)
            return 1
        print(f"\n全部 {len(staged)} 份已签发生成 → {args.out_dir}")
        return 0
    finally:
        shutil.rmtree(staging, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
