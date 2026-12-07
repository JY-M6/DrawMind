"""AI 预标注草案的入库闸门：允许机器标，但不允许机器自己签字。

背景：智能体可以读图并写出 `fields` / `engineering_items` 草案，把三人交叉标注
从「从零标」变成「确认 / 改错」。但草案本质是模型输出，若直接当真值去评分同一套
解析链路，就是自证循环——真值与预测同源，F1 失去意义。本工具把这条边界写成
可执行的检查，而不是写在文档里靠自觉。

用法：
    # 1) 草案体检：结构是否合规，并明确列出「还不能当真值」的原因
    python tools/annotation_draft.py check --draft data/incoming/draft.jsonl

    # 2) 评分 / 封存前的闸门：未人工复核直接退出码 2
    python tools/annotation_draft.py gate --draft data/incoming/draft.jsonl

    # 3) 人工复核完成后升级为真值；签字不足或框未校准则拒绝写文件
    python tools/annotation_draft.py promote --draft data/incoming/draft.jsonl \
        --reviewer alice --reviewer bob --out data/incoming/truth.jsonl

约定（与 docs/annotation.md 第 4 节一致）：
- 真值必须经至少两名**不同**复核人签字，且不得与草案标注者相同；
- 复核争议回看原图定稿，仍无法确定的标 `uncertain` 并计入分母，不得静默删除；
- 框必须精确到可用于 IoU，`coarse` 目视框要先人工校准；
- 升级后 `annotation_source=human_verified`、`label_version` 递增，旧草案保留。

退出码：0 = 通过（可带提醒），2 = 阻塞 / 用法错误。所有命令都不修改输入文件。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

# agent_textlayer_draft：从矢量 PDF 嵌入文字层（pdftotext -bbox）生成的机器草案。
# 与云 OCR / 被测解析器独立，但仍属草案，不允许自动签字、不能当真值。
DRAFT_SOURCES = {"agent_vision_draft", "agent_textlayer_draft", "human_draft"}
VERIFIED_SOURCE = "human_verified"
STATUSES = {"unreviewed", "in_review", "approved"}
REQUIRED = (
    "sample_id", "image", "image_width", "image_height", "box_space",
    "annotation_source", "annotator", "review_status", "label_version",
    "fields", "engineering_items",
)


def _load(path: Path) -> list[dict]:
    rows: list[dict] = []
    with path.open(encoding="utf-8") as handle:
        for number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as error:
                raise ValueError(f"{path}:{number} 不是合法 JSON：{error}") from error
            if not isinstance(row, dict):
                raise ValueError(f"{path}:{number} 必须是 JSON 对象")
            rows.append(row)
    if not rows:
        raise ValueError(f"{path} 里没有样本")
    return rows


def _box_ok(box, space: str) -> bool:
    if not isinstance(box, (list, tuple)) or len(box) != 4:
        return False
    if any(not isinstance(v, (int, float)) or isinstance(v, bool) for v in box):
        return False
    left, top, right, bottom = box
    if not (left < right and top < bottom):
        return False
    if space == "normalized":
        return all(0.0 <= v <= 1.0 for v in box)
    if space == "pixel":
        return all(v >= 0 for v in box)
    return False


def _structural_issues(row: dict) -> tuple[list[str], list[str]]:
    """返回 (阻塞项, 提醒项)：只查结构，不判断能不能当真值。"""
    blocking: list[str] = []
    warnings: list[str] = []
    sid = row.get("sample_id", "<无 sample_id>")

    for key in REQUIRED:
        if key not in row or row[key] is None:
            blocking.append(f"{sid}: 缺必填字段 {key}")
    if blocking:
        return blocking, warnings

    if row["annotation_source"] not in DRAFT_SOURCES | {VERIFIED_SOURCE}:
        blocking.append(f"{sid}: annotation_source={row['annotation_source']!r} 不在允许集合")
    if row["review_status"] not in STATUSES:
        blocking.append(f"{sid}: review_status={row['review_status']!r} 非法")
    if row["box_space"] not in {"pixel", "normalized"}:
        blocking.append(f"{sid}: box_space 必须是 pixel 或 normalized")
    if not isinstance(row["label_version"], int) or isinstance(row["label_version"], bool) or row["label_version"] < 0:
        blocking.append(f"{sid}: label_version 必须是 ≥0 的整数")
    if not isinstance(row["fields"], dict) or not isinstance(row["engineering_items"], list):
        blocking.append(f"{sid}: fields 必须是对象、engineering_items 必须是数组")

    reviewers = row.get("reviewers", [])
    if not isinstance(reviewers, list) or not all(isinstance(r, str) and r.strip() for r in reviewers):
        blocking.append(f"{sid}: reviewers 必须是非空字符串数组")

    for index, item in enumerate(row["engineering_items"], 1):
        if not isinstance(item, dict):
            blocking.append(f"{sid} 条目{index}: 必须是对象")
            continue
        if not item.get("raw_text"):
            blocking.append(f"{sid} 条目{index}: 缺 raw_text（原文必须抄录，不能只写解析值）")
        box = item.get("box")
        if box is None:
            warnings.append(f"{sid} 条目{index}: 无框，定位评分记为缺框、不按失败处理")
        elif not _box_ok(box, row["box_space"]):
            blocking.append(f"{sid} 条目{index}: box={box!r} 不是合法的 {row['box_space']} 框")
        elif item.get("box_precision") == "coarse":
            warnings.append(f"{sid} 条目{index}: 目视粗框，IoU 不可用，需人工校准")
        if item.get("uncertain"):
            warnings.append(f"{sid} 条目{index}: uncertain（{item.get('uncertain_reason', '未写原因')}），必须保留并计入分母")
    return blocking, warnings


def _truth_gate_issues(row: dict) -> list[str]:
    """草案要当真值用时，额外必须满足的条件。"""
    issues: list[str] = []
    sid = row.get("sample_id", "<无 sample_id>")
    if row.get("annotation_source") != VERIFIED_SOURCE:
        issues.append(f"{sid}: 来源仍是 {row.get('annotation_source')!r}，未经人工复核签发")
    if row.get("review_status") != "approved":
        issues.append(f"{sid}: review_status={row.get('review_status')!r}，未定稿")
    reviewers = [r for r in row.get("reviewers", []) if isinstance(r, str)]
    if len(set(reviewers)) < 2:
        issues.append(f"{sid}: 复核签字不足 2 名不同复核人（当前 {len(set(reviewers))} 名）")
    if row.get("annotator") in set(reviewers):
        issues.append(f"{sid}: 草案标注者 {row.get('annotator')!r} 不能复核自己")
    if not isinstance(row.get("label_version"), int) or row["label_version"] < 1:
        issues.append(f"{sid}: label_version 必须 ≥1（草案的 0 不能当真值）")
    coarse = [
        i for i, item in enumerate(row.get("engineering_items", []), 1)
        if isinstance(item, dict) and item.get("box_precision") == "coarse"
    ]
    if coarse:
        issues.append(f"{sid}: {len(coarse)} 条仍是目视粗框（序号 {coarse}），定位真值不可用")
    return issues


def command_check(args: argparse.Namespace) -> int:
    rows = _load(Path(args.draft))
    blocking: list[str] = []
    warnings: list[str] = []
    for row in rows:
        b, w = _structural_issues(row)
        blocking += b
        warnings += w
    for message in blocking:
        print("[阻塞] " + message, file=sys.stderr)
    for message in warnings:
        print("[提醒] " + message)
    print(f"草案结构：{len(rows)} 个样本，阻塞 {len(blocking)} 项，提醒 {len(warnings)} 项。")
    if blocking:
        return 2
    print("注意：结构合规 ≠ 可作真值。未复核草案禁止进入 test split 或成绩计算，请用 gate 复查。")
    return 0


def command_gate(args: argparse.Namespace) -> int:
    rows = _load(Path(args.draft))
    issues: list[str] = []
    for row in rows:
        b, _ = _structural_issues(row)
        issues += b
        if not b:
            issues += _truth_gate_issues(row)
    if issues:
        for message in issues:
            print("[阻断] " + message, file=sys.stderr)
        print(f"共 {len(issues)} 项：这批标注不能作为评分真值，也不能计入真实识别成绩。", file=sys.stderr)
        return 2
    print(f"{len(rows)} 个样本已通过人工复核闸门，可作为真值使用。")
    return 0


def command_promote(args: argparse.Namespace) -> int:
    rows = _load(Path(args.draft))
    reviewers = [r.strip() for r in args.reviewer if r.strip()]
    if len(set(reviewers)) < 2:
        print("至少两名不同复核人：--reviewer 传两次且不能同名。", file=sys.stderr)
        return 2
    if any(r == "workbuddy-agent" for r in reviewers):
        print("复核人不能是草案的智能体本身。", file=sys.stderr)
        return 2

    # 先全量校验，任何一项不通过都不写文件，避免产出半份「已签字」真值。
    problems: list[str] = []
    for row in rows:
        b, _ = _structural_issues(row)
        problems += b
        coarse = [
            i for i, item in enumerate(row.get("engineering_items", []), 1)
            if isinstance(item, dict) and (item.get("box_precision") == "coarse" or item.get("uncertain"))
        ]
        if coarse:
            problems.append(
                f"{row.get('sample_id')}: 条目 {coarse} 仍是粗框或 uncertain，"
                "须人工回看原图校准/定稿后才能签字"
            )
        if row.get("annotator") in reviewers:
            problems.append(f"{row.get('sample_id')}: 草案标注者不能复核自己")
    if problems:
        for message in problems:
            print("[拒绝签字] " + message, file=sys.stderr)
        return 2

    out = Path(args.out)
    if out.exists() and not args.force:
        print(f"{out} 已存在，确认覆盖请加 --force。", file=sys.stderr)
        return 2
    promoted = []
    for row in rows:
        row = dict(row)
        # 先留住草案原始来源，再改成 human_verified；
        # 顺序颠倒会把 promoted_from 也写成 human_verified，来源链就断了。
        origin = row.get("annotation_source")
        row["annotation_source"] = VERIFIED_SOURCE
        row["review_status"] = "approved"
        row["reviewers"] = reviewers
        row["label_version"] = int(row["label_version"]) + 1
        row["promoted_from"] = origin
        for item in row["engineering_items"]:
            item.pop("box_precision", None)
        promoted.append(row)

    out.parent.mkdir(parents=True, exist_ok=True)
    payload = "\n".join(json.dumps(r, ensure_ascii=False) for r in promoted) + "\n"
    fd, temporary = tempfile.mkstemp(prefix=out.name + ".", dir=str(out.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(payload)
        os.replace(temporary, out)
    except Exception:
        if os.path.exists(temporary):
            os.unlink(temporary)
        raise
    print(f"已签发 {len(promoted)} 个样本到 {out}，复核人 {', '.join(reviewers)}；原草案保留不动。")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    check = sub.add_parser("check", help="草案结构体检（不判断能否当真值）")
    check.add_argument("--draft", required=True)
    check.set_defaults(func=command_check)

    gate = sub.add_parser("gate", help="评分/封存前闸门：未人工复核即阻断")
    gate.add_argument("--draft", required=True)
    gate.set_defaults(func=command_gate)

    promote = sub.add_parser("promote", help="两名复核人签字后升级为真值")
    promote.add_argument("--draft", required=True)
    promote.add_argument("--reviewer", action="append", default=[], help="复核人，至少传两次且不同名")
    promote.add_argument("--out", required=True)
    promote.add_argument("--force", action="store_true")
    promote.set_defaults(func=command_promote)

    args = parser.parse_args()
    try:
        return args.func(args)
    except (OSError, ValueError) as error:
        print(f"读取失败：{error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
