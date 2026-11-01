"""T14 独立评分：口径正反例。

重点不是“能算出一个数”，而是计数口径与 docs/annotation.md 第 5 节一致：
重复预测不重复计 TP、数量错误整条算错、absent 不进分母但预测出来算 FP、
uncertain 两边都不计、缺预测按漏检处理。
"""

import json

import pytest

from services.dataset_seal import build_seal, write_seal
from services.scoring import ScoringError, render_markdown, score


def _sample(sample_id="s1", **overrides):
    sample = {
        "sample_id": sample_id,
        "image": f"images/{sample_id}.png",
        "split": "test",
        "group": f"group-{sample_id}",
        "source": "self-drawn",
        "license": "CC BY 4.0",
        "kind": "real",
        "label_version": 1,
        "fields": [
            {"type": "material", "value": "SUS304"},
            {"type": "drawing_number", "value": "DWG-2024-001"},
        ],
        "engineering_items": [
            {"type": "diameter", "raw_text": "4-Ø10", "quantity": 4, "value": 10},
            {"type": "thread", "raw_text": "M8×1.25-6H", "thread": {"pitch": 1.25}},
        ],
    }
    sample.update(overrides)
    return sample


def _seal(tmp_path, samples):
    root = tmp_path / "data"
    root.mkdir(exist_ok=True)
    lines = []
    for sample in samples:
        image = root / sample["image"]
        image.parent.mkdir(parents=True, exist_ok=True)
        image.write_bytes(sample["sample_id"].encode())
        lines.append(json.dumps(sample, ensure_ascii=False))
    (root / "dataset.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    seal = build_seal(root, root / "dataset.jsonl", "score-set")
    path = write_seal(seal, tmp_path / "seal.json")
    return path, root


def _predictions(tmp_path, entries):
    path = tmp_path / "preds.jsonl"
    path.write_text(
        "\n".join(json.dumps(entry, ensure_ascii=False) for entry in entries) + "\n",
        encoding="utf-8",
    )
    return path


def _perfect(sample_id="s1", **overrides):
    entry = {
        "sample_id": sample_id,
        "rule_version": "2026.10-b0.1",
        "fields": [
            {"type": "material", "value": "SUS304"},
            {"type": "drawing_number", "value": "DWG-2024-001"},
        ],
        "engineering_items": [
            {"type": "diameter", "raw_text": "4-Ø10"},
            {"type": "thread", "raw_text": "M8×1.25-6H"},
        ],
    }
    entry.update(overrides)
    return entry


def test_perfect_predictions_score_one(tmp_path):
    seal_path, _ = _seal(tmp_path, [_sample()])
    preds = _predictions(tmp_path, [_perfect()])

    report = score(seal_path, preds, code_commit="deadbeef")

    assert report["fields"]["micro"] == {
        "tp": 2, "fp": 0, "fn": 0, "precision": 1.0, "recall": 1.0, "f1": 1.0
    }
    assert report["items"]["micro"]["f1"] == 1.0
    assert report["scope"]["predicted"] == 1
    assert report["samples"][0]["status"] == "ok"
    assert report["synthetic"] is False


def test_symbol_variants_are_normalized(tmp_path):
    seal_path, _ = _seal(tmp_path, [_sample()])
    preds = _predictions(
        tmp_path,
        [_perfect(engineering_items=[{"type": "diameter", "raw_text": "4-Φ10"},
                                     {"type": "thread", "raw_text": "M8x1.25-6H"}])],
    )

    report = score(seal_path, preds)
    assert report["items"]["micro"]["tp"] == 2


def test_missing_prediction_counts_as_missed(tmp_path):
    seal_path, _ = _seal(tmp_path, [_sample("s1"), _sample("s2")])
    preds = _predictions(tmp_path, [_perfect("s1")])

    report = score(seal_path, preds)

    assert report["scope"]["missing_predictions"] == 1
    row = next(entry for entry in report["samples"] if entry["sample_id"] == "s2")
    assert row["status"] == "missing_prediction"
    assert row["fields"]["fn"] == 2 and row["items"]["fn"] == 2
    # 缺预测按端到端失败处理：真值全部计漏检，不是“没评”。
    assert report["fields"]["micro"]["fn"] == 2
    assert report["items"]["micro"]["fn"] == 2


def test_duplicate_prediction_counts_as_false_positive(tmp_path):
    seal_path, _ = _seal(tmp_path, [_sample()])
    preds = _predictions(
        tmp_path,
        [_perfect(engineering_items=[{"type": "diameter", "raw_text": "4-Ø10"},
                                     {"type": "diameter", "raw_text": "4-Ø10"},
                                     {"type": "thread", "raw_text": "M8×1.25-6H"}])],
    )

    report = score(seal_path, preds)
    assert report["items"]["micro"]["tp"] == 2
    assert report["items"]["micro"]["fp"] == 1
    assert report["items"]["micro"]["fn"] == 0


def test_quantity_error_is_whole_item_error(tmp_path):
    seal_path, _ = _seal(tmp_path, [_sample()])
    preds = _predictions(
        tmp_path,
        [_perfect(engineering_items=[{"type": "diameter", "raw_text": "Ø10"},
                                     {"type": "thread", "raw_text": "M8×1.25-6H"}])],
    )

    report = score(seal_path, preds)
    assert report["items"]["micro"]["tp"] == 1
    assert report["items"]["micro"]["fn"] == 1
    assert report["items"]["micro"]["fp"] == 1


def test_absent_field_prediction_is_false_positive(tmp_path):
    sample = _sample(
        fields=[
            {"type": "material", "value": "SUS304"},
            {"type": "drawing_number", "value": "", "status": "absent"},
        ]
    )
    seal_path, _ = _seal(tmp_path, [sample])
    preds = _predictions(
        tmp_path,
        [_perfect(fields=[{"type": "material", "value": "SUS304"},
                          {"type": "drawing_number", "value": "DWG-X"}])],
    )

    report = score(seal_path, preds)
    assert report["fields"]["micro"]["fp"] == 1
    assert report["fields"]["excluded"]["absent"] == 1
    assert report["fields"]["by_type"]["drawing_number"]["fn"] == 0


def test_uncertain_field_is_excluded_from_both_sides(tmp_path):
    sample = _sample(
        fields=[
            {"type": "material", "value": "", "status": "uncertain"},
            {"type": "drawing_number", "value": "DWG-2024-001"},
        ]
    )
    seal_path, _ = _seal(tmp_path, [sample])
    preds = _predictions(
        tmp_path,
        [_perfect(fields=[{"type": "material", "value": "SUS304"},
                          {"type": "drawing_number", "value": "DWG-2024-001"}])],
    )

    report = score(seal_path, preds)
    assert report["fields"]["micro"]["fp"] == 0
    assert report["fields"]["micro"]["tp"] == 1
    assert report["fields"]["excluded"]["uncertain"] == 1


def test_unknown_sample_in_predictions_is_rejected(tmp_path):
    seal_path, _ = _seal(tmp_path, [_sample()])
    preds = _predictions(tmp_path, [_perfect("ghost")])

    with pytest.raises(ScoringError) as error:
        score(seal_path, preds)

    assert "不在封存集" in str(error.value)


def test_tampered_seal_is_rejected(tmp_path):
    seal_path, _ = _seal(tmp_path, [_sample()])
    seal = json.loads(seal_path.read_text(encoding="utf-8"))
    seal["samples"][0]["fields"][0]["value"] = "改过的材料"
    seal_path.write_text(json.dumps(seal, ensure_ascii=False), encoding="utf-8")
    preds = _predictions(tmp_path, [_perfect()])

    with pytest.raises(ScoringError) as error:
        score(seal_path, preds)

    assert "封存件校验未通过" in str(error.value)


def test_split_filter_requires_matching_samples(tmp_path):
    seal_path, _ = _seal(tmp_path, [_sample(split="dev")])
    preds = _predictions(tmp_path, [_perfect()])

    with pytest.raises(ScoringError) as error:
        score(seal_path, preds, split="test")

    assert "没有 split=test" in str(error.value)


def test_zero_denominator_is_not_applicable(tmp_path):
    sample = _sample(fields=[], engineering_items=[])
    seal_path, _ = _seal(tmp_path, [sample])
    preds = _predictions(tmp_path, [_perfect(fields=[], engineering_items=[])])

    report = score(seal_path, preds)
    micro = report["fields"]["micro"]
    assert micro["precision"] is None and micro["recall"] is None and micro["f1"] is None
    assert report["both_empty_samples"] == 1
    assert report["items"]["macro_f1"] is None


def test_macro_f1_averages_per_type(tmp_path):
    sample = _sample()
    seal_path, _ = _seal(tmp_path, [sample])
    # diameter 全错（FN+FP），thread 全对 → 宏平均 = (0 + 1) / 2
    preds = _predictions(
        tmp_path,
        [_perfect(engineering_items=[{"type": "diameter", "raw_text": "Ø20"},
                                     {"type": "thread", "raw_text": "M8×1.25-6H"}])],
    )

    report = score(seal_path, preds)
    assert report["items"]["by_type"]["diameter"]["f1"] == 0.0
    assert report["items"]["by_type"]["thread"]["f1"] == 1.0
    assert report["items"]["macro_f1"] == 0.5


def test_markdown_report_states_scope_and_disclaimer(tmp_path):
    seal_path, _ = _seal(tmp_path, [_sample(kind="synthetic", license="Apache-2.0")])
    preds = _predictions(tmp_path, [_perfect()])

    report = score(seal_path, preds)
    markdown = render_markdown(report)

    assert "合成数据" in markdown
    assert "逐样本" in markdown
    assert "微平均" in markdown
    assert report["synthetic"] is True


# ---------- 证据定位：只对已匹配条目算 IoU，缺框单列而不是算失败 ----------

def _boxed_sample(sample_id="s1", **overrides):
    sample = _sample(sample_id, **overrides)
    sample.setdefault("box_space", "pixel")
    sample.setdefault("image_width", 1000)
    sample.setdefault("image_height", 1000)
    if "engineering_items" not in overrides:
        sample["engineering_items"] = [
            {"type": "diameter", "raw_text": "4-Ø10", "quantity": 4, "value": 10,
             "box": [200, 200, 300, 260]},
            {"type": "thread", "raw_text": "M8×1.25-6H", "thread": {"pitch": 1.25},
             "box": [500, 500, 600, 540]},
        ]
    return sample


def _boxed_prediction(sample_id="s1", **overrides):
    entry = _perfect(sample_id)
    entry["box_space"] = "pixel"
    if "engineering_items" not in overrides:
        entry["engineering_items"] = [
            {"type": "diameter", "raw_text": "4-Ø10", "box": [200, 200, 300, 260]},
            {"type": "thread", "raw_text": "M8×1.25-6H", "box": [500, 500, 600, 540]},
        ]
    entry.update(overrides)
    return entry


def test_localization_counts_iou_hits(tmp_path):
    seal_path, _ = _seal(tmp_path, [_boxed_sample()])
    preds = _predictions(tmp_path, [_boxed_prediction()])

    location = score(seal_path, preds)["items"]["localization"]

    assert location["iou_threshold"] == 0.5
    assert location["evaluated"] == 2 and location["located"] == 2
    assert location["rate"] == 1.0 and location["untracked"] == 0
    assert location["by_type"]["diameter"] == {"evaluated": 1, "located": 1, "rate": 1.0}


def test_localization_respects_iou_threshold(tmp_path):
    # 100×60 的框在纵向缩到 40：交集 100×40，并集 100×60+100×40-100×40 → IoU=0.8。
    seal_path, _ = _seal(tmp_path, [_boxed_sample()])
    preds = _predictions(
        tmp_path,
        [_boxed_prediction(engineering_items=[
            {"type": "diameter", "raw_text": "4-Ø10", "box": [200, 200, 300, 280]},
            {"type": "thread", "raw_text": "M8×1.25-6H", "box": [500, 500, 600, 540]},
        ])],
    )

    loose = score(seal_path, preds, iou_threshold=0.5)["items"]["localization"]
    strict = score(seal_path, preds, iou_threshold=0.85)["items"]["localization"]

    assert loose["located"] == 2
    assert strict["located"] == 1 and strict["rate"] == 0.5


def test_missing_boxes_are_untracked_not_misses(tmp_path):
    seal_path, _ = _seal(tmp_path, [_sample()])  # 真值没有框
    preds = _predictions(tmp_path, [_perfect()])  # 预测也没有框

    report = score(seal_path, preds)
    location = report["items"]["localization"]

    assert location["evaluated"] == 0 and location["located"] == 0
    assert location["untracked"] == 2
    assert location["rate"] is None
    assert report["samples"][0]["localization"] == {
        "evaluated": 0, "located": 0, "untracked": 2
    }


def test_normalized_prediction_matches_pixel_truth(tmp_path):
    seal_path, _ = _seal(tmp_path, [_boxed_sample()])
    preds = _predictions(
        tmp_path,
        [_boxed_prediction(box_space="normalized", engineering_items=[
            {"type": "diameter", "raw_text": "4-Ø10", "box": [0.2, 0.2, 0.3, 0.26]},
            {"type": "thread", "raw_text": "M8×1.25-6H", "box": [0.5, 0.5, 0.6, 0.54]},
        ])],
    )

    location = score(seal_path, preds)["items"]["localization"]

    assert location["evaluated"] == 2 and location["rate"] == 1.0


def test_invalid_prediction_box_fails_loudly(tmp_path):
    seal_path, _ = _seal(tmp_path, [_boxed_sample()])
    preds = _predictions(
        tmp_path,
        [_boxed_prediction(box_space="normalized", engineering_items=[
            {"type": "diameter", "raw_text": "4-Ø10", "box": [0.3, 0.2, 0.2, 0.26]},
        ])],
    )

    with pytest.raises(ScoringError) as error:
        score(seal_path, preds)

    assert "left<right" in str(error.value)


def test_out_of_range_prediction_box_is_clamped(tmp_path):
    # 预测框压到画布外：按可见区域裁剪后算 IoU，不该让整份报告失败。
    seal_path, _ = _seal(tmp_path, [_boxed_sample()])
    preds = _predictions(
        tmp_path,
        [_boxed_prediction(box_space="normalized", engineering_items=[
            {"type": "diameter", "raw_text": "4-Ø10", "box": [0.2, 0.2, 1.0001, 0.26]},
        ])],
    )

    location = score(seal_path, preds)["items"]["localization"]

    assert location["evaluated"] == 1
    assert location["located"] == 0
    assert location["rate"] == 0.0


def test_iou_threshold_must_be_in_range(tmp_path):
    seal_path, _ = _seal(tmp_path, [_boxed_sample()])
    preds = _predictions(tmp_path, [_boxed_prediction()])

    with pytest.raises(ScoringError):
        score(seal_path, preds, iou_threshold=0)


# ---------- 分层：分母按层各自算，不拿总平均冒充各层 ----------

def test_strata_report_by_template_family_and_clarity(tmp_path):
    seal_path, _ = _seal(
        tmp_path,
        [
            _boxed_sample("s1", template="t1", part_family="shaft", clarity="high"),
            _boxed_sample("s2", template="t2", part_family="plate", clarity="low"),
        ],
    )
    # s1 材料认错：字段 tp=1 fp=1 fn=1；s2 全对。
    preds = _predictions(
        tmp_path,
        [
            _boxed_prediction("s1", fields=[
                {"type": "material", "value": "45钢"},
                {"type": "drawing_number", "value": "DWG-2024-001"},
            ]),
            _boxed_prediction("s2"),
        ],
    )

    report = score(seal_path, preds)

    assert report["strata"]["template"]["t1"]["samples"] == 1
    assert report["strata"]["template"]["t1"]["fields"]["f1"] == 0.5
    assert report["strata"]["template"]["t2"]["fields"]["f1"] == 1.0
    assert report["strata"]["part_family"]["shaft"]["items"]["f1"] == 1.0
    assert set(report["strata"]["clarity"]) == {"high", "low"}
    assert report["strata"]["template"]["t1"]["predicted"] == 1


def test_unlabeled_strata_is_explicit(tmp_path):
    seal_path, _ = _seal(tmp_path, [_sample()])
    preds = _predictions(tmp_path, [_perfect()])

    report = score(seal_path, preds)

    assert "未标注" in report["strata"]["template"]
    assert report["strata"]["template"]["未标注"]["samples"] == 1


def test_markdown_includes_localization_and_strata(tmp_path):
    seal_path, _ = _seal(tmp_path, [_boxed_sample(template="t1")])
    preds = _predictions(tmp_path, [_boxed_prediction()])

    markdown = render_markdown(score(seal_path, preds))

    assert "## 证据定位" in markdown
    assert "阈值 IoU≥0.5" in markdown
    assert "## 分层" in markdown
    assert "### 模板" in markdown


def test_invalid_prediction_image_size_fails(tmp_path):
    seal_path, _ = _seal(tmp_path, [_boxed_sample()])
    preds = _predictions(tmp_path, [_boxed_prediction(image_width="1000")])

    with pytest.raises(ScoringError) as error:
        score(seal_path, preds)

    assert "image_width" in str(error.value)


def test_invalid_prediction_image_size_fails(tmp_path):
    seal_path, _ = _seal(tmp_path, [_boxed_sample()])
    preds = _predictions(tmp_path, [_boxed_prediction(image_width="1000")])

    with pytest.raises(ScoringError) as error:
        score(seal_path, preds)

    assert "image_width" in str(error.value)
