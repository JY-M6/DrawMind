"""两份评分报告的对照（T14）。

对照的前提是「同一批图、同一份真值、同一份 OCR 原响应」。任何一条不成立，
数字差就没有解释力，因此这里直接拒绝，而不是给一个看起来专业的对比表：

- 封存摘要不同：真值或图片已经变了，两份报告不是同一场考试；
- split 或样本集合不同：分母不同，F1 不可直接相减；
- 同一 `sample_id` 的 `input_sha256` 不同：OCR 原响应换了，规则差异无法单独归因。

`input_sha256` 是可选的：老预测没有这个字段时只记警告，不假装证明了两者同源。
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Mapping

COMPARISON_SCHEMA = "report-comparison/1"


class CompareError(Exception):
    """两份报告不可比：一次性列出全部原因。"""

    def __init__(self, problems: Iterable[str]):
        self.problems = list(problems)
        super().__init__(f"报告不可对照（{len(self.problems)} 项）：\n" + "\n".join(self.problems))


def _error_total(row: Mapping[str, Any]) -> int:
    fields = row.get("fields") or {}
    items = row.get("items") or {}
    return sum(
        int(section.get(key) or 0)
        for section in (fields, items)
        for key in ("fp", "fn")
    )


def _sample_f1(row: Mapping[str, Any]) -> float | None:
    fields = row.get("fields") or {}
    items = row.get("items") or {}
    tp = int(fields.get("tp") or 0) + int(items.get("tp") or 0)
    fp = int(fields.get("fp") or 0) + int(items.get("fp") or 0)
    fn = int(fields.get("fn") or 0) + int(items.get("fn") or 0)
    denominator = 2 * tp + fp + fn
    return None if denominator == 0 else round(2 * tp / denominator, 4)


def _valid_digest(value: Any) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(character in "0123456789abcdef" for character in value.lower())
    )


def _verdict(
    baseline: Mapping[str, Any],
    candidate: Mapping[str, Any],
    *,
    input_verified: bool,
) -> tuple[str, list[str]]:
    """多指标判定：错误数相同但 F1/定位下降，不能叫「持平」。"""

    metrics = (
        ("错误数", _error_total_all(candidate), _error_total_all(baseline), False),
        (
            "字段 F1",
            (candidate.get("fields") or {}).get("micro", {}).get("f1"),
            (baseline.get("fields") or {}).get("micro", {}).get("f1"),
            True,
        ),
        (
            "条目 F1",
            (candidate.get("items") or {}).get("micro", {}).get("f1"),
            (baseline.get("items") or {}).get("micro", {}).get("f1"),
            True,
        ),
        (
            "定位成功率",
            (candidate.get("items") or {}).get("localization", {}).get("rate"),
            (baseline.get("items") or {}).get("localization", {}).get("rate"),
            True,
        ),
    )

    improved: list[str] = []
    worsened: list[str] = []
    for name, candidate_value, baseline_value, higher_is_better in metrics:
        if candidate_value is None or baseline_value is None:
            continue
        delta = float(candidate_value) - float(baseline_value)
        if abs(delta) <= 1e-9:
            continue
        direction = 1 if higher_is_better else -1
        text = f"{name} {delta:+.4f}".rstrip("0").rstrip(".")
        if delta * direction > 0:
            improved.append(text)
        else:
            worsened.append(text)

    if not input_verified:
        return "未验证", ["缺少 OCR 原响应指纹，不能给出改善/退化结论"]
    if improved and worsened:
        return "分歧", improved + worsened
    if worsened:
        return "退化", worsened
    if improved:
        return "改善", improved
    return "持平", ["各项指标均无变化"]


def _error_total_all(report: Mapping[str, Any]) -> int:
    return sum(_error_total(row) for row in report.get("samples") or [])


def _delta(baseline: Any, candidate: Any) -> float | None:
    if isinstance(baseline, bool) or isinstance(candidate, bool):
        return None
    if not isinstance(baseline, (int, float)) or not isinstance(candidate, (int, float)):
        return None
    return round(float(candidate) - float(baseline), 4)


def _metric_row(baseline: Mapping[str, Any], candidate: Mapping[str, Any]) -> dict[str, Any]:
    delta: dict[str, float | None] = {}
    for key in sorted(set(baseline) & set(candidate)):
        value = _delta(baseline.get(key), candidate.get(key))
        if value is not None:
            delta[key] = value
    return {
        "baseline": dict(baseline),
        "candidate": dict(candidate),
        "delta": delta,
    }


def _by_type(
    baseline: Mapping[str, Any],
    candidate: Mapping[str, Any],
) -> dict[str, dict[str, Any]]:
    names = sorted(set(baseline or {}) | set(candidate or {}))
    return {
        name: _metric_row((baseline or {}).get(name, {}), (candidate or {}).get(name, {}))
        for name in names
    }


def _check_sections(report: Mapping[str, Any], label: str, problems: list[str]) -> None:
    for section in ("seal", "scope", "code", "fields", "items", "samples"):
        if section not in report:
            problems.append(f"{label} 缺少 {section} 段，不是 {report.get('schema_version')} 报告")


def compare_reports(
    baseline: Mapping[str, Any],
    candidate: Mapping[str, Any],
) -> dict[str, Any]:
    """按同一封存集对照两份报告；不可比时抛 CompareError。"""

    problems: list[str] = []
    _check_sections(baseline, "基线报告", problems)
    _check_sections(candidate, "对照报告", problems)
    if problems:
        raise CompareError(problems)

    baseline_seal = baseline.get("seal") or {}
    candidate_seal = candidate.get("seal") or {}
    if not _valid_digest(baseline_seal.get("digest")) or not _valid_digest(
        candidate_seal.get("digest")
    ):
        problems.append(
            "封存摘要缺失或不是 64 位十六进制：{} vs {}".format(
                baseline_seal.get("digest"), candidate_seal.get("digest")
            )
        )
    elif baseline_seal.get("digest") != candidate_seal.get("digest"):
        problems.append(
            "封存摘要不同：基线 {}，对照 {}；真值或图片已变，两份报告不可比".format(
                baseline_seal.get("digest"), candidate_seal.get("digest")
            )
        )

    baseline_scope = baseline.get("scope") or {}
    candidate_scope = candidate.get("scope") or {}
    if baseline_scope.get("split") != candidate_scope.get("split"):
        problems.append(
            f"split 不同：{baseline_scope.get('split')} vs {candidate_scope.get('split')}"
        )

    baseline_rows = {
        str(row.get("sample_id")): row for row in baseline.get("samples") or []
    }
    candidate_rows = {
        str(row.get("sample_id")): row for row in candidate.get("samples") or []
    }
    only_baseline = sorted(set(baseline_rows) - set(candidate_rows))
    only_candidate = sorted(set(candidate_rows) - set(baseline_rows))
    if only_baseline or only_candidate:
        problems.append(
            "样本集合不同：仅基线 {}，仅对照 {}".format(only_baseline[:5], only_candidate[:5])
        )

    changed_inputs: list[str] = []
    missing_fingerprints = 0
    for sample_id in sorted(set(baseline_rows) & set(candidate_rows)):
        before = baseline_rows[sample_id].get("input_sha256")
        after = candidate_rows[sample_id].get("input_sha256")
        if before and after:
            if before != after:
                changed_inputs.append(sample_id)
        else:
            missing_fingerprints += 1
    if changed_inputs:
        problems.append(
            f"{len(changed_inputs)} 个样本的 OCR 原响应指纹不同：{changed_inputs[:5]}；"
            "无法把差异归因到规则或区域分析"
        )

    if problems:
        raise CompareError(problems)

    warnings: list[str] = []
    if (baseline.get("seal") or {}).get("kind") == ["synthetic"]:
        warnings.append("封存集为合成数据：对照只说明规则行为变化，不代表真实识别效果。")
    baseline_code = baseline.get("code") or {}
    candidate_code = candidate.get("code") or {}
    if baseline_code.get("predictions_sha256") == candidate_code.get("predictions_sha256"):
        warnings.append("两份报告引用同一份预测文件，差异必然为 0，无法说明改进。")
    if (
        baseline_code.get("commit") == candidate_code.get("commit")
        and baseline_code.get("rule_versions") == candidate_code.get("rule_versions")
    ):
        warnings.append("代码提交与规则版本相同，这不是版本对照，只是重复评分。")
    if missing_fingerprints:
        warnings.append(
            f"{missing_fingerprints} 个样本未提供 input_sha256，"
            "不能证明使用同一 OCR 原响应；结论需人工确认。"
        )

    sample_changes: dict[str, list[dict[str, Any]]] = {
        "fixed": [],
        "broken": [],
        "unchanged": [],
    }
    for sample_id in sorted(baseline_rows):
        before = baseline_rows[sample_id]
        after = candidate_rows[sample_id]
        before_f1 = _sample_f1(before)
        after_f1 = _sample_f1(after)
        entry = {
            "sample_id": sample_id,
            "before_errors": _error_total(before),
            "after_errors": _error_total(after),
            "before_f1": before_f1,
            "after_f1": after_f1,
            "before_status": before.get("status"),
            "after_status": after.get("status"),
        }
        if before_f1 is None and after_f1 is None:
            sample_changes["unchanged"].append(entry)
        elif before_f1 is None or after_f1 is None:
            # 一侧没有可计分真值/预测：以错误数判断，避免把“无数据”当满分。
            if entry["after_errors"] < entry["before_errors"]:
                sample_changes["fixed"].append(entry)
            elif entry["after_errors"] > entry["before_errors"]:
                sample_changes["broken"].append(entry)
            else:
                sample_changes["unchanged"].append(entry)
        elif after_f1 > before_f1 + 1e-9:
            sample_changes["fixed"].append(entry)
        elif after_f1 < before_f1 - 1e-9:
            sample_changes["broken"].append(entry)
        else:
            sample_changes["unchanged"].append(entry)

    fields_baseline = baseline.get("fields") or {}
    fields_candidate = candidate.get("fields") or {}
    items_baseline = baseline.get("items") or {}
    items_candidate = candidate.get("items") or {}
    baseline_errors = _error_total_all(baseline)
    candidate_errors = _error_total_all(candidate)
    input_verified = missing_fingerprints == 0
    verdict, verdict_reasons = _verdict(baseline, candidate, input_verified=input_verified)

    return {
        "schema_version": COMPARISON_SCHEMA,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "comparable": True,
        "verdict": verdict,
        "verdict_reasons": verdict_reasons,
        "input_verified": input_verified,
        "errors": {
            "baseline": baseline_errors,
            "candidate": candidate_errors,
            "delta": candidate_errors - baseline_errors,
        },
        "warnings": warnings,
        "baseline": {
            "seal": baseline_seal,
            "scope": baseline_scope,
            "code": baseline_code,
        },
        "candidate": {
            "seal": candidate_seal,
            "scope": candidate_scope,
            "code": candidate_code,
        },
        "fields": {
            "micro": _metric_row(fields_baseline.get("micro") or {}, fields_candidate.get("micro") or {}),
            "by_type": _by_type(fields_baseline.get("by_type") or {}, fields_candidate.get("by_type") or {}),
        },
        "items": {
            "micro": _metric_row(items_baseline.get("micro") or {}, items_candidate.get("micro") or {}),
            "by_type": _by_type(items_baseline.get("by_type") or {}, items_candidate.get("by_type") or {}),
            "localization": _metric_row(
                items_baseline.get("localization") or {},
                items_candidate.get("localization") or {},
            ),
        },
        "samples": {
            "counts": {name: len(entries) for name, entries in sample_changes.items()},
            **sample_changes,
        },
    }


def _fmt(value: Any) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, (int, float)):
        return f"{value:+.4f}".rstrip("0").rstrip(".")
    return str(value)


def _cell(value: Any) -> str:
    if value is None:
        return "不适用"
    if isinstance(value, float):
        return f"{value:.4f}".rstrip("0").rstrip(".")
    return str(value)


def render_markdown(comparison: Mapping[str, Any]) -> str:
    baseline = comparison.get("baseline") or {}
    candidate = comparison.get("candidate") or {}
    lines: list[str] = ["# 评分报告对照", ""]
    lines.append(f"> 结论：**{comparison.get('verdict')}**；"
                 f"错误数 {comparison['errors']['baseline']} → "
                 f"{comparison['errors']['candidate']}"
                 f"（{_fmt(comparison['errors']['delta'])}）。")
    if comparison.get("verdict_reasons"):
        lines.append(f"> 依据：{'；'.join(comparison['verdict_reasons'])}。")
    if comparison.get("input_verified") is False:
        lines.append("> **未验证输入同源**：缺少 `input_sha256`，本表不能作为版本结论使用。")
    lines.append("")
    lines.append("| 项 | 基线 | 对照 |")
    lines.append("| --- | --- | --- |")
    lines.append(f"| 封存摘要 | `{baseline.get('seal', {}).get('digest')}` | "
                 f"`{candidate.get('seal', {}).get('digest')}` |")
    lines.append(f"| 代码提交 | `{baseline.get('code', {}).get('commit')}` | "
                 f"`{candidate.get('code', {}).get('commit')}` |")
    lines.append(f"| 规则版本 | {'、'.join(baseline.get('code', {}).get('rule_versions') or ['未提供'])} | "
                 f"{'、'.join(candidate.get('code', {}).get('rule_versions') or ['未提供'])} |")
    lines.append(f"| 范围 | {baseline.get('scope', {}).get('samples')} 个样本 | "
                 f"{candidate.get('scope', {}).get('samples')} 个样本 |")
    lines.append("")

    if comparison.get("warnings"):
        lines.append("## 读之前先看")
        lines.append("")
        for warning in comparison["warnings"]:
            lines.append(f"- {warning}")
        lines.append("")

    lines.append("## 总体")
    lines.append("")
    lines.append("| 指标 | 基线 | 对照 | 差值 |")
    lines.append("| --- | --- | --- | --- |")
    for name, label in (("fields", "字段"), ("items", "条目")):
        micro = comparison[name]["micro"]
        lines.append(
            f"| {label} F1 | {_cell(micro['baseline'].get('f1'))} | "
            f"{_cell(micro['candidate'].get('f1'))} | {_fmt(micro['delta'].get('f1'))} |"
        )
    location = comparison["items"]["localization"]
    lines.append(
        f"| 定位成功率 | {_cell(location['baseline'].get('rate'))} | "
        f"{_cell(location['candidate'].get('rate'))} | {_fmt(location['delta'].get('rate'))} |"
    )
    lines.append("")

    lines.append("## 逐类 F1")
    lines.append("")
    lines.append("| 类型 | 基线 | 对照 | 差值 |")
    lines.append("| --- | --- | --- | --- |")
    for section, label in (("fields", "字段"), ("items", "条目")):
        for name, entry in comparison[section]["by_type"].items():
            lines.append(
                f"| {label}:{name} | {_cell(entry['baseline'].get('f1'))} | "
                f"{_cell(entry['candidate'].get('f1'))} | {_fmt(entry['delta'].get('f1'))} |"
            )
    lines.append("")

    counts = comparison["samples"]["counts"]
    lines.append("## 逐样本")
    lines.append("")
    lines.append(f"改善 {counts['fixed']} 个，退化 {counts['broken']} 个，不变 {counts['unchanged']} 个。")
    lines.append("")
    broken = comparison["samples"]["broken"]
    if broken:
        lines.append("| 退化样本 | 基线错误 | 对照错误 | 状态变化 |")
        lines.append("| --- | --- | --- | --- |")
        for entry in broken[:20]:
            lines.append(
                f"| {entry['sample_id']} | {entry['before_errors']} | {entry['after_errors']} | "
                f"{entry['before_status']} → {entry['after_status']} |"
            )
        if len(broken) > 20:
            lines.append(f"| … | 其余 {len(broken) - 20} 个见 JSON | | |")
        lines.append("")
    return "\n".join(lines)


def write_comparison(
    comparison: Mapping[str, Any],
    path: Path,
    markdown_path: Path | None = None,
) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(comparison, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if markdown_path is not None:
        markdown_path = Path(markdown_path)
        markdown_path.parent.mkdir(parents=True, exist_ok=True)
        markdown_path.write_text(render_markdown(comparison) + "\n", encoding="utf-8")
    return path
