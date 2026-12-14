"""独立评分（T14）。

口径固定为 `docs/annotation.md` 第 5 节与 `docs/evaluation.md`：

- 预测与真值按「类型 + 规范化值」一一匹配；未匹配预测为 FP，漏检真值为 FN，
  重复预测不重复计 TP；
- 只统一空白与约定符号（直径符号、数字间乘号、全角半角），不接受“看起来接近”的数值；
- 数量、公差、精度代号任一不同，`raw_text` 就不同，按整条错误计（真值 FN + 预测 FP）；
- 字段按「有真值的图纸」做分母；真值标 `absent`/`not_applicable` 的不进分母，
  `uncertain` 单列计数、不参与指标；
- 零分母记 `null`（不适用）并保留计数，不用空样本抬高宏平均；
- 没有预测的样本按端到端失败处理：真值全部计 FN，并单列覆盖数。

评分只读封存件：真值改动、图片被换都会在评分前被发现，避免“边评边改”。
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Mapping

from services.dataset_seal import load_seal, verify_seal
from services.textnorm import normalize_line

REPORT_SCHEMA = "evaluation-report/1"

# 只有「无法判定」两边都不计。absent / not_applicable 表示图上确实没有该字段，
# 此时预测出该字段就是 FP，不能放过去。
EXCLUDED_FROM_METRIC = frozenset({"uncertain"})
# 没有可计分真值的状态（uncertain 另算“两边都不计”）。
NO_TRUTH_STATUSES = frozenset({"absent", "not_applicable", "uncertain"})


class ScoringError(Exception):
    """评分输入不合法：一次性列出全部问题。"""

    def __init__(self, problems: Iterable[str]):
        self.problems = list(problems)
        super().__init__(f"评分失败（{len(self.problems)} 项）：\n" + "\n".join(self.problems))


def normalize_value(value: Any) -> str:
    """与产品同一套契约归一：直径符号、数字间乘号、全半角与空白。

    小数逗号（ISO 图纸常用 `22,5`）在**比对时**归一为小数点：
    `raw_text` 保留图上原样，但真值写逗号、预测写点时不能因此判成两条不同条目。
    """

    text = normalize_line(str(value if value is not None else ""))
    return re.sub(r"(?<=\d),(?=\d{1,2}(?!\d))", ".", text)


def _field_key(field: Mapping[str, Any]) -> tuple[str, str]:
    return (str(field.get("type") or ""), normalize_value(field.get("value")))


def _item_text(item: Mapping[str, Any]) -> str:
    """条目的规范化原文：缺 raw_text 时退回结构化表达。"""

    text = item.get("raw_text")
    if not str(text or "").strip():
        # 真值或预测缺 raw_text 时退回到结构化表达，避免把两条不同条目都算成空串。
        text = " ".join(
            str(part)
            for part in (
                item.get("value_text") or item.get("value"),
                item.get("quantity"),
                item.get("fit_code"),
            )
            if part not in (None, "")
        )
    return normalize_value(text)


def _item_key(item: Mapping[str, Any]) -> tuple[str, str]:
    return (_item_family(item), _item_text(item))


# 真值与预测的类型词表不同：真值按「标注语义」给（unclassified/tolerance/radius…），
# 预测按「解析产物」给（linear/diameter/thread…）。同一个工程条目在两边会落在不同词表上，
# 直接按 type 相等分组会把「文本一字不差」的条目判成不匹配——评测数字会直接归零。
#
# 这里把两边都折到「语义族」再比对：
#   dimension 尺寸类（线性/直径/半径/角度/倒角）
#   tolerance 公差类、thread 螺纹类、roughness 粗糙度类、fit_code 配合代号、gdt 形位公差
#   any 未分类（真值侧的兜底 hint）——通配族，与任何族都可匹配
#
# 折族不是丢掉类型：不同族的条目仍然互不匹配，跨类型换框的保护能力保留。
# 未分类之所以是通配而不是 dimension：它表示「标注时没判定类型」，
# 不能反过来断言这条是尺寸——否则螺纹真值会被尺寸预测冒领。
ITEM_TYPE_FAMILIES: dict[str, str] = {
    # 真值侧词表（标注语义）
    "unclassified": "any",
    "unknown": "any",
    "dimension": "dimension",
    "callout": "dimension",
    "linear": "dimension",
    "diameter": "dimension",
    "radius": "dimension",
    "angle": "dimension",
    "chamfer": "dimension",
    "thickness": "dimension",
    "tolerance": "tolerance",
    "deviation": "tolerance",
    "symmetric": "tolerance",
    "thread": "thread",
    "pipe_thread": "thread",
    "roughness": "roughness",
    "fit_code": "fit_code",
    "gdt": "gdt",
}

# 通配族：与任何族都能匹配，用于「未分类」的真值条目。
ANY_FAMILY = "any"


def _item_family(item: Mapping[str, Any]) -> str:
    """把条目类型折到语义族；未知类型保留原值，不静默并入尺寸类。"""

    raw_type = str(item.get("type") or item.get("hint") or "unknown").strip()
    return ITEM_TYPE_FAMILIES.get(raw_type.lower(), raw_type.lower() or "unknown")


def _report_type(item: Mapping[str, Any]) -> str:
    """逐类报告用的类型名：保留原始 type，不折族，便于定位是哪一类出错。"""

    return str(item.get("type") or item.get("hint") or "unknown").strip() or "unknown"


def _item_region(item: Mapping[str, Any]) -> str:
    """条目所在版面区域；没标注或不认识的值进「未标注」，不猜位置。"""

    region = str(item.get("region") or "").strip()
    return region if region in ITEM_REGIONS else REGION_UNLABELED


def _counts(truth: Counter, predicted: Counter) -> tuple[int, int, int]:
    """多集匹配：重复预测只抵一次，多出来的算 FP。"""

    tp = sum(min(count, predicted.get(key, 0)) for key, count in truth.items())
    fp = sum(max(0, count - truth.get(key, 0)) for key, count in predicted.items())
    fn = sum(max(0, count - predicted.get(key, 0)) for key, count in truth.items())
    return tp, fp, fn


# 条目除了 raw_text，还带结构化解析结果。原文抄对、但数量/公差/螺纹解析错的预测
# 不能算 TP——否则“识别正确”会被解析错误污染。真值提出结构化要求时，预测必须给出
# 且给对；漏字段同样按整条错误处理。预测多出的键不判错（真值可能没标这部分）。
STRUCTURED_ITEM_KEYS = ("quantity", "value", "tolerance", "thread", "fit_code", "unit")


def _canonical_value(value: Any) -> Any:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return round(float(value), 8)
    if isinstance(value, Mapping):
        return tuple(sorted((str(key), _canonical_value(item)) for key, item in value.items()))
    if isinstance(value, (list, tuple)):
        return tuple(_canonical_value(item) for item in value)
    text = normalize_value(value)
    try:
        return round(float(text), 8)
    except ValueError:
        return text


def _values_compatible(first: Any, second: Any) -> bool:
    """比较真值与预测的结构化值：预测必须满足真值提出的要求。

    嵌套字典按**真值的键**逐项检查，而不是只比双方共有的键：
    只比共有键会把「真值要求 6H、预测没给」当成一致——契约 §6 明确
    「精度代号任一错误即整条错误」，漏字段同样是错。
    预测多出的键不判错：真值可能没标这部分。

    布尔与数字必须区分：Python 里 bool 是 int 的子类，`True == 1`。
    不显式区分的话，真值把数量写成 true 会与预测的数量 1 判成一致，
    真值里的布尔笔误会静默变成合法数值。
    """

    if isinstance(first, bool) != isinstance(second, bool):
        return False
    if isinstance(first, Mapping) and isinstance(second, Mapping):
        for key, truth_value in first.items():
            if truth_value in (None, ""):
                continue
            if key not in second:
                return False
            if not _values_compatible(truth_value, second[key]):
                return False
        return True
    return _canonical_value(first) == _canonical_value(second)


def _item_conflict(truth: Mapping[str, Any], pred: Mapping[str, Any]) -> bool:
    """真值提出结构化要求时，预测必须给出且给对。

    契约把 `value`/`tolerance`/`thread` 等定为「规范化比较字段」：真值要求了，
    预测没给就不能算 TP——否则漏解析字段会被当成识别正确，指标被悄悄抬高。
    预测多出的键不判错（真值可能没标这部分）。

    区分两种「预测没给」：
    - 预测**含该键但值为空**：说明这次解析明确没解析出来，按整条错误处理；
    - 预测**完全不含该键**：该字段不参与本次比对，保留「只交 raw_text 的
      简化预测也能评分」的兼容约定。
    用 `key in pred` 区分，不能靠值为 None 判断——两种情况的 get() 结果相同。

    注意：`_values_compatible` 内部是「按真值的键逐项检查」，外层若把缺失的
    键整体跳过，那段逐项检查对嵌套缺失键（如真值要求 6H、预测给了 thread
    但没有 tolerance_class）就永远不会生效。
    """

    for key in STRUCTURED_ITEM_KEYS:
        truth_value = truth.get(key)
        if truth_value in (None, ""):
            # 真值没提要求，预测给什么都不算错。
            continue
        if key not in pred:
            # 预测未提交该字段，不参与本次比对。
            continue
        pred_value = pred.get(key)
        if pred_value in (None, ""):
            # 真值提了要求，预测提交了但值为空：漏解析，按整条错误处理。
            return True
        if not _values_compatible(truth_value, pred_value):
            return True
    return False


def _max_matching(edges: list[tuple[int, int]], left_size: int) -> list[tuple[int, int]]:
    """Kuhn 增广路：在兼容边上求最大基数匹配，保证重复条目不会少配。"""

    adjacency: dict[int, list[int]] = {}
    for left, right in sorted(set(edges)):
        adjacency.setdefault(left, []).append(right)
    matched_left: dict[int, int] = {}

    def augment(left: int, seen: set[int]) -> bool:
        for right in adjacency.get(left, []):
            if right in seen:
                continue
            seen.add(right)
            if right not in matched_left or augment(matched_left[right], seen):
                matched_left[right] = left
                return True
        return False

    for left in range(left_size):
        augment(left, set())
    return sorted((left, right) for right, left in matched_left.items())


def _match_items(
    truth_items: list[Mapping[str, Any]],
    pred_items: list[Mapping[str, Any]],
) -> list[tuple[int, int]]:
    """按「规范化原文」分组，组内按类型族与结构化字段做最大匹配。

    分组只用原文：两边的类型词表不同（真值按标注语义、预测按解析产物），
    按 type 分组会把文本一字不差的条目判成不匹配。类型族在组内作为兼容条件：
    不同族不能配对；真值侧的「未分类」是通配族，可与任一族配对。
    """

    truth_groups: dict[str, list[int]] = {}
    pred_groups: dict[str, list[int]] = {}
    for index, item in enumerate(truth_items):
        truth_groups.setdefault(_item_text(item), []).append(index)
    for index, item in enumerate(pred_items):
        pred_groups.setdefault(_item_text(item), []).append(index)

    pairs: list[tuple[int, int]] = []
    for key in sorted(set(truth_groups) & set(pred_groups)):
        truth_group = truth_groups[key]
        pred_group = pred_groups[key]
        edges = [
            (left, right)
            for left, truth_index in enumerate(truth_group)
            for right, pred_index in enumerate(pred_group)
            if _families_compatible(truth_items[truth_index], pred_items[pred_index])
            and not _item_conflict(truth_items[truth_index], pred_items[pred_index])
        ]
        for left, right in _max_matching(edges, len(truth_group)):
            pairs.append((truth_group[left], pred_group[right]))
    return sorted(pairs)


def _families_compatible(
    truth: Mapping[str, Any], pred: Mapping[str, Any]
) -> bool:
    """类型族是否允许配对：同族可以；真值侧的「未分类」通配。"""

    truth_family = _item_family(truth)
    pred_family = _item_family(pred)
    if ANY_FAMILY in (truth_family, pred_family):
        return True
    return truth_family == pred_family


def _ratio(numerator: int, denominator: int) -> float | None:
    return None if denominator == 0 else round(numerator / denominator, 4)


def _metrics(tp: int, fp: int, fn: int) -> dict[str, Any]:
    precision = _ratio(tp, tp + fp)
    recall = _ratio(tp, tp + fn)
    # F1 用 2TP/(2TP+FP+FN)：全漏检（TP=FP=0）与纯误报（TP=FN=0）都是 0 分，
    # 不能因为 P 或 R 的分母为零就把整类从宏平均里删掉。
    denominator = 2 * tp + fp + fn
    f1 = None if denominator == 0 else round(2 * tp / denominator, 4)
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": precision,
        "recall": recall,
        "f1": f1,
    }


def _add(total: dict[str, int], tp: int, fp: int, fn: int) -> None:
    total["tp"] += tp
    total["fp"] += fp
    total["fn"] += fn


# 证据定位：只有类型与文本都匹配上的条目才谈“位置对不对”，避免用定位指标
# 掩盖漏检。框约定 [left, top, right, bottom]，与封存件一致。
LOCALIZATION_THRESHOLD = 0.5
STRATA = ("template", "part_family", "clarity")
DIMENSION_LABELS = {"template": "模板", "part_family": "零件家族", "clarity": "清晰度"}
UNLABELED = "未标注"

# 区域级条目指标：按条目所在版面区域分桶。
# TP/FN 用真值的 region，FP 用预测的 region——预测区域不同不能改写「这条真值属于哪」，
# 否则错位的预测会把自己算进正确区域的成绩里。
ITEM_REGIONS = ("title_block", "technical_notes", "drawing_area")
REGION_UNLABELED = "未标注"
# 区域判定退化（缺原图尺寸、演示占位坐标）的样本整体进这个桶：
# 不能把退化区域当成真实区域去凑分母，但也不能让它们从总数里消失。
REGION_UNKNOWN_BASIS = "区域未判定"
REGION_BASIS_IMAGE = "image_canvas"
REGION_BASIS_VALUES = ("image_canvas", "keyword_only", "not_applicable")

# 预测来源标记：live=实时云识别，local=本地推理，replay=回放，demo=演示/固定响应。
# 这些分数含义不同，必须分别标明来源。
PREDICTION_MODES = ("live", "local", "replay", "demo")
PREDICTION_MODE_UNKNOWN = "未标记"
REGION_LABELS = {
    "title_block": "标题栏",
    "technical_notes": "技术要求区",
    "drawing_area": "视图区",
    REGION_UNLABELED: "未标注",
    REGION_UNKNOWN_BASIS: "区域未判定",
}


def _unit_box(
    box: Any,
    box_space: str,
    image_width: int | None,
    image_height: int | None,
) -> tuple[float, float, float, float] | None:
    """把框换算到 0—1 坐标；缺少换算信息时返回 None，不猜。"""

    if not isinstance(box, (list, tuple)) or len(box) != 4:
        return None
    try:
        left, top, right, bottom = (float(value) for value in box)
    except (TypeError, ValueError):
        return None
    if right <= left or bottom <= top:
        return None
    if box_space == "normalized":
        # 预测框允许轻微越界（OCR 框可能压到画布边缘），按可见区域裁剪后再算 IoU；
        # 真值框在封存时已严格校验，不会走到这里。
        left, top = max(0.0, left), max(0.0, top)
        right, bottom = min(1.0, right), min(1.0, bottom)
        if right <= left or bottom <= top:
            return None
        return left, top, right, bottom
    if not image_width or not image_height:
        return None
    left = min(1.0, max(0.0, left / image_width))
    top = min(1.0, max(0.0, top / image_height))
    right = min(1.0, max(0.0, right / image_width))
    bottom = min(1.0, max(0.0, bottom / image_height))
    if right <= left or bottom <= top:
        return None
    return left, top, right, bottom


def _iou(
    first: tuple[float, float, float, float],
    second: tuple[float, float, float, float],
) -> float:
    left = max(first[0], second[0])
    top = max(first[1], second[1])
    right = min(first[2], second[2])
    bottom = min(first[3], second[3])
    if right <= left or bottom <= top:
        return 0.0
    intersection = (right - left) * (bottom - top)
    first_area = (first[2] - first[0]) * (first[3] - first[1])
    second_area = (second[2] - second[0]) * (second[3] - second[1])
    union = first_area + second_area - intersection
    return 0.0 if union <= 0 else intersection / union


def _best_assignment(
    allowed: list[list[int]],
    good: set[tuple[int, int]],
    size: int,
) -> list[tuple[int, int]]:
    """在允许的边里挑一组配对：先让**配上的条目最多**，再让 **IoU 达标的最多**。

    只挑「达标数最多」的匹配会出问题：它可能占掉某个预测框，使另一条真值再也
    配不上（结构化不兼容），那条真值就被静默丢掉——定位分母变小、成功率虚高。
    所以覆盖数优先，达标数其次。

    组内条目一般只有个位数，用状态压缩 DP 求最优；同键条目超过 12 个时退回
    二分图最大匹配（覆盖数仍最优，达标数可能少算，方向是保守的）。
    """

    if size <= 12:
        from functools import lru_cache

        @lru_cache(maxsize=None)
        def solve(index: int, mask: int) -> tuple[int, int, tuple[tuple[int, int], ...]]:
            if index == size:
                return 0, 0, ()
            best = solve(index + 1, mask)  # 放弃这一条（覆盖不到时才会更优）
            for right in allowed[index]:
                if mask & (1 << right):
                    continue
                covered, good_count, rest = solve(index + 1, mask | (1 << right))
                candidate = (
                    covered + 1,
                    good_count + (1 if (index, right) in good else 0),
                    ((index, right),) + rest,
                )
                if candidate[:2] > best[:2]:
                    best = candidate
            return best

        return list(solve(0, 0)[2])

    matched_right: dict[int, int] = {}

    def augment(index: int, seen: set[int]) -> bool:
        for right in allowed[index]:
            if right in seen:
                continue
            seen.add(right)
            if right not in matched_right or augment(matched_right[right], seen):
                matched_right[right] = index
                return True
        return False

    for index in range(size):
        augment(index, set())
    return sorted((index, right) for right, index in matched_right.items())


def _localize(
    pairs: list[tuple[int, int]],
    truth_items: list[Mapping[str, Any]],
    pred_items: list[Mapping[str, Any]],
    *,
    truth_space: str,
    truth_size: tuple[int | None, int | None],
    pred_space: str,
    pred_size: tuple[int | None, int | None],
    threshold: float,
) -> tuple[dict[str, int], dict[str, dict[str, int]]]:
    """对**已经匹配上的条目**配框，只在同一匹配键内、且结构化兼容的条目之间比位置。

    两条文本都匹配、但框互换时，不能因为「同在一个配对集合里」互相顶替：
    分组键是规范化原文，组内还要求类型族与结构化字段兼容
    （数量/公差/螺纹…），否则 `4-Ø10` 数量 2 的框会被数量 4 的框冒领。

    组内按「覆盖优先、达标其次」求配对：每条已匹配的真值都必须有归属，
    有框的算 `evaluated`（`IoU ≥ 阈值` 另记 `located`），缺框的算 `untracked`，
    两者之和恒等于已匹配条目数——分母不会因为配不上而缩水。
    """

    stats = {"evaluated": 0, "located": 0, "untracked": 0}
    by_type: dict[str, dict[str, int]] = {}
    if not pairs:
        return stats, by_type

    groups: dict[str, tuple[list[int], list[int]]] = {}
    for truth_index, pred_index in pairs:
        truth_group, pred_group = groups.setdefault(
            _item_text(truth_items[truth_index]), ([], [])
        )
        truth_group.append(truth_index)
        pred_group.append(pred_index)

    for key in sorted(groups):
        truth_group, pred_group = groups[key]
        size = len(truth_group)
        truth_boxes = [
            _unit_box(truth_items[index].get("box"), truth_space, truth_size[0], truth_size[1])
            for index in truth_group
        ]
        pred_boxes = [
            _unit_box(pred_items[index].get("box"), pred_space, pred_size[0], pred_size[1])
            for index in pred_group
        ]
        allowed: list[list[int]] = [[] for _ in range(size)]
        good: set[tuple[int, int]] = set()
        for left, truth_index in enumerate(truth_group):
            for right, pred_index in enumerate(pred_group):
                if not _families_compatible(
                    truth_items[truth_index], pred_items[pred_index]
                ):
                    continue
                if _item_conflict(truth_items[truth_index], pred_items[pred_index]):
                    continue
                allowed[left].append(right)
                if truth_boxes[left] is None or pred_boxes[right] is None:
                    continue
                if _iou(truth_boxes[left], pred_boxes[right]) >= threshold:
                    good.add((left, right))

        matched = _best_assignment(allowed, good, size)
        covered_truth = set()
        for left, right in matched:
            covered_truth.add(left)
            truth_index = truth_group[left]
            item_type = str(truth_items[truth_index].get("type") or "unknown")
            bucket = by_type.setdefault(item_type, {"evaluated": 0, "located": 0})
            if truth_boxes[left] is None or pred_boxes[right] is None:
                stats["untracked"] += 1
                continue
            stats["evaluated"] += 1
            bucket["evaluated"] += 1
            if (left, right) in good:
                stats["located"] += 1
                bucket["located"] += 1
        # 配不上的真值也不能从分母里消失：它无法核对位置，记 untracked。
        for left in range(size):
            if left not in covered_truth:
                stats["untracked"] += 1
    return stats, by_type


def _validate_prediction_boxes(
    entry: dict[str, Any],
    source: str,
    line: int,
    problems: list[str],
) -> None:
    """预测里的框要么合法、要么不写；写坏了说明生成端有 bug，直接失败。"""

    box_space = str(entry.get("box_space") or "pixel").strip().lower()
    if box_space not in {"pixel", "normalized"}:
        problems.append(f"{source} 第 {line} 行 box_space={box_space!r} 非法")
        return
    for name in ("image_width", "image_height"):
        value = entry.get(name)
        if value is None:
            continue
        if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
            problems.append(f"{source} 第 {line} 行 {name}={value!r} 必须是正整数")
            return
    items = entry.get("engineering_items") or []
    if not isinstance(items, list):
        problems.append(f"{source} 第 {line} 行 engineering_items 必须是列表")
        return
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            problems.append(f"{source} 第 {line} 行 engineering_items[{index}] 不是对象")
            continue
        box = item.get("box")
        if box is None:
            continue
        if not isinstance(box, (list, tuple)) or len(box) != 4:
            problems.append(f"{source} 第 {line} 行 engineering_items[{index}].box 必须是 4 个数")
            continue
        try:
            left, top, right, bottom = (float(value) for value in box)
        except (TypeError, ValueError):
            problems.append(f"{source} 第 {line} 行 engineering_items[{index}].box 含非数值")
            continue
        if right <= left or bottom <= top:
            problems.append(
                f"{source} 第 {line} 行 engineering_items[{index}].box 必须 left<right、top<bottom"
            )
            continue
        if box_space == "normalized" and not all(
            -0.02 <= value <= 1.02 for value in (left, top, right, bottom)
        ):
            problems.append(
                f"{source} 第 {line} 行 engineering_items[{index}].box 超出 0—1 归一化范围；"
                "像素坐标请声明 box_space=pixel"
            )


def _validate_pixel_boxes_against_sample(
    sample: Mapping[str, Any],
    prediction: Mapping[str, Any],
    problems: list[str],
) -> None:
    """像素框必须落在声明的画布内（允许 2% 的 OCR 边缘溢出），否则不是“位置偏”，是坐标口径错。

    归一化框被误标成 pixel 时，数值集中在 0—1，形状上无法与“很小的 OCR 框”区分，
    这里不猜；但把 5000 写进 1000 px 的画布必须直接失败，不能裁剪后算成“定位失败”。
    """

    if str(prediction.get("box_space") or "pixel").strip().lower() != "pixel":
        return
    width = prediction.get("image_width") or sample.get("image_width")
    height = prediction.get("image_height") or sample.get("image_height")
    if not isinstance(width, int) or not isinstance(height, int) or width <= 0 or height <= 0:
        return
    sample_id = sample.get("sample_id")
    for index, item in enumerate(prediction.get("engineering_items") or []):
        if not isinstance(item, Mapping):
            continue
        box = item.get("box")
        if not isinstance(box, (list, tuple)) or len(box) != 4:
            continue
        try:
            left, top, right, bottom = (float(value) for value in box)
        except (TypeError, ValueError):
            continue
        if not (-0.02 * width <= left and -0.02 * height <= top
                and right <= 1.02 * width and bottom <= 1.02 * height):
            problems.append(
                f"{sample_id}：预测 engineering_items[{index}] 的像素框 {list(box)} "
                f"超出画布 {width}×{height}；像素坐标请落在图片内，归一化坐标请声明 box_space=normalized"
            )


def read_predictions(path: Path) -> dict[str, dict[str, Any]]:
    predictions: dict[str, dict[str, Any]] = {}
    problems: list[str] = []
    text = Path(path).read_text(encoding="utf-8")
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError as error:
            problems.append(f"{path} 第 {number} 行不是合法 JSON：{error}")
            continue
        if not isinstance(entry, dict):
            problems.append(f"{path} 第 {number} 行不是对象")
            continue
        sample_id = str(entry.get("sample_id") or "").strip()
        if not sample_id:
            problems.append(f"{path} 第 {number} 行缺少 sample_id")
            continue
        if sample_id in predictions:
            problems.append(f"预测里 {sample_id} 重复出现")
            continue
        _validate_prediction_boxes(entry, str(path), number, problems)
        predictions[sample_id] = entry
    if problems:
        raise ScoringError(problems)
    if not predictions:
        raise ScoringError([f"{path} 没有任何预测"])
    return predictions


def _prediction_mode(prediction: Mapping[str, Any]) -> str:
    """预测来源：live / local / replay / demo / 未标记。

    旧预测文件没有这个字段，不能当成 live——那会把演示成绩算成真实云成绩。
    """

    value = str(prediction.get("mode") or "").strip().lower()
    return value if value in PREDICTION_MODES else PREDICTION_MODE_UNKNOWN


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 16), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _git_commit(root: Path | None = None) -> str | None:
    try:
        completed = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=str(root or Path(__file__).resolve().parents[1]),
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    commit = completed.stdout.strip()
    return commit or None


def score(
    seal_path: Path,
    predictions_path: Path,
    *,
    split: str | None = None,
    data_root: Path | None = None,
    code_commit: str | None = None,
    iou_threshold: float = LOCALIZATION_THRESHOLD,
) -> dict[str, Any]:
    """按封存真值给预测打分，返回可直接落盘的报告。"""

    if not 0.0 < float(iou_threshold) <= 1.0:
        raise ScoringError([f"iou_threshold={iou_threshold!r} 必须在 (0, 1] 内"])
    iou_threshold = float(iou_threshold)

    seal = load_seal(Path(seal_path))

    problems = verify_seal(seal, data_root)
    if problems:
        raise ScoringError(["封存件校验未通过，拒绝评分：", *problems])

    samples = list(seal.get("samples", []))
    if split:
        if split not in {"dev", "validation", "test"}:
            raise ScoringError([f"split={split!r} 不在 dev/validation/test"])
        samples = [sample for sample in samples if sample.get("split") == split]
        if not samples:
            raise ScoringError([f"封存集里没有 split={split} 的样本"])

    predictions = read_predictions(Path(predictions_path))
    unknown = sorted(set(predictions) - {str(s.get("sample_id")) for s in seal.get("samples", [])})
    if unknown:
        raise ScoringError([f"预测里有 {len(unknown)} 个样本不在封存集：{unknown[:5]}"])

    box_problems: list[str] = []
    for sample in samples:
        prediction = predictions.get(str(sample.get("sample_id")))
        if prediction is not None:
            _validate_pixel_boxes_against_sample(sample, prediction, box_problems)
    if box_problems:
        raise ScoringError(box_problems)

    # 只统计本次评分范围内的样本，避免把不相干的预测来源算进报告。
    prediction_modes: Counter[str] = Counter()
    for sample in samples:
        prediction = predictions.get(str(sample.get("sample_id")))
        if prediction is not None:
            prediction_modes[_prediction_mode(prediction)] += 1

    field_totals: dict[str, dict[str, int]] = {}
    item_totals: dict[str, dict[str, int]] = {}
    field_micro = {"tp": 0, "fp": 0, "fn": 0}
    item_micro = {"tp": 0, "fp": 0, "fn": 0}
    excluded_counts: Counter[str] = Counter()
    sample_rows: list[dict[str, Any]] = []
    both_empty = 0
    predicted_count = 0
    rule_versions: set[str] = set()
    schema_versions: set[str] = set()
    localization_total = {"evaluated": 0, "located": 0, "untracked": 0}
    localization_by_type: dict[str, dict[str, int]] = {}
    strata: dict[str, dict[str, dict[str, Any]]] = {name: {} for name in STRATA}
    # 区域级条目桶：TP/FN 按真值区域，FP 按预测区域；退化样本整体进「区域未判定」。
    region_totals: dict[str, dict[str, int]] = {}
    region_annotated = False

    for sample in samples:
        sample_id = str(sample.get("sample_id"))
        prediction = predictions.get(sample_id)
        if prediction is not None:
            predicted_count += 1
            if prediction.get("rule_version"):
                rule_versions.add(str(prediction["rule_version"]))
            if prediction.get("schema_version"):
                schema_versions.add(str(prediction["schema_version"]))

        truth_fields = list(sample.get("fields") or [])
        pred_fields = list((prediction or {}).get("fields") or [])

        excluded_types: set[str] = set()
        truth_field_counter: Counter[tuple[str, str]] = Counter()
        for field in truth_fields:
            status = str(field.get("status") or "")
            if status in NO_TRUTH_STATUSES:
                excluded_counts[status] += 1
                if status in EXCLUDED_FROM_METRIC:
                    excluded_types.add(str(field.get("type")))
                continue
            if not str(field.get("value") or "").strip():
                continue
            truth_field_counter[_field_key(field)] += 1

        pred_field_counter: Counter[tuple[str, str]] = Counter()
        for field in pred_fields:
            if str(field.get("type") or "") in excluded_types:
                continue
            if not str(field.get("value") or "").strip():
                continue
            pred_field_counter[_field_key(field)] += 1

        truth_items = list(sample.get("engineering_items") or [])
        pred_items = list((prediction or {}).get("engineering_items") or [])
        item_pairs = _match_items(truth_items, pred_items)
        matched_truth = {truth_index for truth_index, _ in item_pairs}
        matched_pred = {pred_index for _, pred_index in item_pairs}

        field_tp, field_fp, field_fn = _counts(truth_field_counter, pred_field_counter)
        item_tp = len(item_pairs)
        item_fp = len(pred_items) - item_tp
        item_fn = len(truth_items) - item_tp

        for key, count in truth_field_counter.items():
            bucket = field_totals.setdefault(key[0], {"tp": 0, "fp": 0, "fn": 0})
            bucket["fn"] += count
        for key, count in pred_field_counter.items():
            bucket = field_totals.setdefault(key[0], {"tp": 0, "fp": 0, "fn": 0})
            bucket["fp"] += count
        for key in truth_field_counter.keys() & pred_field_counter.keys():
            matched = min(truth_field_counter[key], pred_field_counter[key])
            field_totals[key[0]]["fn"] -= matched
            field_totals[key[0]]["fp"] -= matched
            field_totals[key[0]]["tp"] += matched

        # 逐类统计按**原始 type** 分组（报告要能看出是哪一类错），
        # 匹配分组按语义族（见 _item_family）——两套词表不同，各司其职。
        for truth_index, pred_index in item_pairs:
            item_type = _report_type(truth_items[truth_index])
            item_totals.setdefault(item_type, {"tp": 0, "fp": 0, "fn": 0})["tp"] += 1
        for truth_index, item in enumerate(truth_items):
            if truth_index in matched_truth:
                continue
            item_type = _report_type(item)
            item_totals.setdefault(item_type, {"tp": 0, "fp": 0, "fn": 0})["fn"] += 1
        for pred_index, item in enumerate(pred_items):
            if pred_index in matched_pred:
                continue
            item_type = _report_type(item)
            item_totals.setdefault(item_type, {"tp": 0, "fp": 0, "fn": 0})["fp"] += 1

        # 区域级条目指标：只有 image_canvas 的样本按真实区域分桶；
        # 区域判定退化的样本整体进「区域未判定」，不冒充任何真实区域，
        # 也不从总数里消失——所有桶的 TP+FP+FN 之和必须等于条目微平均。
        region_basis = str(sample.get("region_basis") or REGION_BASIS_IMAGE).strip().lower()
        region_is_canvas = region_basis == REGION_BASIS_IMAGE
        # 只认真值的区域标注：预测自带的 region 不能把区域表「点亮」。
        # 否则真值完全没标区域时，只要预测标了，就会生成一张所有具名区域都是 0 命中的表，
        # 看起来像「区域级成绩」，实际无法评价任何东西。
        for item in truth_items:
            if _item_region(item) in ITEM_REGIONS:
                region_annotated = True
                break

        def _region_bucket(item: Mapping[str, Any]) -> dict[str, int]:
            label = _item_region(item) if region_is_canvas else REGION_UNKNOWN_BASIS
            return region_totals.setdefault(label, {"tp": 0, "fp": 0, "fn": 0})

        for truth_index, pred_index in item_pairs:
            _region_bucket(truth_items[truth_index])["tp"] += 1
        for truth_index, item in enumerate(truth_items):
            if truth_index not in matched_truth:
                _region_bucket(item)["fn"] += 1
        for pred_index, item in enumerate(pred_items):
            if pred_index not in matched_pred:
                _region_bucket(item)["fp"] += 1

        _add(field_micro, field_tp, field_fp, field_fn)
        _add(item_micro, item_tp, item_fp, item_fn)

        sample_localization = {"evaluated": 0, "located": 0, "untracked": 0}
        if prediction is not None and item_tp:
            sample_localization, sample_by_type = _localize(
                item_pairs,
                truth_items,
                pred_items,
                truth_space=str(sample.get("box_space") or "pixel"),
                truth_size=(sample.get("image_width"), sample.get("image_height")),
                pred_space=str(prediction.get("box_space") or "pixel"),
                pred_size=(
                    prediction.get("image_width") or sample.get("image_width"),
                    prediction.get("image_height") or sample.get("image_height"),
                ),
                threshold=iou_threshold,
            )
            for name, counts in sample_by_type.items():
                bucket = localization_by_type.setdefault(name, {"evaluated": 0, "located": 0})
                bucket["evaluated"] += counts["evaluated"]
                bucket["located"] += counts["located"]
            for name in ("evaluated", "located", "untracked"):
                localization_total[name] += sample_localization[name]

        for dimension in STRATA:
            label = str(sample.get(dimension) or "").strip() or UNLABELED
            bucket = strata[dimension].setdefault(
                label,
                {
                    "samples": 0,
                    "predicted": 0,
                    "fields": {"tp": 0, "fp": 0, "fn": 0},
                    "items": {"tp": 0, "fp": 0, "fn": 0},
                },
            )
            bucket["samples"] += 1
            bucket["predicted"] += 1 if prediction is not None else 0
            _add(bucket["fields"], field_tp, field_fp, field_fn)
            _add(bucket["items"], item_tp, item_fp, item_fn)

        # 双空按“图上到底有没有标注”判断；只有 absent/uncertain 的样本不是双空。
        if not truth_fields and not truth_items and not pred_fields and not pred_items:
            both_empty += 1

        status = "ok" if prediction is not None else "missing_prediction"
        if prediction is not None and field_fp + field_fn + item_fp + item_fn:
            status = "partial"
        sample_rows.append(
            {
                "sample_id": sample_id,
                "split": sample.get("split"),
                "status": status,
                "fields": {"tp": field_tp, "fp": field_fp, "fn": field_fn},
                "items": {"tp": item_tp, "fp": item_fp, "fn": item_fn},
                "localization": sample_localization,
                "input_sha256": (prediction or {}).get("input_sha256") or None,
                "field_fn": sorted(_render(key) for key in (truth_field_counter - pred_field_counter)),
                "field_fp": sorted(_render(key) for key in (pred_field_counter - truth_field_counter)),
                "item_fn": sorted(
                    _render(_item_key(item))
                    for index, item in enumerate(truth_items)
                    if index not in matched_truth
                ),
                "item_fp": sorted(
                    _render(_item_key(item))
                    for index, item in enumerate(pred_items)
                    if index not in matched_pred
                ),
            }
        )

    fields_by_type = {name: _metrics(**counts) for name, counts in sorted(field_totals.items())}
    items_by_type = {name: _metrics(**counts) for name, counts in sorted(item_totals.items())}
    macro_values = [entry["f1"] for entry in items_by_type.values() if entry["f1"] is not None]

    strata_report: dict[str, dict[str, Any]] = {}
    for dimension in STRATA:
        strata_report[dimension] = {
            label: {
                "samples": bucket["samples"],
                "predicted": bucket["predicted"],
                "fields": _metrics(**bucket["fields"]),
                "items": _metrics(**bucket["items"]),
            }
            for label, bucket in sorted(strata[dimension].items())
        }

    localization = {
        "iou_threshold": iou_threshold,
        **localization_total,
        "rate": _ratio(localization_total["located"], localization_total["evaluated"]),
        "by_type": {
            name: {
                **counts,
                "rate": _ratio(counts["located"], counts["evaluated"]),
            }
            for name, counts in sorted(localization_by_type.items())
        },
    }

    kinds = {str(sample.get("kind")) for sample in seal.get("samples", [])}
    report: dict[str, Any] = {
        "schema_version": REPORT_SCHEMA,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "seal": {
            "name": seal.get("name"),
            "digest": seal.get("digest"),
            "kind": sorted(kinds),
            "splits": seal.get("splits"),
            "counts": seal.get("counts"),
        },
        "scope": {
            "split": split or "all",
            "samples": len(samples),
            "predicted": predicted_count,
            "missing_predictions": len(samples) - predicted_count,
        },
        "code": {
            "commit": code_commit if code_commit is not None else _git_commit(),
            "predictions_sha256": _file_sha256(Path(predictions_path)),
            "rule_versions": sorted(rule_versions),
            "schema_versions": sorted(schema_versions),
        },
        "synthetic": kinds == {"synthetic"},
        "predictions": {
            "modes": dict(sorted(prediction_modes.items())),
            # 混合来源不能互相印证：一个数里既有实时云结果又有回放/演示，语义不成立。
            "mixed": len(prediction_modes) > 1,
            "live_only": set(prediction_modes) == {"live"},
        },
        "fields": {
            "by_type": fields_by_type,
            "micro": _metrics(**field_micro),
            "excluded": dict(sorted(excluded_counts.items())),
        },
        "items": {
            "by_type": items_by_type,
            "micro": _metrics(**item_micro),
            "macro_f1": round(sum(macro_values) / len(macro_values), 4) if macro_values else None,
            "localization": localization,
            "regions": (
                {
                    label: _metrics(**counts)
                    for label, counts in sorted(region_totals.items())
                }
                if region_annotated
                else None
            ),
        },
        "strata": strata_report,
        "both_empty_samples": both_empty,
        "samples": sample_rows,
    }
    report["disclaimer"] = _disclaimer(report)
    return report


def _render(key: tuple[str, str]) -> str:
    return f"{key[0]}:{key[1]}"


def _disclaimer(report: Mapping[str, Any]) -> str:
    """报告口径声明：数据性质 + 预测来源，两者都影响这个分数能不能当成绩用。"""

    text = _disclaimer_base(report)
    modes = (report.get("predictions") or {}).get("modes") or {}
    if modes.get("local"):
        text = f"含 {modes['local']} 张本地整页推理，不能作为真实云识别成绩。{text}"
    non_live = {name: count for name, count in modes.items() if name not in {"live", "local"}}
    if non_live:
        detail = "、".join(f"{name} {count}" for name, count in sorted(non_live.items()))
        text = f"预测来源含非实时数据（{detail}），不能作为真实云识别成绩。{text}"
    return text


def _disclaimer_base(report: Mapping[str, Any]) -> str:
    if report.get("synthetic"):
        return (
            "本报告基于合成数据，只能验证评分流程与规则行为，不能作为真实识别准确率。"
        )
    scope_split = str((report.get("scope") or {}).get("split") or "all")
    rows = report.get("samples") or []
    row_splits = {str(row.get("split")) for row in rows if row.get("split")}
    if not row_splits:
        row_splits = set((report.get("seal") or {}).get("splits") or [])
    if scope_split == "test" and row_splits == {"test"}:
        return "结果为封存 test split 上的实测值；若按测试错误改过算法，该集只能作为已见样本回归。"
    if row_splits and "test" not in row_splits:
        return "本次只评开发/验证集，不是独立测试成绩；test split 未被使用。"
    if scope_split == "all" and row_splits - {"test"}:
        return "本次把 dev/validation 与 test 混在一起评，不是独立测试成绩。"
    return "本次结果属于开发验证，不是独立测试成绩。"


def render_markdown(report: Mapping[str, Any]) -> str:
    lines: list[str] = []
    seal = report.get("seal", {})
    scope = report.get("scope", {})
    lines.append(f"# 评分报告：{seal.get('name')}")
    lines.append("")
    lines.append(f"> {report.get('disclaimer')}")
    lines.append("")
    lines.append("| 项 | 值 |")
    lines.append("| --- | --- |")
    lines.append(f"| 封存摘要 | `{seal.get('digest')}` |")
    lines.append(f"| 数据类型 | {'、'.join(seal.get('kind') or [])} |")
    lines.append(f"| 范围 | split={scope.get('split')}，样本 {scope.get('samples')} |")
    lines.append(f"| 预测覆盖 | {scope.get('predicted')}/{scope.get('samples')}（缺预测 {scope.get('missing_predictions')}） |")
    modes = (report.get("predictions") or {}).get("modes") or {}
    if modes:
        detail = "、".join(f"{name} {count}" for name, count in modes.items())
        if (report.get("predictions") or {}).get("mixed"):
            detail += "（**来源混合**，不能互相印证）"
        lines.append(f"| 预测来源 | {detail} |")
    lines.append(f"| 代码提交 | `{report.get('code', {}).get('commit')}` |")
    lines.append(f"| 规则版本 | {'、'.join(report.get('code', {}).get('rule_versions') or ['未提供'])} |")
    lines.append("")

    def table(title: str, section: Mapping[str, Any], extra: str = "") -> None:
        lines.append(f"## {title}")
        lines.append("")
        lines.append("| 类型 | TP | FP | FN | P | R | F1 |")
        lines.append("| --- | --- | --- | --- | --- | --- | --- |")
        for name, entry in section.get("by_type", {}).items():
            lines.append(
                "| {name} | {tp} | {fp} | {fn} | {p} | {r} | {f1} |".format(
                    name=name,
                    tp=entry["tp"],
                    fp=entry["fp"],
                    fn=entry["fn"],
                    p=_fmt(entry["precision"]),
                    r=_fmt(entry["recall"]),
                    f1=_fmt(entry["f1"]),
                )
            )
        micro = section.get("micro", {})
        lines.append(
            "| **微平均** | {tp} | {fp} | {fn} | {p} | {r} | {f1} |".format(
                tp=micro.get("tp"),
                fp=micro.get("fp"),
                fn=micro.get("fn"),
                p=_fmt(micro.get("precision")),
                r=_fmt(micro.get("recall")),
                f1=_fmt(micro.get("f1")),
            )
        )
        lines.append("")
        if extra:
            lines.append(extra)
            lines.append("")

    table("基础字段", report.get("fields", {}))
    excluded = report.get("fields", {}).get("excluded") or {}
    if excluded:
        lines.append("真值里排除出分母的状态：" + "、".join(f"{k}={v}" for k, v in excluded.items()))
        lines.append("")
    table(
        "工程条目",
        report.get("items", {}),
        f"宏平均 F1：{_fmt(report.get('items', {}).get('macro_f1'))}；"
        f"真值与预测都为空的样本 {report.get('both_empty_samples', 0)} 个（不计入宏平均）。",
    )

    location = report.get("items", {}).get("localization") or {}
    lines.append("## 证据定位")
    lines.append("")
    if not location.get("evaluated") and not location.get("untracked"):
        lines.append("没有可评估的证据框：真值或预测未提供 box，定位成功率记不适用。")
    else:
        lines.append(
            "阈值 IoU≥{threshold}：定位成功 {located}/{evaluated}（{rate}）；"
            "缺框无法核对 {untracked} 条。".format(
                threshold=location.get("iou_threshold"),
                located=location.get("located", 0),
                evaluated=location.get("evaluated", 0),
                rate=_fmt(location.get("rate")),
                untracked=location.get("untracked", 0),
            )
        )
        if location.get("by_type"):
            lines.append("")
            lines.append("| 条目类型 | 可核对 | 定位成功 | 成功率 |")
            lines.append("| --- | --- | --- | --- |")
            for name, entry in location["by_type"].items():
                lines.append(
                    f"| {name} | {entry['evaluated']} | {entry['located']} | {_fmt(entry['rate'])} |"
                )
    lines.append("")

    lines.append("## 分层")
    lines.append("")
    region_entries = (report.get("items") or {}).get("regions") or {}
    if region_entries:
        lines.append("### 区域级条目指标")
        lines.append("")
        lines.append("TP/FN 按真值区域归桶，FP 按预测区域归桶；退化区域单列。")
        lines.append("")
        lines.append("| 区域 | TP | FP | FN | 精确率 | 召回率 | F1 |")
        lines.append("| --- | --- | --- | --- | --- | --- | --- |")
        for label, entry in region_entries.items():
            lines.append(
                f"| {REGION_LABELS.get(label, label)} | {entry['tp']} | {entry['fp']} | "
                f"{entry['fn']} | {_fmt(entry['precision'])} | {_fmt(entry['recall'])} | "
                f"{_fmt(entry['f1'])} |"
            )
        lines.append("")
    for dimension in STRATA:
        entries = report.get("strata", {}).get(dimension) or {}
        if not entries:
            continue
        lines.append(f"### {DIMENSION_LABELS[dimension]}")
        lines.append("")
        lines.append("| 分层 | 样本 | 有预测 | 字段 F1 | 条目 F1 |")
        lines.append("| --- | --- | --- | --- | --- |")
        for label, entry in entries.items():
            lines.append(
                f"| {label} | {entry['samples']} | {entry['predicted']} | "
                f"{_fmt(entry['fields']['f1'])} | {_fmt(entry['items']['f1'])} |"
            )
        lines.append("")

    lines.append("## 逐样本")
    lines.append("")
    lines.append("| 样本 | split | 状态 | 字段 TP/FP/FN | 条目 TP/FP/FN | 定位 |")
    lines.append("| --- | --- | --- | --- | --- | --- |")
    for row in report.get("samples", []):
        location_row = row.get("localization") or {}
        if location_row.get("evaluated") or location_row.get("untracked"):
            location_text = f"{location_row.get('located', 0)}/{location_row.get('evaluated', 0)}"
        else:
            location_text = "—"
        lines.append(
            "| {sid} | {split} | {status} | {ft}/{ff}/{fn} | {it}/{iff}/{ifn} | {loc} |".format(
                sid=row["sample_id"],
                split=row.get("split"),
                status=row["status"],
                ft=row["fields"]["tp"],
                ff=row["fields"]["fp"],
                fn=row["fields"]["fn"],
                it=row["items"]["tp"],
                iff=row["items"]["fp"],
                ifn=row["items"]["fn"],
                loc=location_text,
            )
        )
    lines.append("")
    return "\n".join(lines)


def _fmt(value: Any) -> str:
    return "不适用" if value is None else f"{value:.4f}".rstrip("0").rstrip(".")


def write_report(report: Mapping[str, Any], path: Path, markdown_path: Path | None = None) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if markdown_path is not None:
        markdown_path = Path(markdown_path)
        markdown_path.parent.mkdir(parents=True, exist_ok=True)
        markdown_path.write_text(render_markdown(report) + "\n", encoding="utf-8")
    return path
