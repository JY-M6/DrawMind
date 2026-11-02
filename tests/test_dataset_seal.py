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


# ---------- 感知近重复：缩放/换编码/调亮度/裁切不能绕过跨 split 检查 ----------

def _drawing(seed=0, width=240, height=160):
    from PIL import ImageDraw

    image = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(image)
    for index in range(6):
        left = 10 + index * 35 + seed * 3
        draw.rectangle([left, 15 + seed, left + 22, 55], outline="black", width=2)
    draw.rectangle([10, 70, width - 10, height - 10], outline="black", width=2)
    draw.line([20, 90, width - 30, 120], fill="black", width=2)
    draw.text((20, 130), f"PART-{seed}-M10", fill="black")
    return image


def _other_drawing(seed=0, width=240, height=160):
    """版式不同的另一张图：圆、斜线、不同文字位置。"""

    from PIL import ImageDraw

    image = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(image)
    for index in range(3):
        radius = 20 + 12 * index
        center_x = 50 + 70 * index
        center_y = 60 + 25 * index
        draw.ellipse(
            [center_x - radius, center_y - radius, center_x + radius, center_y + radius],
            outline="black",
            width=3,
        )
        draw.line([center_x - radius, center_y, center_x + radius, center_y], width=2)
    draw.polygon([(20, 140), (120, 100), (220, 135)], outline="black")
    draw.text((150, 20), f"PLATE {seed}", fill="black")
    return image


def _png_bytes(image, **save_options):
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", **save_options)
    return buffer.getvalue()


def _jpeg_bytes(image, quality=80):
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=quality)
    return buffer.getvalue()


def _build_with_contents(tmp_path, samples, contents):
    root = _write_dataset(tmp_path, samples, contents=contents)
    return build_seal(root, root / "dataset.jsonl", "near-dup")


def test_resized_reencoded_variant_across_groups_is_rejected(tmp_path):
    base = _drawing(0)
    variant = base.resize((120, 80), Image.Resampling.LANCZOS)
    with pytest.raises(SealError) as error:
        _build_with_contents(
            tmp_path,
            [_sample("s1", group="g1"), _sample("s2", group="g2", split="test")],
            {"s1": _png_bytes(base), "s2": _jpeg_bytes(variant)},
        )

    assert "指纹相似度" in str(error.value)
    assert "同源变体必须同组" in str(error.value)


def test_brightness_variant_across_groups_is_rejected(tmp_path):
    from PIL import ImageEnhance

    base = _drawing(0)
    brighter = ImageEnhance.Brightness(base).enhance(1.15)
    with pytest.raises(SealError) as error:
        _build_with_contents(
            tmp_path,
            [_sample("s1", group="g1"), _sample("s2", group="g2")],
            {"s1": _png_bytes(base), "s2": _png_bytes(brighter)},
        )

    assert "指纹相似度" in str(error.value)


def test_cropped_variant_across_groups_is_rejected(tmp_path):
    base = _drawing(0)
    cropped = base.crop((0, 0, 144, 160))  # 左侧 60%，模拟裁掉标题栏/右侧留白
    with pytest.raises(SealError) as error:
        _build_with_contents(
            tmp_path,
            [_sample("s1", group="g1"), _sample("s2", group="g2")],
            {"s1": _png_bytes(base), "s2": _png_bytes(cropped)},
        )

    assert "指纹相似度" in str(error.value)


def test_rotated_scan_variant_across_groups_is_rejected(tmp_path):
    base = _drawing(0)
    rotated = base.transpose(Image.Transpose.ROTATE_90)  # 整页被转 90°，常见于扫描/手机翻拍
    with pytest.raises(SealError) as error:
        _build_with_contents(
            tmp_path,
            [_sample("s1", group="g1"), _sample("s2", group="g2")],
            {"s1": _png_bytes(base), "s2": _png_bytes(rotated)},
        )

    assert "指纹相似度" in str(error.value)


