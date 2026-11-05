"""数据集分组与封存（T08）。

封存一个评测集：清单、文件摘要、许可、分组与真值，产出可校验的 `seal.json`。
评分（T14）只认封存件，避免“边评边改真值”。

边界：

- 只校验「数据能不能用于评测」，不评价标注质量——那是三人交叉复核与 `label_version` 的事；
- 合成与真实必须各自成集：混在一起，准确率就无法说明是真实业务数据还是合成演练；
- 同一 `group` 不允许跨 split：同模板/同源零件的裁剪、增强、扫描变体必须同组，
  否则测试集会被近重复样本污染，成绩不可信；
- 许可未声明或声明为「未核实」的样本拒绝封存，不替使用者承担授权风险。

真值内联进封存件并由摘要覆盖，因此「真值被改」和「图片被换」都能在评分前发现。
"""

from __future__ import annotations

import hashlib
import json
import math
from array import array
from datetime import datetime
from operator import mul
from pathlib import Path
from typing import Any, Iterable, Mapping

from PIL import Image

SCHEMA_VERSION = "dataset-seal/1"

SPLITS = ("dev", "validation", "test")
KINDS = ("synthetic", "real")

# 条目所在版面区域（可选真值）：区域级评测按它分桶。
# 不写就进「未标注」，不从坐标反推——反推出来的区域不能当真值用。
ITEM_REGIONS = ("title_block", "technical_notes", "drawing_area")
# 区域判定依据；只有 image_canvas 的样本计入区域级指标，其余单列「区域未判定」。
REGION_BASIS_IMAGE = "image_canvas"
REGION_BASIS_VALUES = ("image_canvas", "keyword_only", "not_applicable")

# 证据框坐标空间：pixel 为原图像素（left, top, right, bottom），normalized 为 0—1 归一化。
# 像素框必须随样本给出原图宽高，否则无法和归一化预测比较，定位指标会算不准。
BOX_SPACES = ("pixel", "normalized")

# 这些写法等于没有许可，直接拒绝封存。
UNVERIFIED_LICENSES = frozenset(
    {"", "unknown", "none", "n/a", "na", "unlicensed", "未核实", "未提供", "待确认"}
)

# 真值里允许出现的字段类型；与 docs/annotation.md 2.1 的基础字段一致。
FIELD_TYPES = frozenset(
    {"drawing_number", "part_number", "title", "material", "scale"}
)

# 字段状态：图上没有、OCR 漏识、无法判定、不适用。
# absent / not_applicable 不计入分母；uncertain 单列计数，不参与指标。
FIELD_STATUSES = frozenset({"absent", "not_applicable", "uncertain", "ocr_miss"})
EXCLUDED_STATUSES = frozenset({"absent", "not_applicable", "uncertain"})


class SealError(Exception):
    """封存失败：携带全部问题，不只在第一条停下。"""

    def __init__(self, problems: Iterable[str]):
        self.problems = list(problems)
        super().__init__(f"数据集封存失败（{len(self.problems)} 项）：\n" + "\n".join(self.problems))


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 16), b""):
            digest.update(chunk)
    return digest.hexdigest()


# 感知指纹：字节摘要挡不住「换编码、缩放、调亮度、裁一刀」，而这类变体一旦跨 split
# 就会让测试集被同一张图污染。
#
# 做法：把图（或固定比例的裁切区域）缩到 24×24 灰度，减去均值后按标准差归一化成
# 单位向量，用余弦比较。标准化会把线性强度变换（整体亮度、对比度）抵消掉，
# 因此缩放、换编码、JPEG 重压、明暗调整都不影响分数；同时它比二值墨迹更细，
# 能区分「同一套模板的不同零件」。
#
# 实测（Cadsy 130 张真实合成图纸）：不同零件之间最高 0.903，同图的缩放/重压/
# 明暗变体 ≥ 0.994，裁切变体经区域比较 ≥ 0.99，阈值取 0.95。
#
# 边界：这是「疑似同一张图」的启发式，不是图像取证。任意框选、加白边、小角度
# 旋转仍可能绕过；命中要求人工确认分组，而不是自动改写分组。
PERCEPTUAL_VERSION = "gray24-cosine/1"
PERCEPTUAL_GRID = 24
# 余弦 ≥ 0.95 视为疑似近重复：只拦明显变体，不把同模板的不同零件判成重复。
NEAR_DUPLICATE_SIMILARITY = 0.95
# 区域灰度标准差低于此值视为「没有可比较的结构」（纯白、纯色留白），跳过。
MIN_REGION_SPREAD = 6.0
# 交叉比较（小图全图 × 大图局部）的门槛：小图面积 ≤ 大图的 95%，宽高比与区域一致。
AREA_GATE = 0.95
ASPECT_GATE = (0.8, 1.25)


