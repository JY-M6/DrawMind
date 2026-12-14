"""可选的本地 PP-OCRv4 识别器，运行时不下载权重。"""

import hashlib
from functools import lru_cache
from pathlib import Path

from PIL import Image

MODEL_NAME = "ch_PP-OCRv4_rec_infer.onnx"
MAX_PIXELS = 12_000_000
MODEL_PATH = Path(__file__).resolve().parents[1] / ".local_eval" / "models" / MODEL_NAME
MODEL_SHA256 = "48fc40f24f6d2a207a2b1091d3437eb3cc3eb6b676dc3ef9c37384005483683b"


def check_weights(data):
    if hashlib.sha256(data).hexdigest() != MODEL_SHA256:
        raise ValueError("局部复识模型摘要不匹配")


DIGIT_PATH = MODEL_PATH.with_name("digit21.onnx")


def check_digit_weights(data):
    if hashlib.sha256(data).hexdigest() != "71b2a583a78b41d20839415faef2034871e39155ac4cde82d5c4679df9b9f5a9":
        raise ValueError("数字复核模型摘要不匹配")


def rgb_on_white(source):
    """整页和局部统一按白色图纸合成透明区域，避免把透明黑底当油墨。"""
    if "A" not in source.getbands() and "transparency" not in source.info:
        return source.convert("RGB")
    rgba = source.convert("RGBA")
    page = Image.new("RGB", source.size, "white")
    page.paste(rgba, mask=rgba.getchannel("A"))
    return page


def restore_contrast(page):
    """浅灰底、窄灰阶的稀疏线图按分位点拉伸。普通白底图和大面积底纹不处理。"""
    gray = page.convert("L")
    bins = gray.histogram()
    pixels = gray.width * gray.height
    background = max(range(256), key=bins.__getitem__)
    if not 185 <= background <= 249 or sum(bins[background - 5:background + 6]) < pixels * 0.82:
        return page
    count = 0
    for dark, freq in enumerate(bins):
        count += freq
        if count >= 0.001 * pixels:
            break
    if not 52 <= background - dark <= 172 or sum(bins[:background - 20]) > 0.12 * pixels:
        return page
    return gray.point(lambda x: (x - dark) * 255 / (background - dark)).convert(page.mode)


@lru_cache(maxsize=1)
def recognizer():
    """每进程共用只读推理会话，限制并发请求下的线程开销。"""
    data = MODEL_PATH.read_bytes()
    check_weights(data)
    return _reader(data, 320)


@lru_cache(maxsize=1)
def digit_reader():
    data = DIGIT_PATH.read_bytes()
    check_digit_weights(data)
    return _reader(data, 128)


def _reader(data, limit):
    import cv2
    import numpy as np
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    session = ort.InferenceSession(data, sess_options=options, providers=["CPUExecutionProvider"])
    input_name = session.get_inputs()[0].name
    alphabet = [""] + session.get_modelmeta().custom_metadata_map["character"].splitlines() + [" "]

    def read(gray, pad):
        # 短文本按高 48 等比例缩放，右侧零填充。CTC 先合并连续重复，再去空白。
        image = np.pad(gray, pad, constant_values=255)
        width = min(limit, max(1, round(48 * image.shape[1] / image.shape[0])))
        tensor = np.zeros((1, 3, 48, limit), dtype=np.float32)
        tensor[0, :, :, :width] = cv2.resize(image, (width, 48)).astype(np.float32) / 127.5 - 1
        probs = session.run(None, {input_name: tensor})[0][0]
        codes = probs.argmax(axis=1)
        chars = [
            (alphabet[k], float(probs[j, k]))
            for j, k in enumerate(codes)
            if k and (not j or k != codes[j - 1]) and alphabet[k].strip()
        ]
        return "".join(c for c, _ in chars), min((p for _, p in chars), default=0.0)

    return read
