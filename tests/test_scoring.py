"""T14 独立评分：口径正反例。

重点不是“能算出一个数”，而是计数口径与 docs/annotation.md 第 5 节一致：
重复预测不重复计 TP、数量错误整条算错、absent 不进分母但预测出来算 FP、
uncertain 两边都不计、缺预测按漏检处理。
"""

import io
import json

import pytest
from PIL import Image

from services.dataset_seal import build_seal, write_seal
from services.scoring import ScoringError, _item_conflict, render_markdown, score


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
        buffer = io.BytesIO()
        seed = sum(ord(character) for character in sample["sample_id"])
        Image.new(
            "RGB",
            (sample.get("image_width") or 4, sample.get("image_height") or 4),
            (seed % 200, 80, 120),
        ).save(buffer, format="PNG")
        image.write_bytes(buffer.getvalue())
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


# ---------- F1 口径：全漏检与纯误报都是 0 分，不能从宏平均里消失 ----------

def test_metrics_zero_scores_are_zero_not_null():
    from services.scoring import _metrics

    all_missed = _metrics(0, 0, 1)
    false_positive_only = _metrics(0, 1, 0)

    assert all_missed["f1"] == 0.0 and all_missed["recall"] == 0.0
    assert false_positive_only["f1"] == 0.0 and false_positive_only["precision"] == 0.0
    # 只有三项全零才是“不适用”，不能被当成满分或直接删掉。
    assert _metrics(0, 0, 0)["f1"] is None


def test_all_missed_class_counts_zero_in_macro(tmp_path):
    seal_path, _ = _seal(tmp_path, [_sample()])
    # 螺纹整类漏检：直径全对，仍必须把螺纹按 0 分计入宏平均。
    preds = _predictions(
        tmp_path,
        [_perfect(engineering_items=[{"type": "diameter", "raw_text": "4-Ø10"}])],
    )

    report = score(seal_path, preds)
    items = report["items"]

    assert items["by_type"]["thread"]["f1"] == 0.0
    assert items["by_type"]["diameter"]["f1"] == 1.0
    assert items["macro_f1"] == 0.5
    assert items["micro"]["f1"] == 0.6667


def test_false_positive_only_class_counts_zero_in_macro(tmp_path):
    seal_path, _ = _seal(tmp_path, [_sample()])
    preds = _predictions(
        tmp_path,
        [_perfect(engineering_items=[
            {"type": "diameter", "raw_text": "4-Ø10"},
            {"type": "thread", "raw_text": "M8×1.25-6H"},
            {"type": "roughness", "raw_text": "Ra3.2"},
        ])],
    )

    report = score(seal_path, preds)
    items = report["items"]

    # 三类参与宏平均：直径 1.0、螺纹 1.0、纯误报的粗糙度 0.0。
    assert items["by_type"]["roughness"]["f1"] == 0.0
    assert items["macro_f1"] == 0.6667


# ---------- 定位必须在同一匹配键内配框，不能跨类型/跨文本顶替 ----------

def test_localization_does_not_cross_type(tmp_path):
    # 维护者复现：真值 A 直径在左上、B 螺纹在中央；预测 A 直径移到右下，
    # 另有一条 C 粗糙度正好压在螺纹框上。只有 A 文本匹配且位置全错，应定位 0/1。
    seal_path, _ = _seal(tmp_path, [_boxed_sample(engineering_items=[
        {"type": "diameter", "raw_text": "Ø10", "box": [100, 100, 200, 140]},
        {"type": "thread", "raw_text": "M8", "box": [400, 400, 500, 440]},
    ])])
    preds = _predictions(tmp_path, [_boxed_prediction(engineering_items=[
        {"type": "diameter", "raw_text": "Ø10", "box": [800, 800, 900, 840]},
        {"type": "roughness", "raw_text": "Ra3.2", "box": [400, 400, 500, 440]},
    ])])

    location = score(seal_path, preds)["items"]["localization"]

    assert location["evaluated"] == 1
    assert location["located"] == 0
    assert location["by_type"] == {"diameter": {"evaluated": 1, "located": 0, "rate": 0.0}}


def test_localization_does_not_cross_same_type_text(tmp_path):
    # 同类型但原文不同：Ø20 的预测框落在 Ø10 真值框上，不能算 Ø20 定位成功。
    seal_path, _ = _seal(tmp_path, [_boxed_sample(engineering_items=[
        {"type": "diameter", "raw_text": "Ø10", "box": [100, 100, 200, 140]},
        {"type": "diameter", "raw_text": "Ø20", "box": [400, 400, 500, 440]},
    ])])
    preds = _predictions(tmp_path, [_boxed_prediction(engineering_items=[
        {"type": "diameter", "raw_text": "Ø20", "box": [100, 100, 200, 140]},
    ])])

    location = score(seal_path, preds)["items"]["localization"]

    assert location["evaluated"] == 1
    assert location["located"] == 0