def _region_boxes() -> tuple[tuple[str, tuple[float, float, float, float]], ...]:
    """裁切检测用的区域集：全图 + 四边多档裁切 + 中间方阵 + 四角。"""

    boxes: list[tuple[str, tuple[float, float, float, float]]] = [("full", (0.0, 0.0, 1.0, 1.0))]
    for fraction in (0.95, 0.9, 0.85, 0.8, 0.7, 0.6, 0.5):
        tag = int(round(fraction * 100))
        boxes.append((f"left{tag}", (0.0, 0.0, fraction, 1.0)))
        boxes.append((f"right{tag}", (1.0 - fraction, 0.0, 1.0, 1.0)))
        boxes.append((f"top{tag}", (0.0, 0.0, 1.0, fraction)))
        boxes.append((f"bottom{tag}", (0.0, 1.0 - fraction, 1.0, 1.0)))
    for fraction in (0.9, 0.8, 0.7, 0.6, 0.5, 0.4):
        side = (1.0 - fraction) / 2
        boxes.append((f"center{int(round(fraction * 100))}", (side, side, 1.0 - side, 1.0 - side)))
    boxes.extend(
        [
            ("topleft50", (0.0, 0.0, 0.5, 0.5)),
            ("topright50", (0.5, 0.0, 1.0, 0.5)),
            ("bottomleft50", (0.0, 0.5, 0.5, 1.0)),
            ("bottomright50", (0.5, 0.5, 1.0, 1.0)),
        ]
    )
    return tuple(boxes)


_REGION_BOXES = _region_boxes()
_REGION_BY_NAME = dict(_REGION_BOXES)


def _unit_vector(
    gray: Image.Image,
    box: tuple[float, float, float, float],
) -> array | None:
    """把区域缩到 24×24 并标准化成单位向量；没有结构时返回 None。"""

    width, height = gray.size
    left, top, right, bottom = box
    crop = (
        int(left * width),
        int(top * height),
        int(right * width),
        int(bottom * height),
    )
    if crop[2] - crop[0] < 4 or crop[3] - crop[1] < 4:
        return None
    small = gray.crop(crop).resize(
        (PERCEPTUAL_GRID, PERCEPTUAL_GRID), Image.Resampling.LANCZOS
    )
    values = array("f", [float(value) for value in small.tobytes()])
    mean = sum(values) / len(values)
    spread = math.sqrt(sum((value - mean) ** 2 for value in values))
    if spread < MIN_REGION_SPREAD:
        # 纯色/几乎无对比度：没有可比较的结构。
        return None
    inverse = 1.0 / spread
    return array("f", [(value - mean) * inverse for value in values])


def _cosine(first: array, second: array) -> float:
    """两个向量都已按标准差归一，点积即余弦。"""

    return sum(map(mul, first, second))


def _perceptual(image: Image.Image) -> dict[str, Any]:
    """构建期用的指纹：区域向量留在内存里，只把全图向量的摘要写进封存件。"""

    gray = image.convert("L")
    regions: dict[str, array] = {}
    for name, box in _REGION_BOXES:
        vector = _unit_vector(gray, box)
        if vector is not None:
            regions[name] = vector
    # 整页扫描/翻拍常被转 90/180/270 度。非方图旋转后宽高互换，不能直接转向量，
    # 必须对旋转后的图重新缩放，否则长宽比被压扁，向量对不上。
    rotations: list[array] = []
    rotated = gray
    for _ in range(3):
        rotated = rotated.transpose(Image.Transpose.ROTATE_90)
        vector = _unit_vector(rotated, (0.0, 0.0, 1.0, 1.0))
        if vector is not None:
            rotations.append(vector)
    return {
        "version": PERCEPTUAL_VERSION,
        "width": image.size[0],
        "height": image.size[1],
        "full": regions.get("full"),
        "rotations": tuple(rotations),
        "regions": regions,
    }


def perceptual_record(fingerprint: dict[str, Any]) -> dict[str, str]:
    """写进封存件的精简指纹：全图向量的摘要，便于事后核对，不替代完整检查。"""

    full = fingerprint.get("full")
    digest = hashlib.sha256(full.tobytes()).hexdigest() if full is not None else ""
    return {"version": PERCEPTUAL_VERSION, "full": digest}


def _aspect(width: float, height: float, box: tuple[float, float, float, float]) -> float:
    left, top, right, bottom = box
    region_width = max(1e-6, width * (right - left))
    region_height = max(1e-6, height * (bottom - top))
    return region_width / region_height


def _aspect_matches(first: float, second: float) -> bool:
    """裁切变体的宽高比必须和对应区域接近；标题栏这类固定区域靠这条排除。"""

    low, high = ASPECT_GATE
    return low <= first / second <= high


