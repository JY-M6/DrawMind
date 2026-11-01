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
    if baseline_seal.get("digest") != candidate_seal.get("digest"):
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
        entry = {
            "sample_id": sample_id,
            "before_errors": _error_total(before),
            "after_errors": _error_total(after),
            "before_status": before.get("status"),
            "after_status": after.get("status"),
        }
        if entry["after_errors"] < entry["before_errors"]:
            sample_changes["fixed"].append(entry)
        elif entry["after_errors"] > entry["before_errors"]:
            sample_changes["broken"].append(entry)
        else:
            sample_changes["unchanged"].append(entry)

    fields_baseline = baseline.get("fields") or {}
    fields_candidate = candidate.get("fields") or {}
    items_baseline = baseline.get("items") or {}
    items_candidate = candidate.get("items") or {}
    baseline_errors = sum(_error_total(row) for row in baseline_rows.values())
    candidate_errors = sum(_error_total(row) for row in candidate_rows.values())

    if candidate_errors < baseline_errors:
        verdict = "改善"
    elif candidate_errors > baseline_errors:
        verdict = "退化"
    else:
        verdict = "持平"

    return {
        "schema_version": COMPARISON_SCHEMA,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "comparable": True,
        "verdict": verdict,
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
