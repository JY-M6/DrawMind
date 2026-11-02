"""Cadsy 转换脚本回归：数据不完整必须失败，且不得破坏既有真值。

维护者复审复现：labels 缺失时 convert() 直接 continue，samples=0 正常返回，
输出文件已被 "w" 模式截断为 0 字节；下载中断会产出缺样本却“看起来正常”的真值集。
"""

import json

import pytest

from examples.cadsy_to_truth import convert

ANNOTATIONS = [
    {"type": "title_block_label", "text": "TITLE", "box": [0.50, 0.62, 0.60, 0.64], "view": "front"},
    {"type": "title_block_value", "text": "BRACKET", "box": [0.50, 0.58, 0.62, 0.60], "view": "front"},
    {"type": "dimension", "text": "Ø20", "box": [0.10, 0.20, 0.18, 0.22], "view": "front"},
    {"type": "geometric_tolerance", "text": "⌖0.02", "box": [0.70, 0.30, 0.80, 0.32], "view": "front"},
]

PREVIOUS = '{"sample_id": "part-000_asme", "fields": {}}\n'


def _metadata(root, part_id="part-001"):
    row = {"part_id": part_id}
    for style in ("asme", "iso"):
        row[f"{style}_labels"] = f"samples/{part_id}/{style}_labels.json"
        row[f"{style}_image"] = f"samples/{part_id}/{style}.png"
    (root / "metadata.jsonl").write_text(
        json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return row


def _sample_files(root, part_id="part-001", style="asme", annotations=None,
                  labels=True, image=True, labels_text=None):
    base = root / "samples" / part_id
    base.mkdir(parents=True, exist_ok=True)
    if labels:
        content = labels_text if labels_text is not None else json.dumps(
            {"annotations": list(annotations or [])}, ensure_ascii=False
        )
        (base / f"{style}_labels.json").write_text(content, encoding="utf-8")
    if image:
        # 只需存在且非空：转换脚本不解析像素，但必须拦住 0 字节文件。
        (base / f"{style}.png").write_bytes(b"\x89PNG\r\n\x1a\n")


def _existing_output(tmp_path):
    output = tmp_path / "truth" / "annotations.jsonl"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(PREVIOUS, encoding="utf-8")
    return output


def _manifest(tmp_path):
    return tmp_path / "truth" / "annotations.manifest.json"


def test_missing_files_fail_and_keep_previous_output(tmp_path, capsys):
    root = tmp_path / "data"
    root.mkdir()
    _metadata(root)  # 标注与图片一个都没落地
    output = _existing_output(tmp_path)

    with pytest.raises(SystemExit) as exit_info:
        convert(root, output)

    assert exit_info.value.code == 2
    assert output.read_text(encoding="utf-8") == PREVIOUS
    assert not _manifest(tmp_path).exists()
    assert not list(output.parent.glob("*.part"))
    stderr = capsys.readouterr().err
    assert "missing_labels" in stderr and "missing_image" in stderr
    assert "--allow-partial" in stderr


def test_partial_missing_blocks_conversion_by_default(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    _metadata(root)
    _sample_files(root, style="asme", annotations=ANNOTATIONS)  # iso 缺失
    output = _existing_output(tmp_path)

    with pytest.raises(SystemExit) as exit_info:
        convert(root, output)

    assert exit_info.value.code == 2
    assert output.read_text(encoding="utf-8") == PREVIOUS


def test_allow_partial_records_skipped_samples_in_manifest(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    _metadata(root)
    _sample_files(root, style="asme", annotations=ANNOTATIONS)
    output = _existing_output(tmp_path)

    stats = convert(root, output, allow_partial=True)

    assert stats["status"] == "incomplete"
    assert stats["samples"] == 1
    assert stats["skipped"] == 1
    lines = output.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    manifest = json.loads(_manifest(tmp_path).read_text(encoding="utf-8"))
    assert manifest["status"] == "incomplete"
    assert manifest["skipped_count"] == 1
    assert manifest["skipped"][0]["sample_id"] == "part-001_iso"
    # 标注和图片都没落地时两条原因都要写出来，便于定位是下载中断还是目录不全。
    assert manifest["skipped"][0]["reason"] == "missing_labels+missing_image"


def test_complete_dataset_converts_fields_and_items(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    _metadata(root)
    for style in ("asme", "iso"):
        _sample_files(root, style=style, annotations=ANNOTATIONS)
    output = tmp_path / "truth" / "annotations.jsonl"

    stats = convert(root, output)

    assert stats["status"] == "ok"
    assert stats["samples"] == 2
    assert stats["skipped"] == 0
    samples = [json.loads(line) for line in output.read_text(encoding="utf-8").splitlines()]
    first = samples[0]
    assert first["sample_id"] == "part-001_asme"
    assert first["fields"]["title"]["value"] == "BRACKET"
    assert [item["raw_text"] for item in first["engineering_items"]] == ["Ø20"]
    assert first["unsupported"][0]["type"] == "geometric_tolerance"
    manifest = json.loads(_manifest(tmp_path).read_text(encoding="utf-8"))
    assert manifest["status"] == "ok" and manifest["skipped"] == []


def test_metadata_without_paths_is_reported(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    (root / "metadata.jsonl").write_text('{"part_id": "part-009"}\n', encoding="utf-8")

    with pytest.raises(SystemExit) as exit_info:
        convert(root, tmp_path / "truth" / "annotations.jsonl")

    assert exit_info.value.code == 2


def test_empty_metadata_is_refused(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    (root / "metadata.jsonl").write_text("\n", encoding="utf-8")

    with pytest.raises(SystemExit) as exit_info:
        convert(root, tmp_path / "truth" / "annotations.jsonl")

    assert exit_info.value.code == 2


def test_broken_labels_are_listed_not_silently_dropped(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    _metadata(root)
    _sample_files(root, style="asme", labels_text="{ 不是 JSON")
    _sample_files(root, style="iso", annotations=ANNOTATIONS)

    stats = convert(root, tmp_path / "truth" / "annotations.jsonl", allow_partial=True)

    assert stats["status"] == "incomplete"
    assert stats["samples"] == 1
    manifest = json.loads(_manifest(tmp_path).read_text(encoding="utf-8"))
    assert manifest["skipped"][0]["reason"].startswith("invalid_labels")


def test_missing_metadata_points_to_download(tmp_path, capsys):
    with pytest.raises(SystemExit) as exit_info:
        convert(tmp_path / "data", tmp_path / "truth" / "annotations.jsonl")

    assert exit_info.value.code == 2
    assert "--download" in capsys.readouterr().err