def test_localization_duplicate_keys_pair_one_to_one(tmp_path):
    # 真值两条 Ø10（A、B），预测两条 Ø10（B、C）。同键内一对一配对：
    # B 对 B 算成功，A 对 C 位置错，不能把两条预测都算成功。
    seal_path, _ = _seal(tmp_path, [_boxed_sample(engineering_items=[
        {"type": "diameter", "raw_text": "Ø10", "box": [100, 100, 200, 140]},
        {"type": "diameter", "raw_text": "Ø10", "box": [400, 400, 500, 440]},
    ])])
    preds = _predictions(tmp_path, [_boxed_prediction(engineering_items=[
        {"type": "diameter", "raw_text": "Ø10", "box": [400, 400, 500, 440]},
        {"type": "diameter", "raw_text": "Ø10", "box": [700, 700, 800, 740]},
    ])])

    location = score(seal_path, preds)["items"]["localization"]

    assert location["evaluated"] == 2
    assert location["located"] == 1


def test_localization_does_not_swap_boxes_between_matched_items(tmp_path):
    # 维护者复现：两条条目的文本都匹配，但预测把两个框互换了位置。
    # 按条目一一对应后 IoU 都为 0，不能因为「同在一个配对集合里」互相顶替成 2/2。
    seal_path, _ = _seal(tmp_path, [_boxed_sample(engineering_items=[
        {"type": "diameter", "raw_text": "Ø10", "box": [100, 100, 200, 140]},
        {"type": "thread", "raw_text": "M8", "box": [400, 400, 500, 440]},
    ])])
    preds = _predictions(tmp_path, [_boxed_prediction(engineering_items=[
        {"type": "diameter", "raw_text": "Ø10", "box": [400, 400, 500, 440]},
        {"type": "thread", "raw_text": "M8", "box": [100, 100, 200, 140]},
    ])])

    location = score(seal_path, preds)["items"]["localization"]

    assert location["evaluated"] == 2
    assert location["located"] == 0
    assert location["rate"] == 0.0


def test_localization_does_not_swap_boxes_same_type_different_text(tmp_path):
    seal_path, _ = _seal(tmp_path, [_boxed_sample(engineering_items=[
        {"type": "diameter", "raw_text": "Ø10", "box": [100, 100, 200, 140]},
        {"type": "diameter", "raw_text": "Ø20", "box": [400, 400, 500, 440]},
    ])])
    preds = _predictions(tmp_path, [_boxed_prediction(engineering_items=[
        {"type": "diameter", "raw_text": "Ø20", "box": [100, 100, 200, 140]},
        {"type": "diameter", "raw_text": "Ø10", "box": [400, 400, 500, 440]},
    ])])

    location = score(seal_path, preds)["items"]["localization"]

    assert location["evaluated"] == 2
    assert location["located"] == 0


def test_localization_respects_structured_compatibility_inside_key(tmp_path):
    # 原文相同但数量不同：两条都匹配上了，但框只能和同数量的条目比。
    # 若只按「类型+原文」分组、不核对结构化字段，会把接口错位算成 2/2。
    seal_path, _ = _seal(tmp_path, [_boxed_sample(engineering_items=[
        {"type": "diameter", "raw_text": "4-Ø10", "quantity": 2, "box": [100, 100, 200, 140]},
        {"type": "diameter", "raw_text": "4-Ø10", "quantity": 4, "box": [400, 400, 500, 440]},
    ])])
    preds = _predictions(tmp_path, [_boxed_prediction(engineering_items=[
        {"type": "diameter", "raw_text": "4-Ø10", "quantity": 4, "box": [100, 100, 200, 140]},
        {"type": "diameter", "raw_text": "4-Ø10", "quantity": 2, "box": [400, 400, 500, 440]},
    ])])

    location = score(seal_path, preds)["items"]["localization"]

    assert location["evaluated"] == 2
    assert location["located"] == 0