def perceptual_similarity(first: dict[str, Any], second: dict[str, Any]) -> tuple[float, str]:
    """返回 (最高余弦相似度, 命中的比较方式)。

    只比两种组合：

    1. 全图 × 全图（含对方旋转 90/180/270 度的版本）——缩放、换编码、明暗调整、
       整页旋转；
    2. 小图全图 × 大图局部——裁切变体；要求小图面积 ≤ 大图的 95%、宽高比与区域一致。

    不做「左 40% × 左 40%」这类同区域比较：两张不同图纸的标题栏往往一模一样，
    那样比会把整批图纸判成互为近重复。
    """

    first_full = first.get("full")
    second_full = second.get("full")
    if first_full is None or second_full is None:
        return 0.0, ""

    best_score = _cosine(first_full, second_full)
    best_label = "full"
    for index, rotated in enumerate(second.get("rotations") or ()):
        score = _cosine(first_full, rotated)
        if score > best_score:
            best_score = score
            best_label = f"full/旋转{(index + 1) * 90}°"

    first_width, first_height = int(first.get("width") or 0), int(first.get("height") or 0)
    second_width, second_height = int(second.get("width") or 0), int(second.get("height") or 0)
    if not (first_width and first_height and second_width and second_height):
        return best_score, best_label
    first_area = first_width * first_height
    second_area = second_width * second_height
    second_aspect = second_width / second_height
    first_aspect = first_width / first_height

    if second_area <= AREA_GATE * first_area:
        for name, vector in (first.get("regions") or {}).items():
            if name == "full":
                continue
            region_aspect = _aspect(first_width, first_height, _REGION_BY_NAME[name])
            if not _aspect_matches(second_aspect, region_aspect):
                continue
            score = _cosine(vector, second_full)
            if score > best_score:
                best_score = score
                best_label = f"{name}×全图"
    if first_area <= AREA_GATE * second_area:
        for name, vector in (second.get("regions") or {}).items():
            if name == "full":
                continue
            region_aspect = _aspect(second_width, second_height, _REGION_BY_NAME[name])
            if not _aspect_matches(first_aspect, region_aspect):
                continue
            score = _cosine(first_full, vector)
            if score > best_score:
                best_score = score
                best_label = f"全图×{name}"
    return best_score, best_label


