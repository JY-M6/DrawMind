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