def test_localization_keeps_every_matched_item_in_the_denominator(tmp_path):
    # 审计复现：两条真值都匹配上了，但「先最大化 IoU 达标」会占掉唯一能配上的预测框，
    # 另一条真值再也配不上 → 分母缩水、成功率虚高（1/1 而不是 1/2）。
    seal_path, _ = _seal(tmp_path, [_boxed_sample(engineering_items=[
        {"type": "diameter", "raw_text": "Ø10", "quantity": 2, "box": [0, 0, 100, 100]},
        {"type": "diameter", "raw_text": "Ø10", "quantity": 1, "box": [0, 0, 100, 100]},
    ], image_width=100, image_height=100)])
    preds = _predictions(tmp_path, [_boxed_prediction(engineering_items=[
        {"type": "diameter", "raw_text": "Ø10", "box": [0, 0, 100, 100]},
        {"type": "diameter", "raw_text": "Ø10", "quantity": 2, "box": [20, 20, 30, 30]},
    ])])

    report = score(seal_path, preds)
    location = report["items"]["localization"]

    assert report["items"]["micro"]["tp"] == 2
    assert location["evaluated"] == 2
    assert location["located"] == 1
    assert location["rate"] == 0.5
    # 分母不能比已匹配条目少，否则成功率是虚高的。
    assert location["evaluated"] + location["untracked"] == report["items"]["micro"]["tp"]


# ---------- 结构化字段：原文抄对、解析错不能算 TP ----------

def test_structured_field_mismatch_breaks_item_match(tmp_path):
    seal_path, _ = _seal(tmp_path, [_sample(fields=[], engineering_items=[
        {"type": "diameter", "raw_text": "120±0.05",
         "tolerance": {"upper": 0.05, "lower": -0.05}},
        {"type": "thread", "raw_text": "M8×1.25-6H", "thread": {"pitch": 1.25}},
    ])])
    preds = _predictions(tmp_path, [{
        "sample_id": "s1",
        "fields": [],
        "engineering_items": [
            {"type": "diameter", "raw_text": "120±0.05",
             "tolerance": {"upper": 0.5, "lower": -0.5}},
            {"type": "thread", "raw_text": "M8×1.25-6H", "thread": {"pitch": 1.0}},
        ],
    }])

    report = score(seal_path, preds)
    items = report["items"]["micro"]

    assert (items["tp"], items["fp"], items["fn"]) == (0, 2, 2)
    assert report["samples"][0]["status"] == "partial"


def test_structured_field_omitted_is_still_compatible(tmp_path):
    # 预测只交 raw_text 时无法核对结构化解析，仍按原文判对，避免惩罚合法预测格式。
    seal_path, _ = _seal(tmp_path, [_sample(fields=[], engineering_items=[
        {"type": "diameter", "raw_text": "120±0.05",
         "tolerance": {"upper": 0.05, "lower": -0.05}},
    ])])
    preds = _predictions(tmp_path, [{
        "sample_id": "s1", "fields": [],
        "engineering_items": [{"type": "diameter", "raw_text": "120±0.05"}],
    }])

    assert score(seal_path, preds)["items"]["micro"]["tp"] == 1


def test_structured_field_submitted_but_empty_is_an_error(tmp_path):
    """预测提交了结构化字段却是空的，说明这次解析没解析出来，按整条错误处理。

    与「未提交该字段」必须区分：解析产物里这些键始终存在（没解析出来时值为
    null）。把 null 当成「没提交」，会让漏解析字段的预测被当成识别正确。
    """
    seal_path, _ = _seal(tmp_path, [_sample(fields=[], engineering_items=[
        {"type": "diameter", "raw_text": "120±0.05",
         "tolerance": {"upper": 0.05, "lower": -0.05}},
    ])])
    preds = _predictions(tmp_path, [{
        "sample_id": "s1", "fields": [],
        "engineering_items": [
            {"type": "diameter", "raw_text": "120±0.05", "tolerance": None},
        ],
    }])

    assert score(seal_path, preds)["items"]["micro"]["tp"] == 0


def test_nested_structured_key_missing_is_an_error(tmp_path):
    """嵌套字段里真值要求的键预测没给，整条判错。

    真值要求公差带 6H，预测给了 thread 但没有 tolerance_class —— 不能算 TP。
    """
    seal_path, _ = _seal(tmp_path, [_sample(fields=[], engineering_items=[
        {"type": "thread", "raw_text": "M8×1.25-6H",
         "thread": {"nominal_diameter": 8.0, "pitch": 1.25, "tolerance_class": "6H"}},
    ])])
    preds = _predictions(tmp_path, [{
        "sample_id": "s1", "fields": [],
        "engineering_items": [
            {"type": "thread", "raw_text": "M8×1.25-6H",
             "thread": {"nominal_diameter": 8.0, "pitch": 1.25}},
        ],
    }])

    assert score(seal_path, preds)["items"]["micro"]["tp"] == 0


# ---------- 定位：同键内最大化达标配对，而不是先拿最高 IoU ----------

