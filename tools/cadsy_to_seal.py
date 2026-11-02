"""把 Cadsy 真值（examples/cadsy_to_truth.py 的输出）转成封存数据集（T14）。

两份 JSONL 的口径不同，不能直接喂给 `seal_dataset.py`：

| Cadsy 真值 | 封存数据集 |
| --- | --- |
| `fields` 是 `{type: {value, ...}}` 字典 | `fields` 是 `[{type, value}]` 列表 |
| `split` 用 `development` | `split` 只认 dev / validation / test |
| `synthetic: true` | `kind: synthetic` |
| 无 group | 同零件的 asme / iso 必须同组 |

本工具只做口径转换，不改真值内容：字段值、条目 `raw_text`、`box` 原样保留，
并打印字段类型/条目类型分布与被跳过的类型，避免“转换完少了一半还不知道”。

用法：
    python tools/cadsy_to_seal.py --truth data/cadsy/annotations.jsonl \
        --root data/cadsy --out data/cadsy/dataset.jsonl
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from services.dataset_seal import FIELD_TYPES  # noqa: E402

SPLIT_MAP = {
    "development": "dev",
    "dev": "dev",
    "train": "dev",
    "validation": "validation",
    "valid": "validation",
    "test": "test",
}


def _group(sample_id: str, entry: dict[str, Any]) -> str:
    if entry.get("group"):
        return str(entry["group"])
    # part_0001_asme / part_0001_iso → part_0001，保证同一零件的两个视图同组。
    head, _, tail = sample_id.rpartition("_")
    if head and tail in {"asme", "iso"}:
        return head
    return sample_id


def convert(
    truth_path: Path,
    root: Path,
    out_path: Path,
    *,
    allow_partial: bool = False,
) -> dict[str, Any]:
    if not truth_path.is_file():
        raise SystemExit(f"缺少 {truth_path}；先运行 examples/cadsy_to_truth.py --convert")

    rows: list[dict[str, Any]] = []
    skipped_fields: Counter[str] = Counter()
    skipped_items: Counter[str] = Counter()
    field_types: Counter[str] = Counter()
    item_types: Counter[str] = Counter()
    skipped_samples: list[dict[str, str]] = []

    for line in truth_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        entry = json.loads(line)
        sample_id = str(entry.get("sample_id") or "").strip()
        if not sample_id:
            skipped_samples.append({"sample_id": "(缺 sample_id)", "reason": "缺少 sample_id"})
            continue
        split = SPLIT_MAP.get(str(entry.get("split") or "").strip().lower())
        if split is None:
            skipped_samples.append(
                {"sample_id": sample_id, "reason": f"split={entry.get('split')!r} 无法映射"}
            )
            continue
        image = str(entry.get("image") or "").strip()
        if not image or not (root / image).is_file():
            skipped_samples.append({"sample_id": sample_id, "reason": "图片缺失"})
            continue

        # 许可/来源/kind 不能替输入编造：封存的许可闸门依赖这三个字段。
        source = str(entry.get("source") or "").strip()
        license_name = str(entry.get("license") or "").strip()
        synthetic = entry.get("synthetic")
        if not source or not license_name or not isinstance(synthetic, bool):
            skipped_samples.append(
                {
                    "sample_id": sample_id,
                    "reason": "缺少 source/license/synthetic，转换器不替输入编造",
                }
            )
            continue

        fields: list[dict[str, str]] = []
        raw_fields = entry.get("fields") or {}
        if isinstance(raw_fields, dict):
            for field_type, payload in raw_fields.items():
                value = str((payload or {}).get("value") or "").strip()
                if not value:
                    continue
                if field_type not in FIELD_TYPES:
                    skipped_fields[field_type] += 1
                    continue
                fields.append({"type": field_type, "value": value})
                field_types[field_type] += 1
        else:
            skipped_samples.append({"sample_id": sample_id, "reason": "fields 不是字典"})
            continue

        items: list[dict[str, Any]] = []
        for raw_item in entry.get("engineering_items") or []:
            if not isinstance(raw_item, dict):
                skipped_items["条目不是对象"] += 1
                continue
            raw_text = str(raw_item.get("raw_text") or "").strip()
            item_type = str(raw_item.get("type") or raw_item.get("hint") or "").strip()
            if not raw_text:
                skipped_items["缺少 raw_text"] += 1
                continue
            if not item_type:
                skipped_items["缺少 type"] += 1
                continue
            item: dict[str, Any] = {"type": item_type, "raw_text": raw_text}
            if raw_item.get("box") is not None:
                item["box"] = raw_item["box"]
            for key in ("quantity", "tolerance", "fit_code", "value", "unit"):
                if raw_item.get(key) is not None:
                    item[key] = raw_item[key]
            items.append(item)
            item_types[item_type] += 1

        rows.append(
            {
                "sample_id": sample_id,
                "image": image,
                "split": split,
                "group": _group(sample_id, entry),
                "source": source,
                "license": license_name,
                "kind": "synthetic" if synthetic else "real",
                "label_version": int(entry.get("label_version") or 1),
                "box_space": str(entry.get("box_space") or "normalized"),
                "image_width": entry.get("image_width"),
                "image_height": entry.get("image_height"),
                "fields": fields,
                "engineering_items": items,
            }
        )

    partial = bool(skipped_samples or skipped_items)
    status = "incomplete" if partial else "ok"
    by_split = Counter(row["split"] for row in rows)
    summary = {
        "schema_version": "cadsy-seal-dataset/1",
        "status": status,
        "samples": len(rows),
        "by_split": dict(sorted(by_split.items())),
        "field_types": dict(sorted(field_types.items())),
        "item_types": dict(sorted(item_types.items())),
        "skipped_fields": dict(sorted(skipped_fields.items())),
        "skipped_items": dict(sorted(skipped_items.items())),
        "skipped_samples": skipped_samples,
        "written": None,
        "manifest": None,
        "partial": partial,
    }
    if partial and not allow_partial:
        return summary

    out_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = out_path.with_suffix(out_path.suffix + ".tmp")
    temporary.write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, out_path)

    manifest_path = out_path.with_name(out_path.stem + ".manifest.json")
    manifest = {**summary, "written": str(out_path), "manifest": str(manifest_path)}
    temporary_manifest = manifest_path.with_suffix(manifest_path.suffix + ".tmp")
    temporary_manifest.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary_manifest, manifest_path)
    summary["written"] = str(out_path)
    summary["manifest"] = str(manifest_path)
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Cadsy 真值 → 封存数据集")
    parser.add_argument("--truth", default="data/cadsy/annotations.jsonl", help="Cadsy 真值")
    parser.add_argument("--root", default="data/cadsy", help="图片根目录")
    parser.add_argument("--out", default="data/cadsy/dataset.jsonl", help="输出的封存数据集")
    parser.add_argument(
        "--allow-partial",
        action="store_true",
        help="允许跳过坏样本/坏条目，写出 status=incomplete 的清单",
    )
    arguments = parser.parse_args()

    summary = convert(
        Path(arguments.truth),
        Path(arguments.root),
        Path(arguments.out),
        allow_partial=arguments.allow_partial,
    )
    print(
        "samples={samples} by_split={by_split} status={status}".format(
            samples=summary["samples"],
            by_split=summary["by_split"],
            status=summary["status"],
        )
    )
    print(f"字段类型: {summary['field_types']}")
    print(f"条目类型: {summary['item_types']}")
    if summary["skipped_fields"]:
        print(f"跳过字段类型（不在契约内）: {summary['skipped_fields']}")
    if summary["skipped_items"]:
        print(f"跳过条目: {summary['skipped_items']}")
    if summary["skipped_samples"]:
        print(f"跳过样本 {len(summary['skipped_samples'])} 个：")
        for entry in summary["skipped_samples"]:
            print(f"  - {entry['sample_id']}：{entry['reason']}")
    if summary["partial"] and not arguments.allow_partial:
        print(
            "转换不完整：默认不写任何文件。确认要部分转换请加 --allow-partial。",
            file=sys.stderr,
        )
        return 2
    print(f"written: {summary['written']}")
    print(f"manifest: {summary['manifest']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
