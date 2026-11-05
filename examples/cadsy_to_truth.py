"""把 Cadsy 合成技术图纸数据集转换为本项目可用的真值格式。

数据来源：https://huggingface.co/datasets/cadsy/cad-technical-drawings
许可：Apache-2.0（上游 STEP 来自 Zero-to-CAD-100k，需同时遵守其条款）
性质：**合成数据**，只用于开发联调与评分流程演练，不能作为真实识别成绩。

用法：
    python examples/cadsy_to_truth.py --download
    python examples/cadsy_to_truth.py --convert
    python examples/cadsy_to_truth.py --convert --allow-partial   # 数据残缺时显式放行

输出：
    data/cadsy/annotations.jsonl            每行一个样本的真值
    data/cadsy/annotations.manifest.json    状态、样本数与跳过清单（可机检）
    data/cadsy/                             图片、标注与原 metadata

退出码：0 成功；2 数据不完整或 metadata 不可用。失败时**不写任何输出文件**，
既有真值保持原样，避免残缺下载把评测分母悄悄改小。

真值转换保持独立：本脚本不调用 services 下的解析器，避免“用被测实现生成真值”。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, NoReturn

import requests

DATASET = "cadsy/cad-technical-drawings"
API_TREE = f"https://huggingface.co/api/datasets/{DATASET}/tree/main"
RAW_BASE = f"https://huggingface.co/datasets/{DATASET}/resolve/main"
DEFAULT_ROOT = Path("data/cadsy")
CANVAS_WIDTH = 2480
CANVAS_HEIGHT = 1754

# 标题栏标签到字段类型的映射；与 B 的解析规则独立维护，避免同源偏差。
FIELD_LABELS = (
    (
        "drawing_number",
        re.compile(
            r"(?:图号|图纸编号|dwg\s*(?:no|number)|drawing\s*(?:no|number)|"
            r"identification\s*number|document\s*(?:no|number))",
            re.I,
        ),
    ),
    ("part_number", re.compile(r"(?:零件号|零件编号|件号|part\s*(?:no|number))", re.I)),
    ("title", re.compile(r"(?:图纸名称|图名|名称|title|name)", re.I)),
    ("material", re.compile(r"(?:材料|材质|material|mat\.)", re.I)),
    ("scale", re.compile(r"(?:比例|scale)", re.I)),
)

# 工程条目的粗分类提示，只用于分层报告，不替代人工真值。
# ⌀（U+2300 DIAMETER SIGN）与 Ø（U+00D8）同义但不同码位，CAD 图纸常用 ⌀；
# 漏掉它会让 298 条直径标注被误判成其它类型。
ITEM_HINTS = (
    ("thread", re.compile(r"^\s*M\s*\d", re.I)),
    ("roughness", re.compile(r"R[az]\s*\d", re.I)),
    ("diameter", re.compile(r"[ØΦφ⌀]\s*\d")),
    ("radius", re.compile(r"(?<![A-Za-z])R\s*\d")),
    ("angle", re.compile(r"\d\s*°")),
    ("tolerance", re.compile(r"±|[+\-]\s*\d+(?:\.\d+)?"))
)

SUPPORTED_DIMENSION_TYPES = {"dimension", "callout"}

# metadata 里每个样本固定有两种版式；缺任何一种都算数据不完整。
REQUIRED_STYLES = ("asme", "iso")


def _allowed(path: str) -> bool:
    if path == "metadata.jsonl":
        return True
    if not path.startswith("samples/"):
        return False
    parts = path.split("/")
    if len(parts) != 3:
        return False
    name = parts[2]
    return name in ("asme.png", "iso.png") or name.endswith("_labels.json")


def list_files(session: requests.Session) -> list[dict[str, Any]]:
    response = session.get(API_TREE, params={"recursive": "true"}, timeout=60)
    response.raise_for_status()
    entries = response.json()
    return [
        entry
        for entry in entries
        if entry.get("type") == "file" and _allowed(entry.get("path", ""))
    ]


def download(root: Path) -> None:
    """直连下载，直接写目标文件；不经过临时文件移动，避免本机删除保护钩子干扰。"""

    session = requests.Session()
    files = list_files(session)
    skipped = 0
    fetched = 0
    for item in files:
        relative = item["path"]
        destination = root / relative
        expected_size = int(item.get("size") or 0)
        if destination.exists() and destination.stat().st_size == expected_size:
            skipped += 1
            continue
        destination.parent.mkdir(parents=True, exist_ok=True)
        url = f"{RAW_BASE}/{relative}"
        with session.get(url, stream=True, timeout=120) as response:
            response.raise_for_status()
            with open(destination, "wb") as handle:
                for chunk in response.iter_content(chunk_size=1 << 16):
                    handle.write(chunk)
        fetched += 1
        print(f"downloaded {relative}")

    print(f"files={len(files)} fetched={fetched} skipped={skipped} root={root}")


def _center(box: list[float]) -> tuple[float, float]:
    return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2


def _field_type(label: str) -> str | None:
    for field_type, pattern in FIELD_LABELS:
        if pattern.search(label):
            return field_type
    return None


def _item_hint(text: str) -> str:
    for hint, pattern in ITEM_HINTS:
        if pattern.search(text):
            return hint
    return "unclassified"


def _group_rows(
    annotations: list[dict[str, Any]], tolerance: float = 0.02
) -> list[dict[str, Any]]:
    """按纵坐标把标注聚成行；标题栏行高很小，tolerance 用归一化 0.02。"""

    rows: list[dict[str, Any]] = []
    for item in sorted(annotations, key=lambda entry: _center(entry["box"])[1]):
        _cx, cy = _center(item["box"])
        if rows and abs(cy - rows[-1]["y"]) <= tolerance:
            rows[-1]["items"].append(item)
            centers = [_center(entry["box"])[1] for entry in rows[-1]["items"]]
            rows[-1]["y"] = sum(centers) / len(centers)
        else:
            rows.append({"y": cy, "items": [item]})
    return rows


def _pair_title_block(annotations: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """把标题栏标签与其相邻上方行、同一单元格的值配对。

    标题栏是表格：同一行有多个标签，标签上方一行是值。按 x 排序后，
    每个标签的“单元格”从自身左边界到下一个标签的左边界，值必须落在单元格内。
    这样比“最近邻”稳，不会把相邻单元格的日期配给名称。
    """

    labels = [item for item in annotations if item.get("type") == "title_block_label"]
    values = [item for item in annotations if item.get("type") == "title_block_value"]
    if not labels or not values:
        return {}

    label_rows = _group_rows(labels)
    value_rows = _group_rows(values)
    used_values: set[int] = set()
    fields: dict[str, dict[str, Any]] = {}

    for row in label_rows:
        upper_rows = [entry for entry in value_rows if entry["y"] < row["y"] - 0.002]
        if not upper_rows:
            continue
        value_row = max(upper_rows, key=lambda entry: entry["y"])
        ordered = sorted(row["items"], key=lambda entry: entry["box"][0])

        for index, label in enumerate(ordered):
            field_type = _field_type(str(label.get("text", "")))
            if field_type is None or field_type in fields:
                continue
            left = label["box"][0]
            right = (
                ordered[index + 1]["box"][0]
                if index + 1 < len(ordered)
                else 1.0
            )
            cell_values = [
                value
                for value in value_row["items"]
                if left - 0.01 <= _center(value["box"])[0] < right
                and id(value) not in used_values
            ]
            if not cell_values:
                continue
            best = min(
                cell_values,
                key=lambda value: abs(_center(value["box"])[1] - row["y"]),
            )
            used_values.add(id(best))
            fields[field_type] = {
                "value": str(best.get("text", "")).strip(),
                "raw_text": f"{label.get('text', '')} {best.get('text', '')}".strip(),
                "label_box": label["box"],
                "value_box": best["box"],
                "view": label.get("view"),
            }
    return fields


def _die(message: str, code: int = 2) -> NoReturn:
    """数据或参数不满足时非零退出，且不写任何输出文件。"""

    print(message, file=sys.stderr)
    raise SystemExit(code)


def _read_metadata(metadata_path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    text = metadata_path.read_text(encoding="utf-8")
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as error:
            _die(f"{metadata_path} 第 {number} 行不是合法 JSON：{error}")
        if not isinstance(row, dict):
            _die(f"{metadata_path} 第 {number} 行不是对象，无法解析样本路径")
        rows.append(row)
    return rows


def _inspect_row(
    root: Path, row: dict[str, Any]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """预检一行 metadata，返回（可转换计划，被跳过样本）。

    缺文件必须在这里查清：过去缺 labels 直接 continue，会静默产出一个样本数偏少、
    却看起来正常的真值集，评测分母跟着悄悄变，而且旧输出已被截断。
    """

    part_id = row.get("part_id") or row.get("uuid") or "unknown"
    plans: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []

    for style in REQUIRED_STYLES:
        labels_rel = row.get(f"{style}_labels")
        image_rel = row.get(f"{style}_image")
        sample_id = f"{part_id}_{style}"
        entry = {
            "sample_id": sample_id,
            "style": style,
            "labels": labels_rel,
            "image": image_rel,
        }

        if not labels_rel or not image_rel:
            skipped.append({**entry, "reason": "metadata_missing_paths"})
            continue

        labels_path = root / labels_rel
        image_path = root / image_rel
        problems: list[str] = []
        if not labels_path.is_file():
            problems.append("missing_labels")
        elif labels_path.stat().st_size == 0:
            problems.append("empty_labels")
        if not image_path.is_file():
            problems.append("missing_image")
        elif image_path.stat().st_size == 0:
            problems.append("empty_image")
        if problems:
            skipped.append({**entry, "reason": "+".join(problems)})
            continue

        try:
            payload = json.loads(labels_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
            skipped.append({**entry, "reason": f"invalid_labels:{type(error).__name__}"})
            continue
        annotations = payload.get("annotations") if isinstance(payload, dict) else None
        if not isinstance(annotations, list):
            skipped.append({**entry, "reason": "invalid_labels:no_annotations"})
            continue

        plans.append({**entry, "part_id": part_id, "annotations": annotations})

    return plans, skipped


def _build_sample(plan: dict[str, Any]) -> dict[str, Any]:
    """把预检过的标注转成一条真值样本。"""

    annotations = plan["annotations"]
    fields = _pair_title_block(annotations)
    items: list[dict[str, Any]] = []
    unsupported: list[dict[str, Any]] = []
    for annotation in annotations:
        annotation_type = annotation.get("type")
        text = str(annotation.get("text", "")).strip()
        if annotation_type in SUPPORTED_DIMENSION_TYPES:
            items.append(
                {
                    "raw_text": text,
                    "hint": _item_hint(text),
                    "box": annotation["box"],
                    "view": annotation.get("view"),
                }
            )
        elif annotation_type not in {"title_block_label", "title_block_value"}:
            unsupported.append(
                {
                    "type": annotation_type,
                    "text": text,
                    "box": annotation["box"],
                    "view": annotation.get("view"),
                }
            )

    return {
        "sample_id": plan["sample_id"],
        "source": DATASET,
        "license": "Apache-2.0",
        "synthetic": True,
        "split": "development",
        "style": plan["style"],
        "image": plan["image"],
        # 标注框是归一化坐标（0–1）；图像尺寸仅作参考画布记录。
        "box_space": "normalized",
        "image_width": CANVAS_WIDTH,
        "image_height": CANVAS_HEIGHT,
        "fields": fields,
        "engineering_items": items,
        "unsupported": unsupported,
    }


def _skipped_report(skipped: list[dict[str, Any]]) -> str:
    lines = [f"数据不完整：{len(skipped)} 个样本缺少必需文件或标注不可读，未生成真值。"]
    for entry in skipped[:10]:
        where = entry.get("labels") or entry.get("image") or "metadata 未给出路径"
        lines.append(f"  - {entry['sample_id']}：{entry['reason']}（{where}）")
    if len(skipped) > 10:
        lines.append(f"  …… 另有 {len(skipped) - 10} 个，见 --allow-partial 的 manifest")
    lines.append(
        "请重新执行 --download 补齐；确需使用残缺数据时加 --allow-partial，"
        "输出会标 status=incomplete，并在 manifest 记录完整跳过清单。"
    )
    return "\n".join(lines)


def convert(root: Path, output: Path, allow_partial: bool = False) -> dict[str, Any]:
    """转换 metadata 指向的样本；数据不完整时默认失败且不碰既有输出。

    先预检再写出：缺标注、缺图片、标注不可读的样本一次性列清。
    `allow_partial=True` 时才允许生成缺样本的真值集，并在 manifest 里标
    `status=incomplete` 与完整跳过清单，避免评测分母静默变化。
    """

    metadata_path = root / "metadata.jsonl"
    if not metadata_path.is_file():
        _die(f"缺少 {metadata_path}，请先执行 --download")

    rows = _read_metadata(metadata_path)
    if not rows:
        _die(f"{metadata_path} 没有任何样本，拒绝生成空真值集")

    plans: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for row in rows:
        row_plans, row_skipped = _inspect_row(root, row)
        plans.extend(row_plans)
        skipped.extend(row_skipped)

    if not plans:
        _die(_skipped_report(skipped) if skipped else "metadata 里没有可转换样本")
    if skipped and not allow_partial:
        _die(_skipped_report(skipped))

    output.parent.mkdir(parents=True, exist_ok=True)
    manifest_path = output.parent / f"{output.stem}.manifest.json"
    temp_path = output.with_name(f"{output.name}.part")

    counts = {"samples": 0, "fields": 0, "items": 0, "unsupported": 0}
    try:
        with open(temp_path, "w", encoding="utf-8") as writer:
            for plan in plans:
                sample = _build_sample(plan)
                writer.write(json.dumps(sample, ensure_ascii=False) + "\n")
                counts["samples"] += 1
                counts["fields"] += len(sample["fields"])
                counts["items"] += len(sample["engineering_items"])
                counts["unsupported"] += len(sample["unsupported"])
        # 全部样本写完才替换目标文件：中途失败不能留下半份真值。
        os.replace(temp_path, output)
    finally:
        temp_path.unlink(missing_ok=True)

    manifest = {
        "dataset": DATASET,
        "license": "Apache-2.0",
        "synthetic": True,
        "status": "incomplete" if skipped else "ok",
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "metadata": str(metadata_path),
        "output": str(output),
        **counts,
        "skipped_count": len(skipped),
        "skipped": skipped,
        "note": "Cadsy 为合成数据，只能演练流程，不能作为真实识别成绩。",
    }
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    return {
        **counts,
        "status": manifest["status"],
        "skipped": len(skipped),
        "output": str(output),
        "manifest": str(manifest_path),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Cadsy 合成技术图纸 → 本项目真值")
    parser.add_argument("--download", action="store_true", help="下载数据集到 data/cadsy")
    parser.add_argument("--convert", action="store_true", help="转换为 annotations.jsonl")
    parser.add_argument("--root", default=str(DEFAULT_ROOT), help="数据目录")
    parser.add_argument("--output", default="", help="真值输出路径")
    parser.add_argument(
        "--allow-partial",
        action="store_true",
        help="数据不完整时仍生成真值，manifest 标 status=incomplete 并列出跳过样本",
    )
    arguments = parser.parse_args()

    root = Path(arguments.root)
    if arguments.download:
        download(root)
    if arguments.convert or not arguments.download:
        output = Path(arguments.output) if arguments.output else root / "annotations.jsonl"
        stats = convert(root, output, allow_partial=arguments.allow_partial)
        print(
            "samples={samples} fields={fields} items={items} "
            "unsupported={unsupported} status={status} skipped={skipped}".format(**stats)
        )
        print(f"written: {stats['output']}")
        print(f"manifest: {stats['manifest']}")
        if stats["status"] != "ok":
            print("警告：数据不完整，本次真值只能演练流程，不能作为评测分母。")
        print("注意：Cadsy 为合成数据（Apache-2.0），不能作为真实识别成绩。")


if __name__ == "__main__":
    main()