def test_nested_same_key_boxes_use_maximum_matching(tmp_path):
    seal_path, _ = _seal(tmp_path, [_boxed_sample(engineering_items=[
        {"type": "diameter", "raw_text": "Ø10", "box": [0, 0, 200, 1000]},
        {"type": "diameter", "raw_text": "Ø10", "box": [0, 0, 350, 1000]},
    ], image_width=1000, image_height=1000)])
    preds = _predictions(tmp_path, [_boxed_prediction(engineering_items=[
        {"type": "diameter", "raw_text": "Ø10", "box": [0, 0, 350, 1000]},
        {"type": "diameter", "raw_text": "Ø10", "box": [0, 0, 450, 1000]},
    ])])

    location = score(seal_path, preds)["items"]["localization"]

    assert location["evaluated"] == 2
    assert location["located"] == 2


# ---------- 免责声明与双空：按实际评的范围判断 ----------

def test_disclaimer_uses_actual_scope_not_whole_seal(tmp_path):
    seal_path, _ = _seal(tmp_path, [
        _sample("dev1", split="dev"),
        _sample("test1", split="test"),
    ])
    preds = _predictions(tmp_path, [_perfect("dev1")])

    report = score(seal_path, preds, split="dev")

    assert "只评开发" in report["disclaimer"]
    assert "test split 未被使用" in report["disclaimer"]


def test_disclaimer_flags_mixed_splits(tmp_path):
    seal_path, _ = _seal(tmp_path, [
        _sample("dev1", split="dev"),
        _sample("test1", split="test"),
    ])
    preds = _predictions(tmp_path, [_perfect("dev1"), _perfect("test1")])

    report = score(seal_path, preds)

    assert "混在一起" in report["disclaimer"]


def test_absent_only_sample_is_not_both_empty(tmp_path):
    seal_path, _ = _seal(tmp_path, [_sample(fields=[
        {"type": "material", "value": "", "status": "absent"},
    ], engineering_items=[])])
    preds = _predictions(tmp_path, [{"sample_id": "s1", "fields": [], "engineering_items": []}])

    report = score(seal_path, preds)

    assert report["both_empty_samples"] == 0
    assert report["fields"]["excluded"] == {"absent": 1}


def test_pixel_box_mislabeled_as_normalized_fails(tmp_path):
    # 整批预测把像素坐标标成 normalized，不能静默变成 untracked / 不适用。
    seal_path, _ = _seal(tmp_path, [_boxed_sample()])
    preds = _predictions(tmp_path, [_boxed_prediction(box_space="normalized", engineering_items=[
        {"type": "diameter", "raw_text": "4-Ø10", "box": [100, 100, 200, 160]},
    ])])

    with pytest.raises(ScoringError) as error:
        score(seal_path, preds)

    assert "像素坐标请声明" in str(error.value)


def test_pixel_box_outside_canvas_fails(tmp_path):
    # 1000×1000 的图画到 5000：不是“位置偏”，是坐标口径错，直接失败。
    seal_path, _ = _seal(tmp_path, [_boxed_sample()])
    preds = _predictions(tmp_path, [_boxed_prediction(engineering_items=[
        {"type": "diameter", "raw_text": "4-Ø10", "box": [0, 0, 5000, 4000]},
        {"type": "thread", "raw_text": "M8×1.25-6H", "box": [500, 500, 600, 540]},
    ])])

    with pytest.raises(ScoringError) as error:
        score(seal_path, preds)

    assert "超出画布" in str(error.value)
    assert "1000×1000" in str(error.value)


def test_pixel_box_slight_edge_overflow_is_tolerated(tmp_path):
    # OCR 框压到画布边缘 0.5%：仍可评分，不因一个边缘框让整份报告失败。
    seal_path, _ = _seal(tmp_path, [_boxed_sample()])
    preds = _predictions(tmp_path, [_boxed_prediction(engineering_items=[
        {"type": "diameter", "raw_text": "4-Ø10", "box": [-5, -5, 300, 260]},
        {"type": "thread", "raw_text": "M8×1.25-6H", "box": [500, 500, 1005, 1005]},
    ])])

    location = score(seal_path, preds)["items"]["localization"]

    assert location["evaluated"] == 2


def test_symbol_normalization_does_not_collapse_different_values(tmp_path):
    # 归一化只统一符号，不能让 Ø10 与 Ø20 变成同一个键。
    seal_path, _ = _seal(tmp_path, [_sample(engineering_items=[
        {"type": "diameter", "raw_text": "Ø10", "value": 10},
    ])])
    preds = _predictions(tmp_path, [{
        "sample_id": "s1", "fields": [],
        "engineering_items": [{"type": "diameter", "raw_text": "Ø20", "value": 20}],
    }])

    items = score(seal_path, preds)["items"]["micro"]

    assert (items["tp"], items["fp"], items["fn"]) == (0, 1, 1)


