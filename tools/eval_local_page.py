"""封存图纸的本地整页 OCR 回归。无云请求，不读取真值框进行识别。"""

import argparse
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.dataset_seal import SealError, load_seal, verify_seal
from services.extractor import parse_document
from services.ocr_model import MODEL_PATH, MODEL_SHA256, check_weights
from services.ocr_provider import OCRBlock
from services.scoring import score, write_report
from tools.cloud_output_to_predictions import convert


def recognize(image, engine):
    from PIL import Image
    from services.local_ocr import LocalReview, MAX_PIXELS

    with Image.open(image) as source:
        width, height = source.size
        if width * height > MAX_PIXELS or source.getexif().get(274, 1) != 1:
            raise ValueError(f"图像尺寸或方向不支持局部复识：{image.name}")
    raw, _ = engine(str(image))
    blocks = []
    for index, (points, text, confidence) in enumerate(raw or []):
        xs, ys = zip(*points)
        blocks.append(OCRBlock(
            text, min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys),
            float(confidence), f"b{index}", text,
        ))
    meta = {"image_width": width, "image_height": height}
    review = LocalReview(image.read_bytes(), blocks)
    result = parse_document(blocks, image_meta=meta, local_review=review)
    return raw, {
        "task": {**meta, "mode": "replay"},
        "result": result,
        "blocks": [b.to_dict() for b in blocks + review.extra],
    }


def run(args):
    from rapidocr_onnxruntime import RapidOCR
    from importlib.metadata import version

    seal = load_seal(args.seal)
    root = args.data_root or args.seal.parent
    problems = verify_seal(seal, root)
    if problems:
        raise SealError(problems)
    images = [(s["sample_id"], root / s["image"]) for s in seal["samples"] if s["split"] == args.split]
    if not images or args.out.exists():
        raise ValueError("所选分组为空或输出目录已存在")
    check_weights(MODEL_PATH.read_bytes())
    engine = RapidOCR(
        rec_model_path=str(MODEL_PATH), max_side_len=args.max_side,
        det_limit_type="min", det_limit_side_len=736, intra_op_num_threads=3, inter_op_num_threads=1,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=args.out.parent) as tmp:
        work = Path(tmp) / "report"
        outputs = work / "outputs"
        outputs.mkdir(parents=True)
        mapping = {}
        for i, (sample_id, image) in enumerate(images, 1):
            job = f"page-{i:05d}"
            mapping[job] = sample_id
            raw, payload = recognize(image, engine)
            for suffix, value in (".ocr.json", raw), (".json", payload):
                (outputs / (job + suffix)).write_text(json.dumps(value, ensure_ascii=False), encoding="utf8")
            print(f"已完成 {i}/{len(images)}", flush=True)
        predictions = work / "predictions.jsonl"
        convert(outputs, args.seal, predictions, mapping=mapping, data_root=root)
        report = score(args.seal, predictions, data_root=root, split=args.split)
        report["local_page"] = {
            "rapidocr": version("rapidocr-onnxruntime"), "max_side_len": args.max_side,
            "model_sha256": MODEL_SHA256, "mapping": mapping,
        }
        write_report(report, work / "score.json", work / "score.md")
        work.rename(args.out)
    print(f"本地整页回归，工程条目 {report['items']['micro']}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seal", required=True, type=Path, help="封存文件")
    parser.add_argument("--data-root", type=Path, help="默认使用封存文件所在目录")
    parser.add_argument("--split", choices=("dev", "validation", "test"), required=True)
    parser.add_argument("--max-side", type=int, choices=(2000, 3100), default=3100)
    parser.add_argument("--out", type=Path, required=True, help="新建的本地报告目录")
    run(parser.parse_args())
