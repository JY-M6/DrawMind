"""校验并打包首批已签发真值（10 张原版底图 + 10 份 JSONL + 签名记录 + SHA256SUMS）。

用于收尾 PR #42 的生成物交付问题：
- 只打包固定签发的原版输入资产与校验清单，不包含可重建的叠加图、网页或临时测试产物；
- 打包前强制校验 JSONL LF 换行、PNG 原版哈希、图像尺寸与 ``annotation_draft.py gate`` 10/10 通过；
- ZIP 采用固定时间戳与排序，使同一批输入在任意机器上复算得到确定性 SHA256。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Any

from PIL import Image

HERE = Path(__file__).resolve().parent
INCOMING_DIR = HERE.parent
REPO_ROOT = INCOMING_DIR.parent.parent
DEFAULT_TRUTH_DIR = INCOMING_DIR / "truth"
GATE_SCRIPT = REPO_ROOT / "tools" / "annotation_draft.py"
FIXED_ZIP_TIME = (2026, 11, 22, 0, 0, 0)


def sha256_bytes(data: bytes) -> str:
    """计算字节串的小写 SHA256 摘要。"""
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    """读取文件字节并计算小写 SHA256 摘要。"""
    return sha256_bytes(path.read_bytes())


def load_sha256sums(sums_path: Path) -> dict[str, str]:
    """解析标准 ``<sha256>  <relpath>`` 清单文件。"""
    raw = sums_path.read_bytes()
    if b"\r\n" in raw:
        raise ValueError(f"{sums_path} 包含 CRLF 换行，期望 LF 以保持跨平台哈希一致")
    mapping: dict[str, str] = {}
    for lineno, line in enumerate(raw.decode("utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        parts = line.split("  ", 1)
        if len(parts) != 2 or len(parts[0]) != 64:
            raise ValueError(f"{sums_path}:{lineno} 格式错误：{line!r}")
        digest, relpath = parts
        if relpath in mapping:
            raise ValueError(f"{sums_path}:{lineno} 重复路径：{relpath}")
        mapping[relpath] = digest.lower()
    return mapping


def _run_gate_check(jsonl_path: Path) -> None:
    """调用仓库内 ``tools/annotation_draft.py gate`` 检查单份真值。"""
    env = dict(os.environ)
    env.setdefault("PYTHONUTF8", "1")
    proc = subprocess.run(
        [sys.executable, str(GATE_SCRIPT), "gate", "--draft", str(jsonl_path)],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if proc.returncode != 0:
        detail = (proc.stdout + "\n" + proc.stderr).strip()
        raise ValueError(f"gate 校验失败（{jsonl_path.name}）：{detail}")


def verify_signed_truth(
    truth_dir: Path = DEFAULT_TRUTH_DIR,
    *,
    run_gate: bool = True,
) -> dict[str, Any]:
    """校验签发真值目录完整性、字节哈希、图像尺寸、dev 口径与 gate 结果。"""
    truth_dir = truth_dir.resolve()
    record_path = truth_dir / "签名记录.json"
    sums_path = truth_dir / "SHA256SUMS.txt"
    if not record_path.is_file():
        raise ValueError(f"缺少签名记录文件：{record_path}")
    if not sums_path.is_file():
        raise ValueError(f"缺少哈希清单文件：{sums_path}")

    rec_bytes = record_path.read_bytes()
    rec = json.loads(rec_bytes.decode("utf-8"))
    files = rec.get("files") or []
    errors: list[str] = []

    if rec.get("samples") != len(files) or len(files) == 0:
        errors.append(f"签名记录 samples={rec.get('samples')} 与 files={len(files)} 不一致")

    total_items = 0
    expected_files: dict[str, str] = {"签名记录.json": sha256_bytes(rec_bytes)}
    verified_parts: list[str] = []

    for item in files:
        part = str(item.get("part_number") or "")
        jsonl_name = f"{part}_标注草案.jsonl"
        jsonl_path = truth_dir / jsonl_name
        img_name = str(item.get("image") or "")
        img_rel = f"img/{img_name}"
        img_path = truth_dir / "img" / img_name

        if not jsonl_path.is_file():
            errors.append(f"缺少签发 JSONL：{jsonl_path}")
            continue
        jbytes = jsonl_path.read_bytes()
        if b"\r\n" in jbytes:
            errors.append(f"{jsonl_name} 包含 CRLF，必须保持 LF 字节以匹配签名哈希")
        jhash = sha256_bytes(jbytes)
        if jhash != item.get("sha256"):
            errors.append(f"{jsonl_name} SHA256 不匹配：实际 {jhash} != 记录 {item.get('sha256')}")
        expected_files[jsonl_name] = jhash

        lines = jbytes.decode("utf-8").splitlines()
        if len(lines) != 1:
            errors.append(f"{jsonl_name} 期望单行 JSONL，实际 {len(lines)} 行")
            continue
        row = json.loads(lines[0])
        if row.get("review_status") != "approved":
            errors.append(f"{jsonl_name} review_status={row.get('review_status')} != approved")
        if int(row.get("label_version") or 0) < 1:
            errors.append(f"{jsonl_name} label_version={row.get('label_version')} < 1")
        if row.get("split") != "dev":
            errors.append(f"{jsonl_name} split={row.get('split')} != dev（当前批次仅作 dev 校准）")

        items_list = row.get("engineering_items") or []
        total_items += len(items_list)
        if len(items_list) != item.get("items"):
            errors.append(f"{jsonl_name} 条目数 {len(items_list)} != 记录 {item.get('items')}")

        if not img_path.is_file():
            errors.append(f"缺少原版签发底图：{img_path}")
            continue
        ihash = sha256_file(img_path)
        if ihash != item.get("image_sha256"):
            errors.append(f"{img_rel} SHA256 不匹配：实际 {ihash} != 记录 {item.get('image_sha256')}")
        if row.get("file_sha256") and row.get("file_sha256") != item.get("image_sha256"):
            errors.append(
                f"{jsonl_name} file_sha256={row.get('file_sha256')} != image_sha256={item.get('image_sha256')}"
            )
        expected_files[img_rel] = ihash

        try:
            with Image.open(img_path) as im:
                width, height = im.size
        except Exception as exc:
            errors.append(f"{img_rel} 无法作为有效图像读取：{exc}")
        else:
            if (width, height) != (row.get("image_width"), row.get("image_height")):
                errors.append(
                    f"{img_rel} 尺寸 {(width, height)} 与 JSONL 声明 {(row.get('image_width'), row.get('image_height'))} 不一致"
                )

        if run_gate:
            try:
                _run_gate_check(jsonl_path)
            except ValueError as exc:
                errors.append(str(exc))

        verified_parts.append(part)

    if total_items != rec.get("items"):
        errors.append(f"累计条目数 {total_items} != 签名记录 {rec.get('items')}")

    sums_map = load_sha256sums(sums_path)
    if set(sums_map.keys()) != set(expected_files.keys()):
        missing = sorted(set(expected_files.keys()) - set(sums_map.keys()))
        extra = sorted(set(sums_map.keys()) - set(expected_files.keys()))
        errors.append(f"SHA256SUMS.txt 覆盖文件不一致：missing={missing}, extra={extra}")
    else:
        for relpath, digest in expected_files.items():
            if sums_map[relpath] != digest:
                errors.append(
                    f"SHA256SUMS.txt 中 {relpath} 摘要过时：{sums_map[relpath]} != {digest}"
                )

    if errors:
        raise ValueError("签发真值校验失败：\n- " + "\n- ".join(errors))

    return {
        "truth_dir": str(truth_dir),
        "samples": len(verified_parts),
        "items": total_items,
        "split": "dev",
        "files_verified": len(expected_files) + 1,
        "record_sha256": expected_files["签名记录.json"],
        "sums_sha256": sha256_file(sums_path),
        "gate_passed": run_gate,
        "parts": verified_parts,
    }


def build_signed_package(
    truth_dir: Path = DEFAULT_TRUTH_DIR,
    out_zip: Path = REPO_ROOT / "核验记录" / "batch1-truth-signed-v1.zip",
    *,
    run_gate: bool = True,
) -> dict[str, Any]:
    """校验全部签发资产后生成固定哈希的 ZIP 交付包。"""
    summary = verify_signed_truth(truth_dir, run_gate=run_gate)
    truth_dir = Path(summary["truth_dir"])
    out_zip = out_zip.resolve()
    out_zip.parent.mkdir(parents=True, exist_ok=True)

    rel_paths = sorted(load_sha256sums(truth_dir / "SHA256SUMS.txt").keys())
    rel_paths.append("SHA256SUMS.txt")
    rel_paths = sorted(set(rel_paths))

    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel in rel_paths:
            src = truth_dir / rel
            info = zipfile.ZipInfo(filename=rel, date_time=FIXED_ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zf.writestr(info, src.read_bytes())

    summary["zip_path"] = str(out_zip)
    summary["zip_sha256"] = sha256_file(out_zip)
    summary["zip_bytes"] = out_zip.stat().st_size
    summary["archived_files"] = len(rel_paths)
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="校验并打包首批已签发真值与原版底图")
    parser.add_argument("--truth-dir", type=Path, default=DEFAULT_TRUTH_DIR, help="真值目录（默认 data/incoming/truth）")
    parser.add_argument("--verify", action="store_true", help="执行全量校验（未指定 --out 时默认执行）")
    parser.add_argument("--skip-gate", action="store_true", help="仅做哈希与字段检查，跳过 gate 子进程")
    parser.add_argument("--out", type=Path, default=None, help="输出固定打包 ZIP 路径")
    parser.add_argument("--json", action="store_true", help="输出 JSON 摘要")
    args = parser.parse_args(argv)

    run_gate = not args.skip_gate
    try:
        if args.out is not None:
            result = build_signed_package(args.truth_dir, args.out, run_gate=run_gate)
        else:
            result = verify_signed_truth(args.truth_dir, run_gate=run_gate)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(
            f"签发真值校验 PASS：samples={result['samples']}, items={result['items']}, "
            f"files={result['files_verified']}, split={result['split']}, gate={result['gate_passed']}"
        )
        print(f"SHA256SUMS.txt sha256={result['sums_sha256']}")
        if "zip_path" in result:
            print(
                f"已打包（{result['archived_files']} 个文件，{result['zip_bytes']} 字节）：{result['zip_path']}"
            )
            print(f"ZIP sha256={result['zip_sha256']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
