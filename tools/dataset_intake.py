"""图到位后的入库与合格判定：只填事实，不猜内容。

用法：
    # 1) 图到了，生成待填标注骨架（摘要、像素尺寸、相对路径自动填好，其余留空）
    python tools/dataset_intake.py init --images data/incoming --out data/incoming/annotations.jsonl

    # 2) 标注填完，判定这包输入是否合格（只报告，不写文件）
    python tools/dataset_intake.py check --root data/incoming \
        --annotations data/incoming/annotations.jsonl --target 20

两条命令的边界：

- `init` 只写**能从文件本身得到的事实**：相对路径、SHA-256、像素宽高。
  许可、来源、合成/真实、分组、条目一律留 null——替标注员猜一个，
  等于把没有授权或没有标注的图混进评测。
- `check` **复用封存层的校验**（同一条规则，不另写一套），另外补三件封存不管的事：
  目标规模对照、有没有 test split、有没有「有图没标注」。

退出码：0 = 合格（可以有提醒项），2 = 有阻塞项 / 用法错误。`check` 不写任何文件。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from services.dataset_seal import (  # noqa: E402
    SealError,
    _sha256_file,
    build_seal,
    read_dataset,
)

IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp")


def _image_files(directory: Path) -> list[Path]:
    return sorted(
        path
        for path in directory.rglob("*")
        if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES
    )


def _pixel_size(path: Path) -> tuple[int | None, int | None]:
    """读像素宽高；读不出来返回 (None, None)，由 check 报「图片无法解码」。"""

    try:
        from PIL import Image

        with Image.open(path) as image:
            return int(image.width), int(image.height)
    except Exception:  # noqa: BLE001 - 坏图不该中断整批扫描
        return None, None


def _sample_id(relative: Path) -> str:
    """由相对路径生成稳定编号：可追溯，且不依赖标注顺序。"""

    stem = relative.with_suffix("").as_posix()
    cleaned = "".join("-" if character in " /\\" else character for character in stem)
    return cleaned.strip("-") or "sample"


def command_init(arguments: argparse.Namespace) -> int:
    images = Path(arguments.images)
    if not images.is_dir():
        print(f"图片目录不存在：{images}", file=sys.stderr)
        return 2

    root = Path(arguments.root) if arguments.root else images
    out = Path(arguments.out)
    if out.exists() and not arguments.force:
        print(f"{out} 已存在。它会覆盖已填的标注，确认重来请加 --force。", file=sys.stderr)
        return 2

    files = _image_files(images)
    if not files:
        print(f"{images} 里没有找到图片（支持 {'/'.join(IMAGE_SUFFIXES)}）。", file=sys.stderr)
        return 2

    rows: list[dict] = []
    undecodable: list[str] = []
    for path in files:
        relative = path.relative_to(root) if path.is_relative_to(root) else path
        width, height = _pixel_size(path)
        if width is None:
            undecodable.append(relative.as_posix())
        rows.append(
            {
                "sample_id": _sample_id(relative),
                "image": relative.as_posix(),
                # 以下四项必须由人确认：授权、来源、合成/真实、分组。
                # 这里留 null 而不是默认值，check 会把它们逐条报出来。
                "source": None,
                "license": None,
                "kind": None,
                "group": None,
                "split": None,
                # label_version 是标注轮次，从 1 起；改过标注要递增，check 会核对它是 ≥1 的整数。
                "label_version": 1,
                "box_space": "pixel",
                "image_width": width,
                "image_height": height,
                # 文件摘要能让人在标注前就核对「审的是不是这张图」，也是查重依据。
                "file_sha256": _sha256_file(path),
                "fields": [],
                "engineering_items": [],
            }
        )

    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n",
        encoding="utf-8",
    )
    print(f"已生成标注骨架：{out}（{len(rows)} 张图）")
    print("下一步：逐张填 source / license / kind / group，再补 fields 与 engineering_items。")
    print(f"填完运行：python tools/dataset_intake.py check --root {root} --annotations {out}")
    if undecodable:
        print(f"注意：{len(undecodable)} 张图无法解码，已照样登记：{undecodable[:5]}")
    return 0


def _collect_blocking(root: Path, annotations: Path) -> tuple[list[str], list, list[str]]:
    """复用封存层校验拿阻塞项，同时返回原始条目与清单问题。"""

    entries: list[dict] = []
    read_problems: list[str] = []
    try:
        entries = [entry for entry in read_dataset(annotations) if isinstance(entry, dict)]
    except SealError as error:
        read_problems.extend(error.problems)
    except OSError as error:
        read_problems.append(f"读不到清单：{error}")

    blocking: list[str] = []
    if read_problems:
        blocking.extend(read_problems)
    else:
        try:
            build_seal(root, annotations, "readiness")
        except SealError as error:
            blocking.extend(error.problems)
    return blocking, entries, read_problems


def _collect_warnings(
    root: Path,
    annotations: Path,
    entries: list[dict],
    *,
    target: int | None,
    require_test: bool,
) -> tuple[list[str], dict]:
    warnings: list[str] = []
    facts: dict = {}

    splits: dict[str, int] = {}
    kinds: dict[str, int] = {}
    items_total = 0
    items_without_box = 0
    empty_samples: list[str] = []
    for entry in entries:
        split = str(entry.get("split") or "").strip()
        if split:
            splits[split] = splits.get(split, 0) + 1
        kind = str(entry.get("kind") or "").strip()
        if kind:
            kinds[kind] = kinds.get(kind, 0) + 1
        items = entry.get("engineering_items") or []
        if not items:
            empty_samples.append(str(entry.get("sample_id")))
        for item in items:
            if not isinstance(item, dict):
                continue
            items_total += 1
            if item.get("box") is None:
                items_without_box += 1

    facts["samples"] = len(entries)
    facts["splits"] = dict(sorted(splits.items()))
    facts["kinds"] = dict(sorted(kinds.items()))
    facts["items"] = items_total
    facts["items_without_box"] = items_without_box

    if target is not None and len(entries) < target:
        warnings.append(f"样本数 {len(entries)} < 目标 {target}，还差 {target - len(entries)} 张")
    if not splits.get("test"):
        message = "没有 test split，只能出开发验证成绩"
        warnings.append(("【阻塞】" if require_test else "") + message)
    if empty_samples:
        warnings.append(
            f"{len(empty_samples)} 个样本还没有任何工程条目：{empty_samples[:5]}"
        )
    if items_total and items_without_box:
        ratio = items_without_box / items_total
        warnings.append(
            f"{items_without_box}/{items_total} 条条目没有证据框（{ratio:.0%}），"
            "定位指标只能覆盖带框的条目"
        )

    referenced = {
        str(entry.get("image") or "").replace("\\", "/")
        for entry in entries
        if entry.get("image")
    }
    on_disk = {
        path.relative_to(root).as_posix()
        for path in _image_files(root)
        if path.is_relative_to(root)
    }
    unreferenced = sorted(on_disk - referenced)
    if unreferenced:
        warnings.append(
            f"{len(unreferenced)} 张图在目录里但没进清单（未标注）：{unreferenced[:5]}"
        )
    facts["images_on_disk"] = len(on_disk)
    facts["images_unreferenced"] = len(unreferenced)

    if require_test and splits.get("test"):
        warnings = [text for text in warnings if not text.startswith("【阻塞】")]
    return warnings, facts


def command_check(arguments: argparse.Namespace) -> int:
    root = Path(arguments.root)
    annotations = Path(arguments.annotations)
    if not root.is_dir():
        print(f"数据根目录不存在：{root}", file=sys.stderr)
        return 2
    if not annotations.is_file():
        print(f"清单不存在：{annotations}", file=sys.stderr)
        return 2

    blocking, entries, _ = _collect_blocking(root, annotations)
    warnings, facts = _collect_warnings(
        root,
        annotations,
        entries,
        target=arguments.target,
        require_test=arguments.require_test,
    )
    missing_test = any(text.endswith("只能出开发验证成绩") and text.startswith("【阻塞】") for text in warnings)
    if missing_test:
        blocking.append("没有 test split（--require-test）")
    warnings = [text for text in warnings if not text.startswith("【阻塞】")]

    ready = not blocking
    report = {
        "root": str(root),
        "annotations": str(annotations),
        "ready": ready,
        "target": arguments.target,
        "facts": facts,
        "blocking": blocking,
        "warnings": warnings,
    }

    if arguments.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"输入合格判定：{annotations}")
        print(f"  数据根目录：{root}")
        print(f"  样本 {facts['samples']} 个"
              + (f"（目标 {arguments.target}）" if arguments.target is not None else ""))
        if facts["splits"]:
            print("  分配：" + "、".join(f"{name} {count}" for name, count in facts["splits"].items()))
        if facts["kinds"]:
            print("  数据性质：" + "、".join(f"{name} {count}" for name, count in facts["kinds"].items()))
        print(f"  条目 {facts['items']} 条，其中无框 {facts['items_without_box']} 条")
        print(f"  目录图片 {facts['images_on_disk']} 张，未进清单 {facts['images_unreferenced']} 张")
        print()
        if blocking:
            print(f"阻塞项（{len(blocking)} 条，修完才能入库）")
            for problem in blocking:
                print(f"  - {problem}")
        else:
            print("阻塞项：无")
        print()
        if warnings:
            print(f"提醒（{len(warnings)} 条，不阻止入库，但会影响能不能出成绩）")
            for warning in warnings:
                print(f"  - {warning}")
        else:
            print("提醒：无")
        print()
        print("结论：" + ("可以入库（仍有提醒项）" if ready and warnings else "可以入库" if ready else "现在不能入库"))

    return 0 if ready else 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="图到位后的入库与合格判定：init 生成待填骨架，check 判定能否入库。"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    init = subparsers.add_parser("init", help="扫描图片，生成待填标注骨架")
    init.add_argument("--images", required=True, help="图片目录")
    init.add_argument("--root", default="", help="数据集根目录（image 路径相对它，默认同 --images）")
    init.add_argument("--out", required=True, help="输出的标注清单 annotations.jsonl")
    init.add_argument("--force", action="store_true", help="覆盖已存在的清单（会丢掉已填内容）")
    init.set_defaults(handler=command_init)

    check = subparsers.add_parser("check", help="判定一包输入是否合格（不写文件）")
    check.add_argument("--root", required=True, help="数据根目录")
    check.add_argument("--annotations", required=True, help="标注清单 annotations.jsonl")
    check.add_argument("--target", type=int, default=None, help="目标样本数，例如 20")
    check.add_argument("--require-test", action="store_true", help="把「没有 test split」当作阻塞项")
    check.add_argument("--json", action="store_true", help="输出机器可读 JSON")
    check.set_defaults(handler=command_check)

    return parser


def main(argv: list[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    try:
        return int(arguments.handler(arguments))
    except SealError as error:
        print(str(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
