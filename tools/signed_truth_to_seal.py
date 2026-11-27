"""把已签发人工真值（data/incoming/truth/*.jsonl）转成封存数据集（dataset_seal 格式）。

两套格式的口径差异如下，本工具只做无损格式映射与门禁校核，不篡改真值内容：

| 签发真值（annotation_draft） | 封存数据集（dataset_seal） |
| --- | --- |
| `fields` 是 `{type: {value, status, note}}` 字典 | `fields` 是 `[{type, value, status}]` 列表 |
| 在场字段 `status == "present"` | 在场字段 `status == ""`（缺席保留 `"absent"` 等） |
| `image` 为文件名（位于 `truth/img/`） | `image` 为相对 `--root` 的安全路径 |
| 保留 `split`（首批 10 张固定为 `"dev"`） | 保留原 `split` 与 `group`，不改写分组 |

用法：
    python tools/signed_truth_to_seal.py --truth-dir data/incoming/truth \
        --out 核验记录/eval_dev/dataset.jsonl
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

from services.dataset_seal import (  # noqa: E402
    FIELD_STATUSES,
    FIELD_TYPES,
    ITEM_REGIONS,
    KINDS,
    REGION_BASIS_IMAGE,
    SPLITS,
    UNVERIFIED_LICENSES,
)

ITEM_EXPORT_KEYS = (
    "type",
    "raw_text",
    "region",
    "box",
    "quantity",
    "tolerance",
    "thread",
    "fit_code",
    "depth",
    "through",
    "value",
    "unit",
)


def _relative_image_path(img_path: Path, root: Path) -> str | None:
    try:
        rel = img_path.resolve().relative_to(root.resolve())
    except ValueError:
        return None
    return rel.as_posix()


def _convert_fields(
    raw_fields: Any,
    sample_id: str,
    field_types: Counter[str],
    field_statuses: Counter[str],
    errors: list[str],
) -> list[dict[str, str]]:
    converted: list[dict[str, str]] = []
    if isinstance(raw_fields, dict):
        items_iter = [(k, v) for k, v in raw_fields.items()]
    elif isinstance(raw_fields, list):
        items_iter = [(entry.get("type"), entry) for entry in raw_fields if isinstance(entry, dict)]
    else:
        errors.append(f"{sample_id}: fields 类型无效（{type(raw_fields).__name__}）")
        return converted

    for field_type, payload in items_iter:
        ft = str(field_type or "").strip()
        if ft not in FIELD_TYPES:
            errors.append(f"{sample_id}: 未知字段类型 {ft!r}")
            continue
        if not isinstance(payload, dict):
            errors.append(f"{sample_id}: 字段 {ft} 值不是对象")
            continue
        raw_status = str(payload.get("status") or "").strip()
        raw_value = "" if payload.get("value") is None else str(payload.get("value")).strip()

        if raw_status in {"present", ""}:
            if not raw_value:
                errors.append(f"{sample_id}: 字段 {ft} 标记在场但缺少 value")
                continue
            converted.append({"type": ft, "value": raw_value, "status": ""})
            field_statuses["present"] += 1
        elif raw_status in {"absent", "not_applicable"}:
            converted.append({"type": ft, "value": "", "status": raw_status})
            field_statuses[raw_status] += 1
        elif raw_status in FIELD_STATUSES:
            if raw_status == "ocr_miss" and not raw_value:
                errors.append(f"{sample_id}: 字段 {ft} 标了 ocr_miss 但缺少 value")
                continue
            converted.append({"type": ft, "value": raw_value, "status": raw_status})
            field_statuses[raw_status] += 1
        else:
            errors.append(f"{sample_id}: 字段 {ft} 的 status={raw_status!r} 非法")
            continue
        field_types[ft] += 1
    return converted


def convert(
    truth_dir: Path,
    out_path: Path,
    *,
    img_dir: Path | None = None,
    root: Path | None = None,
    allow_partial: bool = False,
) -> dict[str, Any]:
    """将已签发真值 JSONL 批量转换为 dataset_seal 可封存格式。"""
    truth_dir = truth_dir.resolve()
    resolved_img_dir = (img_dir or (truth_dir / "img")).resolve()
    resolved_root = (root or truth_dir).resolve()

    if not truth_dir.is_dir():
        raise SystemExit(f"真值目录不存在：{truth_dir}")
    jsonl_files = sorted(truth_dir.glob("*_标注草案.jsonl"))
    if not jsonl_files:
        raise SystemExit(f"{truth_dir} 下未找到 *_标注草案.jsonl")

    rows: list[dict[str, Any]] = []
    errors: list[str] = []
    field_types: Counter[str] = Counter()
    field_statuses: Counter[str] = Counter()
    item_types: Counter[str] = Counter()
    by_split: Counter[str] = Counter()
    by_region: Counter[str] = Counter()

    for jpath in jsonl_files:
        lines = [ln for ln in jpath.read_text(encoding="utf-8").splitlines() if ln.strip()]
        if not lines:
            errors.append(f"{jpath.name}: 文件为空")
            continue
        for lineno, line in enumerate(lines, start=1):
            entry = json.loads(line)
            sample_id = str(entry.get("sample_id") or "").strip()
            if not sample_id:
                errors.append(f"{jpath.name}:{lineno}: 缺少 sample_id")
                continue
            if entry.get("review_status") != "approved" or int(entry.get("label_version") or 0) < 1:
                errors.append(
                    f"{sample_id}: 非已签发真值（review_status={entry.get('review_status')!r}, label_version={entry.get('label_version')!r}）"
                )
                continue

            split = str(entry.get("split") or "").strip()
            kind = str(entry.get("kind") or "").strip()
            source = str(entry.get("source") or "").strip()
            license_name = str(entry.get("license") or "").strip()
            group = str(entry.get("group") or "").strip()
            if split not in SPLITS:
                errors.append(f"{sample_id}: split={split!r} 不在 {SPLITS}")
                continue
            if kind not in KINDS:
                errors.append(f"{sample_id}: kind={kind!r} 不在 {KINDS}")
                continue
            if not source or license_name.casefold() in UNVERIFIED_LICENSES or not group:
                errors.append(f"{sample_id}: 缺少有效 source/license/group")
                continue

            img_name = Path(str(entry.get("image") or "").strip()).name
            img_path = resolved_img_dir / img_name
            if not img_name or not img_path.is_file():
                errors.append(f"{sample_id}: 缺少签发底图 {img_path}")
                continue
            rel_image = _relative_image_path(img_path, resolved_root)
            if rel_image is None:
                errors.append(f"{sample_id}: 底图 {img_path} 不在 --root ({resolved_root}) 之下")
                continue

            fields = _convert_fields(entry.get("fields"), sample_id, field_types, field_statuses, errors)

            items: list[dict[str, Any]] = []
            for idx, raw_item in enumerate(entry.get("engineering_items") or []):
                if not isinstance(raw_item, dict):
                    errors.append(f"{sample_id}: engineering_items[{idx}] 不是对象")
                    continue
                raw_text = str(raw_item.get("raw_text") or "").strip()
                item_type = str(raw_item.get("type") or raw_item.get("hint") or "").strip()
                if not raw_text or not item_type:
                    errors.append(f"{sample_id}: engineering_items[{idx}] 缺少 raw_text 或 type")
                    continue
                region = str(raw_item.get("region") or "").strip()
                if region and region not in ITEM_REGIONS:
                    errors.append(f"{sample_id}: engineering_items[{idx}] region={region!r} 不在 {ITEM_REGIONS}")
                    continue
                item = {
                    key: raw_item[key]
                    for key in ITEM_EXPORT_KEYS
                    if key in raw_item and raw_item[key] is not None
                }
                item["type"] = item_type
                item["raw_text"] = raw_text
                if region:
                    item["region"] = region
                    by_region[region] += 1
                else:
                    by_region["untagged"] += 1
                items.append(item)
                item_types[item_type] += 1

            by_split[split] += 1
            rows.append(
                {
                    "sample_id": sample_id,
                    "image": rel_image,
                    "split": split,
                    "group": group,
                    "source": source,
                    "license": license_name,
                    "kind": kind,
                    "label_version": int(entry["label_version"]),
                    "box_space": str(entry.get("box_space") or "normalized"),
                    "region_basis": REGION_BASIS_IMAGE,
                    "image_width": entry.get("image_width"),
                    "image_height": entry.get("image_height"),
                    "fields": fields,
                    "engineering_items": items,
                }
            )

    if errors and not allow_partial:
        raise SystemExit("签发真值转换失败：\n- " + "\n- ".join(errors))

    out_path = out_path.resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_out = out_path.with_suffix(out_path.suffix + ".tmp")
    tmp_out.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
        encoding="utf-8",
    )
    os.replace(tmp_out, out_path)

    summary = {
        "schema_version": "signed-truth-seal-dataset/1",
        "status": "incomplete" if errors else "ok",
        "samples": len(rows),
        "items": sum(item_types.values()),
        "by_split": dict(sorted(by_split.items())),
        "field_types": dict(sorted(field_types.items())),
        "field_statuses": dict(sorted(field_statuses.items())),
        "item_types": dict(sorted(item_types.items())),
        "by_region": dict(sorted(by_region.items())),
        "errors": errors,
        "written": str(out_path),
    }
    manifest_path = out_path.with_name(out_path.stem + ".manifest.json")
    tmp_man = manifest_path.with_suffix(manifest_path.suffix + ".tmp")
    tmp_man.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp_man, manifest_path)
    summary["manifest"] = str(manifest_path)
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="将已签发真值 JSONL 转为 dataset_seal 格式")
    parser.add_argument(
        "--truth-dir",
        type=Path,
        default=ROOT / "data" / "incoming" / "truth",
        help="签发真值目录（默认 data/incoming/truth）",
    )
    parser.add_argument("--img-dir", type=Path, default=None, help="签发底图目录（默认 <truth-dir>/img）")
    parser.add_argument("--root", type=Path, default=None, help="计算相对 image 路径的根目录（默认 <truth-dir>）")
    parser.add_argument("--out", type=Path, required=True, help="输出 dataset.jsonl 路径")
    parser.add_argument("--allow-partial", action="store_true", help="允许存在部分错误时仍输出有效样本")
    args = parser.parse_args(argv)

    summary = convert(
        args.truth_dir,
        args.out,
        img_dir=args.img_dir,
        root=args.root,
        allow_partial=args.allow_partial,
    )
    print(
        f"转换完成：samples={summary['samples']}, items={summary['items']}, "
        f"split={summary['by_split']}, fields={summary['field_statuses']}"
    )
    print(f"已写入：{summary['written']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
