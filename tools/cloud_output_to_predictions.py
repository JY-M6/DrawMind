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

from services.dataset_seal import ITEM_REGIONS, SealError, load_seal, verify_seal  # noqa: E402
from services.scoring import PREDICTION_MODES, PREDICTION_MODE_UNKNOWN  # noqa: E402


def _looks_like_uuid(name: str) -> bool:
    """判断文件名是否是 uuid.hex 形式（app 用 uuid.uuid4().hex 作 job_id）。"""

    return len(name) == 32 and all(character in "0123456789abcdef" for character in name.lower())


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 16), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _block_box(block: dict[str, Any]) -> list[float] | None:
    """文字块的像素外接矩形；有四点时用四点，否则用 left/top/width/height。

    畸形输入（点数不足、坐标为 None、坐标不是数字）一律当作「没有框」，
    不能让一个坏块抛未捕获异常把整批转换打断——那样整次转换零产出。
    """

    polygon = block.get("polygon")
    if isinstance(polygon, list) and polygon:
        xs: list[float] = []
        ys: list[float] = []
        for point in polygon:
            if not isinstance(point, dict):
                continue
            try:
                xs.append(float(point["x"]))
                ys.append(float(point["y"]))
            except (KeyError, TypeError, ValueError):
                continue
        if xs and len(xs) == len(ys):
            return [min(xs), min(ys), max(xs), max(ys)]
    try:
        left = float(block.get("left") or 0.0)
        top = float(block.get("top") or 0.0)
        width = float(block.get("width") or 0.0)
        height = float(block.get("height") or 0.0)
    except (TypeError, ValueError):
        return None
    if width <= 0 or height <= 0:
        return None
    return [left, top, left + width, top + height]


