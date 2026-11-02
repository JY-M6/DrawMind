"""T14 报告对照：只在同一场考试里比分数。

重点验证拒绝条件——封存摘要、split、样本集、OCR 输入指纹任一不同都必须失败，
而不是生成一张看起来专业、实际不可比的对比表。
"""

import copy
import io
import json

import pytest

from PIL import Image

from services.dataset_seal import build_seal, write_seal
from services.report_compare import CompareError, compare_reports, render_markdown
from services.scoring import score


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
        "template": "t1",
        "part_family": "shaft",
        "clarity": "high",
        "fields": [
            {"type": "material", "value": "SUS304"},
            {"type": "drawing_number", "value": "DWG-2024-001"},
        ],
        "engineering_items": [
            {"type": "diameter", "raw_text": "4-Ø10", "quantity": 4, "value": 10},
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
        Image.new("RGB", (4, 4), (seed % 200, 80, 120)).save(buffer, format="PNG")
        image.write_bytes(buffer.getvalue())
        lines.append(json.dumps(sample, ensure_ascii=False))
    (root / "dataset.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    seal = build_seal(root, root / "dataset.jsonl", "compare-set")
    return write_seal(seal, tmp_path / "seal.json")


def _predictions(tmp_path, entries, name="preds.jsonl"):
    path = tmp_path / name
    path.write_text(
        "\n".join(json.dumps(entry, ensure_ascii=False) for entry in entries) + "\n",
        encoding="utf-8",
    )
    return path


def _prediction(sample_id="s1", material="SUS304", **overrides):
    entry = {
        "sample_id": sample_id,
        "rule_version": "2026.10-b0.1",
        "input_sha256": "a" * 64,
        "fields": [
            {"type": "material", "value": material},
            {"type": "drawing_number", "value": "DWG-2024-001"},
        ],
        "engineering_items": [{"type": "diameter", "raw_text": "4-Ø10"}],
    }
    entry.update(overrides)
    return entry


def _reports(tmp_path, baseline_material="45钢", candidate_material="SUS304"):
    seal_path = _seal(tmp_path, [_sample()])
    baseline = score(
        seal_path,
        _predictions(tmp_path, [_prediction(material=baseline_material)], "base.jsonl"),
        code_commit="base-commit",
    )
    candidate = score(
        seal_path,
        _predictions(tmp_path, [_prediction(material=candidate_material)], "new.jsonl"),
        code_commit="new-commit",
    )
    return baseline, candidate


def test_compare_reports_improvement(tmp_path):
    baseline, candidate = _reports(tmp_path)

    comparison = compare_reports(baseline, candidate)

    assert comparison["comparable"] is True
    assert comparison["verdict"] == "改善"
    assert comparison["errors"] == {"baseline": 2, "candidate": 0, "delta": -2}
    assert comparison["samples"]["counts"] == {"fixed": 1, "broken": 0, "unchanged": 0}
    assert comparison["fields"]["micro"]["delta"]["f1"] == 0.5


def test_compare_reports_regression(tmp_path):
    baseline, candidate = _reports(tmp_path, baseline_material="SUS304", candidate_material="45钢")

    comparison = compare_reports(baseline, candidate)

    assert comparison["verdict"] == "退化"
    assert comparison["samples"]["broken"][0]["sample_id"] == "s1"


def test_compare_rejects_different_seal_digest(tmp_path):
    baseline, candidate = _reports(tmp_path)
    tampered = copy.deepcopy(candidate)
    tampered["seal"]["digest"] = "0" * 64

    with pytest.raises(CompareError) as error:
        compare_reports(baseline, tampered)

    assert "封存摘要不同" in str(error.value)


def test_compare_rejects_different_split(tmp_path):
    baseline, _ = _reports(tmp_path)
    candidate = copy.deepcopy(baseline)
    candidate["scope"]["split"] = "dev"

    with pytest.raises(CompareError) as error:
        compare_reports(baseline, candidate)

    assert "split 不同" in str(error.value)


def test_compare_rejects_different_sample_sets(tmp_path):
    baseline, _ = _reports(tmp_path)
    candidate = copy.deepcopy(baseline)
    candidate["samples"] = candidate["samples"][:0]

    with pytest.raises(CompareError) as error:
        compare_reports(baseline, candidate)

    assert "样本集合不同" in str(error.value)


def test_compare_rejects_changed_ocr_fingerprint(tmp_path):
    baseline, candidate = _reports(tmp_path)
    baseline["samples"][0]["input_sha256"] = "a" * 64
    candidate["samples"][0]["input_sha256"] = "b" * 64

    with pytest.raises(CompareError) as error:
        compare_reports(baseline, candidate)

    assert "OCR 原响应指纹不同" in str(error.value)


def test_compare_warns_when_fingerprint_missing(tmp_path):
    baseline, candidate = _reports(tmp_path)
    for report in (baseline, candidate):
        for row in report["samples"]:
            row["input_sha256"] = None

    comparison = compare_reports(baseline, candidate)

    assert comparison["input_verified"] is False
    assert comparison["verdict"] == "未验证"
    assert any("未提供 input_sha256" in warning for warning in comparison["warnings"])


def test_compare_warns_when_predictions_are_identical(tmp_path):
    seal_path = _seal(tmp_path, [_sample()])
    predictions = _predictions(tmp_path, [_prediction()])
    baseline = score(seal_path, predictions, code_commit="same")
    candidate = score(seal_path, predictions, code_commit="same")

    comparison = compare_reports(baseline, candidate)

    assert comparison["verdict"] == "持平"
    assert any("同一份预测文件" in warning for warning in comparison["warnings"])
    assert any("代码提交与规则版本相同" in warning for warning in comparison["warnings"])


def test_compare_markdown_lists_regressions(tmp_path):
    baseline, candidate = _reports(tmp_path, baseline_material="SUS304", candidate_material="45钢")

    markdown = render_markdown(compare_reports(baseline, candidate))

    assert "**退化**" in markdown
    assert "| s1 |" in markdown
    assert "## 逐样本" in markdown


def test_compare_rejects_missing_digest(tmp_path):
    baseline, candidate = _reports(tmp_path)
    baseline["seal"].pop("digest")

    with pytest.raises(CompareError) as error:
        compare_reports(baseline, candidate)

    assert "封存摘要缺失" in str(error.value)


def test_same_error_count_but_lower_f1_is_regression(tmp_path):
    # 基线多一个 FP、对照多一个 FN，错误总数相同，但 F1 从 0.8 掉到 0.6667。
    seal_path = _seal(tmp_path, [_sample()])
    baseline = score(
        seal_path,
        _predictions(tmp_path, [_prediction(fields=[
            {"type": "material", "value": "SUS304"},
            {"type": "drawing_number", "value": "DWG-2024-001"},
            {"type": "title", "value": "多余的标题"},
        ])], "base.jsonl"),
        code_commit="base",
    )
    candidate = score(
        seal_path,
        _predictions(tmp_path, [_prediction(fields=[
            {"type": "material", "value": "SUS304"},
        ])], "new.jsonl"),
        code_commit="new",
    )

    comparison = compare_reports(baseline, candidate)

    assert comparison["errors"]["delta"] == 0
    assert comparison["fields"]["micro"]["delta"]["f1"] == -0.1333
    assert comparison["verdict"] == "退化"
    assert comparison["samples"]["broken"][0]["sample_id"] == "s1"


def test_localization_collapse_is_regression_even_without_item_errors(tmp_path):
    baseline, candidate = _reports(tmp_path, "SUS304", "SUS304")
    baseline["items"].setdefault("localization", {})["rate"] = 1.0
    candidate["items"].setdefault("localization", {})["rate"] = 0.0

    comparison = compare_reports(baseline, candidate)

    assert comparison["errors"]["delta"] == 0
    assert comparison["verdict"] == "退化"
    assert any("定位成功率" in reason for reason in comparison["verdict_reasons"])
