"""独立评分（T14）。

用法：
    python tools/score.py --seal data/myset/seal.json --predictions preds.jsonl \
        --out reports/report.json --markdown reports/report.md --split test --iou 0.5

评分只认封存件：真值或图片被改动、预测里出现封存集之外的样本，都会直接失败，
不会“凑合打个分”。条目的证据框按 `box` = [left, top, right, bottom] 计算 IoU，
`box_space` 取 `pixel`（默认）或 `normalized`；真值为像素框时封存件必须带原图宽高。

预测文件每行一个样本：
    {"sample_id": "...", "rule_version": "...", "schema_version": "...",
     "input_sha256": "同一 OCR 原响应指纹（可选，版本对照时校验）",
     "box_space": "pixel",
     "fields": [{"type": "material", "value": "SUS304"}],
     "engineering_items": [{"type": "thread", "raw_text": "M8×1.25-6H",
                            "box": [120, 340, 210, 372]}]}
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from services.dataset_seal import SealError  # noqa: E402
from services.scoring import ScoringError, score, write_report  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="按封存真值给预测打分")
    parser.add_argument("--seal", required=True, help="封存件 seal.json")
    parser.add_argument("--predictions", required=True, help="预测 jsonl")
    parser.add_argument("--out", required=True, help="报告 JSON 输出路径")
    parser.add_argument("--markdown", default="", help="可选：同时输出 Markdown 报告")
    parser.add_argument("--split", default="", help="只评某个 split（dev/validation/test）")
    parser.add_argument("--root", default="", help="数据根目录（默认用封存件记录的值）")
    parser.add_argument("--iou", type=float, default=0.5, help="证据定位的 IoU 阈值，默认 0.5")
    arguments = parser.parse_args()

    try:
        report = score(
            Path(arguments.seal),
            Path(arguments.predictions),
            split=arguments.split or None,
            data_root=Path(arguments.root) if arguments.root else None,
            iou_threshold=arguments.iou,
        )
    except (ScoringError, SealError) as error:
        print(str(error), file=sys.stderr)
        return 2

    markdown = Path(arguments.markdown) if arguments.markdown else None
    path = write_report(report, Path(arguments.out), markdown)

    fields = report["fields"]["micro"]
    items = report["items"]["micro"]
    print(f"report: {path}")
    if markdown:
        print(f"markdown: {markdown}")
    print(
        "fields  TP={tp} FP={fp} FN={fn}  P={p} R={r} F1={f1}".format(
            tp=fields["tp"], fp=fields["fp"], fn=fields["fn"],
            p=fields["precision"], r=fields["recall"], f1=fields["f1"],
        )
    )
    print(
        "items   TP={tp} FP={fp} FN={fn}  P={p} R={r} F1={f1} 宏平均F1={macro}".format(
            tp=items["tp"], fp=items["fp"], fn=items["fn"],
            p=items["precision"], r=items["recall"], f1=items["f1"],
            macro=report["items"]["macro_f1"],
        )
    )
    location = report["items"]["localization"]
    print(
        "定位    IoU≥{threshold}  {located}/{evaluated}（{rate}）缺框 {untracked}".format(
            threshold=location["iou_threshold"],
            located=location["located"],
            evaluated=location["evaluated"],
            rate="不适用" if location["rate"] is None else location["rate"],
            untracked=location["untracked"],
        )
    )
    print(f"覆盖 {report['scope']['predicted']}/{report['scope']['samples']}；{report['disclaimer']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