# ---------- 两套类型词表：真值按标注语义，预测按解析产物（2026-11-02） ----------


def test_truth_and_prediction_type_vocabularies_still_match(tmp_path):
    """真值用 unclassified、预测用 linear/diameter 时，文本一致仍要算 TP。"""

    sample = _sample(
        engineering_items=[
            {"type": "unclassified", "raw_text": "25"},
            {"type": "diameter", "raw_text": "⌀80"},
        ]
    )
    seal_path, _ = _seal(tmp_path, [sample])
    preds = _predictions(
        tmp_path,
        [
            _perfect(
                engineering_items=[
                    {"type": "linear", "raw_text": "25"},
                    {"type": "diameter", "raw_text": "Ø80"},
                ]
            )
        ],
    )

    report = score(seal_path, preds)

    assert report["items"]["micro"]["tp"] == 2
    assert report["items"]["micro"]["fp"] == 0
    assert report["items"]["micro"]["fn"] == 0


def test_different_type_families_still_do_not_match(tmp_path):
    """折族不是丢掉类型：真值已判定类型时，不同族不能配对。"""

    sample = _sample(
        engineering_items=[{"type": "thread", "raw_text": "M8×1.25-6H"}]
    )
    seal_path, _ = _seal(tmp_path, [sample])
    preds = _predictions(
        tmp_path, [_perfect(engineering_items=[{"type": "linear", "raw_text": "M8×1.25-6H"}])]
    )

    report = score(seal_path, preds)

    assert report["items"]["micro"]["tp"] == 0
    assert report["items"]["micro"]["fp"] == 1
    assert report["items"]["micro"]["fn"] == 1


def test_unclassified_truth_is_wildcard_not_a_claim_of_dimension(tmp_path):
    """真值「未分类」表示没判定类型，不能反过来断言这条是尺寸。"""

    sample = _sample(
        engineering_items=[{"type": "unclassified", "raw_text": "M8×1.25-6H"}]
    )
    seal_path, _ = _seal(tmp_path, [sample])
    preds = _predictions(
        tmp_path, [_perfect(engineering_items=[{"type": "thread", "raw_text": "M8×1.25-6H"}])]
    )

    report = score(seal_path, preds)

    assert report["items"]["micro"]["tp"] == 1


def test_missing_structured_field_counts_as_whole_item_error():
    """契约 §6：精度代号 6H 丢了就是整条错误，不能因为“共有键相同”放过。"""

    truth = {"type": "thread", "raw_text": "M8×1.25", "thread": {"pitch": 1.25, "tolerance_class": "6H"}}
    pred = {"type": "thread", "raw_text": "M8×1.25", "thread": {"pitch": 1.25}}

    assert _item_conflict(truth, pred) is True


def test_extra_prediction_fields_do_not_count_as_error():
    """真值没标的部分，预测多给不判错。"""

    truth = {"type": "thread", "raw_text": "M8×1.25", "thread": {"pitch": 1.25}}
    pred = {
        "type": "thread",
        "raw_text": "M8×1.25",
        "thread": {"pitch": 1.25, "tolerance_class": "6H"},
    }

    assert _item_conflict(truth, pred) is False


def test_boolean_is_not_compatible_with_number(tmp_path):
    """布尔与数字不能判成一致。

    Python 里 bool 是 int 的子类，`True == 1`。不显式区分的话，
    预测把数量写成 true 会与真值的数量 1 判成一致，指标被抬高。

    真值侧的布尔在封存层就被拒了（见 test_dataset_seal.py），
    这里测的是评分器自身的第二道防线：外部构造的预测文件可能绕过封存。
    """
    seal_path, _ = _seal(tmp_path, [_sample(fields=[], engineering_items=[
        {"type": "diameter", "raw_text": "4-Ø10", "quantity": 1},
    ])])
    preds = _predictions(tmp_path, [{
        "sample_id": "s1", "fields": [],
        "engineering_items": [
            {"type": "diameter", "raw_text": "4-Ø10", "quantity": True},
        ],
    }])

    assert score(seal_path, preds)["items"]["micro"]["tp"] == 0


