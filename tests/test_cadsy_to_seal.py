"""Cadsy 真值 → 封存数据集的口径转换（T14）。

Cadsy 的 `fields` 是字典、`split=development`、没有 group，直接喂给封存会全部失败。
这里验证转换后的数据集能被封存、评分，且证据框在 130 样本规模下仍可定位。
"""

import io
import json
import subprocess
import sys
from pathlib import Path

from PIL import Image

from services.dataset_seal import build_seal
from services.scoring import score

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


def _fixture(tmp_path):
    root = tmp_path / "cadsy"
    rows = []
    for style, offset in (("asme", 0.00), ("iso", 0.01)):
        image = root / "samples" / "part_0001" / f"{style}.png"
        image.parent.mkdir(parents=True, exist_ok=True)
        buffer = io.BytesIO()
        Image.new("RGB", (1000, 700), "white" if style == "asme" else "black").save(
            buffer, format="PNG"
        )
        image.write_bytes(buffer.getvalue())
        rows.append(
            {
                "sample_id": f"part_0001_{style}",
                "source": "cadsy/cad-technical-drawings",
                "license": "Apache-2.0",
                "synthetic": True,
                "split": "development",
                "image": f"samples/part_0001/{style}.png",
                "box_space": "normalized",
                "image_width": 1000,
                "image_height": 700,
                "fields": {
                    "title": {"value": f"Shaft {style}"},
                    "scale": {"value": "2:1"},
                    "material": {"value": ""},
                    "surface_treatment": {"value": "镀锌"},
                },
                "engineering_items": [
                    {"raw_text": "Ø10", "hint": "diameter", "box": [0.1 + offset, 0.2, 0.2 + offset, 0.24]},
                    {"raw_text": "25", "hint": "unclassified", "box": [0.3, 0.2, 0.36, 0.24]},
                ],
            }
        )
    truth = root / "annotations.jsonl"
    truth.write_text("\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n", encoding="utf-8")
    return root, truth


def test_convert_maps_fields_split_and_group(tmp_path):
    root, truth = _fixture(tmp_path)
    out = root / "dataset.jsonl"

    completed = _run(
        "tools/cadsy_to_seal.py", "--truth", str(truth), "--root", str(root), "--out", str(out)
    )

    assert completed.returncode == 0, completed.stderr
    dataset = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert [row["sample_id"] for row in dataset] == ["part_0001_asme", "part_0001_iso"]
    assert {row["split"] for row in dataset} == {"dev"}
    assert {row["group"] for row in dataset} == {"part_0001"}
    assert {row["kind"] for row in dataset} == {"synthetic"}
    assert dataset[0]["fields"] == [
        {"type": "title", "value": "Shaft asme"},
        {"type": "scale", "value": "2:1"},
    ]
    assert dataset[0]["engineering_items"][0]["box"] == [0.1, 0.2, 0.2, 0.24]
    # 空值不计数；契约外的类型必须显式列出，不能悄悄丢
    assert "surface_treatment" in completed.stdout


def test_missing_image_is_reported_and_skipped(tmp_path):
    root, truth = _fixture(tmp_path)
    (root / "samples" / "part_0001" / "iso.png").unlink()
    out = root / "dataset.jsonl"

    completed = _run(
        "tools/cadsy_to_seal.py", "--truth", str(truth), "--root", str(root),
        "--out", str(out), "--allow-partial",
    )

    assert completed.returncode == 0, completed.stderr
    dataset = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert [row["sample_id"] for row in dataset] == ["part_0001_asme"]
    assert "part_0001_iso" in completed.stdout
    manifest = json.loads((root / "dataset.manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "incomplete"
    assert manifest["skipped_samples"][0]["sample_id"] == "part_0001_iso"


def test_converted_dataset_seals_and_localizes(tmp_path):
    root, truth = _fixture(tmp_path)
    out = root / "dataset.jsonl"
    completed = _run(
        "tools/cadsy_to_seal.py", "--truth", str(truth), "--root", str(root), "--out", str(out)
    )
    assert completed.returncode == 0, completed.stderr

    seal = build_seal(root, out, "cadsy-fixture")
    predictions = tmp_path / "preds.jsonl"
    predictions.write_text(
        "\n".join(
            json.dumps(
                {
                    "sample_id": sample["sample_id"],
                    "box_space": sample["box_space"],
                    "fields": [{"type": f["type"], "value": f["value"]} for f in sample["fields"]],
                    "engineering_items": [
                        {key: item[key] for key in ("type", "raw_text", "box")}
                        for item in sample["engineering_items"]
                    ],
                },
                ensure_ascii=False,
            )
            for sample in seal["samples"]
        )
        + "\n",
        encoding="utf-8",
    )
    seal_path = tmp_path / "seal.json"
    seal_path.write_text(json.dumps(seal, ensure_ascii=False), encoding="utf-8")

    report = score(seal_path, predictions, data_root=None)

    assert report["fields"]["micro"]["f1"] == 1.0
    assert report["items"]["micro"]["f1"] == 1.0
    assert report["items"]["localization"]["evaluated"] == 4
    assert report["items"]["localization"]["located"] == 4


def test_partial_conversion_fails_without_allow(tmp_path):
    root, truth = _fixture(tmp_path)
    (root / "samples" / "part_0001" / "iso.png").unlink()
    out = root / "dataset.jsonl"

    completed = _run(
        "tools/cadsy_to_seal.py", "--truth", str(truth), "--root", str(root), "--out", str(out)
    )

    assert completed.returncode == 2
    assert not out.exists()
    assert "默认不写任何文件" in completed.stderr


def test_missing_license_is_not_fabricated(tmp_path):
    root, truth = _fixture(tmp_path)
    rows = [json.loads(line) for line in truth.read_text(encoding="utf-8").splitlines()]
    rows[0].pop("license")
    truth.write_text("\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n", encoding="utf-8")
    out = root / "dataset.jsonl"

    completed = _run(
        "tools/cadsy_to_seal.py", "--truth", str(truth), "--root", str(root),
        "--out", str(out), "--allow-partial",
    )

    assert completed.returncode == 0, completed.stderr
    assert "不替输入编造" in completed.stdout
    manifest = json.loads((root / "dataset.manifest.json").read_text(encoding="utf-8"))
    assert manifest["skipped_samples"][0]["sample_id"] == "part_0001_asme"


def test_dropped_items_are_counted(tmp_path):
    root, truth = _fixture(tmp_path)
    rows = [json.loads(line) for line in truth.read_text(encoding="utf-8").splitlines()]
    rows[0]["engineering_items"].append({"hint": "diameter"})
    truth.write_text("\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n", encoding="utf-8")
    out = root / "dataset.jsonl"

    completed = _run(
        "tools/cadsy_to_seal.py", "--truth", str(truth), "--root", str(root),
        "--out", str(out), "--allow-partial",
    )

    assert completed.returncode == 0, completed.stderr
    assert "缺少 raw_text" in completed.stdout
    manifest = json.loads((root / "dataset.manifest.json").read_text(encoding="utf-8"))
    assert manifest["skipped_items"] == {"缺少 raw_text": 1}
