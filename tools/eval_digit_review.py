"""用训练和选轮次均未使用的 Simplex 字体比较原始数字列和导出的数字模型。"""

import sys
from pathlib import Path

import numpy as np
import onnxruntime as ort

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from services.ocr_model import DIGIT_PATH, MODEL_PATH, check_digit_weights, check_weights
from tools.train_digit_review import samples


def evaluate(path, check, datasets):
    raw = path.read_bytes()
    check(raw)
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    session = ort.InferenceSession(raw, sess_options=options, providers=["CPUExecutionProvider"])
    alphabet = [""] + session.get_modelmeta().custom_metadata_map["character"].splitlines()
    select = [0] + [alphabet.index(str(i)) for i in range(10)]
    for images, labels in datasets:
        hits = 0
        for i in range(0, len(images), 16):
            probs = session.run(None, {session.get_inputs()[0].name: images[i:i + 16]})[0]
            codes = probs[:, :, select].argmax(axis=2)
            for row, truth in zip(codes, labels[i:i + 16]):
                result = row[(row != 0) & (row != np.r_[0, row[:-1]])]
                hits += int(np.array_equal(result, truth))
        print(path.name, labels.shape[1], "位数字", hits, "/", len(labels), flush=True)


if __name__ == "__main__":
    rng = np.random.default_rng(211214)
    test = [samples(rng, [0], 512, length) for length in (1, 2)]
    evaluate(MODEL_PATH, check_weights, test)
    evaluate(DIGIT_PATH, check_digit_weights, test)
