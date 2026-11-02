"""命令行端到端：plan → build → verify → score 的真实退出码与产物。

库函数单测覆盖不到 argparse 名称、默认值与退出码，这里用子进程跑真实命令。
"""

import io
import json
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image

REPO = Path(__file__).resolve().parents[1]
PYTHON = sys.executable


def _run(*arguments: str):
    return subprocess.run(
        [PYTHON, *arguments],
        cwd=str(REPO),
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def _raw_dataset(tmp_path, count=3):
    root = tmp_path / "data"
    (root / "images").mkdir(parents=True, exist_ok=True)
    lines = []
    for index in range(count):
        sample_id = f"c{index}"
        buffer = io.BytesIO()
        Image.new("RGB", (4, 4), (index * 30 % 200, 80, 120)).save(buffer, format="PNG")
        (root / "images" / f"{sample_id}.png").write_bytes(buffer.getvalue())
        lines.append(
            json.dumps(
                {
                    "sample_id": sample_id,
                    "image": f"images/{sample_id}.png",
                    "group": f"g{index}",
                    "source": "self-drawn",
                    "license": "CC BY 4.0",
                    "kind": "real",
                    "label_version": 1,
                    "fields": [{"type": "material", "value": "45钢"}],
                    "engineering_items": [{"type": "diameter", "raw_text": f"{index + 1}-Ø10"}],
                },
                ensure_ascii=False,
            )
        )
    path = root / "raw.jsonl"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return root, path


def _plan(root, raw):
    plan = _run(
        "tools/seal_dataset.py", "plan",
        "--dataset", str(raw), "--out", str(root / "split.jsonl"),
        "--ratios", "2:1:1", "--seed", "cli",
    )
    assert plan.returncode == 0, plan.stderr
    assert "counts=" in plan.stdout
    return root / "split.jsonl"


def test_cli_plan_build_verify_score(tmp_path):
    root, raw = _raw_dataset(tmp_path)
    split = _plan(root, raw)

    build = _run(
        "tools/seal_dataset.py", "build",
        "--root", str(root), "--dataset", str(split),
        "--name", "cli-set", "--out", str(root / "seal.json"), "--require-test",
    )
    assert build.returncode == 0, build.stderr
    assert (root / "seal.json").is_file()

    verify = _run("tools/seal_dataset.py", "verify", "--seal", str(root / "seal.json"))
    assert verify.returncode == 0, verify.stderr
    assert "verified" in verify.stdout

    predictions = root / "preds.jsonl"
    predictions.write_text(
        json.dumps(
            {
                "sample_id": "c0",
                "fields": [{"type": "material", "value": "45钢"}],
                "engineering_items": [{"type": "diameter", "raw_text": "1-Ø10"}],
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    score = _run(
        "tools/score.py",
        "--seal", str(root / "seal.json"),
        "--predictions", str(predictions),
        "--out", str(root / "report.json"),
        "--markdown", str(root / "report.md"),
    )
    assert score.returncode == 0, score.stderr
    assert (root / "report.json").is_file()
    assert "微平均" in (root / "report.md").read_text(encoding="utf-8")


def test_cli_build_fails_with_nonzero_exit(tmp_path):
    root, raw = _raw_dataset(tmp_path, count=1)
    (root / "images" / "c0.png").unlink()  # 图片缺失

    completed = _run(
        "tools/seal_dataset.py", "build",
        "--root", str(root), "--dataset", str(raw),
        "--name", "broken", "--out", str(root / "seal.json"),
    )

    assert completed.returncode == 2
    assert "图片不存在" in completed.stderr
    assert not (root / "seal.json").exists()


def test_cli_score_rejects_unknown_sample(tmp_path):
    root, raw = _raw_dataset(tmp_path, count=1)
    split = _plan(root, raw)
    build = _run(
        "tools/seal_dataset.py", "build",
        "--root", str(root), "--dataset", str(split),
        "--name", "cli-set", "--out", str(root / "seal.json"),
    )
    assert build.returncode == 0, build.stderr

    predictions = root / "ghost.jsonl"
    predictions.write_text(
        json.dumps({"sample_id": "ghost", "fields": [], "engineering_items": []}) + "\n",
        encoding="utf-8",
    )
    completed = _run(
        "tools/score.py",
        "--seal", str(root / "seal.json"),
        "--predictions", str(predictions),
        "--out", str(root / "report.json"),
    )

    assert completed.returncode == 2
    assert "不在封存集" in completed.stderr


def _single_report(root, seal_path, material, name):
    predictions = root / f"{name}.jsonl"
    predictions.write_text(
        json.dumps(
            {
                "sample_id": "c0",
                "input_sha256": "a" * 64,
                "fields": [{"type": "material", "value": material}],
                "engineering_items": [{"type": "diameter", "raw_text": "1-Ø10"}],
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    report = root / f"{name}.json"
    completed = _run(
        "tools/score.py",
        "--seal", str(seal_path),
        "--predictions", str(predictions),
        "--out", str(report),
    )
    assert completed.returncode == 0, completed.stderr
    return report


def test_cli_compare_reports(tmp_path):
    root, raw = _raw_dataset(tmp_path, count=1)
    split = _plan(root, raw)
    build = _run(
        "tools/seal_dataset.py", "build",
        "--root", str(root), "--dataset", str(split),
        "--name", "cli-set", "--out", str(root / "seal.json"),
    )
    assert build.returncode == 0, build.stderr
    baseline = _single_report(root, root / "seal.json", "SUS304", "base")
    candidate = _single_report(root, root / "seal.json", "45钢", "new")

    completed = _run(
        "tools/compare_reports.py",
        "--baseline", str(baseline),
        "--candidate", str(candidate),
        "--out", str(root / "compare.json"),
        "--markdown", str(root / "compare.md"),
    )

    assert completed.returncode == 0, completed.stderr
    assert "结论: 改善" in completed.stdout
    assert (root / "compare.json").is_file()
    assert "逐样本" in (root / "compare.md").read_text(encoding="utf-8")


def test_cli_compare_rejects_tampered_report(tmp_path):
    root, raw = _raw_dataset(tmp_path, count=1)
    split = _plan(root, raw)
    build = _run(
        "tools/seal_dataset.py", "build",
        "--root", str(root), "--dataset", str(split),
        "--name", "cli-set", "--out", str(root / "seal.json"),
    )
    assert build.returncode == 0, build.stderr
    baseline = _single_report(root, root / "seal.json", "45钢", "base")
    candidate = _single_report(root, root / "seal.json", "45钢", "new")

    report = json.loads(candidate.read_text(encoding="utf-8"))
    report["seal"]["digest"] = "0" * 64
    candidate.write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")

    completed = _run(
        "tools/compare_reports.py",
        "--baseline", str(baseline),
        "--candidate", str(candidate),
        "--out", str(root / "compare.json"),
    )

    assert completed.returncode == 2
    assert "封存摘要不同" in completed.stderr
    assert not (root / "compare.json").exists()


# ---------- 真实云输出 → 评分预测文件（T14 / 华为云接入） ----------


def _cloud_output(tmp_path, job_id, items, blocks, regions=None):
    """造一份 app 的真实输出：结构化结果 + 云端原响应。"""

    outputs = tmp_path / "outputs"
    outputs.mkdir(exist_ok=True)
    payload = {
        "job_id": job_id,
        "task": {
            "task_id": job_id,
            "provider": "huaweicloud-ocr",
            "mode": "live",
            "image_width": 2480,
            "image_height": 1754,
            "coordinate_space": "original_pixels",
            "rule_version": "2026.11-b0.2",
        },
        "provider": "huaweicloud-ocr",
        "result": {
            "schema_version": "2026.10-b0.1",
            "rule_version": "2026.11-b0.2",
            "fields": [{"type": "material", "value": "45钢"}],
            "engineering_items": items,
            "regions": regions or [],
        },
        "blocks": blocks,
    }
    (outputs / f"{job_id}.json").write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8"
    )
    (outputs / f"{job_id}.ocr.json").write_text(
        json.dumps({"result": {"words_block_count": len(blocks)}}), encoding="utf-8"
    )
    return outputs


def test_cli_cloud_output_to_predictions(tmp_path):
    """真实输出转出的预测要有条目框与 OCR 原响应指纹，否则定位与版本对照都用不了。"""

    root, raw = _raw_dataset(tmp_path, count=1)
    plan = _plan(root, raw)
    build = _run(
        "tools/seal_dataset.py", "build",
        "--root", str(root), "--dataset", str(plan),
        "--name", "cli-set", "--out", str(tmp_path / "seal.json"),
    )
    assert build.returncode == 0, build.stderr

    outputs = _cloud_output(
        tmp_path,
        "job001",
        [
            {
                "type": "diameter",
                "raw_text": "4-Ø10",
                "source_block_ids": ["b001"],
                "value": 10.0,
            }
        ],
        [
            {
                "block_id": "b001",
                "text": "4-Ø10",
                "left": 100,
                "top": 200,
                "width": 80,
                "height": 20,
                "confidence": 0.97,
                "polygon": [
                    {"x": 100, "y": 200}, {"x": 180, "y": 200},
                    {"x": 180, "y": 220}, {"x": 100, "y": 220},
                ],
            }
        ],
    )

    convert = _run(
        "tools/cloud_output_to_predictions.py",
        "--outputs", str(outputs),
        "--seal", str(tmp_path / "seal.json"),
        "--out", str(tmp_path / "preds.jsonl"),
    )
    assert convert.returncode == 0, convert.stderr

    record = json.loads((tmp_path / "preds.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert record["sample_id"] == "c0"
    assert record["box_space"] == "pixel"
    assert record["engineering_items"][0]["box"] == [100.0, 200.0, 180.0, 220.0]
    # 原响应指纹：没有它，版本对照无法证明两次预测同源。
    assert len(record["input_sha256"]) == 64
    assert record["fields"] == [{"type": "material", "value": "45钢"}]


# ---------- 位置对位：uuid 文件名下按位置对位是不可靠的 ----------

def test_uuid_job_ids_cannot_use_positional_mapping(tmp_path):
    """app 用 uuid.uuid4().hex 作 job_id，按文件名排序对位会随机错配。

    uuid 字典序与封存顺序无关，错配后 unmatched 为空、stats 正常、全程无报错——
    评测数字会静默地全是错的。默认必须拒绝，要求显式 --map。
    """
    root, raw = _raw_dataset(tmp_path, count=1)
    plan = _plan(root, raw)
    build = _run(
        "tools/seal_dataset.py", "build",
        "--root", str(root), "--dataset", str(plan),
        "--name", "cli-set", "--out", str(tmp_path / "seal.json"),
    )
    assert build.returncode == 0, build.stderr

    outputs = _cloud_output(tmp_path, "a" * 32, [], [])
    convert = _run(
        "tools/cloud_output_to_predictions.py",
        "--outputs", str(outputs),
        "--seal", str(tmp_path / "seal.json"),
        "--out", str(tmp_path / "preds.jsonl"),
    )
    assert convert.returncode == 2
    assert "uuid" in convert.stderr
    assert not (tmp_path / "preds.jsonl").exists()


def test_explicit_map_is_accepted_with_uuid_job_ids(tmp_path):
    """显式 --map 是 uuid 文件名下的正确用法，必须能跑通。"""
    root, raw = _raw_dataset(tmp_path, count=1)
    plan = _plan(root, raw)
    build = _run(
        "tools/seal_dataset.py", "build",
        "--root", str(root), "--dataset", str(plan),
        "--name", "cli-set", "--out", str(tmp_path / "seal.json"),
    )
    assert build.returncode == 0, build.stderr

    outputs = _cloud_output(tmp_path, "b" * 32, [], [])
    convert = _run(
        "tools/cloud_output_to_predictions.py",
        "--outputs", str(outputs),
        "--seal", str(tmp_path / "seal.json"),
        "--out", str(tmp_path / "preds.jsonl"),
        "--map", "b" * 32 + "=c0",
    )
    assert convert.returncode == 0, convert.stderr
    record = json.loads((tmp_path / "preds.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert record["sample_id"] == "c0"


def test_map_with_unknown_job_id_is_rejected(tmp_path):
    """--map 里 job_id 拼错必须报错，不能静默落到位置对位。"""
    root, raw = _raw_dataset(tmp_path, count=1)
    plan = _plan(root, raw)
    build = _run(
        "tools/seal_dataset.py", "build",
        "--root", str(root), "--dataset", str(plan),
        "--name", "cli-set", "--out", str(tmp_path / "seal.json"),
    )
    assert build.returncode == 0, build.stderr

    outputs = _cloud_output(tmp_path, "job001", [], [])
    convert = _run(
        "tools/cloud_output_to_predictions.py",
        "--outputs", str(outputs),
        "--seal", str(tmp_path / "seal.json"),
        "--out", str(tmp_path / "preds.jsonl"),
        "--map", "job001x=c0",
    )
    assert convert.returncode == 2
    assert "不存在" in convert.stderr


def test_empty_conversion_does_not_destroy_existing_predictions(tmp_path):
    """转换不出记录时不能清空已有的好预测文件。"""
    root, raw = _raw_dataset(tmp_path, count=1)
    plan = _plan(root, raw)
    build = _run(
        "tools/seal_dataset.py", "build",
        "--root", str(root), "--dataset", str(plan),
        "--name", "cli-set", "--out", str(tmp_path / "seal.json"),
    )
    assert build.returncode == 0, build.stderr

    good = tmp_path / "preds.jsonl"
    good.write_text('{"sample_id": "c0", "engineering_items": []}\n', encoding="utf-8")

    # 所有 job 都是失败状态 → 没有可写记录
    outputs = tmp_path / "outputs"
    outputs.mkdir(exist_ok=True)
    (outputs / "job001.json").write_text(
        json.dumps({"status": "failed"}), encoding="utf-8"
    )
    convert = _run(
        "tools/cloud_output_to_predictions.py",
        "--outputs", str(outputs),
        "--seal", str(tmp_path / "seal.json"),
        "--out", str(good),
    )
    assert convert.returncode == 2
    # 已有文件必须原封不动
    assert good.read_text(encoding="utf-8") == '{"sample_id": "c0", "engineering_items": []}\n'


# ---------- 位置对位：uuid 文件名下按位置对位是不可靠的 ----------



def test_conversion_writes_atomically(tmp_path, monkeypatch):
    """转换写文件必须走「临时文件 + 原子替换」。

    直接写目标文件会先截断再写：中途失败就把已有的好预测变成半成品，
    而且现场只剩一个截断的文件，没有线索。
    """
    root, raw = _raw_dataset(tmp_path, count=1)
    plan = _plan(root, raw)
    build = _run(
        "tools/seal_dataset.py", "build",
        "--root", str(root), "--dataset", str(plan),
        "--name", "cli-set", "--out", str(tmp_path / "seal.json"),
    )
    assert build.returncode == 0, build.stderr

    outputs = _cloud_output(tmp_path, "job001", [], [])
    out = tmp_path / "preds.jsonl"

    import tools.cloud_output_to_predictions as conv

    original = conv.Path.write_text

    def exploding_write_text(self, *args, **kwargs):
        # 只让临时文件写入失败，模拟中途崩溃
        if str(self).endswith(".tmp"):
            raise OSError("模拟写入中断")
        return original(self, *args, **kwargs)

    monkeypatch.setattr(conv.Path, "write_text", exploding_write_text)
    try:
        with pytest.raises(OSError):
            conv.convert(outputs, tmp_path / "seal.json", out)
    finally:
        monkeypatch.undo()

    # 目标文件不能被创建或截断
    assert not out.exists()


def test_cloud_conversion_maps_region_id_to_semantic_region(tmp_path):
    """app 的 region_id 要翻成语义 region，否则预测侧 FP 全进「未标注」桶。

    封存真值用的是 `title_block` / `drawing_area` 这类语义标签，app 的条目只带
    运行时 `region_id`。转换器必须按 `result.regions[]` 做映射，区域级精确率才有意义。
    """
    root, raw = _raw_dataset(tmp_path, count=1)
    plan = _plan(root, raw)
    build = _run(
        "tools/seal_dataset.py", "build",
        "--root", str(root), "--dataset", str(plan),
        "--name", "cli-set", "--out", str(tmp_path / "seal.json"),
    )
    assert build.returncode == 0, build.stderr

    outputs = _cloud_output(
        tmp_path,
        "job001",
        [
            {"type": "diameter", "raw_text": "4-Ø10", "region_id": "R1"},
            {"type": "diameter", "raw_text": "Ø99", "region_id": "R2"},
            {"type": "diameter", "raw_text": "Ø88", "region_id": "R404"},
        ],
        [],
        regions=[
            {"region_id": "R1", "type": "title_block"},
            {"region_id": "R2", "type": "drawing_area"},
            {"region_id": "R3", "type": "unknown_type"},
        ],
    )
    convert = _run(
        "tools/cloud_output_to_predictions.py",
        "--outputs", str(outputs),
        "--seal", str(tmp_path / "seal.json"),
        "--out", str(tmp_path / "preds.jsonl"),
        "--map", "job001=c0",
    )
    assert convert.returncode == 0, convert.stderr

    record = json.loads((tmp_path / "preds.jsonl").read_text(encoding="utf-8").splitlines()[0])
    regions = [item.get("region") for item in record["engineering_items"]]
    assert regions == ["title_block", "drawing_area", None]


def test_cloud_conversion_maps_region_id_to_semantic_region(tmp_path):
    """app 的 region_id 要翻成语义 region，否则预测侧 FP 全进「未标注」桶。

    封存真值用的是 `title_block` / `drawing_area` 这类语义标签，app 的条目只带
    运行时 `region_id`。转换器必须按 `result.regions[]` 做映射，区域级精确率才有意义。
    """
    root, raw = _raw_dataset(tmp_path, count=1)
    plan = _plan(root, raw)
    build = _run(
        "tools/seal_dataset.py", "build",
        "--root", str(root), "--dataset", str(plan),
        "--name", "cli-set", "--out", str(tmp_path / "seal.json"),
    )
    assert build.returncode == 0, build.stderr

    outputs = _cloud_output(
        tmp_path,
        "job001",
        [
            {"type": "diameter", "raw_text": "4-Ø10", "region_id": "R1"},
            {"type": "diameter", "raw_text": "Ø99", "region_id": "R2"},
            {"type": "diameter", "raw_text": "Ø88", "region_id": "R404"},
        ],
        [],
        regions=[
            {"region_id": "R1", "type": "title_block"},
            {"region_id": "R2", "type": "drawing_area"},
            {"region_id": "R3", "type": "unknown_type"},
        ],
    )
    convert = _run(
        "tools/cloud_output_to_predictions.py",
        "--outputs", str(outputs),
        "--seal", str(tmp_path / "seal.json"),
        "--out", str(tmp_path / "preds.jsonl"),
        "--map", "job001=c0",
    )
    assert convert.returncode == 0, convert.stderr

    record = json.loads((tmp_path / "preds.jsonl").read_text(encoding="utf-8").splitlines()[0])
    regions = [item.get("region") for item in record["engineering_items"]]
    assert regions == ["title_block", "drawing_area", None]


def test_parser_gap_report_classifies_coverage(tmp_path):
    """规则覆盖体检要把「完全命中 / 拆分覆盖 / 未解析 / 原文不一致」分开。

    这是规则覆盖体检，不是识别成绩：只喂 raw_text，不经过 OCR 与图像。
    """
    dataset = tmp_path / "truth.jsonl"
    dataset.write_text("\n".join(json.dumps(entry, ensure_ascii=False) for entry in [
        {"sample_id": "s1", "engineering_items": [
            {"type": "diameter", "raw_text": "Ø10"},
            {"type": "unclassified", "raw_text": "22,5"},
            {"type": "unclassified", "raw_text": "⌀4 ↧6 ⌴⌀6.5 ↧4"},
            {"type": "unclassified", "raw_text": "H 5"},
            {"type": "unclassified", "raw_text": "⌀0.05 A"},
        ]},
    ]) + "\n", encoding="utf-8")
    out = tmp_path / "gaps.json"
    report = _run(
        "tools/parser_gap_report.py",
        "--dataset", str(dataset),
        "--allow-bare-number",
        "--out", str(out),
    )
    assert report.returncode == 0, report.stderr

    totals = json.loads(out.read_text(encoding="utf-8"))["totals"]
    assert totals["truth_items"] == 5
    assert totals["text_match"] == 2          # Ø10、22,5
    assert totals["covered_decomposed"] == 1  # ⌀4 ↧6 ⌴⌀6.5 ↧4 拆成两个直径
    assert totals["text_diff"] == 1           # H 5 丢掉 H
    assert totals["unparsed"] == 1            # ⌀0.05 A 是形位公差帧
    assert totals["text_match"] + totals["covered_decomposed"] + totals["text_diff"] + totals["unparsed"] == 5


def test_parser_gap_report_without_bare_number_leaves_bare_unparsed(tmp_path):
    dataset = tmp_path / "truth.jsonl"
    dataset.write_text(json.dumps({
        "sample_id": "s1",
        "engineering_items": [{"type": "unclassified", "raw_text": "22,5"}],
    }, ensure_ascii=False) + "\n", encoding="utf-8")
    out = tmp_path / "gaps.json"
    report = _run(
        "tools/parser_gap_report.py",
        "--dataset", str(dataset),
        "--out", str(out),
    )
    assert report.returncode == 0, report.stderr

    totals = json.loads(out.read_text(encoding="utf-8"))["totals"]
    assert totals["unparsed"] == 1
    assert totals["text_match"] == 0


def test_parser_gap_report_classifies_coverage(tmp_path):
    """规则覆盖体检要把「完全命中 / 拆分覆盖 / 未解析 / 原文不一致」分开。

    这是规则覆盖体检，不是识别成绩：只喂 raw_text，不经过 OCR 与图像。
    """
    dataset = tmp_path / "truth.jsonl"
    dataset.write_text("\n".join(json.dumps(entry, ensure_ascii=False) for entry in [
        {"sample_id": "s1", "engineering_items": [
            {"type": "diameter", "raw_text": "Ø10"},
            {"type": "unclassified", "raw_text": "22,5"},
            {"type": "unclassified", "raw_text": "⌀4 ↧6 ⌴⌀6.5 ↧4"},
            {"type": "unclassified", "raw_text": "H 5"},
            {"type": "unclassified", "raw_text": "⌀0.05 A"},
        ]},
    ]) + "\n", encoding="utf-8")
    out = tmp_path / "gaps.json"
    report = _run(
        "tools/parser_gap_report.py",
        "--dataset", str(dataset),
        "--allow-bare-number",
        "--out", str(out),
    )
    assert report.returncode == 0, report.stderr

    totals = json.loads(out.read_text(encoding="utf-8"))["totals"]
    assert totals["truth_items"] == 5
    assert totals["text_match"] == 2          # Ø10、22,5
    assert totals["covered_decomposed"] == 1  # ⌀4 ↧6 ⌴⌀6.5 ↧4 拆成两个直径
    assert totals["text_diff"] == 1           # H 5 丢掉 H
    assert totals["unparsed"] == 1            # ⌀0.05 A 是形位公差帧
    assert totals["text_match"] + totals["covered_decomposed"] + totals["text_diff"] + totals["unparsed"] == 5


def test_parser_gap_report_without_bare_number_leaves_bare_unparsed(tmp_path):
    dataset = tmp_path / "truth.jsonl"
    dataset.write_text(json.dumps({
        "sample_id": "s1",
        "engineering_items": [{"type": "unclassified", "raw_text": "22,5"}],
    }, ensure_ascii=False) + "\n", encoding="utf-8")
    out = tmp_path / "gaps.json"
    report = _run(
        "tools/parser_gap_report.py",
        "--dataset", str(dataset),
        "--out", str(out),
    )
    assert report.returncode == 0, report.stderr

    totals = json.loads(out.read_text(encoding="utf-8"))["totals"]
    assert totals["unparsed"] == 1
    assert totals["text_match"] == 0


def test_conversion_tolerates_non_list_regions(tmp_path):
    """`regions` 不是数组时按「没有区域信息」处理，不能让整批转换崩掉。

    旧版 app 或畸形输出可能把 regions 写成对象/数字；直接迭代一个整数会
    抛 TypeError，一份坏输出就让整批评测零产出。
    """
    root, raw = _raw_dataset(tmp_path, count=1)
    plan = _plan(root, raw)
    build = _run(
        "tools/seal_dataset.py", "build",
        "--root", str(root), "--dataset", str(plan),
        "--name", "cli-set", "--out", str(tmp_path / "seal.json"),
    )
    assert build.returncode == 0, build.stderr

    outputs = _cloud_output(
        tmp_path, "job001",
        [{"type": "diameter", "raw_text": "4-Ø10", "region_id": "R1"}],
        [],
        regions=5,
    )
    convert = _run(
        "tools/cloud_output_to_predictions.py",
        "--outputs", str(outputs),
        "--seal", str(tmp_path / "seal.json"),
        "--out", str(tmp_path / "preds.jsonl"),
        "--map", "job001=c0",
    )
    assert convert.returncode == 0, convert.stderr

    record = json.loads((tmp_path / "preds.jsonl").read_text(encoding="utf-8").splitlines()[0])
    # 映射不到时干脆不带该键，评分侧按「未标注」处理。
    assert record["engineering_items"][0].get("region") is None


def test_conflicting_duplicate_region_id_is_dropped(tmp_path):
    """同一 region_id 指向两种类型时不下结论，而不是取最后一个。

    猜一个会把该区域的 FP 记到错误的桶里，宁可让这些条目进「未标注」。
    """
    root, raw = _raw_dataset(tmp_path, count=1)
    plan = _plan(root, raw)
    build = _run(
        "tools/seal_dataset.py", "build",
        "--root", str(root), "--dataset", str(plan),
        "--name", "cli-set", "--out", str(tmp_path / "seal.json"),
    )
    assert build.returncode == 0, build.stderr

    outputs = _cloud_output(
        tmp_path, "job001",
        [{"type": "diameter", "raw_text": "4-Ø10", "region_id": "R1"}],
        [],
        regions=[
            {"region_id": "R1", "type": "title_block"},
            {"region_id": "R1", "type": "drawing_area"},
        ],
    )
    convert = _run(
        "tools/cloud_output_to_predictions.py",
        "--outputs", str(outputs),
        "--seal", str(tmp_path / "seal.json"),
        "--out", str(tmp_path / "preds.jsonl"),
        "--map", "job001=c0",
    )
    assert convert.returncode == 0, convert.stderr

    record = json.loads((tmp_path / "preds.jsonl").read_text(encoding="utf-8").splitlines()[0])
    # 映射不到时干脆不带该键，评分侧按「未标注」处理。
    assert record["engineering_items"][0].get("region") is None


def test_conversion_carries_prediction_mode(tmp_path):
    """转换器把 task.mode 带进预测，评分才能区分实时与演示。"""
    root, raw = _raw_dataset(tmp_path, count=1)
    plan = _plan(root, raw)
    build = _run(
        "tools/seal_dataset.py", "build",
        "--root", str(root), "--dataset", str(plan),
        "--name", "cli-set", "--out", str(tmp_path / "seal.json"),
    )
    assert build.returncode == 0, build.stderr

    outputs = _cloud_output(tmp_path, "job001", [{"type": "diameter", "raw_text": "4-Ø10"}], [])
    convert = _run(
        "tools/cloud_output_to_predictions.py",
        "--outputs", str(outputs),
        "--seal", str(tmp_path / "seal.json"),
        "--out", str(tmp_path / "preds.jsonl"),
        "--map", "job001=c0",
    )
    assert convert.returncode == 0, convert.stderr

    record = json.loads((tmp_path / "preds.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert record["mode"] == "live"


def test_conversion_marks_missing_mode_as_unmarked(tmp_path):
    """输出里没有 task.mode 时记「未标记」，不能默认成 live。"""
    root, raw = _raw_dataset(tmp_path, count=1)
    plan = _plan(root, raw)
    build = _run(
        "tools/seal_dataset.py", "build",
        "--root", str(root), "--dataset", str(plan),
        "--name", "cli-set", "--out", str(tmp_path / "seal.json"),
    )
    assert build.returncode == 0, build.stderr

    outputs = _cloud_output(tmp_path, "job001", [{"type": "diameter", "raw_text": "4-Ø10"}], [])
    job = outputs / "job001.json"
    payload = json.loads(job.read_text(encoding="utf-8"))
    payload["task"].pop("mode")
    job.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    convert = _run(
        "tools/cloud_output_to_predictions.py",
        "--outputs", str(outputs),
        "--seal", str(tmp_path / "seal.json"),
        "--out", str(tmp_path / "preds.jsonl"),
        "--map", "job001=c0",
    )
    assert convert.returncode == 0, convert.stderr

    record = json.loads((tmp_path / "preds.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert record["mode"] == "未标记"


# ---------- 入库：生成待填骨架只写事实，不猜许可/来源/分组 ----------

def _incoming_images(tmp_path, sizes=((8, 6), (10, 4))):
    root = tmp_path / "incoming"
    root.mkdir(parents=True, exist_ok=True)
    for index, (width, height) in enumerate(sizes):
        Image.new("RGB", (width, height), (30 * index % 200, 90, 140)).save(
            root / f"d{index + 1}.png"
        )
    return root


def test_dataset_intake_init_writes_only_facts(tmp_path):
    root = _incoming_images(tmp_path)
    out = tmp_path / "annotations.jsonl"

    init = _run("tools/dataset_intake.py", "init", "--images", str(root), "--out", str(out))
    assert init.returncode == 0, init.stderr

    rows = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(rows) == 2
    assert rows[0]["image"] == "d1.png"
    assert (rows[0]["image_width"], rows[0]["image_height"]) == (8, 6)
    assert (rows[1]["image_width"], rows[1]["image_height"]) == (10, 4)
    assert len(rows[0]["file_sha256"]) == 64
    # 这四项必须由人确认，工具不能替标注员猜。
    assert rows[0]["source"] is None
    assert rows[0]["license"] is None
    assert rows[0]["kind"] is None
    assert rows[0]["group"] is None
    assert rows[0]["split"] is None
    assert rows[0]["engineering_items"] == []


def test_dataset_intake_init_refuses_to_overwrite_annotations(tmp_path):
    root = _incoming_images(tmp_path)
    out = tmp_path / "annotations.jsonl"
    assert _run("tools/dataset_intake.py", "init", "--images", str(root), "--out", str(out)).returncode == 0

    marker = out.read_text(encoding="utf-8")
    again = _run("tools/dataset_intake.py", "init", "--images", str(root), "--out", str(out))
    assert again.returncode == 2
    assert "--force" in again.stderr
    # 已填内容不能被悄悄覆盖
    assert out.read_text(encoding="utf-8") == marker


def test_dataset_intake_init_rejects_empty_directory(tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    result = _run(
        "tools/dataset_intake.py", "init",
        "--images", str(empty), "--out", str(tmp_path / "a.jsonl"),
    )
    assert result.returncode == 2
    assert "没有找到图片" in result.stderr


# ---------- 合格判定：阻塞与提醒分开，且不写文件 ----------

def _ready_package(tmp_path, count=2):
    root, raw = _raw_dataset(tmp_path, count=count)
    plan = _plan(root, raw)
    return root, plan


def test_dataset_intake_check_accepts_ready_package(tmp_path):
    root, plan = _ready_package(tmp_path)

    result = _run(
        "tools/dataset_intake.py", "check",
        "--root", str(root), "--annotations", str(plan),
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "结论：可以入库" in result.stdout
    assert "阻塞项：无" in result.stdout


def test_dataset_intake_check_blocks_missing_license(tmp_path):
    root, raw = _raw_dataset(tmp_path, count=1)
    lines = [json.loads(line) for line in raw.read_text(encoding="utf-8").splitlines() if line.strip()]
    lines[0]["license"] = None
    broken = tmp_path / "broken.jsonl"
    broken.write_text(
        "\n".join(json.dumps(line, ensure_ascii=False) for line in lines) + "\n",
        encoding="utf-8",
    )

    result = _run(
        "tools/dataset_intake.py", "check",
        "--root", str(root), "--annotations", str(broken),
    )
    assert result.returncode == 2
    assert "许可" in result.stdout
    assert "结论：现在不能入库" in result.stdout


def test_dataset_intake_check_reports_target_shortfall_as_warning(tmp_path):
    root, plan = _ready_package(tmp_path, count=2)

    result = _run(
        "tools/dataset_intake.py", "check",
        "--root", str(root), "--annotations", str(plan), "--target", "20",
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "还差 18 张" in result.stdout


def test_dataset_intake_check_requires_test_split_only_when_asked(tmp_path):
    root, plan = _ready_package(tmp_path, count=2)

    relaxed = _run("tools/dataset_intake.py", "check", "--root", str(root), "--annotations", str(plan))
    assert relaxed.returncode == 0

    strict = _run(
        "tools/dataset_intake.py", "check",
        "--root", str(root), "--annotations", str(plan), "--require-test",
    )
    assert strict.returncode == 2
    assert "test split" in strict.stdout


def test_dataset_intake_check_json_is_machine_readable(tmp_path):
    root, plan = _ready_package(tmp_path, count=2)

    result = _run(
        "tools/dataset_intake.py", "check",
        "--root", str(root), "--annotations", str(plan), "--json",
    )
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["ready"] is True
    assert report["facts"]["samples"] == 2
    assert report["blocking"] == []
    assert isinstance(report["warnings"], list)


def test_dataset_intake_check_never_writes_files(tmp_path):
    """判定只报告，不落盘：输入包可能还在评审中，不能被工具改动。"""
    root, plan = _ready_package(tmp_path, count=2)

    before = sorted(path.relative_to(tmp_path).as_posix() for path in tmp_path.rglob("*"))
    _run("tools/dataset_intake.py", "check", "--root", str(root), "--annotations", str(plan), "--target", "20")
    after = sorted(path.relative_to(tmp_path).as_posix() for path in tmp_path.rglob("*"))

    assert before == after