def test_structured_field_not_submitted_is_not_compared(tmp_path):
    """预测完全没提交该字段时，不参与本次比对（兼容只交 raw_text 的预测）。

    这与「提交了但值为空」是两种不同情况：
    - 提交了值为空 → 这次解析没解析出来 → 整条错误；
    - 根本没提交   → 无法核对 → 不参与比对。

    两者混为一谈会把指标往两个方向都带偏：把空值当未提交会放过漏解析，
    把未提交当空值会惩罚合法的简化预测格式。
    """
    seal_path, _ = _seal(tmp_path, [_sample(fields=[], engineering_items=[
        {"type": "diameter", "raw_text": "120±0.05",
         "tolerance": {"upper": 0.05, "lower": -0.05}},
    ])])
    preds = _predictions(tmp_path, [{
        "sample_id": "s1", "fields": [],
        "engineering_items": [{"type": "diameter", "raw_text": "120±0.05"}],
    }])

    assert score(seal_path, preds)["items"]["micro"]["tp"] == 1




# ---------- 区域级条目指标：按真值/预测区域分桶 ----------

def _region_report(report):
    return (report.get("items") or {}).get("regions") or {}


def test_region_level_items_bucket_by_truth_and_prediction(tmp_path):
    """TP/FN 按真值区域，FP 按预测区域；各桶之和等于条目微平均。"""

    seal_path, _ = _seal(tmp_path, [_sample(fields=[], engineering_items=[
        {"type": "diameter", "raw_text": "Ø10", "region": "title_block"},
        {"type": "thread", "raw_text": "M8", "region": "drawing_area"},
    ])])
    preds = _predictions(tmp_path, [{
        "sample_id": "s1", "fields": [],
        "engineering_items": [
            {"type": "diameter", "raw_text": "Ø10", "region": "title_block"},
            {"type": "thread", "raw_text": "M8", "region": "drawing_area"},
            {"type": "diameter", "raw_text": "Ø99", "region": "drawing_area"},
        ],
    }])

    report = score(seal_path, preds)
    regions = _region_report(report)

    assert (regions["title_block"]["tp"], regions["title_block"]["fp"],
            regions["title_block"]["fn"]) == (1, 0, 0)
    assert (regions["drawing_area"]["tp"], regions["drawing_area"]["fp"],
            regions["drawing_area"]["fn"]) == (1, 1, 0)
    micro = report["items"]["micro"]
    assert sum(entry["tp"] + entry["fp"] + entry["fn"] for entry in regions.values()) == (
        micro["tp"] + micro["fp"] + micro["fn"]
    )


def test_region_tp_uses_truth_region_not_prediction(tmp_path):
    """预测把区域标错也不能改写「这条真值属于哪」——否则错位预测会挤进正确区域。"""

    seal_path, _ = _seal(tmp_path, [_sample(fields=[], engineering_items=[
        {"type": "diameter", "raw_text": "Ø10", "region": "title_block"},
    ])])
    preds = _predictions(tmp_path, [{
        "sample_id": "s1", "fields": [],
        "engineering_items": [
            {"type": "diameter", "raw_text": "Ø10", "region": "drawing_area"},
        ],
    }])

    regions = _region_report(score(seal_path, preds))

    assert regions["title_block"]["tp"] == 1
    assert "drawing_area" not in regions


def test_region_level_excludes_degraded_basis_into_unknown_bucket(tmp_path):
    """区域判定退化的样本整体进「区域未判定」，不冒充真实区域，也不从总数消失。"""

    seal_path, _ = _seal(tmp_path, [_sample(
        fields=[],
        region_basis="keyword_only",
        engineering_items=[
            {"type": "diameter", "raw_text": "Ø10", "region": "title_block"},
        ],
    )])
    preds = _predictions(tmp_path, [{
        "sample_id": "s1", "fields": [],
        "engineering_items": [{"type": "diameter", "raw_text": "Ø10", "region": "title_block"}],
    }])

    report = score(seal_path, preds)
    regions = _region_report(report)

    assert set(regions) == {"区域未判定"}
    assert regions["区域未判定"]["tp"] == 1
    micro = report["items"]["micro"]
    assert regions["区域未判定"]["tp"] == micro["tp"]


def test_region_metrics_are_absent_without_region_truth(tmp_path):
    """真值与预测都没标区域时不输出区域维度，不硬造「未标注」表。"""

    seal_path, _ = _seal(tmp_path, [_sample(fields=[], engineering_items=[
        {"type": "diameter", "raw_text": "Ø10"},
    ])])
    preds = _predictions(tmp_path, [{
        "sample_id": "s1", "fields": [],
        "engineering_items": [{"type": "diameter", "raw_text": "Ø10"}],
    }])

    report = score(seal_path, preds)

    assert report["items"]["regions"] is None
    assert "区域级条目指标" not in render_markdown(report)


