"""对封存集中的一组样本复算条目与证据框；不改正式评分结果。"""

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services import scoring as sc
from services.dataset_seal import SealError, load_seal


def joint_matches(sample, prediction):
    """先要求原文、类型族、结构字段和位置均合格，再对所有候选一对一匹配。"""
    truth = sample.get("engineering_items") or []
    guesses = prediction.get("engineering_items") or []

    def box(item, page):
        return sc._unit_box(
            item.get("box"),
            page.get("box_space") or "pixel",
            page.get("image_width") or sample.get("image_width"),
            page.get("image_height") or sample.get("image_height"),
        )

    candidates = defaultdict(list)
    for j, guess in enumerate(guesses):
        bounds = box(guess, prediction)
        if bounds:
            candidates[sc._item_text(guess)].append((j, bounds))

    edges = []
    for i, item in enumerate(truth):
        bounds = box(item, sample)
        if not bounds:
            continue
        for j, other in candidates[sc._item_text(item)]:
            if (
                sc._families_compatible(item, guesses[j])
                and not sc._item_conflict(item, guesses[j])
                and sc._iou(bounds, other) >= sc.LOCALIZATION_THRESHOLD
            ):
                edges.append((i, j))
    return sc._max_matching(edges, len(truth))


def audit(seal_path, predictions_path, group, *, split="test", data_root=None):
    """先让正式评分器检查封存及坐标。缺失的预测保留在分母，不能把它当空页删掉。"""
    report = sc.score(
        seal_path,
        predictions_path,
        split=split,
        data_root=data_root or seal_path.parent,
    )
    samples = {
        s["sample_id"]: s
        for s in load_seal(seal_path)["samples"]
        if s["split"] == split and s["group"] == group
    }
    if not samples:
        raise ValueError(f"{split} 中没有分组 {group}")
    predictions = sc.read_predictions(predictions_path)
    modes = Counter()
    rows = []
    for row in report["samples"]:
        name = row["sample_id"]
        if name not in samples:
            continue
        sample, pred = samples[name], predictions.get(name, {})
        modes[sc._prediction_mode(pred) if pred else "missing"] += 1
        truth = sample.get("engineering_items") or []
        keys = [sc._item_text(item) for item in truth]
        occurrences = Counter(keys)
        repeated = {i for i, key in enumerate(keys) if occurrences[key] > 1}
        joint = {i for i, _ in joint_matches(sample, pred)}
        rows.append(
            {
                "sample_id": name,
                **row["items"],
                "fields": row["fields"],
                "located": row["localization"]["located"],
                "joint": len(joint),
                "repeated": len(repeated),
                "repeated_joint": len(repeated & joint),
            }
        )

    counts = {key: sum(r[key] for r in rows) for key in ("tp", "fp", "fn")}
    aligned = sum(r["joint"] for r in rows)
    # 只作为端到端诊断：缺框、错位、多报和漏检均不能抬高联合命中率。
    return {
        "seal": report["seal"]["digest"],
        "predictions_sha256": report["code"]["predictions_sha256"],
        "group": group,
        "split": split,
        "modes": dict(modes),
        "iou": sc.LOCALIZATION_THRESHOLD,
        "items": sc._metrics(**counts),
        "fields": sc._metrics(**{k: sum(r["fields"][k] for r in rows) for k in counts}),
        "located": sum(r["located"] for r in rows),
        "joint": sc._metrics(
            aligned,
            counts["tp"] + counts["fp"] - aligned,
            counts["tp"] + counts["fn"] - aligned,
        ),
        "repeated": sum(r["repeated"] for r in rows),
        "repeated_joint": sum(r["repeated_joint"] for r in rows),
        "pages": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seal", type=Path, required=True, help="封存文件")
    parser.add_argument(
        "--predictions", type=Path, required=True, help="单次运行的预测 JSONL"
    )
    parser.add_argument("--group", required=True, help="封存样本的 group，精确匹配")
    parser.add_argument(
        "--split", choices=("dev", "validation", "test"), default="test"
    )
    parser.add_argument(
        "--data-root", type=Path, help="原图根目录，默认为封存文件所在目录"
    )
    args = parser.parse_args()
    try:
        result = audit(
            args.seal,
            args.predictions,
            args.group,
            split=args.split,
            data_root=args.data_root,
        )
        print(json.dumps(result, indent=2, ensure_ascii=False))
    except (OSError, ValueError, SealError, sc.ScoringError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
