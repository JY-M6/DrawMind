"""把真实识别输出转成可评分的预测文件（T14）。

为什么需要这个工具：
真实云响应经 `POST /api/recognize` 后落在 `outputs/{job_id}.json`（结构化结果）与
`outputs/{job_id}.ocr.json`（云端原响应）。但评分器要的预测文件另有两样东西，
app 的输出里没有：

1. **条目的证据框**。`engineering_items` 只有 `source_block_ids`，没有 `box`；
   而评分器的 IoU 定位只对带框的条目计算。这里按 `source_block_ids` 回查
   `blocks[]`，用文字块的四点外接矩形补上 `box`（像素坐标，与原图同空间）。
2. **OCR 原响应指纹 `input_sha256`**。报告对照要求同一 `sample_id` 的两次预测
   指纹一致，否则「版本改进」可能只是换了图。指纹取云端原响应的 SHA-256。

用法：
    python tools/cloud_output_to_predictions.py --outputs outputs \
        --seal data/myset/seal.json --out preds.jsonl

`--outputs` 目录里每个 `{job_id}.json` 对应一个样本；`sample_id` 默认取
封存件里的顺序对位（`--map` 可显式给 `job_id=sample_id` 映射）。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from services.dataset_seal import SealError, load_seal, verify_seal  # noqa: E402


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 16), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _block_box(block: dict[str, Any]) -> list[float] | None:
    """文字块的像素外接矩形；有四点时用四点，否则用 left/top/width/height。"""

    polygon = block.get("polygon")
    if isinstance(polygon, list) and polygon:
        xs = [float(point["x"]) for point in polygon if "x" in point]
        ys = [float(point["y"]) for point in polygon if "y" in point]
        if len(xs) == len(ys) and xs:
            return [min(xs), min(ys), max(xs), max(ys)]
    left = float(block.get("left") or 0.0)
    top = float(block.get("top") or 0.0)
    width = float(block.get("width") or 0.0)
    height = float(block.get("height") or 0.0)
    if width <= 0 or height <= 0:
        return None
    return [left, top, left + width, top + height]


def _item_box(item: dict[str, Any], blocks: dict[str, dict[str, Any]]) -> list[float] | None:
    """条目框：取其来源文字块的外接矩形（多块时取并集）。"""

    boxes = []
    for block_id in item.get("source_block_ids") or []:
        block = blocks.get(block_id)
        if not block:
            continue
        box = _block_box(block)
        if box:
            boxes.append(box)
    if not boxes:
        return None
    return [
        min(box[0] for box in boxes),
        min(box[1] for box in boxes),
        max(box[2] for box in boxes),
        max(box[3] for box in boxes),
    ]


def convert(
    outputs_dir: Path,
    seal_path: Path,
    out_path: Path,
    *,
    mapping: dict[str, str] | None = None,
) -> dict[str, Any]:
    seal = load_seal(seal_path)
    problems = verify_seal(seal)
    if problems:
        raise SealError(problems)

    samples = list(seal.get("samples") or [])
    job_files = sorted(
        path for path in outputs_dir.glob("*.json") if not path.name.endswith(".ocr.json")
    )
    if not job_files:
        raise SystemExit(f"{outputs_dir} 里没有找到识别结果 JSON。")

    mapping = mapping or {}
    lines: list[str] = []
    stats = {"samples": 0, "items": 0, "boxed": 0, "fields": 0, "fingerprinted": 0}
    unmatched: list[str] = []
    position = 0

    for job_path in job_files:
        job_id = job_path.stem
        sample_id = mapping.get(job_id)
        if sample_id is None:
            # 没有显式映射时按封存件顺序对位：第一个输出对应第一个样本。
            # 计数用的是已消耗的样本位置，失败样本也要占位，否则后面的会错位。
            if position >= len(samples):
                unmatched.append(f"{job_id}: 封存件里没有更多样本可对位")
                continue
            sample_id = str(samples[position]["sample_id"])
        position += 1
        payload = json.loads(job_path.read_text(encoding="utf-8"))
        if payload.get("status") == "failed":
            unmatched.append(f"{job_id}: 识别失败，没有预测")
            continue

        result = payload.get("result") or {}
        blocks = {
            str(block.get("block_id")): block
            for block in payload.get("blocks") or []
            if isinstance(block, dict)
        }
        task = payload.get("task") or {}

        items = []
        for item in result.get("engineering_items") or []:
            if not isinstance(item, dict):
                continue
            entry: dict[str, Any] = {
                "type": item.get("type"),
                "raw_text": item.get("raw_text"),
            }
            box = _item_box(item, blocks)
            if box:
                entry["box"] = box
                stats["boxed"] += 1
            # 结构化字段按「键是否存在」原样转发，不按值是否为空筛掉。
            # 解析产物里这些键始终存在（没解析出来时值为 null）：值 null 表示
            # 「这次解析没解析出来」，是整条错误；键缺失表示「未提交该字段」。
            # 两者含义不同，筛掉 null 会把解析失败伪装成未提交，绕过评分口径。
            for key in ("quantity", "value", "tolerance", "thread", "fit_code", "unit"):
                if key in item:
                    entry[key] = item[key]
            items.append(entry)
            stats["items"] += 1

        fields = []
        for field in result.get("fields") or []:
            if not isinstance(field, dict):
                continue
            value = str(field.get("value") or "").strip()
            if not value:
                continue
            fields.append({"type": field.get("type"), "value": value})
            stats["fields"] += 1

        ocr_path = job_path.with_name(f"{job_path.stem}.ocr.json")
        input_sha256 = _sha256_file(ocr_path) if ocr_path.exists() else None
        if input_sha256:
            stats["fingerprinted"] += 1

        record: dict[str, Any] = {
            "sample_id": sample_id,
            "rule_version": task.get("rule_version") or result.get("rule_version"),
            "schema_version": result.get("schema_version"),
            "box_space": "pixel",
            "image_width": task.get("image_width"),
            "image_height": task.get("image_height"),
            "fields": fields,
            "engineering_items": items,
        }
        if input_sha256:
            record["input_sha256"] = input_sha256
        lines.append(json.dumps(record, ensure_ascii=False))
        stats["samples"] += 1

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    return {"stats": stats, "unmatched": unmatched}


def main() -> int:
    parser = argparse.ArgumentParser(description="真实识别输出 → 评分预测文件")
    parser.add_argument("--outputs", required=True, help="app 的 outputs 目录")
    parser.add_argument("--seal", required=True, help="封存件 seal.json")
    parser.add_argument("--out", required=True, help="预测 jsonl 输出路径")
    parser.add_argument(
        "--map",
        default="",
        help="job_id=sample_id 映射，多组用逗号分隔；不给则按封存件顺序对位",
    )
    arguments = parser.parse_args()

    mapping: dict[str, str] = {}
    for pair in arguments.map.split(","):
        pair = pair.strip()
        if not pair:
            continue
        if "=" not in pair:
            print(f"--map 格式应为 job_id=sample_id：{pair}", file=sys.stderr)
            return 2
        job_id, sample_id = pair.split("=", 1)
        mapping[job_id.strip()] = sample_id.strip()

    try:
        result = convert(
            Path(arguments.outputs),
            Path(arguments.seal),
            Path(arguments.out),
            mapping=mapping,
        )
    except SealError as error:
        print(str(error), file=sys.stderr)
        return 2

    stats = result["stats"]
    print(
        f"预测文件：{arguments.out}  样本 {stats['samples']}  条目 {stats['items']}"
        f"（带框 {stats['boxed']}）  字段 {stats['fields']}"
        f"  原响应指纹 {stats['fingerprinted']}"
    )
    for note in result["unmatched"]:
        print(f"跳过：{note}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
