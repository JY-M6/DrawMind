"""规则覆盖体检：把真值条目的 raw_text 逐条喂给解析器，统计覆盖与缺口。

**这不是识别准确率**：它绕过了 OCR、区域划分与图像质量，只回答一件事——
「图上写的这种表达，解析器认不认、认成什么」。用于 T19 的规则边界错误分析，
不能写成真实成绩。

用法：
    python tools/parser_gap_report.py --dataset data/cadsy/dataset.jsonl \
        --allow-bare-number --out parser-gaps.json

    # Cadsy 没有区域标注；--allow-bare-number 把每条当作视图区标注，
    # 模拟「这张图的裸数字都该被当成尺寸」的理想条件。
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from services.engineering import parse_engineering_items  # noqa: E402
from services.scoring import _item_family, normalize_value  # noqa: E402

DISCLAIMER = (
    "本报告把真值条目的 raw_text 逐条喂给解析器，绕过了 OCR、区域划分与图像质量，"
    "只用于规则覆盖体检；百分比不是识别准确率。"
)


def _read_dataset(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    problems: list[str] = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError as error:
            problems.append(f"第 {number} 行不是合法 JSON：{error}")
            continue
        if not isinstance(entry, dict):
            problems.append(f"第 {number} 行不是对象")
            continue
        rows.append(entry)
    if problems:
        raise SystemExit("\n".join(problems))
    if not rows:
        raise SystemExit(f"{path} 里没有样本。")
    return rows


def _rate(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 4) if denominator else None


def build_report(dataset: Path, *, allow_bare_number: bool, limit: int) -> dict[str, Any]:
    rows = _read_dataset(dataset)
    totals = {
        "truth_items": 0,
        "text_match": 0,
        "unparsed": 0,
        "text_diff": 0,
        "covered_decomposed": 0,
        "multiple_produced": 0,
        "family_mismatch": 0,
    }
    by_type: dict[str, Counter[str]] = {}
    examples: dict[str, list[dict[str, Any]]] = {
        "unparsed": [],
        "text_diff": [],
        "family_mismatch": [],
    }

    for entry in rows:
        sample_id = str(entry.get("sample_id") or "")
        for item in entry.get("engineering_items") or []:
            if not isinstance(item, dict):
                continue
            text = str(item.get("raw_text") or "").strip()
            if not text:
                continue
            total = totals
            total["truth_items"] += 1
            truth_type = str(item.get("type") or "unknown")
            bucket = by_type.setdefault(truth_type, Counter())
            bucket["truth_items"] += 1

            produced = parse_engineering_items(
                [text],
                [{"allow_bare_number": allow_bare_number}],
            )
            if not produced:
                total["unparsed"] += 1
                bucket["unparsed"] += 1
                if len(examples["unparsed"]) < limit:
                    examples["unparsed"].append(
                        {"sample_id": sample_id, "type": truth_type, "raw_text": text}
                    )
                continue

            produced_texts = [normalize_value(g.get("raw_text")) for g in produced]
            truth_text = normalize_value(text)
            if truth_text in produced_texts:
                total["text_match"] += 1
                bucket["text_match"] += 1
            elif len(produced) > 1 and all(
                part and part in truth_text for part in produced_texts
            ):
                # 一条复合标注被拆成多个条目，但每个子条目都出现在原文里：
                # 内容没有丢，只是粒度不同，单列「拆分覆盖」而不是算解析错。
                total["covered_decomposed"] += 1
                bucket["covered_decomposed"] += 1
            else:
                total["text_diff"] += 1
                bucket["text_diff"] += 1
                if len(examples["text_diff"]) < limit:
                    examples["text_diff"].append(
                        {
                            "sample_id": sample_id,
                            "type": truth_type,
                            "raw_text": text,
                            "produced": [g.get("raw_text") for g in produced],
                        }
                    )

            if len(produced) > 1:
                total["multiple_produced"] += 1
                bucket["multiple_produced"] += 1

            truth_family = _item_family(item)
            produced_families = {_item_family(g) for g in produced}
            if truth_family != "any" and truth_family not in produced_families:
                total["family_mismatch"] += 1
                bucket["family_mismatch"] += 1
                if len(examples["family_mismatch"]) < limit:
                    examples["family_mismatch"].append(
                        {
                            "sample_id": sample_id,
                            "type": truth_type,
                            "raw_text": text,
                            "produced_types": [g.get("type") for g in produced],
                        }
                    )

    by_type_report = {
        name: {
            **dict(counts),
            "text_match_rate": _rate(counts.get("text_match", 0), counts.get("truth_items", 0)),
            "unparsed_rate": _rate(counts.get("unparsed", 0), counts.get("truth_items", 0)),
        }
        for name, counts in sorted(by_type.items())
    }
    return {
        "schema_version": "parser-gap-report/1",
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "dataset": str(dataset),
        "parameters": {
            "allow_bare_number": allow_bare_number,
            "examples_limit": limit,
        },
        "totals": {
            **totals,
            "text_match_rate": _rate(totals["text_match"], totals["truth_items"]),
            "unparsed_rate": _rate(totals["unparsed"], totals["truth_items"]),
            "text_diff_rate": _rate(totals["text_diff"], totals["truth_items"]),
            "covered_decomposed_rate": _rate(
                totals["covered_decomposed"], totals["truth_items"]
            ),
            "multiple_produced_rate": _rate(
                totals["multiple_produced"], totals["truth_items"]
            ),
            "family_mismatch_rate": _rate(totals["family_mismatch"], totals["truth_items"]),
        },
        "by_truth_type": by_type_report,
        "examples": examples,
        "disclaimer": DISCLAIMER,
    }


def render_markdown(report: dict[str, Any]) -> str:
    totals = report["totals"]
    lines = [
        "## 规则覆盖体检（不是识别成绩）",
        "",
        report["disclaimer"],
        "",
        "| 指标 | 数量 | 占比 |",
        "| --- | --- | --- |",
        f"| 真值条目 | {totals['truth_items']} | 100% |",
        f"| 原文完全命中 | {totals['text_match']} | {_fmt(totals['text_match_rate'])} |",
        f"| 未解析 | {totals['unparsed']} | {_fmt(totals['unparsed_rate'])} |",
        f"| 拆分覆盖（子条目都在原文里） | {totals['covered_decomposed']} | {_fmt(totals['covered_decomposed_rate'])} |",
        f"| 解析出但原文不一致 | {totals['text_diff']} | {_fmt(totals['text_diff_rate'])} |",
        f"| 一条拆成多条 | {totals['multiple_produced']} | {_fmt(totals['multiple_produced_rate'])} |",
        f"| 类型族不一致 | {totals['family_mismatch']} | {_fmt(totals['family_mismatch_rate'])} |",
        "",
    ]
    if report.get("by_truth_type"):
        lines.extend(["| 真值类型 | 条目 | 原文命中 | 未解析 |", "| --- | --- | --- | --- |"])
        for name, entry in report["by_truth_type"].items():
            lines.append(
                f"| {name} | {entry.get('truth_items', 0)} | "
                f"{entry.get('text_match', 0)} | {entry.get('unparsed', 0)} |"
            )
        lines.append("")
    return "\n".join(lines)


def _fmt(value: Any) -> str:
    return "不适用" if value is None else f"{float(value) * 100:.1f}%"


def main() -> int:
    parser = argparse.ArgumentParser(description="规则覆盖体检（不是识别准确率）")
    parser.add_argument("--dataset", required=True, help="含 engineering_items 的 JSONL")
    parser.add_argument("--out", default="", help="报告 JSON 输出路径；不给则只打印摘要")
    parser.add_argument(
        "--allow-bare-number",
        action="store_true",
        help="把每条真值当作视图区标注，允许裸数字（Cadsy 没有区域标注时用）",
    )
    parser.add_argument("--limit", type=int, default=20, help="每类保留的样例数，默认 20")
    parser.add_argument("--markdown", action="store_true", help="同时打印 Markdown 摘要")
    arguments = parser.parse_args()

    report = build_report(
        Path(arguments.dataset),
        allow_bare_number=arguments.allow_bare_number,
        limit=max(0, arguments.limit),
    )
    if arguments.out:
        out = Path(arguments.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"报告：{out}")
    if arguments.markdown:
        print(render_markdown(report))
    else:
        totals = report["totals"]
        print(
            f"真值条目 {totals['truth_items']}；原文命中 {totals['text_match']}"
            f"（{_fmt(totals['text_match_rate'])}）；未解析 {totals['unparsed']}"
            f"（{_fmt(totals['unparsed_rate'])}）；拆分覆盖 {totals['covered_decomposed']}"
            f"；原文不一致 {totals['text_diff']}；一条拆多条 {totals['multiple_produced']}"
        )
        print(report["disclaimer"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
