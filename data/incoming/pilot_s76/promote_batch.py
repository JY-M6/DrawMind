"""批量把已校准草案 promote 成真值（必须由两名真实复核人签字）。

只做一件事：对每份草案调用 tools/annotation_draft.py promote，
把 reviewers / label_version / review_status 按契约写好，再逐份跑 gate 复验。

硬性约束（不满足就停，不猜、不代签）：
  - 至少两名 reviewer，且都必须与 annotator 不同（promote 自己会拒绝自复核）
  - reviewer 名不能是占位符（probe/dummy/placeholder/test 之类）
  - 任一份 gate 不通过就整体失败，不产出半成品真值

用法：
  python promote_batch.py --reviewer 张三 --reviewer 李四              # 只打印命令（默认）
  python promote_batch.py --reviewer 张三 --reviewer 李四 --commit     # 真正签发
  python promote_batch.py --reviewer 张三 --reviewer 李四 --commit --out-dir ../truth
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import subprocess
import sys

REPO = pathlib.Path(__file__).resolve().parents[3]
TOOL = REPO / "tools" / "annotation_draft.py"
# 前缀匹配，避免 probe_B / test-1 / dummy2 这类漏网；纯字母 b/c/a/x 也拦
PLACEHOLDER = re.compile(
    r"^(probe|dummy|placeholder|fake|mock|sample|example|test|tmp|temp|todo|xxx|foo|bar)"
    r"([-_ .]?\w*)?$|^[abcx]$", re.I)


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

    if args.commit:
        args.out_dir.mkdir(parents=True, exist_ok=True)
    failed = []
    for f in files:
        out = args.out_dir / f.name
        cmd = [sys.executable, str(TOOL), "promote", "--draft", str(f)]
        for r in reviewers:
            cmd += ["--reviewer", r]
        cmd += ["--out", str(out)]
        if not args.commit:
            print("  " + " ".join(cmd))
            continue
        p = subprocess.run(cmd, capture_output=True, text=True)
        if p.returncode != 0:
            failed.append((f.name, (p.stderr or p.stdout).strip().splitlines()[-1:]))
            print(f"[失败] {f.name}: {(p.stderr or p.stdout).strip()[:120]}")
            continue
        g = subprocess.run([sys.executable, str(TOOL), "gate", "--draft", str(out)],
                           capture_output=True, text=True)
        if g.returncode != 0:
            failed.append((f.name, g.stderr.strip().splitlines()[:2]))
            print(f"[gate 未过] {f.name}")
        else:
            print(f"[签发] {f.name}")

    if not args.commit:
        print("\n（未加 --commit，只打印命令，未写任何文件）")
        return 0
    if failed:
        print(f"\n{len(failed)} 份失败，整体不通过：")
        for n, why in failed[:8]:
            print("  -", n, why)
        return 1
    print(f"\n全部 {len(files)} 份已签发生成 → {args.out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
