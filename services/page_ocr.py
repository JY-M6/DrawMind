"""本地整页 OCR。只在显式选择 local 时加载模型，不使用云端凭证和演示文本。"""

import io
from functools import lru_cache
from importlib.metadata import version
from threading import Lock

from PIL import Image

from services.ocr_model import MODEL_PATH, MODEL_SHA256, check_weights, restore_contrast, rgb_on_white
from services.ocr_provider import OCRBlock, OCRProvider, _location_polygon
from services.vertical_ocr import needs_turn, turn_back


MAX_SIDE = 3100
_ENGINE_LOCK = Lock()


@lru_cache(maxsize=1)
def engine():
    from rapidocr_onnxruntime import RapidOCR

    check_weights(MODEL_PATH.read_bytes())
    return RapidOCR(
        rec_model_path=str(MODEL_PATH), max_side_len=MAX_SIDE,
        det_limit_type="min", det_limit_side_len=736,
        intra_op_num_threads=3, inter_op_num_threads=1,
    )


def page_blocks(raw):
    """保留检测器四点和原文。无效框不凭空补坐标。"""
    blocks = []
    for index, (points, text, confidence) in enumerate(raw or [], 1):
        if not text.strip():
            continue
        polygon = _location_polygon(points)
        left = top = width = height = 0.0
        if polygon:
            xs = [p["x"] for p in polygon]
            ys = [p["y"] for p in polygon]
            left, top = min(xs), min(ys)
            width, height = max(xs) - left, max(ys) - top
        blocks.append(OCRBlock(
            text=text.strip(), text_raw=text, left=left, top=top, width=width, height=height,
            confidence=float(confidence), block_id=f"b{index:03d}", polygon=polygon,
        ))
    return blocks


class LocalPageOCRProvider(OCRProvider):
    name = "rapidocr-ppocrv4"

    def recognize(self, image_bytes: bytes, filename: str = "", demo_text: str = "") -> list[OCRBlock]:
        self.turned = []
        self.raw_response = None
        # 同一个检测器在调用时修改预处理参数。串行使用推理会话，原始结果仅存于本次请求。
        with _ENGINE_LOCK, Image.open(io.BytesIO(image_bytes)) as source:
            model = engine()
            page = restore_contrast(rgb_on_white(source))
            # 两次显式指定参数，避免 RapidOCR 沿用上一个请求的阈值。
            raw, timings = model(page, box_thresh=0.5, text_score=0.5, unclip_ratio=1.6)
            blocks = page_blocks(raw)
            turned = None
            if needs_turn(blocks, *source.size):
                turned, costs = model(page.transpose(Image.Transpose.ROTATE_270),
                                      box_thresh=0.35, text_score=0.45, unclip_ratio=1.85)
                self.turned = page_blocks(turn_back(turned or [], source.height))
        self.raw_response = {
            "provider": self.name, "mode": "local", "version": version("rapidocr-onnxruntime"),
            "recognition_sha256": MODEL_SHA256, "max_side_len": MAX_SIDE, "lines": raw or [],
        }
        if timings and len(timings) == 3:
            self.raw_response["seconds"] = dict(zip(("detect", "classify", "recognize"), timings))
        if turned is not None:
            self.raw_response["clockwise_90"] = {"lines": turned, "seconds": costs,
                                                 "coordinate_space": "clockwise_90_pixels"}
        if not blocks:
            raise ValueError("本地整页未识别到文字")
        return blocks