def test_variants_in_same_group_are_allowed(tmp_path):
    base = _drawing(0)
    variant = base.resize((120, 80), Image.Resampling.LANCZOS)
    root = _write_dataset(
        tmp_path,
        [_sample("s1", group="same"), _sample("s2", group="same")],
        contents={"s1": _png_bytes(base), "s2": _jpeg_bytes(variant)},
    )

    seal = build_seal(root, root / "dataset.jsonl", "same-group")

    assert seal["counts"]["total"] == 2


def test_visually_different_drawings_are_not_flagged(tmp_path):
    root = _write_dataset(
        tmp_path,
        [_sample("s1", group="g1"), _sample("s2", group="g2")],
        contents={"s1": _png_bytes(_drawing(0)), "s2": _png_bytes(_other_drawing(1))},
    )

    seal = build_seal(root, root / "dataset.jsonl", "distinct")

    assert seal["counts"]["total"] == 2


def test_distinct_from_override_is_recorded(tmp_path):
    base = _drawing(0)
    variant = base.resize((120, 80), Image.Resampling.LANCZOS)
    root = _write_dataset(
        tmp_path,
        [
            _sample("s1", group="g1", distinct_from=["s2"]),
            _sample("s2", group="g2"),
        ],
        contents={"s1": _png_bytes(base), "s2": _jpeg_bytes(variant)},
    )

    seal = build_seal(root, root / "dataset.jsonl", "override")

    samples = {sample["sample_id"]: sample for sample in seal["samples"]}
    assert samples["s1"]["distinct_from"] == ["s2"]


def test_distinct_from_unknown_id_is_rejected(tmp_path):
    with pytest.raises(SealError) as error:
        _build(tmp_path, [_sample("s1", distinct_from=["ghost"])])

    assert "distinct_from 引用了不存在的样本" in str(error.value)


def test_perceptual_fingerprint_is_recorded_and_verified(tmp_path):
    # 纯色图没有可比结构，指纹为空串；用有内容的图验证记录格式。
    root = _write_dataset(tmp_path, [_sample("s1")], contents={"s1": _png_bytes(_drawing(0))})
    seal = build_seal(root, root / "dataset.jsonl", "fingerprint")
    path = write_seal(seal, tmp_path / "seal.json")
    loaded = load_seal(path)

    record = loaded["files"][0]["perceptual"]
    assert record["version"] == "gray24-cosine/1"
    assert len(record["full"]) == 64
    assert verify_seal(loaded) == []


def test_verify_rejects_broken_perceptual_fingerprint(tmp_path):
    _, seal = _build(tmp_path, [_sample("s1")])
    seal["files"][0]["perceptual"]["full"] = "not-a-hash"
    seal["digest"] = _digest({key: value for key, value in seal.items() if key != "digest"})

    problems = verify_seal(seal)

    assert any("全图感知指纹" in problem for problem in problems)


# ---------- EXIF 方向：带证据框时坐标口径无法判定，必须拒绝 ----------

def _jpeg_with_orientation(image, orientation):
    buffer = io.BytesIO()
    exif = Image.Exif()
    exif[274] = orientation
    image.save(buffer, format="JPEG", exif=exif, quality=90)
    return buffer.getvalue()


def test_exif_orientation_with_boxes_is_rejected(tmp_path):
    with pytest.raises(SealError) as error:
        _build_with_contents(
            tmp_path,
            [_sample("s1", box_space="pixel", image_width=240, image_height=160,
                     engineering_items=[
                         {"type": "diameter", "raw_text": "Ø10", "box": [10, 10, 60, 40]},
                     ])],
            {"s1": _jpeg_with_orientation(_drawing(0), 6)},
        )

    assert "EXIF 方向标记" in str(error.value)


