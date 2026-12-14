"""只在合成短数字上微调 PP-OCRv4 的数字输出层，冻结特征层，不读取评测图。"""

import argparse
import os
import sys
from pathlib import Path

if __name__ == "__main__":
    os.environ["OPENBLAS_NUM_THREADS"] = "1"

import cv2
import numpy as np
import onnxruntime as ort

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from services.ocr_model import MODEL_PATH, check_weights


def samples(rng, fonts, count, length):
    # 训练与验证使用不同字体，保留单字以抑制把单字强拆成两字。
    data = np.zeros((count, 3, 48, 128), np.float32)
    digits = rng.integers(0, 10, (count, length))
    for i, row in enumerate(digits):
        font = int(rng.choice(fonts))
        thickness = int(rng.integers(1, 4))
        h = int(rng.integers(22, 43))
        pieces = []
        for d in row:
            src = np.zeros((90, 80), np.uint8)
            cv2.putText(src, str(d), (5, 61), font, 1.7, 255, thickness, cv2.LINE_AA)
            x, y, w, ch = cv2.boundingRect(src)
            pieces.append(cv2.resize(src[y:y + ch, x:x + w], (int(h * rng.uniform(.39, .76)), h)))
        if length == 2:
            a, b = pieces
            gap = int(rng.integers(1, 6))
            ink = np.hstack((a, np.zeros((h, gap), np.uint8), b))
            if rng.random() < .75:
                y = int(h * rng.uniform(.2, .75))
                left, right = np.flatnonzero(a[y] > 60), np.flatnonzero(b[y] > 60)
                if len(left) and len(right):
                    k = int(rng.integers(1, 1 + max(2, h // 4)))
                    ink[y:y+k, left[-1]:a.shape[1]+gap+right[0]+1] = 255
        else:
            ink = pieces[0]
        if rng.random() < .5:
            ink = cv2.GaussianBlur(ink, (3, 3), .7)
        image = np.pad(255 - ink, round(h * rng.uniform(.08, .38)), constant_values=255)
        width = round(48 * image.shape[1] / image.shape[0])
        data[i, :, :, :width] = cv2.resize(image, (width, 48)).astype(np.float32) / 127.5 - 1
    return data, digits + 1


def ctc_gradient(logits, labels):
    """CTC 前向后向求每帧后验。相邻相同数字之间必须经过空白。"""
    batch, frames, _ = logits.shape
    paths = np.zeros((batch, labels.shape[1] * 2 + 1), dtype=int)
    paths[:, 1::2] = labels
    jump = paths[:, 2:] != paths[:, :-2]
    prob = np.exp(logits - logits.max(axis=2, keepdims=True))
    prob /= prob.sum(axis=2, keepdims=True)
    weight = np.take_along_axis(prob, paths[:, None, :], axis=2).astype(np.float64)
    alpha = np.zeros_like(weight)
    state = np.zeros(paths.shape)
    state[:, 0] = 1
    for t in range(frames):
        nxt = state.copy()
        nxt[:, 1:] += state[:, :-1]
        nxt[:, 2:] += state[:, :-2] * jump
        state = alpha[:, t] = nxt * weight[:, t]
    likelihood = state[:, -2:].sum(axis=1)
    beta = np.zeros(paths.shape)
    beta[:, -2:] = 1
    grad = prob.copy()
    for t in reversed(range(frames)):
        post = alpha[:, t] * beta / np.maximum(likelihood[:, None], 1e-100)
        np.add.at(grad[:, t], (np.arange(batch)[:, None], paths), -post)
        state = beta * weight[:, t]
        beta = state.copy()
        beta[:, :-1] += state[:, 1:]
        beta[:, :-2] += state[:, 2:] * jump
    return grad / batch


def train(out):
    import onnx
    from onnx import numpy_helper

    raw = MODEL_PATH.read_bytes()
    check_weights(raw)
    model = onnx.load_from_string(raw)
    alphabet = [""] + model.metadata_props[0].value.splitlines()
    select = [0] + [alphabet.index(str(i)) for i in range(10)]
    nodes = model.graph.node
    head = list(nodes[-3:])
    assert [n.op_type for n in head] == ["MatMul", "Add", "Softmax"]
    params = [next(n for n in nodes if n.output[0] == layer.input[1]).attribute[0] for layer in head[:2]]
    w, b = (numpy_helper.to_array(a.t)[..., select] for a in params)
    original = np.vstack((w, b)).astype(np.float64)
    del nodes[-3:]
    del model.graph.output[:]
    feature = onnx.helper.make_tensor_value_info(head[0].input[0], onnx.TensorProto.FLOAT, [None, None, len(w)])
    model.graph.output.append(feature)
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    session = ort.InferenceSession(model.SerializeToString(), options, providers=["CPUExecutionProvider"])
    rng = np.random.default_rng(2101)

    def features(fonts, count, length):
        data, labels = samples(rng, fonts, count, length)
        blocks = [session.run(None, {session.get_inputs()[0].name: data[i:i+32]})[0] for i in range(0, count, 32)]
        values = np.concatenate(blocks)
        return np.pad(values, ((0, 0), (0, 0), (0, 1)), constant_values=1).astype(np.float64), labels

    training = [features([2, 3, 4, 5], count, length) for length, count in [(1, 512), (2, 2560)]]
    valid = [features([1], 512, length) for length in (1, 2)]

    def accuracy(weights):
        scores = []
        for data, targets in valid:
            codes = (data @ weights).argmax(axis=2)
            keep = (codes != 0) & (codes != np.pad(codes[:, :-1], ((0, 0), (1, 0))))
            scores.append(sum(np.array_equal(row[mask], label) for row, mask, label in zip(codes, keep, targets)))
        return scores

    weights = original.copy()
    best, chosen = accuracy(weights), weights.copy()
    print("裁剪后未微调", best, flush=True)
    m = v = step = 0
    for epoch in range(12):
        for data, targets in training:
            for ids in np.split(rng.permutation(len(data)), len(data) // 64):
                x = data[ids]
                grad = ctc_gradient(x @ weights, targets[ids])
                g = np.einsum("bti,btj->ij", x, grad) + .002 * (weights - original)
                step += 1
                m, v = .9 * m + .1 * g, .999 * v + .001 * g * g
                weights -= .004 * (m / (1 - .9 ** step)) / (np.sqrt(v / (1 - .999 ** step)) + 1e-8)
        score = accuracy(weights)
        print(epoch + 1, score, flush=True)
        if sum(score) > sum(best):
            best, chosen = score, weights.copy()
    if np.array_equal(chosen, original):
        raise RuntimeError("验证集未提升，不发布模型")
    # 删除原来的输出矩阵，只保留冻结特征层和空白、0 至 9 的新层。
    for name, array in zip([n.input[1] for n in head[:2]], [chosen[:-1], chosen[-1]]):
        node = next(n for n in nodes if n.output[0] == name)
        node.attribute[0].t.CopyFrom(numpy_helper.from_array(array.astype(np.float32)))
    nodes.extend(head)
    model.metadata_props[0].value = "\n".join("0123456789")
    model.graph.output[0].CopyFrom(onnx.helper.make_tensor_value_info(
        head[-1].output[0], onnx.TensorProto.FLOAT, [None, None, 11]))
    onnx.checker.check_model(model)
    with out.open("xb") as f:
        f.write(model.SerializeToString())
    print("选用验证成绩", best)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    train(parser.parse_args().out)
