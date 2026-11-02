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
    """与产品同一套契约归一：直径符号、数字间乘号、全半角与空白。"""

    return normalize_line(str(value if value is not None else ""))


def _field_key(field: Mapping[str, Any]) -> tuple[str, str]:
    return (str(field.get("type") or ""), normalize_value(field.get("value")))


def _item_key(item: Mapping[str, Any]) -> tuple[str, str]:
    item_type = str(item.get("type") or item.get("hint") or "unknown")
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
    return (item_type, normalize_value(text))


def _counts(truth: Counter, predicted: Counter) -> tuple[int, int, int]:
    """多集匹配：重复预测只抵一次，多出来的算 FP。"""

    tp = sum(min(count, predicted.get(key, 0)) for key, count in truth.items())
    fp = sum(max(0, count - truth.get(key, 0)) for key, count in predicted.items())
    fn = sum(max(0, count - predicted.get(key, 0)) for key, count in truth.items())
    return tp, fp, fn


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
        predictions[sample_id] = entry
    if problems:
        raise ScoringError(problems)
    if not predictions:
        raise ScoringError([f"{path} 没有任何预测"])
    return predictions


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
) -> dict[str, Any]:
    """按封存真值给预测打分，返回可直接落盘的报告。"""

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

        truth_item_counter = Counter(
            _item_key(item) for item in (sample.get("engineering_items") or [])
        )
        pred_item_counter = Counter(
            _item_key(item) for item in ((prediction or {}).get("engineering_items") or [])
        )

        field_tp, field_fp, field_fn = _counts(truth_field_counter, pred_field_counter)
        item_tp, item_fp, item_fn = _counts(truth_item_counter, pred_item_counter)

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

        for key, count in truth_item_counter.items():
            item_totals.setdefault(key[0], {"tp": 0, "fp": 0, "fn": 0})["fn"] += count
        for key, count in pred_item_counter.items():
            item_totals.setdefault(key[0], {"tp": 0, "fp": 0, "fn": 0})["fp"] += count
        for key in truth_item_counter.keys() & pred_item_counter.keys():
            matched = min(truth_item_counter[key], pred_item_counter[key])
            item_totals[key[0]]["fn"] -= matched
            item_totals[key[0]]["fp"] -= matched
            item_totals[key[0]]["tp"] += matched

        _add(field_micro, field_tp, field_fp, field_fn)
        _add(item_micro, item_tp, item_fp, item_fn)

        if not truth_field_counter and not truth_item_counter and not pred_field_counter and not pred_item_counter:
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
                "field_fn": sorted(_render(key) for key in (truth_field_counter - pred_field_counter)),
                "field_fp": sorted(_render(key) for key in (pred_field_counter - truth_field_counter)),
                "item_fn": sorted(_render(key) for key in (truth_item_counter - pred_item_counter)),
                "item_fp": sorted(_render(key) for key in (pred_item_counter - truth_item_counter)),
            }
        )

    fields_by_type = {name: _metrics(**counts) for name, counts in sorted(field_totals.items())}
    items_by_type = {name: _metrics(**counts) for name, counts in sorted(item_totals.items())}
    macro_values = [entry["f1"] for entry in items_by_type.values() if entry["f1"] is not None]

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
        "fields": {
            "by_type": fields_by_type,
            "micro": _metrics(**field_micro),
            "excluded": dict(sorted(excluded_counts.items())),
        },
        "items": {
            "by_type": items_by_type,
            "micro": _metrics(**item_micro),
            "macro_f1": round(sum(macro_values) / len(macro_values), 4) if macro_values else None,
        },
        "both_empty_samples": both_empty,
        "samples": sample_rows,
    }
    report["disclaimer"] = _disclaimer(report)
    return report


def _render(key: tuple[str, str]) -> str:
    return f"{key[0]}:{key[1]}"


def _disclaimer(report: Mapping[str, Any]) -> str:
    if report.get("synthetic"):
        return (
            "本报告基于合成数据，只能验证评分流程与规则行为，不能作为真实识别准确率。"
        )
    if "test" not in (report.get("seal", {}).get("splits") or []):
        return "封存集不含 test split：本次结果属于开发验证，不是独立测试成绩。"
    return "结果为封存集上的实测值；若按测试错误改过算法，该集只能作为已见样本回归。"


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

    lines.append("## 逐样本")
    lines.append("")
    lines.append("| 样本 | split | 状态 | 字段 TP/FP/FN | 条目 TP/FP/FN |")
    lines.append("| --- | --- | --- | --- | --- |")
    for row in report.get("samples", []):
        lines.append(
            "| {sid} | {split} | {status} | {ft}/{ff}/{fn} | {it}/{iff}/{ifn} |".format(
                sid=row["sample_id"],
                split=row.get("split"),
                status=row["status"],
                ft=row["fields"]["tp"],
                ff=row["fields"]["fp"],
                fn=row["fields"]["fn"],
                it=row["items"]["tp"],
                iff=row["items"]["fp"],
                ifn=row["items"]["fn"],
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