def test_exif_orientation_without_boxes_is_recorded(tmp_path):
    root = _write_dataset(
        tmp_path,
        [_sample("s1")],
        contents={"s1": _jpeg_with_orientation(_drawing(0), 6)},
    )

    seal = build_seal(root, root / "dataset.jsonl", "orientation")

    assert seal["files"][0]["orientation"] == 6


# ---------- 分组归一：写法差异不该让同组检查空转 ----------

def test_group_normalization_covers_separator_and_width_variants():
    """分隔符写法差异与全角字符不应把同一个零件家族拆成两组。"""

    from services.dataset_seal import _normalize_group

    assert _normalize_group("Template-A") == _normalize_group("template-a")
    assert _normalize_group("part 1") == _normalize_group("part/1")
    assert _normalize_group("part_1") == _normalize_group("part-1")
    assert _normalize_group("ＡＢ") == _normalize_group("AB")


def test_assign_splits_uses_normalized_group():
    """切分必须按归一后的 group 分组，否则同组样本可能跨 split。

    build 阶段用的是归一 group；这里用原始 group 切分的话，
    「Template-A」与「template-a」会被当成两组，同组样本因此跨 split 分布。
    """

    entries = [
        {"sample_id": "s1", "group": "Template-A"},
        {"sample_id": "s2", "group": "template-a"},
        {"sample_id": "s3", "group": "part/1"},
        {"sample_id": "s4", "group": "part_1"},
    ]

    assigned, _ = assign_splits(entries, (1, 1, 1))

    by_group: dict[str, set[str]] = {}
    for entry in assigned:
        by_group.setdefault(entry["group"], set()).add(entry["split"])
    assert all(len(splits) == 1 for splits in by_group.values())


# ---------- NaN/Infinity：能通过 JSON 解析进来，必须在源头拒绝 ----------

def test_non_finite_item_value_is_rejected(tmp_path):
    """NaN/Infinity 能被 Python 的 json 解析接受，不能带着进封存件。

    写进评分报告时会抛未捕获异常，而且它们永远比不出大小。
    """

    sample = _sample("s1", engineering_items=[
        {"type": "diameter", "raw_text": "Ø10", "quantity": float("nan")},
    ])

    with pytest.raises(SealError) as error:
        _build(tmp_path, [sample])

    assert "NaN/Infinity" in str(error.value)


def test_non_finite_field_value_is_rejected(tmp_path):
    sample = _sample("s1", fields=[
        {"type": "material", "value": float("inf")},
    ])

    with pytest.raises(SealError) as error:
        _build(tmp_path, [sample])

    assert "NaN/Infinity" in str(error.value)


def test_non_finite_nested_thread_value_is_rejected(tmp_path):
    """嵌套结构里的 NaN 也要拦住，不能只看顶层字段。"""

    sample = _sample("s1", engineering_items=[
        {"type": "thread", "raw_text": "M8×1.25",
         "thread": {"nominal_diameter": 8.0, "pitch": float("nan")}},
    ])

    with pytest.raises(SealError) as error:
        _build(tmp_path, [sample])

    assert "NaN/Infinity" in str(error.value)


# ---------- 分组归一：写法差异不该让同组检查空转 ----------

def test_group_normalization_covers_separator_and_width_variants():
    """分隔符写法差异与全角字符不应把同一个零件家族拆成两组。"""

    from services.dataset_seal import _normalize_group

    assert _normalize_group("Template-A") == _normalize_group("template-a")
    assert _normalize_group("part 1") == _normalize_group("part/1")
    assert _normalize_group("part_1") == _normalize_group("part-1")
    assert _normalize_group("ＡＢ") == _normalize_group("AB")


