"""通过隔离的本机 HTTP 服务验收封存图片，保存完整本地响应、耗时和原版导出。"""

import argparse
from contextlib import contextmanager
from hashlib import sha256
from importlib.metadata import version
from io import BytesIO
import json
import math
import os
from pathlib import Path
from statistics import median
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from time import perf_counter
from zipfile import BadZipFile

from openpyxl import load_workbook
import requests
from werkzeug.serving import make_server

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.dataset_seal import SealError, load_seal, verify_seal
from services.scoring import score, write_report
from tools.cloud_output_to_predictions import convert


def require(condition, message):
    if not condition:
        raise ValueError(message)


def save_json(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")


@contextmanager
def loopback(storage):
    # 此工具作为独立命令运行。导入应用前覆盖路径和模式，忽略项目 .env 中的云端选择。
    os.environ.update(
        HUAWEI_MODE="local", DRAWMIND_STORAGE_ROOT=str(storage),
        HUAWEI_AK="", HUAWEI_SK="", HUAWEI_PROJECT_ID="", USE_HUAWEI_NLP="0",
    )
    from app import app
    from serve import configuration_errors

    require(app.config["HUAWEI_MODE"] == "local", "仅支持本地模式")
    for key, folder in (("OUTPUT_FOLDER", "outputs"), ("UPLOAD_FOLDER", "uploads")):
        require(Path(app.config[key]).resolve() == storage / folder, "必须在独立进程使用隔离存储")
    errors = configuration_errors(app.config, "127.0.0.1")
    require(not errors, "、".join(errors))
    with make_server("127.0.0.1", 0, app) as server, requests.Session() as session:
        session.trust_env = False
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            def request(method, path, **kwargs):
                return session.request(
                    method, f"http://127.0.0.1:{server.server_port}{path}",
                    timeout=(5, 240), allow_redirects=False, **kwargs,
                )
            yield request
        finally:
            server.shutdown()
            worker.join()


def check_payload(data, expected_version=1):
    task = data["task"]
    require(data["status"] == "completed" and data["job_id"] == task["task_id"], "识别状态或编号错误")
    require(task["mode"] == "local" and task["coordinate_space"] == "original_pixels", "非本地原图坐标")
    require(data["provider"] == task["provider"] == data["result"]["provider"] == "rapidocr-ppocrv4",
            "识别来源不一致")
    require(data["result_version"] == task["result_version"] == expected_version, "结果版本错误")
    blocks = {b["block_id"]: b for b in data["blocks"]}
    require(len(blocks) == len(data["blocks"]), "证据编号重复")
    for b in blocks.values():
        require(0 <= b["left"] <= b["left"] + b["width"] <= task["image_width"]
                and 0 <= b["top"] <= b["top"] + b["height"] <= task["image_height"], "证据坐标越界")
    require(data["completeness"] == data["result"]["completeness"], "完整度快照不符")
    for kind in ("fields", "engineering_items", "issues"):
        require(data[kind] == data["result"][kind], f"{kind} 顶层与快照不符")
        for row in data[kind]:
            require(all(key in blocks for key in row.get("source_block_ids") or []), "引用了不存在的证据块")
    return {kind: len(data[kind]) for kind in ("blocks", "fields", "engineering_items", "issues")}


def check_workbook(content, data):
    book = load_workbook(BytesIO(content), read_only=True)
    try:
        require(len(book.sheetnames) == 10, "缺少工作表")
        for sheet in book:
            rows = sheet.values
            header = list(next(rows))
            columns = [header.index(k) for k in ("任务编号", "结果版本", "任务提供方", "运行模式")]
            for row in rows:
                require([row[i] for i in columns] == [data["job_id"], data["result_version"], data["provider"], "local"],
                        f"{sheet.title} 任务或版本不一致")
        for name, kind, key in (("工程条目", "engineering_items", "item_id"), ("OCR证据", "blocks", "block_id"),
                                ("字段复核", "fields", "field_id"), ("校核问题", "issues", "issue_id")):
            ids = [row[0] for row in book[name].iter_rows(min_row=2, values_only=True) if row[0]]
            require(ids == [row[key] for row in data[kind]], f"{name} 编号不一致")
    finally:
        book.close()


def run_page(request, storage, out, image, row):
    # 文件名不携带零件信息。图片是推理的唯一输入，真值只在评分时读取。
    data = image.read_bytes()
    require(sha256(data).hexdigest() == row["image_sha256"], "待上传文件与封存不符")
    name = row["id"]
    elapsed = row["ms"]
    start = perf_counter()
    response = request("POST", "/api/recognize", files={"file": ("drawing" + image.suffix, data)})
    elapsed["recognize"] = round((perf_counter() - start) * 1000, 2)
    row["http"]["recognize"] = response.status_code
    (out / "outputs" / f"{name}.json").write_bytes(response.content)
    require(response.status_code == 200, f"识别接口 HTTP {response.status_code}")
    payload = response.json()
    row["counts"] = check_payload(payload)
    require(payload["task"]["image_width"] == row["width"] and payload["task"]["image_height"] == row["height"],
            "返回的原图尺寸与封存不符")
    job = row["job_id"] = payload["job_id"]
    raw = (storage / "outputs" / f"{job}.ocr.json").read_bytes()
    (out / "outputs" / f"{name}.ocr.json").write_bytes(raw)
    row["ocr_sha256"] = sha256(raw).hexdigest()
    require(json.loads(raw)["mode"] == "local", "识别原文来源不符")
    for key, path, suffix in [
        ("task", f"/api/tasks/{job}?result_version=1", "json"),
        ("export", f"/api/export/{job}?result_version=1", "xlsx"),
    ]:
        before = perf_counter()
        res = request("GET", path)
        elapsed[key] = round((perf_counter() - before) * 1000, 2)
        row["http"][key] = res.status_code
        require(res.status_code == 200, f"{key} HTTP {res.status_code}")
        (out / key / f"{name}.{suffix}").write_bytes(res.content)
        if key == "task":
            require(res.json() == payload, "任务回读与原响应不一致")
        else:
            elapsed["total"] = round((perf_counter() - start) * 1000, 2)
            require(res.headers.get("X-Task-Id") == job and res.headers.get("X-Result-Version") == "1",
                    "导出版本头不一致")
            check_workbook(res.content, payload)
            row["xlsx_sha256"] = sha256(res.content).hexdigest()
    row["status"] = "ok"


def check_revision(request, out, row):
    """仅在隔离库里改复核状态。不得改值、代替人工确认或用第二版评分。"""
    name, job = row["id"], row["job_id"]
    original = json.loads((out / "outputs" / f"{name}.json").read_bytes())
    require(original["fields"], "任务快照缺少可复核的字段占位")
    field = next((f for f in original["fields"] if f["value"]), original["fields"][0])
    body = {"field_id": field["field_id"], "review_status": "needs_review", "result_version": 1,
            "reason": "自动化版本检查，仅标记待复核，未人工审定"}
    folder = out / "revisions" / name
    folder.mkdir(parents=True)
    save_json(folder / "request.json", body)
    base = f"/api/tasks/{job}"
    results = {}
    for key, method, url, status in [
        ("patch", "PATCH", base + "/fields", 200),
        ("conflict", "PATCH", base + "/fields", 409),
        ("current", "GET", base, 200),
        ("history", "GET", base + "?result_version=1", 200),
        ("export", "GET", f"/api/export/{job}?result_version=2", 200),
    ]:
        res = request(method, url, **({"json": body} if method == "PATCH" else {}))
        row.setdefault("revision_http", {})[key] = res.status_code
        suffix = "xlsx" if key == "export" else "json"
        (folder / f"{key}.{suffix}").write_bytes(res.content)
        require(res.status_code == status, f"复核 {key} 返回 {res.status_code}")
        if key == "export":
            require(res.headers.get("X-Task-Id") == job and res.headers.get("X-Result-Version") == "2",
                    "复核后导出版本头不一致")
            check_workbook(res.content, results["current"])
        else:
            results[key] = res.json()
    updated = results["patch"]
    check_payload(updated, expected_version=2)
    require(updated == results["current"] and original == results["history"], "修订快照回读不一致")
    require(updated["blocks"] == original["blocks"] and updated["engineering_items"] == original["engineering_items"],
            "修订覆盖了原始证据或工程条目")
    saved = next((f for f in updated["fields"] if f["field_id"] == field["field_id"]), None)
    require(saved is not None and saved["review_status"] == body["review_status"], "复核字段状态错误")
    require([(f["field_id"], f["value"]) for f in updated["fields"]]
            == [(f["field_id"], f["value"]) for f in original["fields"]], "复核时字段值发生变化")
    row["revision_checked"] = True


def summarize(rows):
    result = {}
    for key in ("recognize", "task", "export", "total"):
        values = sorted(row["ms"][key] for row in rows if row["status"] == "ok")
        if values:
            result[key] = {"median": round(median(values), 2), "p95": values[math.ceil(len(values)*0.95)-1],
                           "max": values[-1]}
    return result


def run(args):
    root, out = args.data_root or args.seal.parent, args.out
    seal = load_seal(args.seal)
    problems = verify_seal(seal, root)
    if problems:
        raise SealError(problems)
    images = [s for s in seal["samples"] if s["split"] == args.split]
    require(images, "指定分组为空")
    hashes = {f["sample_id"]: f["sha256"] for f in seal["files"]}
    out.mkdir(parents=True, exist_ok=False)
    for folder in ("outputs", "task", "export"):
        (out / folder).mkdir()
    rows = []
    manifest = {"seal_digest": seal["digest"], "split": args.split, "mode": "local",
                "engine": version("rapidocr-onnxruntime"), "pages": rows}
    with TemporaryDirectory(dir=out.resolve()) as tmp, loopback(Path(tmp)) as request:
        health = request("GET", "/api/health")
        require(health.json().get("ocr_mode") == "local", "未处于本地识别模式")
        (out / "health.json").write_bytes(health.content)
        for i, sample in enumerate(images, 1):
            sample_id = sample["sample_id"]
            row = {"id": f"page-{i:03d}", "sample_id": sample_id, "image_sha256": hashes[sample_id],
                   "width": sample["image_width"], "height": sample["image_height"],
                   "status": "failed", "ms": {}, "http": {}}
            rows.append(row)
            try:
                run_page(request, Path(tmp), out, root / sample["image"], row)
            except (ValueError, OSError, KeyError, BadZipFile, requests.RequestException) as exc:
                row["error"] = f"{type(exc).__name__}: {str(exc)[:180]}"
            save_json(out / "manifest.json", manifest)
            print(f"{i}/{len(images)} {sample_id} {row['status']} {row['ms']}", flush=True)
        listed = set()
        for page in range(1, math.ceil(len(rows) / 100) + 1):
            res = request("GET", f"/api/drawings?page={page}&page_size=100")
            (out / f"drawings-{page}.json").write_bytes(res.content)
            for item in res.json()["items"]:
                require(item["mode"] == "local" and item["result_version"] == 1, "图纸库模式或版本错误")
                listed.add(item["task_id"])
        if args.revision_check:
            for row in rows:
                if row["status"] != "ok":
                    continue
                try:
                    check_revision(request, out, row)
                except (ValueError, OSError, KeyError, BadZipFile, requests.RequestException) as exc:
                    row["revision_error"] = f"{type(exc).__name__}: {str(exc)[:180]}"
            manifest["revisions_checked"] = sum(bool(row.get("revision_checked")) for row in rows)
    manifest["library_matches"] = listed == {r["job_id"] for r in rows if r.get("job_id")}
    manifest["timing_ms"] = summarize(rows)
    manifest["completed"] = sum(row["status"] == "ok" for row in rows)
    save_json(out / "manifest.json", manifest)
    # 只使用识别 POST 的原始响应和真实任务映射。无预测的封存样本仍参与评分。
    predictions = out / "predictions.jsonl"
    mapping = {row["id"]: row["sample_id"] for row in rows if row.get("ocr_sha256")}
    if mapping:
        with TemporaryDirectory(dir=out) as folder:
            for name in mapping:
                for suffix in (".json", ".ocr.json"):
                    filename = name + suffix
                    (Path(folder) / filename).write_bytes((out / "outputs" / filename).read_bytes())
            convert(Path(folder), args.seal, predictions, mapping=mapping, data_root=root)
    else:
        predictions.write_text("", encoding="utf-8")
    report = score(args.seal, predictions, data_root=root, split=args.split)
    write_report(report, out / "score.json", out / "score.md")
    print(f"本地整页 HTTP 实测 {manifest['completed']}/{len(rows)}，工程条目 {report['items']['micro']}")
    require(manifest["library_matches"] and manifest["completed"] == len(rows), "存在未通过的页面或图纸库不符")
    if args.revision_check:
        require(manifest["revisions_checked"] == len(rows), "存在未通过的复核回读或冲突检查")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seal", type=Path, required=True, help="封存文件")
    parser.add_argument("--data-root", type=Path, help="默认使用封存目录")
    parser.add_argument("--split", choices=("dev", "validation", "test"), required=True)
    parser.add_argument("--out", type=Path, required=True, help="尚不存在的响应与报告目录")
    parser.add_argument("--revision-check", action="store_true", help="额外检查每页的复核、版本冲突与历史导出")
    run(parser.parse_args())