def test_region_metrics_render_in_markdown(tmp_path):
    seal_path, _ = _seal(tmp_path, [_sample(fields=[], engineering_items=[
        {"type": "diameter", "raw_text": "Ø10", "region": "drawing_area"},
    ])])
    preds = _predictions(tmp_path, [{
        "sample_id": "s1", "fields": [],
        "engineering_items": [{"type": "diameter", "raw_text": "Ø10", "region": "drawing_area"}],
    }])

    text = render_markdown(score(seal_path, preds))

    assert "区域级条目指标" in text
    assert "视图区" in text


def test_decimal_comma_and_dot_are_the_same_value(tmp_path):
    """真值写 ISO 小数逗号、预测写小数点时，应按同一值匹配。

    匹配键是规范化原文：`22,5` 与 `22.5` 在比对时统一为 `22.5`，
    否则同一张图换个书写习惯就会被判成 FN+FP。
    """
    seal_path, _ = _seal(tmp_path, [_sample(fields=[], engineering_items=[
        {"type": "linear", "raw_text": "22,5"},
    ])])
    preds = _predictions(tmp_path, [{
        "sample_id": "s1", "fields": [],
        "engineering_items": [{"type": "linear", "raw_text": "22.5", "value": 22.5}],
    }])

    assert score(seal_path, preds)["items"]["micro"]["tp"] == 1


def test_decimal_comma_and_dot_are_the_same_value(tmp_path):
    """真值写 ISO 小数逗号、预测写小数点时，应按同一值匹配。

    匹配键是规范化原文：`22,5` 与 `22.5` 在比对时统一为 `22.5`，
    否则同一张图换个书写习惯就会被判成 FN+FP。
    """
    seal_path, _ = _seal(tmp_path, [_sample(fields=[], engineering_items=[
        {"type": "linear", "raw_text": "22,5"},
    ])])
    preds = _predictions(tmp_path, [{
        "sample_id": "s1", "fields": [],
        "engineering_items": [{"type": "linear", "raw_text": "22.5", "value": 22.5}],
    }])

    assert score(seal_path, preds)["items"]["micro"]["tp"] == 1


def test_region_table_is_not_triggered_by_predictions_alone(tmp_path):
    """真值没标区域时，预测标了也不能把区域表生成出来。

    否则会得到一张所有具名区域 0 命中的表——看着像「区域级成绩」，
    实际真值根本没说每条属于哪个区域，评价不了任何东西。
    """
    seal_path, _ = _seal(tmp_path, [_sample(fields=[], engineering_items=[
        {"type": "diameter", "raw_text": "Ø10"},
    ])])
    preds = _predictions(tmp_path, [{
        "sample_id": "s1", "fields": [],
        "engineering_items": [
            {"type": "diameter", "raw_text": "Ø10", "region": "title_block"},
        ],
    }])

    report = score(seal_path, preds)

    assert report["items"]["regions"] is None
    assert "区域级条目指标" not in render_markdown(report)


def test_region_basis_is_case_insensitive(tmp_path):
    """手写封存件里写成 IMAGE_CANVAS 时，不应被当成区域判定退化。

    build 会把 region_basis 归一为小写，但没有强制力：封存件是明文 JSON，
    评分器自己不能只认小写，否则同一份数据大小写不同就换个结论。
    """
    from services.dataset_seal import _digest

    seal_path, _ = _seal(tmp_path, [_sample(fields=[], engineering_items=[
        {"type": "diameter", "raw_text": "Ø10", "region": "title_block"},
    ])])
    seal = json.loads(seal_path.read_text(encoding="utf-8"))
    seal["samples"][0]["region_basis"] = "IMAGE_CANVAS"
    seal["digest"] = _digest({key: value for key, value in seal.items() if key != "digest"})
    seal_path.write_text(json.dumps(seal, ensure_ascii=False), encoding="utf-8")

    preds = _predictions(tmp_path, [{
        "sample_id": "s1", "fields": [],
        "engineering_items": [
            {"type": "diameter", "raw_text": "Ø10", "region": "title_block"},
        ],
    }])

    regions = _region_report(score(seal_path, preds))

    assert "title_block" in regions
    assert "区域未判定" not in regions


def test_region_table_is_not_triggered_by_predictions_alone(tmp_path):
    """真值没标区域时，预测标了也不能把区域表生成出来。

    否则会得到一张所有具名区域 0 命中的表——看着像「区域级成绩」，
    实际真值根本没说每条属于哪个区域，评价不了任何东西。
    """
    seal_path, _ = _seal(tmp_path, [_sample(fields=[], engineering_items=[
        {"type": "diameter", "raw_text": "Ø10"},
    ])])
    preds = _predictions(tmp_path, [{
        "sample_id": "s1", "fields": [],
        "engineering_items": [
            {"type": "diameter", "raw_text": "Ø10", "region": "title_block"},
        ],
    }])

    report = score(seal_path, preds)

    assert report["items"]["regions"] is None
    assert "区域级条目指标" not in render_markdown(report)