def _item_box(item: dict[str, Any], blocks: dict[str, dict[str, Any]]) -> list[float] | None:
    """条目框：取其来源文字块的外接矩形（多块时取并集）。

    `source_block_ids` 不是列表时按单个 id 处理——原实现会按字符迭代，
    把 "b001" 拆成 'b','0','0','1' 四个 id 全部查不到，静默产出无框条目。
    """

    raw_ids = item.get("source_block_ids")
    if isinstance(raw_ids, str):
        block_ids = [raw_ids]
    elif isinstance(raw_ids, (list, tuple)):
        block_ids = [str(value) for value in raw_ids]
    else:
        block_ids = []

    boxes = []
    for block_id in block_ids:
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
    allow_positional: bool = False,
    data_root: Path | None = None,
) -> dict[str, Any]:
    seal = load_seal(seal_path)
    problems = verify_seal(seal, data_root)
    if problems:
        raise SealError(problems)

    samples = list(seal.get("samples") or [])
    job_files = sorted(
        path for path in outputs_dir.glob("*.json") if not path.name.endswith(".ocr.json")
    )
    if not job_files:
        raise SystemExit(f"{outputs_dir} 里没有找到识别结果 JSON。")

    mapping = mapping or {}
    # 映射里写了 job_id 但目录里没有这个文件：静默忽略会让对位悄悄错位，
    # 必须在转换前就报出来。
    job_ids = {path.stem for path in job_files}
    unknown_mappings = sorted(set(mapping) - job_ids)
    if unknown_mappings:
        raise SealError(
            [
                f"--map 里的 job_id 在 {outputs_dir} 里不存在：{unknown_mappings}；"
                "拼错 job_id 会让预测被派给错误的样本。"
            ]
        )
    unknown_samples = sorted(set(mapping.values()) - {str(s.get("sample_id")) for s in samples})
    if unknown_samples:
        raise SealError(
            [f"--map 里的 sample_id 不在封存件里：{unknown_samples}"]
        )

    # 位置对位只在「文件名顺序确实等于封存顺序」时成立。
    # app 用 uuid.uuid4().hex 作 job_id，字典序与封存顺序毫无关系，
    # 按位置对位会把每张图的预测随机派给一个样本，而且全程没有任何报错——
    # 评测数字会静默地全是错的。检测到 uuid 形式的文件名就拒绝，
    # 要按位置对位必须显式 --allow-positional。
    if not mapping and not allow_positional:
        uuid_like = sorted(path.stem for path in job_files if _looks_like_uuid(path.stem))
        if uuid_like:
            raise SealError(
                [
                    f"{len(uuid_like)} 个输出文件名是 uuid 形式（如 {uuid_like[0][:8]}…），"
                    "按文件名排序对位到封存样本是不可靠的：uuid 字典序与封存顺序无关，"
                    "会把预测派给错误的样本且不报错。",
                    "请用 --map job_id=sample_id 显式映射；",
                    "若确认输出文件已按封存顺序命名，可加 --allow-positional 强制按位置对位。",
                ]
            )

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

        result = payload.get("result")
        if not isinstance(result, dict):
            # result 不是对象时按空结果处理，不能让 .get 抛 AttributeError
            # 把整批转换打断——那样一次坏输出会让这次评测零产出。
            result = {}
        blocks = {
            str(block.get("block_id")): block
            for block in payload.get("blocks") or []
            if isinstance(block, dict)
        }
        task = payload.get("task") or {}
        # app 的条目带的是运行时 region_id，封存真值用的是语义 region。
        # 这里按 regions[] 把 region_id 翻成语义标签，否则预测侧的 FP 会全部落进
        # 「未标注」桶，区域级精确率失去意义。
        #
        # regions 不是数组时（旧版 app、畸形输出）按「没有区域信息」处理：
        # 直接迭代一个整数会抛 TypeError，一个坏字段让整批转换零产出。
        raw_regions = result.get("regions")
        region_list = raw_regions if isinstance(raw_regions, list) else []
        region_types: dict[str, str] = {}
        conflicted: set[str] = set()
        for region in region_list:
            if not isinstance(region, dict):
                continue
            region_id = str(region.get("region_id"))
            region_type = str(region.get("type"))
            if region_type not in ITEM_REGIONS:
                continue
            # 同一 region_id 指向两种类型时无法判断该信哪个，宁可不下结论：
            # 猜一个会让该区域的 FP 记到错误的桶里。
            if region_id in region_types and region_types[region_id] != region_type:
                conflicted.add(region_id)
                continue
            region_types[region_id] = region_type
        for region_id in conflicted:
            region_types.pop(region_id, None)

        items = []
        for item in result.get("engineering_items") or []:
            if not isinstance(item, dict):
                continue
            entry: dict[str, Any] = {
                "type": item.get("type"),
                "raw_text": item.get("raw_text"),
            }
            region = str(item.get("region") or "").strip()
            if region in ITEM_REGIONS:
                entry["region"] = region
            else:
                mapped = region_types.get(str(item.get("region_id") or "").strip())
                if mapped:
                    entry["region"] = mapped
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
            raw_value = field.get("value")
            # `value or ""` 会把 0 和 False 一起丢掉——数值 0 是合法真值，
            # 丢了它评分侧会记成「漏检」而不是「值错」，指标口径就错了。
            if raw_value is None:
                continue
            value = str(raw_value).strip()
            if not value:
                continue
            fields.append({"type": field.get("type"), "value": value})
            stats["fields"] += 1

        ocr_path = job_path.with_name(f"{job_path.stem}.ocr.json")
        input_sha256 = _sha256_file(ocr_path) if ocr_path.exists() else None
        if input_sha256:
            stats["fingerprinted"] += 1

        # 带上来预测来源：实时云识别 / 回放既有响应 / 演示固定响应。
        # 不写这个字段，评分时无法区分「真实云结果」和「演示结果」，
        # 一个数里混着两种来源，语义不成立。
        mode = str(task.get("mode") or "").strip().lower()
        record: dict[str, Any] = {
            "sample_id": sample_id,
            "mode": mode if mode in PREDICTION_MODES else PREDICTION_MODE_UNKNOWN,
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

    # 原子写入：先写临时文件再替换。中途失败不会把已有的好预测截断成半成品。
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if not lines:
        # 没有可写的预测时不要清空已有文件——那会把上次的好结果直接毁掉，
        # 报错信息还只出现在评分端（"没有任何预测"），现场已经无从查起。
        raise SealError(
            [
                "没有生成任何预测记录，拒绝覆盖已有的预测文件。",
                f"目标文件：{out_path}",
                "若确实要清空，请先手动删除该文件。",
            ]
        )
    temporary = out_path.with_name(out_path.name + ".tmp")
    try:
        temporary.write_text("\n".join(lines) + "\n", encoding="utf-8")
        temporary.replace(out_path)
    finally:
        if temporary.exists():
            temporary.unlink()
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
    parser.add_argument(
        "--allow-positional",
        action="store_true",
        help="确认输出文件已按封存顺序命名，允许按位置对位（默认拒绝）",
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
            allow_positional=arguments.allow_positional,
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
