"""粘连数字复核与重复标签的 CTC 回归。"""

import itertools

import pytest

cv2 = pytest.importorskip("cv2")
np = pytest.importorskip("numpy")
from services.guided_sizes import touching_pair
from tools import prepare_local_ocr


def test_thicker_join_requires_both_views():
    page = np.full((200, 300), 255, np.uint8)
    for x in [161, 181]:
        cv2.rectangle(page, (x, 100), (x + 15, 130), 0, 2)
    page[114:119, 176:182] = 0
    page[138:140, 125:245] = 0

    def read(*votes):
        it = iter(votes)
        return touching_pair(page, (156, 94, 202, 136), "8", .7, lambda crop: ("88", .999),
                             digits=(lambda crop: (next(it), .999)) if votes else None)

    assert not read()
    assert read("88", "88")[0] == "88"
    assert not read("88", "86")
    assert not read("86", "88")
    page[110:120, 176:182] = 0
    assert not read("88", "88")
    page[110:120, 176:182] = 255
    assert not read("88", "88")


def test_reject_wrong_model(tmp_path, monkeypatch):
    monkeypatch.setattr(prepare_local_ocr, "DIGIT_PATH", tmp_path / "digit.onnx")
    source = tmp_path / "wrong"
    source.write_bytes(b"invalid")
    with pytest.raises(ValueError, match="摘要"):
        prepare_local_ocr.prepare_digits(source)
    assert not prepare_local_ocr.DIGIT_PATH.exists()


@pytest.mark.parametrize("target", [(1, 1), (1, 2)])
def test_gradient_matches_enumeration(target):
    pytest.importorskip("onnxruntime")
    from tools.train_digit_review import ctc_gradient

    logits = np.random.default_rng(21).normal(size=(1, 4, 3))
    paths = [row for row in itertools.product(range(3), repeat=4)
             if tuple(k for k, _ in itertools.groupby(row) if k) == target]

    def loss():
        p = np.exp(logits[0])
        p /= p.sum(axis=1, keepdims=True)
        return -np.log(sum(np.prod(p[np.arange(4), row]) for row in paths))

    grad = ctc_gradient(logits, np.array([target]))
    for index in np.ndindex(logits.shape):
        value = logits[index]
        logits[index] = value + 1e-5
        plus = loss()
        logits[index] = value - 1e-5
        minus = loss()
        logits[index] = value
        assert grad[index] == pytest.approx((plus - minus) / 2e-5, abs=1e-8)