def test_region_basis_is_case_insensitive(tmp_path):
    """手写封存件里写成 IMAGE_CANVAS 时，不应被当成区域判定退化。

    build 会把 region_basis 归一为小写，但没有强制力：封存件是明文 JSON，
    评分器自己不能只认小写，否则同一份数据大小写不同就换个结论。
    """
    from services.dataset_seal import _digest

    seal_path, _ = _seal(tmp_path, [_sample(fields=[], engineering_items=[
        {"type": "diameter", "raw_text": "Ø10", "region": "title_block"},
    ])])
    seal = json.loads(seal_path.read_text(encoding="utf-8"))
    seal["samples"][0]["region_basis"] = "IMAGE_CANVAS"
    seal["digest"] = _digest({key: value for key, value in seal.items() if key != "digest"})
    seal_path.write_text(json.dumps(seal, ensure_ascii=False), encoding="utf-8")

    preds = _predictions(tmp_path, [{
        "sample_id": "s1", "fields": [],
        "engineering_items": [
            {"type": "diameter", "raw_text": "Ø10", "region": "title_block"},
        ],
    }])

    regions = _region_report(score(seal_path, preds))

    assert "title_block" in regions
    assert "区域未判定" not in regions


# ---------- 预测来源标记：live / replay / demo / 未标记 ----------

def test_predictions_without_mode_are_marked_unmarked(tmp_path):
    """旧预测文件没有 mode 字段时记「未标记」，不能默认成实时。

    默认成 live 会把演示或回放结果算成真实云成绩——这正是路线图 B2
    要求「合成、回放和真实预测分别标记」的原因。
    """
    seal_path, _ = _seal(tmp_path, [_sample(fields=[], engineering_items=[
        {"type": "diameter", "raw_text": "Ø10"},
    ])])
    preds = _predictions(tmp_path, [{
        "sample_id": "s1", "fields": [],
        "engineering_items": [{"type": "diameter", "raw_text": "Ø10"}],
    }])

    report = score(seal_path, preds)

    assert report["predictions"]["modes"] == {"未标记": 1}
    assert report["predictions"]["live_only"] is False
    assert "非实时" in report["disclaimer"]


def test_live_predictions_do_not_trigger_mode_warning(tmp_path):
    seal_path, _ = _seal(tmp_path, [_sample(fields=[], engineering_items=[
        {"type": "diameter", "raw_text": "Ø10"},
    ])])
    preds = _predictions(tmp_path, [{
        "sample_id": "s1", "mode": "live", "fields": [],
        "engineering_items": [{"type": "diameter", "raw_text": "Ø10"}],
    }])

    report = score(seal_path, preds)

    assert report["predictions"]["modes"] == {"live": 1}
    assert report["predictions"]["live_only"] is True
    assert "非实时" not in report["disclaimer"]


def test_mixed_prediction_modes_are_flagged(tmp_path):
    """混合来源必须显式标出：一个数里既有实时又有演示，不能互相印证。"""
    seal_path, _ = _seal(tmp_path, [
        _sample("s1", fields=[], engineering_items=[{"type": "diameter", "raw_text": "Ø10"}]),
        _sample("s2", fields=[], engineering_items=[{"type": "diameter", "raw_text": "Ø20"}]),
    ])
    preds = _predictions(tmp_path, [
        {"sample_id": "s1", "mode": "live", "fields": [],
         "engineering_items": [{"type": "diameter", "raw_text": "Ø10"}]},
        {"sample_id": "s2", "mode": "demo", "fields": [],
         "engineering_items": [{"type": "diameter", "raw_text": "Ø20"}]},
    ])

    report = score(seal_path, preds)

    assert report["predictions"]["modes"] == {"demo": 1, "live": 1}
    assert report["predictions"]["mixed"] is True
    assert "demo" in report["disclaimer"]
    assert "来源混合" in render_markdown(report)


def test_unknown_mode_value_is_not_treated_as_live(tmp_path):
    """拼错的 mode（如 'Live '、'online'）不能滑进实时口径。"""
    seal_path, _ = _seal(tmp_path, [_sample(fields=[], engineering_items=[
        {"type": "diameter", "raw_text": "Ø10"},
    ])])
    preds = _predictions(tmp_path, [{
        "sample_id": "s1", "mode": "online", "fields": [],
        "engineering_items": [{"type": "diameter", "raw_text": "Ø10"}],
    }])

    report = score(seal_path, preds)

    assert report["predictions"]["modes"] == {"未标记": 1}
