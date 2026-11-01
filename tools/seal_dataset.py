"""数据集分组、封存与校验（T08）。

用法：
    python tools/seal_dataset.py plan --dataset raw.jsonl --out split.jsonl --ratios 45:15:30
    python tools/seal_dataset.py build --root data/myset --dataset split.jsonl \
        --name myset-v1 --out data/myset/seal.json --require-test
    python tools/seal_dataset.py verify --seal data/myset/seal.json

`plan` 按 group 切分 dev/validation/test（同组不跨 split，种子固定可复现）；
`build` 生成封存件（清单、SHA256、许可、分组、真值），结构或授权有问题时退出码 2，
一次列出全部问题；`verify` 在评分前确认封存件与图片没有被改动。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from services.dataset_seal import (  # noqa: E402
    SPLITS,
    SealError,
    assign_splits,
    build_seal,
    load_seal,
    read_dataset,
    verify_seal,
    write_seal,
)


def _parse_ratios(text: str) -> tuple[int, int, int]:
    parts = [part.strip() for part in text.split(":")]
    if len(parts) != len(SPLITS):
        raise SealError([f"--ratios 需要 {len(SPLITS)} 段，例如 45:15:30，实际 {text!r}"])
    try:
        values = tuple(int(part) for part in parts)
    except ValueError as error:
        raise SealError([f"--ratios 只能写整数：{text!r}"]) from error
    return values  # type: ignore[return-value]


def _plan(arguments: argparse.Namespace) -> int:
    entries = read_dataset(Path(arguments.dataset))
    assigned, stats = assign_splits(entries, _parse_ratios(arguments.ratios), arguments.seed)
    out = Path(arguments.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        "\n".join(json.dumps(entry, ensure_ascii=False) for entry in assigned) + "\n",
        encoding="utf-8",
    )
    print(f"split plan: {out}")
    print(f"counts={stats['counts']} groups={stats['groups']} seed={stats['seed']}")
    if stats["empty_splits"]:
        print(f"警告：这些 split 没有分到样本 {stats['empty_splits']}，可能需要更多数据。")
    return 0


def _build(arguments: argparse.Namespace) -> int:
    seal = build_seal(
        Path(arguments.root),
        Path(arguments.dataset),
        arguments.name,
        require_test=arguments.require_test,
    )
    path = write_seal(seal, Path(arguments.out))
    counts = seal["counts"]
    print(f"sealed: {path}")
    print(f"name={seal['name']} digest={seal['digest']}")
    print(
        "total={total} by_split={by_split} kinds={by_kind} groups={groups}".format(
            total=counts["total"],
            by_split=counts["by_split"],
            by_kind=sorted(counts["by_kind"]),
            groups=seal["groups"]["total"],
        )
    )
    if "test" not in seal["splits"]:
        print("警告：封存集没有 test split，不能作为冻结测试集使用。")
    return 0


def _verify(arguments: argparse.Namespace) -> int:
    seal = load_seal(Path(arguments.seal))
    problems = verify_seal(seal, Path(arguments.root) if arguments.root else None)
    if problems:
        print(f"校验失败（{len(problems)} 项）：", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        return 2
    print(f"verified: {arguments.seal} digest={seal['digest']} samples={seal['counts']['total']}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="数据集封存与校验")
    subparsers = parser.add_subparsers(dest="command", required=True)

    plan = subparsers.add_parser("plan", help="按 group 切分 dev/validation/test")
    plan.add_argument("--dataset", required=True, help="未分组的数据集清单")
    plan.add_argument("--out", required=True, help="输出已带 split 的清单")
    plan.add_argument("--ratios", default="45:15:30", help="dev:validation:test 目标比例")
    plan.add_argument("--seed", default="drawmind", help="稳定切分用的种子，同种子结果可复现")
    plan.set_defaults(handler=_plan)

    build = subparsers.add_parser("build", help="生成封存件")
    build.add_argument("--root", required=True, help="数据根目录（image 路径相对它解析）")
    build.add_argument("--dataset", required=True, help="数据集清单 dataset.jsonl")
    build.add_argument("--name", required=True, help="封存集名称，如 myset-v1")
    build.add_argument("--out", required=True, help="封存件输出路径 seal.json")
    build.add_argument("--require-test", action="store_true", help="要求必须包含 test split")
    build.set_defaults(handler=_build)

    verify = subparsers.add_parser("verify", help="校验封存件与图片")
    verify.add_argument("--seal", required=True, help="封存件路径")
    verify.add_argument("--root", default="", help="数据根目录（默认用封存时记录的值）")
    verify.set_defaults(handler=_verify)

    arguments = parser.parse_args()
    try:
        return arguments.handler(arguments)
    except SealError as error:
        print(str(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
