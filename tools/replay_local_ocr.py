"""仅回放封存开发集，不创建云客户端。原响应与图片分别由输入指纹和封存摘要约束。"""

import argparse
import json
import re
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.dataset_seal import SealError, load_seal, verify_seal
from services.extractor import parse_document
from services.ocr_model import MODEL_SHA256
from services.ocr_provider import (
    DIRECTION_UNCORRECTED,
    _parse_ocr_payload,
    _response_direction,
)
from services.scoring import score, write_report
from tools.cloud_output_to_predictions import convert


def read_map(path, expected):
    mapping = {}
    for pair in path.read_text(encoding="utf-8-sig").strip().split(","):
        job, _, sample = pair.strip().partition("=")
        if not re.fullmatch(r"[a-fA-F0-9]{32}", job) or not sample:
            raise ValueError("映射须为逗号分隔的任务编号=样本编号")
        if job in mapping or sample in mapping.values():
            raise ValueError("任务与样本必须一一对应")
        mapping[job] = sample
    if not mapping or set(mapping.values()) != set(expected):
        raise ValueError("映射必须恰好覆盖全部 dev 样本")
    return mapping


def replay(raw, image, mode):
    payload = json.loads(raw)
    if _response_direction(payload) != DIRECTION_UNCORRECTED or payload.get("error_code"):
        raise ValueError("原响应失败或坐标方向不明确")
    blocks = _parse_ocr_payload(payload)
    if not blocks:
        raise ValueError("没有可回放的文字块")
    from PIL import Image

    with Image.open(image) as source:
        width, height = source.size
        if source.getexif().get(274, 1) != 1:
            raise ValueError("原图方向不支持")
    for b in blocks:
        if not (0 <= b.left <= b.left + b.width <= width and 0 <= b.top <= b.top + b.height <= height):
            b.polygon = None
            b.left = b.top = b.width = b.height = 0.0
    meta = {"image_width": width, "image_height": height}
    review = None
    if mode != "rules":
        from services.local_ocr import MAX_PIXELS, LocalReview

        if width * height <= MAX_PIXELS:
            review = LocalReview(image.read_bytes(), blocks, geometry_only=mode == "geometry")
    result = parse_document(blocks, image_meta=meta, local_review=review)
    if review is not None:
        blocks.extend(review.extra)
    return {"task": {**meta, "mode": "replay"}, "result": result, "blocks": [b.to_dict() for b in blocks]}


def run(args):
    seal = load_seal(args.seal)
    root = args.data_root or Path(seal["base_dir"])
    problems = verify_seal(seal, root)
    if problems:
        raise SealError(problems)
    images = {s["sample_id"]: root / s["image"] for s in seal["samples"] if s["split"] == "dev"}
    mapping = read_map(args.map_file, images)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    if args.out.exists():
        raise ValueError("输出目录已存在，请指定新目录")
    with TemporaryDirectory(dir=args.out.parent) as temp:
        outputs = Path(temp) / "outputs"
        outputs.mkdir()
        report_dir = Path(temp) / "reports"
        report_dir.mkdir()
        for job, sample in mapping.items():
            name = f"{job}.ocr.json"
            raw = (args.outputs / name).read_bytes()
            result = replay(raw, images[sample], args.mode)
            (outputs / name).write_bytes(raw)
            (outputs / f"{job}.json").write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        predictions = report_dir / "predictions.jsonl"
        convert(outputs, args.seal, predictions, mapping=mapping, data_root=root)
        report = score(args.seal, predictions, data_root=root, split="dev")
        report["replay"] = {
            "mode": args.mode,
            "model_sha256": MODEL_SHA256 if args.mode == "refine" else None,
        }
        write_report(report, report_dir / "score.json", report_dir / "score.md")
        report_dir.rename(args.out)
    print(f"开发集离线回放 {args.mode}，工程条目 {report['items']['micro']}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seal", type=Path, required=True, help="封存文件")
    parser.add_argument("--data-root", type=Path, help="原图根目录，文件摘要必须与封存一致")
    parser.add_argument("--outputs", type=Path, required=True, help="原始 .ocr.json 目录")
    parser.add_argument("--map-file", type=Path, required=True, help="任务编号与样本编号映射")
    parser.add_argument(
        "--mode",
        choices=["rules", "geometry", "refine"],
        default="refine",
        help="文字规则、增加几何处理、再增加本地模型",
    )
    parser.add_argument("--out", type=Path, required=True, help="尚不存在的报告目录")
    try:
        run(parser.parse_args())
    except (ValueError, OSError, ImportError, SealError) as exc:
        parser.error(str(exc))
