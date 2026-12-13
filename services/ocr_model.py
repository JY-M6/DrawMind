"""可选的本地 PP-OCRv4 识别器，运行时不下载权重。"""

import hashlib
from functools import lru_cache
from pathlib import Path

MODEL_NAME = "ch_PP-OCRv4_rec_infer.onnx"
MODEL_PATH = Path(__file__).resolve().parents[1] / ".local_eval" / "models" / MODEL_NAME
MODEL_SHA256 = "48fc40f24f6d2a207a2b1091d3437eb3cc3eb6b676dc3ef9c37384005483683b"


def check_weights(data):
    if hashlib.sha256(data).hexdigest() != MODEL_SHA256:
        raise ValueError("局部复识模型摘要不匹配")


@lru_cache(maxsize=1)
def recognizer():
    """每进程共用只读推理会话，限制并发请求下的线程开销。"""
    import cv2
    import numpy as np
    import onnxruntime as ort

    data = MODEL_PATH.read_bytes()
    check_weights(data)
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    session = ort.InferenceSession(data, sess_options=options, providers=["CPUExecutionProvider"])
    input_name = session.get_inputs()[0].name
    alphabet = [""] + session.get_modelmeta().custom_metadata_map["character"].splitlines() + [" "]

    def read(gray, pad):
        # 短文本按高 48 等比例缩放，右侧零填充。CTC 先合并连续重复，再去空白。
        image = np.pad(gray, pad, constant_values=255)
        width = min(320, max(1, round(48 * image.shape[1] / image.shape[0])))
        tensor = np.zeros((1, 3, 48, 320), dtype=np.float32)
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
