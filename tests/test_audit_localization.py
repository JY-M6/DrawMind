"""分组复核是独立的定位诊断，不能改变原评分器或借用其他位置的命中。"""

import json

import pytest
from PIL import Image

from services.dataset_seal import build_seal, write_seal
from services.scoring import ScoringError
from tools.audit_localization import audit, joint_matches

LEFT = [0, 0, 0.2, 0.2]
RIGHT = [0.6, 0.6, 0.8, 0.8]


def item(box, **extra):
    return {"type": "linear", "raw_text": "10", "box": box, **extra}


def page(*items, **extra):
    return {"box_space": "normalized", "engineering_items": list(items), **extra}


def test_use_all_candidates_without_double_counting():
    # 内容相同的两条标注中，只有第二条有对应的预测框。缺框或重复预测不能再记一次。
    truth = page(item(LEFT), item(RIGHT))
    guesses = page(item(RIGHT), item(RIGHT), {"type": "linear", "raw_text": "10"})
    assert joint_matches(truth, guesses) == [(1, 0)]
    assert joint_matches(truth, page(item(RIGHT), item(LEFT))) == [(0, 1), (1, 0)]


def test_type_quantity_and_text_must_all_match():
    truth = page(item(LEFT, type="diameter", quantity=2))
    guesses = page(
        item(LEFT, type="thread", quantity=2),
        item(LEFT, quantity=3),
        item(LEFT, raw_text="11", quantity=2),
    )
    assert joint_matches(truth, guesses) == []


def test_pixel_boxes_use_original_dimensions_and_include_threshold():
    truth = page(item(LEFT), image_width=100, image_height=50)
    assert joint_matches(truth, page(item([0, 0, 10, 10]), box_space="pixel")) == [
        (0, 0)
    ]
    assert joint_matches(truth, page(item([0, 0, 9, 10]), box_space="pixel")) == []


def test_audit_preserves_official_counts_and_separates_stress_group(tmp_path):
    rows = []
    for i, group in enumerate(("part", "part", "stress"), 1):
        name = f"p{i}"
        Image.new("RGB", (32, 32), (i * 50, 20, 100)).save(tmp_path / f"{name}.png")
        rows.append(
            page(
                item(LEFT),
                item(RIGHT),
                sample_id=name,
                image=f"{name}.png",
                group=group,
                source="self-drawn",
                license="CC BY 4.0",
                split="test",
                kind="synthetic",
                label_version=1,
                fields=[{"type": "title", "value": name}],
            )
        )
    dataset = tmp_path / "dataset.jsonl"
    dataset.write_text("\n".join(map(json.dumps, rows)), encoding="utf-8")
    seal = write_seal(build_seal(tmp_path, dataset, "audit"), tmp_path / "seal.json")
    predictions = tmp_path / "predictions.jsonl"
    predictions.write_text(
        "\n".join(
            map(
                json.dumps,
                [
                    page(item(RIGHT), sample_id="p1", mode="local"),
                    page(item(LEFT), item(RIGHT), sample_id="p3", mode="replay"),
                ],
            )
        ),
        encoding="utf-8",
    )

    report = audit(seal, predictions, "part")
    assert report["modes"] == {"local": 1, "missing": 1}
    assert report["fields"]["fn"] == 2
    assert report["items"]["tp"] == 1 and report["items"]["fn"] == 3
    assert report["located"] == 0  # 正式口径先选第一条同值真值，再检查位置。
    assert report["repeated"] == 4 and report["repeated_joint"] == 1
    assert report["joint"]["recall"] == 0.25
    assert audit(seal, predictions, "stress")["joint"]["tp"] == 2
    with pytest.raises(ValueError, match="没有分组"):
        audit(seal, predictions, "unknown")
    (tmp_path / "p1.png").write_bytes(b"changed")
    with pytest.raises(ScoringError):
        audit(seal, predictions, "part")