def canonical_json(payload: Any) -> str:
    """稳定序列化：键排序、紧凑分隔符，用于计算摘要。"""

    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _digest(payload: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def _safe_relative(value: str) -> bool:
    path = Path(value)
    return not path.is_absolute() and ".." not in path.parts


def _normalize_fields(raw: Any, sample_id: str) -> tuple[list[dict[str, str]], list[str]]:
    problems: list[str] = []
    fields: list[dict[str, str]] = []
    if raw is None:
        return fields, problems
    if not isinstance(raw, list):
        return fields, [f"{sample_id}：fields 必须是列表"]

    for index, entry in enumerate(raw):
        if not isinstance(entry, dict):
            problems.append(f"{sample_id}：fields[{index}] 不是对象")
            continue
        field_type = str(entry.get("type") or "").strip()
        # NaN/Infinity 会在 str() 后变成 "nan"/"inf" 字面量混进真值，
        # 与其让脏数据进封存件，不如在源头拒绝。
        if _non_finite_paths(entry.get("value"), "value"):
            problems.append(f"{sample_id}：fields[{index}] 的 value 含 NaN/Infinity")
            continue
        value = str(entry.get("value") or "").strip()
        status = str(entry.get("status") or "").strip()
        if field_type not in FIELD_TYPES:
            problems.append(f"{sample_id}：fields[{index}] 的 type={field_type!r} 不在字段字典内")
            continue
        if status and status not in FIELD_STATUSES:
            problems.append(f"{sample_id}：fields[{index}] 的 status={status!r} 不在 {sorted(FIELD_STATUSES)}")
            continue
        if status in {"absent", "not_applicable"} and value:
            problems.append(f"{sample_id}：{field_type} 标了 {status} 又给了值 {value!r}")
            continue
        if not status and not value:
            problems.append(f"{sample_id}：{field_type} 既没有 value 也没有 status")
            continue
        if status == "ocr_miss" and not value:
            problems.append(f"{sample_id}：{field_type} 标了 ocr_miss 但没给真值")
            continue
        fields.append({"type": field_type, "value": value, "status": status})

    # 五个基础字段都是单值字段：同一张图出现两个同类型真值，评分分母会算不清。
    seen_types: set[str] = set()
    for field in fields:
        if field["type"] in seen_types:
            problems.append(f"{sample_id}：{field['type']} 出现多次，单值字段每图只能有一条真值")
        seen_types.add(field["type"])
    return fields, problems


def _normalize_box(
    raw: Any,
    sample_id: str,
    index: int,
    *,
    box_space: str,
) -> tuple[list[float] | None, list[str]]:
    """校验证据框。约定 [left, top, right, bottom]，与 Cadsy 标注一致。"""

    if raw is None:
        return None, []
    if not isinstance(raw, (list, tuple)) or len(raw) != 4:
        return None, [f"{sample_id}：engineering_items[{index}] 的 box 必须是 4 个数"]
    if any(isinstance(value, bool) for value in raw):
        return None, [f"{sample_id}：engineering_items[{index}] 的 box 不能是布尔值"]
    try:
        left, top, right, bottom = (float(value) for value in raw)
    except (TypeError, ValueError):
        return None, [f"{sample_id}：engineering_items[{index}] 的 box 含非数值"]
    if not all(math.isfinite(value) for value in (left, top, right, bottom)):
        return None, [f"{sample_id}：engineering_items[{index}] 的 box 含 NaN/Infinity"]
    if right <= left or bottom <= top:
        return None, [
            f"{sample_id}：engineering_items[{index}] 的 box 必须是 left<right、top<bottom"
        ]

    problems: list[str] = []
    if box_space == "normalized" and not all(
        0.0 <= value <= 1.0 for value in (left, top, right, bottom)
    ):
        problems.append(
            f"{sample_id}：engineering_items[{index}] 归一化 box 超出 0—1：{raw!r}"
        )
    return [left, top, right, bottom], problems


def _non_finite_paths(value: Any, prefix: str = "") -> list[str]:
    """找出结构化值里的 NaN/Infinity 路径。

    NaN 与 Infinity 能通过 JSON 解析进入封存件（Python 的 json 默认接受
    NaN/Infinity），写到评分报告时会抛未捕获异常。它们也永远比不出大小，
    属于必须拒绝的输入，不能带着进封存件。
    """

    if isinstance(value, bool):
        return []
    if isinstance(value, (int, float)):
        return [prefix] if not math.isfinite(float(value)) else []
    if isinstance(value, Mapping):
        found: list[str] = []
        for key, item in value.items():
            found.extend(_non_finite_paths(item, f"{prefix}.{key}" if prefix else str(key)))
        return found
    if isinstance(value, (list, tuple)):
        found = []
        for index, item in enumerate(value):
            found.extend(_non_finite_paths(item, f"{prefix}[{index}]"))
        return found
    return []


def _boolean_paths(value: Any, prefix: str = "") -> list[str]:
    """找出结构化值里的布尔值路径。

    Python 里 bool 是 int 的子类，`True == 1`。真值把 `quantity` 写成 `true`
    时，它会变成数量 1，与预测的 `quantity: 1` 兼容——真值里的布尔笔误会
    静默变成合法数值。数值字段上出现布尔值一律是输入错误。
    """

    if isinstance(value, bool):
        return [prefix]
    if isinstance(value, Mapping):
        found: list[str] = []
        for key, item in value.items():
            found.extend(_boolean_paths(item, f"{prefix}.{key}" if prefix else str(key)))
        return found
    if isinstance(value, (list, tuple)):
        found = []
        for index, item in enumerate(value):
            found.extend(_boolean_paths(item, f"{prefix}[{index}]"))
        return found
    return []


def _normalize_items(
    raw: Any,
    sample_id: str,
    *,
    box_space: str = "pixel",
    image_width: int | None = None,
    image_height: int | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    problems: list[str] = []
    items: list[dict[str, Any]] = []
    if raw is None:
        return items, problems
    if not isinstance(raw, list):
        return items, [f"{sample_id}：engineering_items 必须是列表"]

    if box_space == "pixel" and (image_width is None or image_height is None):
        if any(isinstance(entry, dict) and entry.get("box") is not None for entry in raw):
            problems.append(
                f"{sample_id}：box_space=pixel 时必须给 image_width/image_height，"
                "否则证据框无法换算到同一坐标空间"
            )

    for index, entry in enumerate(raw):
        if not isinstance(entry, dict):
            problems.append(f"{sample_id}：engineering_items[{index}] 不是对象")
            continue
        raw_text = entry.get("raw_text")
        item_type = str(entry.get("type") or entry.get("hint") or "").strip()
        if not str(raw_text or "").strip():
            problems.append(f"{sample_id}：engineering_items[{index}] 缺少 raw_text")
            continue
        if not item_type:
            problems.append(f"{sample_id}：engineering_items[{index}] 缺少 type")
            continue
        region = str(entry.get("region") or "").strip()
        if region and region not in ITEM_REGIONS:
            problems.append(
                f"{sample_id}：engineering_items[{index}] 的 region={region!r} "
                f"不在 {ITEM_REGIONS}"
            )
            region = ""
        box, box_problems = _normalize_box(
            entry.get("box"),
            sample_id,
            index,
            box_space=box_space,
        )
        problems.extend(box_problems)
        if (
            box is not None
            and box_space == "pixel"
            and image_width is not None
            and image_height is not None
            and (box[0] < 0 or box[1] < 0 or box[2] > image_width or box[3] > image_height)
        ):
            problems.append(
                f"{sample_id}：engineering_items[{index}] 的像素框超出画布 "
                f"{image_width}×{image_height}：{box}"
            )
        item: dict[str, Any] = {
            "type": item_type,
            "raw_text": str(raw_text).strip(),
            "region": region or None,
            "quantity": entry.get("quantity"),
            "tolerance": entry.get("tolerance"),
            "thread": entry.get("thread"),
            "fit_code": entry.get("fit_code"),
            "value": entry.get("value"),
            "unit": entry.get("unit"),
            "box": box,
        }
        # 结构化字段里的 NaN/Infinity 必须拒绝：它们能通过 JSON 解析进来，
        # 写进报告时会抛未捕获异常，而且永远比不出大小。
        # 布尔值同样要拒绝：Python 里 bool 是 int 的子类，True == 1，
        # 真值把 quantity 写成 true 会变成数量 1，与预测的 quantity: 1 兼容。
        for key in ("quantity", "value", "tolerance", "thread", "fit_code", "unit"):
            bad = _non_finite_paths(item[key], key)
            if bad:
                problems.append(
                    f"{sample_id}：engineering_items[{index}] 的 {key} 含 NaN/Infinity"
                )
            booleans = _boolean_paths(item[key], key)
            if booleans:
                problems.append(
                    f"{sample_id}：engineering_items[{index}] 的 {key} 含布尔值"
                    f"（{'、'.join(booleans)}），数值字段不能写 true/false"
                )
        items.append(item)
    return items, problems



def _normalize_group(value: Any) -> str:
    """分组键必须归一，否则大小写/分隔符差异会让同组检查空转。

    分隔符差异（`/`、`_`、`-`、空格）常常只是写法不同，指向同一个零件家族；
    全角字符也要折成半角，否则同一组会因输入法差异被拆成两组。
    归一后仍不同名的分组，按设计放行——宁可漏拦，也不能把无关的图误判成同组。
    """

    text = str(value or "")
    # 全角 → 半角（含全角空格与全角字母）
    text = "".join(
        chr(ord(char) - 0xFEE0) if 0xFF01 <= ord(char) <= 0xFF5E else char
        for char in text
    )
    text = text.replace("\u3000", " ")
    # 分隔符统一成一种，其余压成单空格
    for separator in ("/", "\\", "_", "-", "–", "—", ".", ":"):
        text = text.replace(separator, " ")
    return " ".join(text.split()).casefold()


def _normalize_sample(entry: Any, index: int) -> tuple[dict[str, Any], list[str]]:
    if not isinstance(entry, dict):
        return {}, [f"第 {index} 行不是对象"]

    problems: list[str] = []
    sample_id = str(entry.get("sample_id") or "").strip()
    if not sample_id:
        sample_id = f"第{index}行"
        problems.append(f"{sample_id}：缺少 sample_id")

    image = str(entry.get("image") or "").strip()
    if not image:
        problems.append(f"{sample_id}：缺少 image")
    elif not _safe_relative(image):
        problems.append(f"{sample_id}：image 必须是相对路径且不含 ..，实际 {image!r}")

    split = str(entry.get("split") or "").strip()
    if split not in SPLITS:
        problems.append(f"{sample_id}：split={split!r} 不在 {SPLITS}")

    group = _normalize_group(entry.get("group"))
    if not group:
        problems.append(f"{sample_id}：缺少 group（同模板/同源零件必须同组，否则会泄漏）")

    license_name = str(entry.get("license") or "").strip()
    if license_name.casefold() in UNVERIFIED_LICENSES:
        problems.append(f"{sample_id}：许可未核实（{license_name or '空'}），拒绝封存")

    kind = str(entry.get("kind") or "").strip()
    if kind not in KINDS:
        problems.append(f"{sample_id}：kind={kind!r} 不在 {KINDS}")

    label_version = entry.get("label_version")
    if not isinstance(label_version, int) or isinstance(label_version, bool) or label_version < 1:
        problems.append(f"{sample_id}：label_version 必须是 ≥1 的整数")

    raw_distinct = entry.get("distinct_from")
    if raw_distinct is None:
        distinct_from: list[str] = []
    elif not isinstance(raw_distinct, list):
        problems.append(f"{sample_id}：distinct_from 必须是样本 ID 列表")
        distinct_from = []
    else:
        distinct_from = sorted({str(item).strip() for item in raw_distinct if str(item).strip()})
        if sample_id in distinct_from:
            problems.append(f"{sample_id}：distinct_from 不能引用自己")
            distinct_from = [item for item in distinct_from if item != sample_id]

    box_space = str(entry.get("box_space") or "pixel").strip().lower()
    if box_space not in BOX_SPACES:
        problems.append(f"{sample_id}：box_space={box_space!r} 不在 {BOX_SPACES}")

    region_basis = str(entry.get("region_basis") or REGION_BASIS_IMAGE).strip().lower()
    if region_basis not in REGION_BASIS_VALUES:
        problems.append(
            f"{sample_id}：region_basis={region_basis!r} 不在 {REGION_BASIS_VALUES}"
        )
        region_basis = REGION_BASIS_IMAGE

    image_width = entry.get("image_width")
    image_height = entry.get("image_height")
    for name, value in (("image_width", image_width), ("image_height", image_height)):
        if value is None:
            continue
        if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
            problems.append(f"{sample_id}：{name} 必须是正整数，实际 {value!r}")
            image_width = image_height = None
            break

    fields, field_problems = _normalize_fields(entry.get("fields"), sample_id)
    items, item_problems = _normalize_items(
        entry.get("engineering_items"),
        sample_id,
        box_space=box_space,
        image_width=image_width if isinstance(image_width, int) else None,
        image_height=image_height if isinstance(image_height, int) else None,
    )
    problems.extend(field_problems)
    problems.extend(item_problems)

    sample = {
        "sample_id": sample_id,
        "image": image,
        "split": split,
        "group": group,
        "source": str(entry.get("source") or "").strip(),
        "license": license_name,
        "kind": kind,
        "label_version": label_version if isinstance(label_version, int) else None,
        "template": str(entry.get("template") or "").strip(),
        "part_family": str(entry.get("part_family") or "").strip(),
        "clarity": str(entry.get("clarity") or "").strip(),
        "sensitive": bool(entry.get("sensitive", False)),
        # 人工确认「与这些样本不是同一张图」后，可跳过感知近重复拦截；决定写进封存件备查。
        "distinct_from": distinct_from,
        "box_space": box_space,
        "region_basis": region_basis,
        "image_width": image_width if isinstance(image_width, int) else None,
        "image_height": image_height if isinstance(image_height, int) else None,
        "fields": fields,
        "engineering_items": items,
    }
    return sample, problems


def assign_splits(
    entries: list[dict[str, Any]],
    ratios: tuple[int, int, int] = (45, 15, 30),
    seed: str = "drawmind",
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """按 group 切分 dev/validation/test，保证同组样本不跨 split。

    以「组」为最小单位、按剩余目标缺口分配，因此不会为了凑比例把同一模板的
    裁剪/增强样本拆到两边。组顺序由 (组大小, 组名的稳定哈希) 决定，同一输入
    与同一 seed 永远得到同一结果，便于复现。

    分配是计划而非真理：比例只能尽量贴近，组粒度大时会偏离，报告里给出实际计数。
    """

    if len(ratios) != len(SPLITS):
        raise SealError([f"ratios 必须给出 {len(SPLITS)} 个值（{SPLITS}）"])
    if any(value < 0 for value in ratios) or sum(ratios) <= 0:
        raise SealError(["ratios 必须是非负数且总和大于 0"])
    if not entries:
        raise SealError(["没有样本可分配"])

    groups: dict[str, list[int]] = {}
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            raise SealError([f"第 {index + 1} 行不是对象"])
        # 必须用归一后的 group 分组：build 阶段用的是归一 group，
        # 这里用原始 group 切分会让「Template-A」与「template-a」被当成两组，
        # 同组样本因此可能跨 split 分布——防泄漏在这条路径上是空转的。
        group = _normalize_group(entry.get("group"))
        if not group:
            raise SealError([f"第 {index + 1} 行缺少 group，无法按组切分"])
        groups.setdefault(group, []).append(index)

    total = len(entries)
    total_ratio = sum(ratios)
    targets = [total * value / total_ratio for value in ratios]
    assigned = [0 for _ in SPLITS]

    def order_key(group: str) -> tuple[int, str]:
        digest = hashlib.sha256(f"{seed}:{group}".encode("utf-8")).hexdigest()
        return (-len(groups[group]), digest)

    result = [dict(entry) for entry in entries]
    for group in sorted(groups, key=order_key):
        members = groups[group]
        deficits = [targets[index] - assigned[index] for index in range(len(SPLITS))]
        choice = max(range(len(SPLITS)), key=lambda index: (deficits[index], -index))
        for index in members:
            result[index]["split"] = SPLITS[choice]
        assigned[choice] += len(members)

    stats = {
        "counts": {SPLITS[index]: assigned[index] for index in range(len(SPLITS))},
        "groups": len(groups),
        "seed": seed,
        "empty_splits": [SPLITS[index] for index in range(len(SPLITS)) if assigned[index] == 0],
    }
    return result, stats


def read_dataset(path: Path) -> list[Any]:
    entries: list[Any] = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            entries.append(json.loads(line))
        except json.JSONDecodeError as error:
            raise SealError([f"{path} 第 {number} 行不是合法 JSON：{error}"]) from error
    return entries


def build_seal(
    root: Path,
    dataset_path: Path,
    name: str,
    *,
    require_test: bool = False,
) -> dict[str, Any]:
    """读取数据集并生成封存件；任何结构问题一次性抛 SealError。"""

    root = Path(root)
    dataset_path = Path(dataset_path)
    if not dataset_path.is_file():
        raise SealError([f"数据集清单不存在：{dataset_path}"])
    if not root.is_dir():
        raise SealError([f"数据根目录不存在：{root}"])

    entries = read_dataset(dataset_path)
    if not entries:
        raise SealError(["数据集清单为空"])

    samples: list[dict[str, Any]] = []
    problems: list[str] = []
    for index, entry in enumerate(entries, start=1):
        sample, sample_problems = _normalize_sample(entry, index)
        samples.append(sample)
        problems.extend(sample_problems)

    # 同一批样本之间的交叉检查：重复 ID、分组跨 split、图片内容重复、合成/真实混用。
    seen_ids: set[str] = set()
    group_splits: dict[str, set[str]] = {}
    image_owners: dict[str, str] = {}
    pixel_owners: dict[str, str] = {}
    perceptual_by_sample: dict[str, dict[str, Any]] = {}
    files: list[dict[str, Any]] = []

    for sample in samples:
        sample_id = sample["sample_id"]
        if sample_id in seen_ids:
            problems.append(f"{sample_id}：sample_id 重复")
        seen_ids.add(sample_id)
        group = sample["group"]
        if group:
            group_splits.setdefault(group, set()).add(sample["split"])

        image = sample["image"]
        if not image or not _safe_relative(image):
            continue
        image_path = root / image
        if not image_path.is_file():
            problems.append(f"{sample_id}：图片不存在 {image}")
            continue
        size = image_path.stat().st_size
        if size == 0:
            problems.append(f"{sample_id}：图片是 0 字节 {image}")
            continue
        digest = _sha256_file(image_path)
        owner = image_owners.get(digest)
        if owner is not None:
            problems.append(
                f"{sample_id}：图片内容与 {owner} 完全相同（同一图片重复计入会放大指标）"
            )
            continue
        image_owners[digest] = sample_id

        try:
            with Image.open(image_path) as image_file:
                actual_width, actual_height = image_file.size
                try:
                    orientation = int(image_file.getexif().get(274, 1) or 1)
                except (TypeError, ValueError):
                    orientation = 1
                pixel_digest = hashlib.sha256(
                    image_file.convert("RGB").tobytes()
                ).hexdigest()
                fingerprint = _perceptual(image_file)
        except Exception as error:  # noqa: BLE001 - 任何解码失败都不能进入评测
            problems.append(f"{sample_id}：图片无法解码 {image}：{error}")
            continue
        has_boxes = any(
            item.get("box") is not None for item in sample.get("engineering_items") or []
        )
        if orientation != 1 and has_boxes:
            problems.append(
                f"{sample_id}：图片带 EXIF 方向标记（Orientation={orientation}），"
                "证据框是按显示方向还是原始像素画的无法判定；"
                "请按显示方向重新导出并移除方向标记后再封存"
            )
        declared = (sample.get("image_width"), sample.get("image_height"))
        if declared[0] is not None and declared != (actual_width, actual_height):
            problems.append(
                f"{sample_id}：声明的图片尺寸 {declared[0]}×{declared[1]} 与真实 "
                f"{actual_width}×{actual_height} 不一致，证据框比例会整体错位"
            )
        pixel_owner = pixel_owners.get(pixel_digest)
        if pixel_owner is not None:
            problems.append(
                f"{sample_id}：像素内容与 {pixel_owner} 相同（仅编码/元数据不同），"
                "同一张图不能重复计入"
            )
        else:
            pixel_owners[pixel_digest] = sample_id
        files.append(
            {
                "sample_id": sample_id,
                "image": image,
                "sha256": digest,
                "pixel_sha256": pixel_digest,
                "width": actual_width,
                "height": actual_height,
                "orientation": orientation,
                "perceptual": perceptual_record(fingerprint),
                "bytes": size,
            }
        )
        perceptual_by_sample[sample_id] = fingerprint

    for group, splits in sorted(group_splits.items()):
        if len(splits) > 1:
            problems.append(
                f"分组 {group} 同时出现在 {sorted(splits)}：同组样本必须留在同一 split，否则测试集被泄漏"
            )

    # 感知近重复：字节摘要与像素摘要都挡不住缩放、换编码、调亮度、裁切。
    # 同组变体是允许的（T08 要求它们同组），只有跨 group 才构成泄漏。
    sample_by_id = {sample["sample_id"]: sample for sample in samples}
    known_ids = set(sample_by_id)
    for sample in samples:
        unknown = [item for item in sample["distinct_from"] if item not in known_ids]
        if unknown:
            problems.append(
                f"{sample['sample_id']}：distinct_from 引用了不存在的样本 {unknown}"
            )

    perceptual_ids = sorted(perceptual_by_sample)
    for position, first_id in enumerate(perceptual_ids):
        first_sample = sample_by_id[first_id]
        for second_id in perceptual_ids[position + 1 :]:
            second_sample = sample_by_id[second_id]
            if first_sample["group"] == second_sample["group"]:
                continue
            if (
                second_id in first_sample["distinct_from"]
                or first_id in second_sample["distinct_from"]
            ):
                continue
            score, label = perceptual_similarity(
                perceptual_by_sample[first_id], perceptual_by_sample[second_id]
            )
            if score >= NEAR_DUPLICATE_SIMILARITY:
                problems.append(
                    f"{first_id} 与 {second_id}：指纹相似度 {score:.3f}/1（{label}），"
                    "疑似同一张图的缩放/裁切/增强变体，但分组 "
                    f"{first_sample['group']!r} 与 {second_sample['group']!r} 不同；"
                    "同源变体必须同组，否则测试集会被近重复样本污染。"
                    "若人工确认不是同一张图，请在样本里用 distinct_from 声明。"
                )

    kinds = {sample["kind"] for sample in samples if sample["kind"]}
    if len(kinds) > 1:
        problems.append(f"同一封存集混用 {sorted(kinds)}：合成与真实必须各自成集")

    splits_present = sorted({sample["split"] for sample in samples if sample["split"] in SPLITS})
    if require_test and "test" not in splits_present:
        problems.append("要求包含 test split，但当前封存集没有 test 样本")

    if problems:
        raise SealError(problems)

    counts = {
        "total": len(samples),
        "by_split": {split: sum(1 for s in samples if s["split"] == split) for split in splits_present},
        "by_kind": {kind: sum(1 for s in samples if s["kind"] == kind) for kind in sorted(kinds)},
        "by_source": _count_by(samples, "source"),
        "by_license": _count_by(samples, "license"),
    }
    groups_by_split = {
        split: len({s["group"] for s in samples if s["split"] == split})
        for split in splits_present
    }

    seal: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "name": name,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "base_dir": str(root.resolve()),
        "dataset": str(dataset_path),
        "counts": counts,
        "splits": splits_present,
        "groups": {"total": len(group_splits), "by_split": groups_by_split},
        "files": sorted(files, key=lambda entry: entry["sample_id"]),
        "samples": sorted(samples, key=lambda entry: entry["sample_id"]),
    }
    seal["digest"] = _digest(seal)
    return seal


def _count_by(samples: list[dict[str, Any]], key: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for sample in samples:
        value = sample.get(key) or "未填写"
        counts[value] = counts.get(value, 0) + 1
    return dict(sorted(counts.items()))


def write_seal(seal: dict[str, Any], path: Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(seal, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    return path


def load_seal(path: Path) -> dict[str, Any]:
    try:
        seal = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise SealError([f"无法读取封存件 {path}：{error}"]) from error
    if not isinstance(seal, dict) or seal.get("schema_version") != SCHEMA_VERSION:
        raise SealError([f"{path} 不是 {SCHEMA_VERSION} 封存件"])
    return seal


def verify_seal(seal: dict[str, Any], root: Path | None = None) -> list[str]:
    """先校验结构，再校验摘要与图片；返回问题列表，空表示通过。"""

    problems: list[str] = []
    required = (
        "schema_version",
        "name",
        "created_at",
        "base_dir",
        "dataset",
        "counts",
        "splits",
        "groups",
        "files",
        "samples",
        "digest",
    )
    missing = [key for key in required if key not in seal]
    if missing:
        problems.append(f"封存件缺少字段：{missing}")
    if not isinstance(seal.get("files"), list) or not isinstance(seal.get("samples"), list):
        return problems + ["封存件的 files/samples 必须是列表"]

    files = seal.get("files") or []
    samples = seal.get("samples") or []
    counts = seal.get("counts") or {}
    if counts.get("total") != len(samples) or len(files) != len(samples):
        problems.append(
            f"封存件计数不一致：counts.total={counts.get('total')}，"
            f"samples={len(samples)}，files={len(files)}"
        )

    sample_ids = [str(sample.get("sample_id")) for sample in samples]
    file_ids = [str(entry.get("sample_id")) for entry in files]
    if len(set(sample_ids)) != len(sample_ids):
        problems.append("封存件里 sample_id 重复")
    if set(sample_ids) != set(file_ids):
        problems.append("封存件的 samples 与 files 样本集合不一致")

    sample_by_image = {str(sample.get("image")): sample for sample in samples}
    for entry in files:
        if not entry.get("sha256") or len(str(entry["sha256"])) != 64:
            problems.append(f"{entry.get('sample_id')}：files 里的 sha256 缺失或格式错误")
        image = str(entry.get("image") or "")
        sample = sample_by_image.get(image)
        if sample is None:
            problems.append(f"{entry.get('sample_id')}：files 里的图片 {image!r} 不在 samples 中")
            continue
        declared = (sample.get("image_width"), sample.get("image_height"))
        actual = (entry.get("width"), entry.get("height"))
        if None not in declared and None not in actual and declared != actual:
            problems.append(
                f"{entry.get('sample_id')}：样本声明尺寸 {declared} 与 files 记录 {actual} 不一致"
            )
        orientation = entry.get("orientation")
        if orientation is not None and orientation not in range(1, 9):
            problems.append(
                f"{entry.get('sample_id')}：files 里的 EXIF 方向 {orientation!r} 不在 1—8"
            )
        perceptual = entry.get("perceptual")
        if perceptual is not None:
            if not isinstance(perceptual, dict) or perceptual.get("version") != PERCEPTUAL_VERSION:
                problems.append(
                    f"{entry.get('sample_id')}：感知指纹版本不是 {PERCEPTUAL_VERSION}"
                )
            else:
                packed = perceptual.get("full")
                # 空串表示这张图没有可比的结构（纯白等），允许存在；
                # 非空时必须是 64 位十六进制的 sha256。
                if not isinstance(packed, str):
                    problems.append(f"{entry.get('sample_id')}：感知指纹不是字符串")
                elif packed and (
                    len(packed) != 64
                    or any(character not in "0123456789abcdef" for character in packed)
                ):
                    problems.append(
                        f"{entry.get('sample_id')}：全图感知指纹不是 64 位十六进制"
                    )

    splits = sorted({str(sample.get("split")) for sample in samples if sample.get("split")})
    if sorted(str(item) for item in (seal.get("splits") or [])) != splits:
        problems.append(f"封存件 splits={seal.get('splits')} 与样本实际 {splits} 不一致")

    payload = {key: value for key, value in seal.items() if key != "digest"}
    if _digest(payload) != seal.get("digest"):
        problems.append("封存摘要不匹配：封存件内容被改动过")

    base = Path(root) if root is not None else Path(str(seal.get("base_dir") or ""))
    for entry in files:
        image = entry.get("image")
        if not image or not _safe_relative(str(image)):
            problems.append(f"{entry.get('sample_id')}：封存件里的 image 路径非法 {image!r}")
            continue
        image_path = base / str(image)
        if not image_path.is_file():
            problems.append(f"{entry.get('sample_id')}：图片缺失 {image}")
            continue
        if _sha256_file(image_path) != entry.get("sha256"):
            problems.append(f"{entry.get('sample_id')}：图片内容与封存摘要不一致 {image}")
            continue
        if entry.get("width") and entry.get("height"):
            try:
                with Image.open(image_path) as image_file:
                    if image_file.size != (entry["width"], entry["height"]):
                        problems.append(
                            f"{entry.get('sample_id')}：图片实际尺寸 {image_file.size} "
                            f"与封存记录 {(entry['width'], entry['height'])} 不一致"
                        )
            except Exception as error:  # noqa: BLE001
                problems.append(f"{entry.get('sample_id')}：图片无法解码 {image}：{error}")
    return problems
