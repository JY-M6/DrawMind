"""命令行端到端：plan → build → verify → score 的真实退出码与产物。

库函数单测覆盖不到 argparse 名称、默认值与退出码，这里用子进程跑真实命令。
"""

import io
import io
import json
import subprocess
import sys
from pathlib import Path

from PIL import Image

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