def test_assign_splits_uses_normalized_group():
    """切分必须按归一后的 group 分组，否则同组样本可能跨 split。

    build 阶段用的是归一 group；这里用原始 group 切分的话，
    「Template-A」与「template-a」会被当成两组，同组样本因此跨 split 分布。
    """

    entries = [
        {"sample_id": "s1", "group": "Template-A"},
        {"sample_id": "s2", "group": "template-a"},
        {"sample_id": "s3", "group": "part/1"},
        {"sample_id": "s4", "group": "part_1"},
    ]

    assigned, _ = assign_splits(entries, (1, 1, 1))

    by_group: dict[str, set[str]] = {}
    for entry in assigned:
        by_group.setdefault(entry["group"], set()).add(entry["split"])
    assert all(len(splits) == 1 for splits in by_group.values())


# ---------- NaN/Infinity：能通过 JSON 解析进来，必须在源头拒绝 ----------

def test_non_finite_item_value_is_rejected(tmp_path):
    """NaN/Infinity 能被 Python 的 json 解析接受，不能带着进封存件。

    写进评分报告时会抛未捕获异常，而且它们永远比不出大小。
    """

    sample = _sample("s1", engineering_items=[
        {"type": "diameter", "raw_text": "Ø10", "quantity": float("nan")},
    ])

    with pytest.raises(SealError) as error:
        _build(tmp_path, [sample])

    assert "NaN/Infinity" in str(error.value)


def test_non_finite_field_value_is_rejected(tmp_path):
    sample = _sample("s1", fields=[
        {"type": "material", "value": float("inf")},
    ])

    with pytest.raises(SealError) as error:
        _build(tmp_path, [sample])

    assert "NaN/Infinity" in str(error.value)


def test_non_finite_nested_thread_value_is_rejected(tmp_path):
    """嵌套结构里的 NaN 也要拦住，不能只看顶层字段。"""

    sample = _sample("s1", engineering_items=[
        {"type": "thread", "raw_text": "M8×1.25",
         "thread": {"nominal_diameter": 8.0, "pitch": float("nan")}},
    ])

    with pytest.raises(SealError) as error:
        _build(tmp_path, [sample])

    assert "NaN/Infinity" in str(error.value)


def test_boolean_in_structured_field_is_rejected(tmp_path):
    """数值字段写 true/false 必须拒绝。

    Python 里 bool 是 int 的子类，`True == 1`：真值把 quantity 写成 true 时，
    它会变成数量 1，与预测的 quantity: 1 判成一致——真值里的布尔笔误会
    静默变成合法数值。
    """

    sample = _sample("s1", engineering_items=[
        {"type": "diameter", "raw_text": "4-Ø10", "quantity": True},
    ])

    with pytest.raises(SealError) as error:
        _build(tmp_path, [sample])

    assert "布尔值" in str(error.value)


def test_boolean_in_nested_thread_value_is_rejected(tmp_path):
    sample = _sample("s1", engineering_items=[
        {"type": "thread", "raw_text": "M8×1.25",
         "thread": {"nominal_diameter": 8.0, "tolerance_class": True}},
    ])

    with pytest.raises(SealError) as error:
        _build(tmp_path, [sample])

    assert "布尔值" in str(error.value)


def test_boolean_in_structured_field_is_rejected(tmp_path):
    """数值字段写 true/false 必须拒绝。

    Python 里 bool 是 int 的子类，`True == 1`：真值把 quantity 写成 true 时，
    它会变成数量 1，与预测的 quantity: 1 判成一致——真值里的布尔笔误会
    静默变成合法数值。
    """

    sample = _sample("s1", engineering_items=[
        {"type": "diameter", "raw_text": "4-Ø10", "quantity": True},
    ])

    with pytest.raises(SealError) as error:
        _build(tmp_path, [sample])

    assert "布尔值" in str(error.value)


def test_boolean_in_nested_thread_value_is_rejected(tmp_path):
    sample = _sample("s1", engineering_items=[
        {"type": "thread", "raw_text": "M8×1.25",
         "thread": {"nominal_diameter": 8.0, "tolerance_class": True}},
    ])

    with pytest.raises(SealError) as error:
        _build(tmp_path, [sample])

    assert "布尔值" in str(error.value)
