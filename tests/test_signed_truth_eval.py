"""签发真值转封存数据集及 dev 评测链路的回归测试。"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from services.dataset_seal import SealError, build_seal, verify_seal
from tools.signed_truth_to_seal import convert

REPO = Path(__file__).resolve().parents[1]


def test_signed_truth_converts_and_seals_as_dev_only(tmp_path):
    """首批 10 张已签发真值应无损转为 dev 封存集，且 require_test=True 必须拒绝。"""
    dataset_path = tmp_path / "dataset.jsonl"
    summary = convert(REPO / "data" / "incoming" / "truth", dataset_path)
    assert summary["samples"] == 10
    assert summary["items"] == 113
    assert summary["by_split"] == {"dev": 10}
    assert summary["field_statuses"] == {"present": 20, "absent": 30}

    seal = build_seal(
        REPO / "data" / "incoming" / "truth",
        dataset_path,
        "test-s76-dev",
        require_test=False,
    )
    assert verify_seal(seal, root=REPO / "data" / "incoming" / "truth") == []
    assert seal["counts"]["by_split"] == {"dev": 10}

    try:
        build_seal(
            REPO / "data" / "incoming" / "truth",
            dataset_path,
            "test-s76-require-test",
            require_test=True,
        )
    except SealError as exc:
        assert "test" in str(exc)
    else:
        raise AssertionError("没有 test split 时 require_test=True 应拒绝封存")


def test_signed_truth_to_seal_rejects_unreviewed_draft(tmp_path):
    """未通过人工复核签发的 human_draft 必须被转换器拒绝。"""
    truth_dir = tmp_path / "fake_truth"
    img_dir = truth_dir / "img"
    img_dir.mkdir(parents=True)
    sample_png = REPO / "data" / "incoming" / "truth" / "img" / "MGAALU-001001.png"
    (img_dir / "MGAALU-001001.png").write_bytes(sample_png.read_bytes())

    draft_src = REPO / "data" / "incoming" / "batch1-final-113" / "MGAALU-001001_标注草案.jsonl"
    (truth_dir / "MGAALU-001001_标注草案.jsonl").write_text(
        draft_src.read_text(encoding="utf-8"),
        encoding="utf-8",
    )

    proc = subprocess.run(
        [
            sys.executable,
            str(REPO / "tools" / "signed_truth_to_seal.py"),
            "--truth-dir",
            str(truth_dir),
            "--out",
            str(tmp_path / "out.jsonl"),
        ],
        cwd=str(REPO),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert proc.returncode != 0
    assert "非已签发真值" in (proc.stdout + proc.stderr)
