"""两份评分报告对照（T14）。

用法：
    python tools/compare_reports.py --baseline reports/base.json \
        --candidate reports/new.json --out reports/compare.json \
        --markdown reports/compare.md

不可比时（封存摘要、split、样本集或 OCR 输入指纹不同）退出码 2，并一次列出原因；
可比时退出码 0，结论是改善 / 退化 / 持平。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from services.report_compare import (  # noqa: E402
    CompareError,
    compare_reports,
    write_comparison,
)


def _read(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise CompareError([f"{path} 不是可读的评分报告：{error}"]) from error


def main() -> int:
    parser = argparse.ArgumentParser(description="对照两份评分报告")
    parser.add_argument("--baseline", required=True, help="基线报告 JSON")
    parser.add_argument("--candidate", required=True, help="对照报告 JSON")
    parser.add_argument("--out", required=True, help="对照结果 JSON")
    parser.add_argument("--markdown", default="", help="可选：Markdown 对照表")
    arguments = parser.parse_args()

    try:
        comparison = compare_reports(
            _read(Path(arguments.baseline)),
            _read(Path(arguments.candidate)),
        )
    except CompareError as error:
        print(str(error), file=sys.stderr)
        return 2

    markdown = Path(arguments.markdown) if arguments.markdown else None
    path = write_comparison(comparison, Path(arguments.out), markdown)
    print(f"comparison: {path}")
    if markdown:
        print(f"markdown:   {markdown}")
    errors = comparison["errors"]
    print(
        f"结论: {comparison['verdict']}  错误 {errors['baseline']} -> "
        f"{errors['candidate']}（{errors['delta']:+d}）"
    )
    counts = comparison["samples"]["counts"]
    print(
        f"样本: 改善 {counts['fixed']} / 退化 {counts['broken']} / 不变 {counts['unchanged']}"
    )
    for warning in comparison["warnings"]:
        print(f"提示: {warning}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
