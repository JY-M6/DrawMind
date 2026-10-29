"""把 Cadsy 合成技术图纸数据集转换为本项目可用的真值格式。

数据来源：https://huggingface.co/datasets/cadsy/cad-technical-drawings
许可：Apache-2.0（上游 STEP 来自 Zero-to-CAD-100k，需同时遵守其条款）
性质：**合成数据**，只用于开发联调与评分流程演练，不能作为真实识别成绩。

用法：
    python examples/cadsy_to_truth.py --download
    python examples/cadsy_to_truth.py --convert

输出：
    data/cadsy/annotations.jsonl   每行一个样本的真值
    data/cadsy/                       图片、标注与原 metadata

真值转换保持独立：本脚本不调用 services 下的解析器，避免“用被测实现生成真值”。
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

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
ITEM_HINTS = (
    ("thread", re.compile(r"^\s*M\s*\d", re.I)),
    ("roughness", re.compile(r"R[az]\s*\d", re.I)),
    ("diameter", re.compile(r"[ØΦφ]\s*\d")),
    ("radius", re.compile(r"(?<![A-Za-z])R\s*\d")),
    ("angle", re.compile(r"\d\s*°")),
    ("tolerance", re.compile(r"±|[+\-]\s*\d+(?:\.\d+)?"))
)

SUPPORTED_DIMENSION_TYPES = {"dimension", "callout"}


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


def convert(root: Path, output: Path) -> dict[str, int]:
    metadata_path = root / "metadata.jsonl"
    if not metadata_path.exists():
        raise SystemExit(f"缺少 {metadata_path}，请先执行 --download")

    samples = 0
    field_count = 0
    item_count = 0
    unsupported_count = 0
    output.parent.mkdir(parents=True, exist_ok=True)

    with open(output, "w", encoding="utf-8") as writer:
        for line in metadata_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            part_id = row.get("part_id") or row.get("uuid")
            for style in ("asme", "iso"):
                labels_rel = row.get(f"{style}_labels")
                image_rel = row.get(f"{style}_image")
                if not labels_rel or not image_rel:
                    continue
                labels_path = root / labels_rel
                if not labels_path.exists():
                    continue
                annotations = json.loads(labels_path.read_text(encoding="utf-8")).get(
                    "annotations", []
                )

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
                    elif annotation_type not in {
                        "title_block_label",
                        "title_block_value",
                    }:
                        unsupported.append(
                            {
                                "type": annotation_type,
                                "text": text,
                                "box": annotation["box"],
                                "view": annotation.get("view"),
                            }
                        )

                sample = {
                    "sample_id": f"{part_id}_{style}",
                    "source": DATASET,
                    "license": "Apache-2.0",
                    "synthetic": True,
                    "split": "development",
                    "style": style,
                    "image": str(image_rel),
                    # 标注框是归一化坐标（0–1）；图像尺寸仅作参考画布记录。
                    "box_space": "normalized",
                    "image_width": CANVAS_WIDTH,
                    "image_height": CANVAS_HEIGHT,
                    "fields": fields,
                    "engineering_items": items,
                    "unsupported": unsupported,
                }
                writer.write(json.dumps(sample, ensure_ascii=False) + "\n")
                samples += 1
                field_count += len(fields)
                item_count += len(items)
                unsupported_count += len(unsupported)

    return {
        "samples": samples,
        "fields": field_count,
        "items": item_count,
        "unsupported": unsupported_count,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Cadsy 合成技术图纸 → 本项目真值")
    parser.add_argument("--download", action="store_true", help="下载数据集到 data/cadsy")
    parser.add_argument("--convert", action="store_true", help="转换为 annotations.jsonl")
    parser.add_argument("--root", default=str(DEFAULT_ROOT), help="数据目录")
    parser.add_argument("--output", default="", help="真值输出路径")
    arguments = parser.parse_args()

    root = Path(arguments.root)
    if arguments.download:
        download(root)
    if arguments.convert or not arguments.download:
        output = Path(arguments.output) if arguments.output else root / "annotations.jsonl"
        stats = convert(root, output)
        print(
            "samples={samples} fields={fields} items={items} unsupported={unsupported}".format(
                **stats
            )
        )
        print(f"written: {output}")
        print("注意：Cadsy 为合成数据（Apache-2.0），不能作为真实识别成绩。")


if __name__ == "__main__":
    main()
