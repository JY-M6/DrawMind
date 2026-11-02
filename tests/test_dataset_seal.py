"""T08 数据集分组与封存：正反例。

封存要挡住的是「看起来能评、其实评不了」的数据：缺许可、同组跨 split、
同一张图被计两次、合成与真实混在一起。
"""

import io
import json

import pytest
from PIL import Image

from services.dataset_seal import (
    SealError,
    _digest,
    assign_splits,
    build_seal,
    load_seal,
    verify_seal,
    write_seal,
)


def _sample(sample_id="s1", **overrides):
    sample = {
        "sample_id": sample_id,
        "image": f"images/{sample_id}.png",
        "split": "dev",
        "group": f"group-{sample_id}",
        "source": "self-drawn",
        "license": "CC BY 4.0",
        "kind": "real",
        "label_version": 1,
        "template": "t1",
        "part_family": "shaft",
        "clarity": "high",
        "sensitive": False,
        "fields": [{"type": "material", "value": "SUS304"}],
        "engineering_items": [
            {"type": "diameter", "raw_text": "4-Ø10", "quantity": 4, "value": 10}
        ],
    }
    sample.update(overrides)
    return sample



def _png(width=4, height=4, color="white"):
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buffer, format="PNG")
    return buffer.getvalue()


def _write_dataset(tmp_path, samples, contents=None):
    root = tmp_path / "data"
    root.mkdir(exist_ok=True)
    lines = []
    for sample in samples:
        image = root / sample["image"]
        image.parent.mkdir(parents=True, exist_ok=True)
        width = sample.get("image_width") or 4
        height = sample.get("image_height") or 4
        seed = sum(ord(character) for character in sample["sample_id"])
        default = _png(width, height, (seed % 200, 80, 120))
        image.write_bytes((contents or {}).get(sample["sample_id"], default))
        lines.append(json.dumps(sample, ensure_ascii=False))
    (root / "dataset.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return root


def _build(tmp_path, samples, **kwargs):
    root = _write_dataset(tmp_path, samples)
    seal = build_seal(root, root / "dataset.jsonl", "test-set", **kwargs)
    return root, seal


def test_build_records_counts_groups_and_hashes(tmp_path):
    root, seal = _build(
        tmp_path,
        [
            _sample("s1", split="dev", group="g1"),
            _sample("s2", split="dev", group="g1"),
            _sample("s3", split="test", group="g3"),
        ],
        require_test=True,
    )

    assert seal["counts"]["total"] == 3
    assert seal["counts"]["by_split"] == {"dev": 2, "test": 1}
    assert seal["groups"]["total"] == 2
    assert seal["groups"]["by_split"] == {"dev": 1, "test": 1}
    assert [entry["sample_id"] for entry in seal["files"]] == ["s1", "s2", "s3"]
    assert all(len(entry["sha256"]) == 64 for entry in seal["files"])
    assert len(seal["digest"]) == 64


def test_duplicate_sample_id_is_rejected(tmp_path):
    with pytest.raises(SealError) as error:
        _build(tmp_path, [_sample("s1"), _sample("s1", image="images/other.png")])

    assert "sample_id 重复" in str(error.value)


def test_group_cannot_span_splits(tmp_path):
    with pytest.raises(SealError) as error:
        _build(
            tmp_path,
            [
                _sample("s1", split="dev", group="same-template"),
                _sample("s2", split="test", group="same-template"),
            ],
        )

    assert "同组样本必须留在同一 split" in str(error.value)


def test_same_image_content_is_rejected(tmp_path):
    content = _png(4, 4, "white")
    root = _write_dataset(
        tmp_path,
        [_sample("s1"), _sample("s2")],
        contents={"s1": content, "s2": content},
    )

    with pytest.raises(SealError) as error:
        build_seal(root, root / "dataset.jsonl", "dup")

    assert "图片内容与" in str(error.value)


def test_unverified_license_is_rejected(tmp_path):
    with pytest.raises(SealError) as error:
        _build(tmp_path, [_sample("s1", license="未核实")])

    assert "许可未核实" in str(error.value)


def test_mixed_kind_is_rejected(tmp_path):
    with pytest.raises(SealError) as error:
        _build(tmp_path, [_sample("s1", kind="real"), _sample("s2", kind="synthetic")])

    assert "合成与真实必须各自成集" in str(error.value)


def test_missing_image_is_rejected(tmp_path):
    root = _write_dataset(tmp_path, [_sample("s1")])
    (root / "images" / "s1.png").unlink()

    with pytest.raises(SealError) as error:
        build_seal(root, root / "dataset.jsonl", "broken")

    assert "图片不存在" in str(error.value)


def test_absolute_or_parent_path_is_rejected(tmp_path):
    with pytest.raises(SealError) as error:
        _build(tmp_path, [_sample("s1", image="../outside.png")])

    assert "相对路径" in str(error.value)


def test_absent_field_cannot_carry_value(tmp_path):
    with pytest.raises(SealError) as error:
        _build(
            tmp_path,
            [_sample("s1", fields=[{"type": "scale", "value": "1:1", "status": "absent"}])],
        )

    assert "标了 absent 又给了值" in str(error.value)


def test_unknown_field_type_is_rejected(tmp_path):
    with pytest.raises(SealError) as error:
        _build(tmp_path, [_sample("s1", fields=[{"type": "diameter", "value": "10"}])])

    assert "不在字段字典内" in str(error.value)


def test_item_without_raw_text_is_rejected(tmp_path):
    with pytest.raises(SealError) as error:
        _build(tmp_path, [_sample("s1", engineering_items=[{"type": "diameter"}])])

    assert "缺少 raw_text" in str(error.value)


def test_require_test_without_test_split(tmp_path):
    with pytest.raises(SealError) as error:
        _build(tmp_path, [_sample("s1", split="dev")], require_test=True)

    assert "没有 test 样本" in str(error.value)


def test_verify_detects_changed_image(tmp_path):
    root, seal = _build(tmp_path, [_sample("s1")])
    path = write_seal(seal, tmp_path / "seal.json")
    loaded = load_seal(path)

    assert verify_seal(loaded) == []

    (root / "images" / "s1.png").write_bytes(_png(4, 4, "black"))
    problems = verify_seal(loaded)
    assert any("图片内容与封存摘要不一致" in problem for problem in problems)


def test_verify_detects_changed_seal(tmp_path):
    _, seal = _build(tmp_path, [_sample("s1")])
    seal["counts"]["total"] = 99  # 改内容但不动 digest

    problems = verify_seal(seal)
    assert any("封存摘要不匹配" in problem for problem in problems)


def test_duplicate_single_value_field_is_rejected(tmp_path):
    with pytest.raises(SealError) as error:
        _build(
            tmp_path,
            [_sample("s1", fields=[
                {"type": "material", "value": "SUS304"},
                {"type": "material", "value": "45钢"},
            ])],
        )

    assert "单值字段" in str(error.value)


# ---------- 分组：按 group 切分，同组不跨 split ----------

def _entries(count, group_size=3):
    return [
        {"sample_id": f"s{index}", "group": f"g{index // group_size}", "split": "dev"}
        for index in range(count)
    ]


def test_assign_splits_keeps_groups_whole():
    assigned, stats = assign_splits(_entries(12), (2, 1, 1))

    by_group: dict[str, set[str]] = {}
    for entry in assigned:
        by_group.setdefault(entry["group"], set()).add(entry["split"])
    assert all(len(splits) == 1 for splits in by_group.values())
    assert stats["counts"] == {"dev": 6, "validation": 3, "test": 3}
    assert stats["empty_splits"] == []


def test_assign_splits_is_deterministic():
    first, _ = assign_splits(_entries(12), (2, 1, 1), seed="drawmind")
    second, _ = assign_splits(_entries(12), (2, 1, 1), seed="drawmind")

    assert [entry["split"] for entry in first] == [entry["split"] for entry in second]


def test_assign_splits_reports_empty_splits():
    _, stats = assign_splits(_entries(6), (45, 15, 30))

    assert stats["empty_splits"]  # 数据太少时明确报告，而不是假装分成三份


def test_assign_splits_requires_group():
    with pytest.raises(SealError) as error:
        assign_splits([{"sample_id": "s1", "split": "dev"}], (1, 1, 1))

    assert "缺少 group" in str(error.value)


def test_assign_splits_rejects_bad_ratios():
    with pytest.raises(SealError):
        assign_splits(_entries(6), (0, 0, 0))


# ---------- 分组：按 group 切分，同组不跨 split ----------

def _entries(count, group_size=3):
    return [
        {"sample_id": f"s{index}", "group": f"g{index // group_size}", "split": "dev"}
        for index in range(count)
    ]


def test_assign_splits_keeps_groups_whole():
    assigned, stats = assign_splits(_entries(12), (2, 1, 1))

    by_group: dict[str, set[str]] = {}
    for entry in assigned:
        by_group.setdefault(entry["group"], set()).add(entry["split"])
    assert all(len(splits) == 1 for splits in by_group.values())
    assert stats["counts"] == {"dev": 6, "validation": 3, "test": 3}
    assert stats["empty_splits"] == []


def test_assign_splits_is_deterministic():
    first, _ = assign_splits(_entries(12), (2, 1, 1), seed="drawmind")
    second, _ = assign_splits(_entries(12), (2, 1, 1), seed="drawmind")

    assert [entry["split"] for entry in first] == [entry["split"] for entry in second]


def test_assign_splits_reports_empty_splits():
    _, stats = assign_splits(_entries(6), (45, 15, 30))

    assert stats["empty_splits"]  # 数据太少时明确报告，而不是假装分成三份


def test_assign_splits_requires_group():
    with pytest.raises(SealError) as error:
        assign_splits([{"sample_id": "s1", "split": "dev"}], (1, 1, 1))

    assert "缺少 group" in str(error.value)


def test_assign_splits_rejects_bad_ratios():
    with pytest.raises(SealError):
        assign_splits(_entries(6), (0, 0, 0))


# ---------- 证据框：坐标口径必须可换算，否则定位指标不可信 ----------

def test_pixel_boxes_require_image_size(tmp_path):
    with pytest.raises(SealError) as error:
        _build(
            tmp_path,
            [_sample("s1", engineering_items=[
                {"type": "diameter", "raw_text": "4-Ø10", "box": [10, 10, 60, 40]},
            ])],
        )

    assert "box_space=pixel" in str(error.value)


def test_pixel_box_with_image_size_is_kept(tmp_path):
    _, seal = _build(
        tmp_path,
        [_sample("s1", box_space="pixel", image_width=1000, image_height=800,
                 engineering_items=[
                     {"type": "diameter", "raw_text": "4-Ø10", "box": [10, 10, 60, 40]},
                 ])],
    )

    sample = seal["samples"][0]
    assert sample["box_space"] == "pixel"
    assert sample["image_width"] == 1000
    assert sample["engineering_items"][0]["box"] == [10.0, 10.0, 60.0, 40.0]


def test_normalized_box_out_of_range_is_rejected(tmp_path):
    with pytest.raises(SealError) as error:
        _build(
            tmp_path,
            [_sample("s1", box_space="normalized", engineering_items=[
                {"type": "diameter", "raw_text": "4-Ø10", "box": [0.1, 0.1, 1.4, 0.4]},
            ])],
        )

    assert "归一化 box" in str(error.value)


def test_reversed_box_is_rejected(tmp_path):
    with pytest.raises(SealError) as error:
        _build(
            tmp_path,
            [_sample("s1", box_space="normalized", engineering_items=[
                {"type": "diameter", "raw_text": "4-Ø10", "box": [0.5, 0.2, 0.4, 0.3]},
            ])],
        )

    assert "left<right" in str(error.value)


# ---------- 图片尺寸/坐标/结构：封存件不能自称可信 ----------

def test_declared_image_size_must_match_actual(tmp_path):
    root = _write_dataset(
        tmp_path,
        [_sample("s1", box_space="pixel", image_width=1000, image_height=800,
                 engineering_items=[
                     {"type": "diameter", "raw_text": "Ø10", "box": [10, 10, 60, 40]},
                 ])],
        contents={"s1": _png(4, 4)},
    )
    with pytest.raises(SealError) as error:
        build_seal(root, root / "dataset.jsonl", "dims")

    assert "与真实" in str(error.value)


def test_non_finite_box_is_rejected(tmp_path):
    with pytest.raises(SealError) as error:
        _build(
            tmp_path,
            [_sample("s1", box_space="pixel", image_width=4, image_height=4,
                     engineering_items=[
                         {"type": "diameter", "raw_text": "Ø10",
                          "box": [0, 0, float("inf"), 4]},
                     ])],
        )

    assert "Infinity" in str(error.value)


def test_pixel_box_outside_canvas_is_rejected(tmp_path):
    with pytest.raises(SealError) as error:
        _build(
            tmp_path,
            [_sample("s1", box_space="pixel", image_width=4, image_height=4,
                     engineering_items=[
                         {"type": "diameter", "raw_text": "Ø10", "box": [0, 0, 9, 4]},
                     ])],
        )

    assert "超出画布" in str(error.value)


def test_reencoded_same_pixels_is_rejected(tmp_path):
    root = tmp_path / "data"
    (root / "images").mkdir(parents=True)
    normal = tmp_path / "normal.png"
    optimized = tmp_path / "optimized.png"
    Image.new("RGB", (16, 16), "white").save(normal, format="PNG")
    Image.new("RGB", (16, 16), "white").save(optimized, format="PNG", optimize=True)
    assert normal.read_bytes() != optimized.read_bytes()
    (root / "images" / "s1.png").write_bytes(normal.read_bytes())
    (root / "images" / "s2.png").write_bytes(optimized.read_bytes())
    lines = [
        json.dumps(_sample("s1"), ensure_ascii=False),
        json.dumps(_sample("s2"), ensure_ascii=False),
    ]
    (root / "dataset.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")

    with pytest.raises(SealError) as error:
        build_seal(root, root / "dataset.jsonl", "dup")

    assert "像素内容与" in str(error.value)


def test_group_is_casefolded_before_leak_check(tmp_path):
    with pytest.raises(SealError) as error:
        _build(
            tmp_path,
            [
                _sample("s1", group="Template-A/shaft-1", split="dev"),
                _sample("s2", group="template-a/shaft-1/", split="test"),
            ],
        )

    assert "同组样本必须留在同一 split" in str(error.value)


def test_verify_rejects_missing_files_section(tmp_path):
    _, seal = _build(tmp_path, [_sample("s1")])
    broken = {key: value for key, value in seal.items() if key not in ("files", "digest")}
    broken["digest"] = _digest(broken)

    problems = verify_seal(broken)

    assert any("缺少字段" in problem for problem in problems)
