from __future__ import annotations

import json
import re
import uuid
import warnings
from dataclasses import replace
from datetime import datetime
from hashlib import sha256
from pathlib import Path

from flask import Flask, jsonify, render_template, request, send_file
from PIL import Image
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.utils import secure_filename

from config import Config
from services.cloud_input import cloud_image_error
from services.excel_exporter import REVIEW_ARTIFACT, export_excel_stream
from services.extractor import extract_structured
from services.item_review import validate_item_patch
from services.ocr_model import MAX_PIXELS
from services.ocr_provider import DEMO_DRAWING_TEXT, build_ocr_provider
from services.page_rotation import working_png
from services.revisions import apply_engineering_patch, apply_patch, prepare_task, validate_patch
from services.task_store import RevisionError, create_snapshot, list_drawings, load_snapshot, revise_snapshot

app = Flask(__name__)
app.config.from_object(Config)
Path(app.config["UPLOAD_FOLDER"]).mkdir(parents=True, exist_ok=True)
Path(app.config["OUTPUT_FOLDER"]).mkdir(parents=True, exist_ok=True)


def _allowed_file(filename: str) -> bool:
    return (
        "." in filename
        and filename.rsplit(".", 1)[1].lower() in app.config["ALLOWED_EXTENSIONS"]
    )


def _upload_folder() -> Path:
    return Path(app.config["UPLOAD_FOLDER"])


def _output_folder() -> Path:
    return Path(app.config["OUTPUT_FOLDER"])


def _ensure_storage_dirs() -> None:
    _upload_folder().mkdir(parents=True, exist_ok=True)
    _output_folder().mkdir(parents=True, exist_ok=True)


def _json_path(job_id: str) -> Path:
    return _output_folder() / f"{job_id}.json"


def _load_job(job_id: str, version=None) -> dict | None:
    snapshot = load_snapshot(_output_folder(), job_id, version)
    if snapshot is not None:
        return snapshot
    path = _json_path(job_id)
    if not path.exists() or version not in (None, 1):
        return None
    return prepare_task(json.loads(path.read_text(encoding="utf-8")))


def _demo_samples() -> list[dict[str, str]]:
    # 只放本期范围内的二维机械零件图；电路图等已在校核口径中声明不在本期范围。
    return [
        {
            "id": "mechanical_shaft",
            "name": "传动轴组件",
            "kind": "机械图",
            "url": "/static/samples/mechanical_shaft.png",
            "filename": "mechanical_shaft.png",
            "text": "零件号：JX-2024-001\n图纸名称：传动轴组件\n材料：45钢\n尺寸：Ø32×120，M8×1.25，R5，120±0.05 mm\n数量：2\n表面处理：发黑\n技术要求\n1. 未注圆角R2。\n2. 未注公差按GB/T 1804-m执行。\n3. 安装前去除毛刺。\n备注：装配时注意方向标记。\nDWG-2024-001-A",
        },
        {
            "id": "cover_plate",
            "name": "端盖",
            "kind": "机械图",
            "url": "/static/samples/cover_plate.png",
            "filename": "cover_plate.png",
            "text": "零件号：FG-2024-018\n图纸名称：端盖\n材料：HT200\n尺寸：Ø500，Ø180，4-Ø20，R10，Ra3.2\n数量：1\n表面处理：发黑\n技术要求\n1. 未注圆角 R3。\n2. 未注公差按 GB/T 1804-m 执行。\n3. 去毛刺。\n备注：配合面不得有划伤。",
        },
        {
            "id": "bracket",
            "name": "安装支架",
            "kind": "机械图",
            "url": "/static/samples/bracket.png",
            "filename": "bracket.png",
            "text": "零件号：ZJ-2024-007\n图纸名称：安装支架\n材料：Q235\n尺寸：80×60，M8，C2，Ra3.2\n数量：2\n表面处理：镀锌\n技术要求\n1. 未注倒角 C1。\n2. 未注公差按 GB/T 1804-m 执行。\n3. 焊接后校平。\n备注：孔位对称。",
        },
    ]


def _coordinates_within_image(block, image_width: int, image_height: int) -> bool:
    """坐标必须落在原图范围内；四点与矩形都要检查，越界不截断。

    非法四点已在适配器内清零；这里再校验一次，覆盖矩形输入越界的情况，
    避免前端用矩形补框，把无效坐标显示成有效证据。
    """

    if block.polygon:
        points = [(point["x"], point["y"]) for point in block.polygon]
    else:
        if block.width <= 0 or block.height <= 0:
            return False
        points = [
            (block.left, block.top),
            (block.left + block.width, block.top + block.height),
        ]
    return all(0 <= x <= image_width and 0 <= y <= image_height for x, y in points)


def _restore_original_pixel_frame(result, blocks, rotation):
    """Map every displayed geometry back; a bad block stays text-only, never clipped."""
    mapped = []
    invalid = 0
    for block in blocks:
        try:
            mapped.append(rotation.original_block(block))
        except (ValueError, OverflowError):
            invalid += 1
            mapped.append(replace(block, polygon=None, left=0.0, top=0.0, width=0.0, height=0.0))
    for region in result.get("regions", []):
        if not region.get("bbox"):
            continue
        try:
            region["bbox"] = rotation.original_bbox(region["bbox"])
        except (ValueError, OverflowError):
            region["bbox"] = None
    for key in ("image_meta", "region_meta"):
        result.setdefault(key, {}).update(image_width=rotation.width, image_height=rotation.height)
    result["ocr_orientation"] = {
        "requested_clockwise": rotation.clockwise,
        "working_width": rotation.working_size[0],
        "working_height": rotation.working_size[1],
        "missing_geometry_count": invalid,
        "evidence_space": "original_pixels",
    }
    return mapped


@app.get("/")
def index():
    return render_template(
        "index.html",
        ocr_mode=app.config["HUAWEI_MODE"],
        demo_text=DEMO_DRAWING_TEXT,
        samples=_demo_samples(),
        max_size_mb=app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024),
    )


@app.get("/api/health")
def health():
    return jsonify(
        {
            "status": "ok",
            "ocr_mode": app.config["HUAWEI_MODE"],
            "service": "engineering-drawing-extractor",
        }
    )


@app.post("/api/recognize")
def recognize():
    file = request.files.get("file")
    if file is None or not file.filename:
        return jsonify({"error": "请选择一张工程图纸图片。"}), 400
    if not _allowed_file(file.filename):
        return jsonify({"error": "仅支持 png、jpg、jpeg、bmp、tif、tiff、webp 图片。"}), 400

    extension = file.filename.rsplit(".", 1)[1].lower()
    image_format = {"jpg": "JPEG", "jpeg": "JPEG", "tif": "TIFF", "tiff": "TIFF"}.get(
        extension, extension.upper()
    )
    mode = str(app.config["HUAWEI_MODE"]).strip().lower()
    cloud_mode = mode in {"sdk", "huawei", "huaweicloud", "cloud"}
    local_mode = mode == "local"
    profile = request.form.get("ocr_profile", "standard")
    if profile not in {"standard", "scan"} or len(request.form.getlist("ocr_profile")) > 1:
        return jsonify({"error": "未知识别配置。", "error_code": "OCR_PROFILE_INVALID"}), 400
    if profile == "scan" and not local_mode:
        return jsonify({"error": "扫描图补读只支持本机 OCR。", "error_code": "OCR_PROFILE_LOCAL_ONLY"}), 400
    turn = request.form.get("ocr_rotate_clockwise", "0")
    if turn not in {"0", "90", "180", "270"} or len(request.form.getlist("ocr_rotate_clockwise")) > 1:
        return jsonify({"error": "旋正角度须选 0、90、180 或 270 度。", "error_code": "OCR_ROTATION_INVALID"}), 400
    if turn != "0" and not local_mode:
        return jsonify({"error": "手动旋正只支持本机 OCR。", "error_code": "OCR_ROTATION_LOCAL_ONLY"}), 400
    file.stream.seek(0, 2)
    byte_count = file.stream.tell()
    file.stream.seek(0)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(file.stream, formats=[image_format]) as image:
                image.verify()
            file.stream.seek(0)
            with Image.open(file.stream, formats=[image_format]) as image:
                image_width, image_height = image.size
                if local_mode and (
                    image_width * image_height > MAX_PIXELS
                    or min(image.size) < 32 or max(image.size) > 12 * min(image.size)
                ):
                    return jsonify({
                        "error": "本地识别要求不超过1200万像素，短边至少32像素，长短边比不超过12。",
                        "error_code": "LOCAL_IMAGE_INVALID",
                    }), 400
                if cloud_mode:
                    error = cloud_image_error(image_width, image_height, byte_count)
                    if error:
                        return jsonify({"error": error, "error_code": "CLOUD_IMAGE_INVALID"}), 400
                if turn != "0" and getattr(image, "n_frames", 1) != 1:
                    return jsonify({
                        "error": "多页图像不能一次旋正，请先单页导出。",
                        "error_code": "OCR_ROTATION_SINGLE_FRAME_ONLY",
                    }), 400
                if cloud_mode or local_mode:
                    if image.getexif().get(274, 1) != 1:
                        # 自动旋转和坐标映射尚未验收，先拒绝可能与页面显示不一致的输入。
                        return jsonify({
                            "error": "图片含EXIF旋转或镜像方向，请按显示方向重新导出并移除方向标记后上传。",
                            "error_code": "EXIF_ORIENTATION_UNSUPPORTED",
                        }), 400
                image.load()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombWarning, Image.DecompressionBombError):
        return jsonify({"error": "图片损坏、格式与后缀不符或像素过大，请更换图片。"}), 400
    finally:
        file.stream.seek(0)

    safe_name = secure_filename(file.filename) or "drawing"
    job_id = uuid.uuid4().hex
    _ensure_storage_dirs()
    upload_path = _upload_folder() / f"{job_id}_{safe_name}"
    file.save(upload_path)

    stage = "初始化"
    try:
        refine = local_mode or (cloud_mode and app.config.get("DRAWMIND_OCR_REFINE"))
        if refine:
            # 先确认本地依赖和权重可用，避免模型缺失时仍发生云调用费用。
            stage = "局部复识初始化"
            from services.local_ocr import LocalReview
            from services.ocr_model import recognizer
            recognizer()
            if image_width * image_height > MAX_PIXELS:
                refine = False
                app.logger.info("图像超出局部复识范围，仅使用云结果：job_id=%s", job_id)
            stage = "初始化"
        options = {**app.config, "DRAWMIND_OCR_PROFILE": "scan"} if profile == "scan" else app.config
        provider = build_ocr_provider(options)
        image_bytes = upload_path.read_bytes()
        original_sha = sha256(image_bytes).hexdigest()
        rotation = None
        work_width, work_height = image_width, image_height
        if turn != "0":
            stage = "手动旋正"
            image_bytes, rotation = working_png(image_bytes, int(turn))
            work_width, work_height = rotation.working_size
        stage = "OCR"
        blocks = provider.recognize(
            image_bytes=image_bytes,
            filename=file.filename,
            demo_text=request.form.get("demo_text", ""),
        )
        # Demo 的坐标是占位值，不对应上传图；前端演示使用示例标注坐标，
        # 若按原图范围判越界会把所有占位块清零并打乱行序，因此只校验真实 OCR。
        if provider.name != "demo":
            for block in blocks:
                if not _coordinates_within_image(block, work_width, work_height):
                    # 越界或非法坐标不截断成假证据；原始响应仍按任务号留存。
                    block.polygon = None
                    block.left = block.top = block.width = block.height = 0.0
        raw_response = getattr(provider, "raw_response", None)
        if raw_response is not None:
            if rotation:
                raw_response["input_rotation"] = {
                    "clockwise": rotation.clockwise, "coordinate_space": "ocr_working_pixels",
                    "original_size": [image_width, image_height], "working_size": [work_width, work_height],
                }
            # 原始识别响应仅在服务端按任务号留存。
            (_output_folder() / f"{job_id}.ocr.json").write_text(
                json.dumps(raw_response, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        stage = "结构化解析"
        # 区域划分依赖原图真实宽高：这里传上去，不能退化成用文字包围盒当画布。
        # 演示坐标是占位值、不对应上传图，显式标记后区域结果不参与复核。
        coordinate_space = (
            "demo_placeholder" if provider.name == "demo" else "original_pixels"
        )
        review = None
        if refine and provider.name != "demo":
            stage = "局部复识"
            review = LocalReview(image_bytes, blocks, discover=local_mode, turned=getattr(provider, "turned", ()))
            stage = "结构化解析"
        result = extract_structured(
            blocks,
            filename=file.filename,
            image_meta={"image_width": work_width, "image_height": work_height},
            coordinate_space=coordinate_space,
            local_review=review,
        )
        provider_name = provider.name
        if review is not None and review.active:
            blocks = [*blocks, *review.extra]
            if cloud_mode:
                provider_name += "+ppocrv4"
        if profile == "scan":
            from services.scan_fusion import append_scan_items
            supplement = [b for b in getattr(provider, "scan_candidates", ())
                          if _coordinates_within_image(b, work_width, work_height)]
            added = append_scan_items(result, blocks, supplement)
            blocks = [*blocks, *added]
            stats = getattr(provider, "scan_review_meta", {"status": "unavailable"})
            result["scan_review"] = {**stats, "queued_for_review": len(added)}
        if rotation:
            blocks = _restore_original_pixel_frame(result, blocks, rotation)
        result.update(
            {
                "ocr_profile": profile,
                "job_id": job_id,
                "provider": provider_name,
                "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            }
        )
    except Exception as exc:
        # 不记录异常全文，避免第三方异常携带认证头、密钥或请求正文。
        app.logger.warning("识别任务失败：job_id=%s，stage=%s，exception_type=%s", job_id, stage, type(exc).__name__)
        failure = {
            "job_id": job_id,
            "status": "failed",
            "error_code": "RECOGNITION_FAILED",
            "error": "识别失败，请凭任务编号检查服务配置或稍后重试。",
        }
        record = {
            **failure,
            "stage": stage,
            "ocr_mode": app.config["HUAWEI_MODE"],
            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        _json_path(job_id).write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
        return jsonify(failure), 502

    # 文字块也要带 region_id：C 的检查器按块显示所属区域，不能只给字段和条目。
    block_region = {}
    for region in result.get("regions", []):
        for block_id in region.get("block_ids", []):
            block_region.setdefault(block_id, region["region_id"])
    block_payload = []
    for block in blocks:
        item = block.to_dict()
        item["region_id"] = block_region.get(item.get("block_id"))
        block_payload.append(item)

    payload = {
        "job_id": job_id,
        "task": {
            "task_id": job_id,
            # provider/mode 必须随 task 下发：前端一旦看到 task 就不再回填默认值。
            "provider": provider_name,
            "mode": "demo" if provider.name == "demo" else ("local" if local_mode else "live"),
            "ocr_profile": profile,
            "ocr_rotate_clockwise": int(turn),
            "source_image_sha256": original_sha,
            "image_width": image_width,
            "image_height": image_height,
            "coordinate_space": coordinate_space,
        },
        "provider": provider_name,
        "result": result,
        "blocks": block_payload,
    }
    payload = prepare_task(payload, enable_item_review=True)
    create_snapshot(_output_folder(), payload)
    _json_path(job_id).write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return jsonify(payload)


def _validate_task_id(task_id):
    if not re.fullmatch(r"[0-9a-f]{32}", task_id):
        raise RevisionError("INVALID_TASK_ID", "任务编号必须为32位小写十六进制文本。")


@app.get("/api/drawings")
def get_drawings():
    pagination = {}
    for key, default, maximum in (("page", "1", 2**31 - 1), ("page_size", "20", 100)):
        value = request.args.get(key, default)
        if (len(value) > 10 or not value.isascii() or not value.isdecimal()
                or not 1 <= int(value) <= maximum):
            raise RevisionError("INVALID_PAGINATION", "page须为正整数，page_size须为1至100的整数。")
        pagination[key] = int(value)
    filters = {key: request.args.get(key, "").strip() for key in ("drawing_number", "name", "material")}
    return jsonify(list_drawings(_output_folder(), filters, **pagination))


@app.get("/api/tasks/<task_id>")
def get_task(task_id):
    _validate_task_id(task_id)
    payload = _load_job(task_id, _requested_version())
    if payload is None:
        raise RevisionError("RESULT_NOT_FOUND", "找不到该任务或指定版本。", 404)
    return jsonify(payload)


def _requested_version():
    version = request.args.get("result_version")
    if version is not None and (len(version) > 10 or not version.isascii() or not version.isdecimal()
                                or not 1 <= int(version) < 2**31):
        raise RevisionError("INVALID_VERSION", "result_version必须为正整数。")
    return int(version) if version is not None else None


@app.patch("/api/tasks/<task_id>/fields")
def patch_task_fields(task_id):
    _validate_task_id(task_id)
    body = request.get_json(silent=True)
    validate_patch(body)
    legacy = _load_job(task_id)
    if legacy and legacy.get("status") != "failed" and "fields" not in legacy.get("result", {}):
        raise RevisionError("TASK_REPROCESS_REQUIRED", "该历史任务缺少结构化字段，请重新识别后再修订。", 409)
    payload = revise_snapshot(
        _output_folder(), task_id, body["result_version"],
        lambda current: apply_patch(current, body), legacy=legacy,
    )
    return jsonify(payload)


@app.patch("/api/tasks/<task_id>/engineering-items")
def patch_engineering_item(task_id):
    _validate_task_id(task_id)
    body = request.get_json(silent=True)
    validate_item_patch(body)
    legacy = _load_job(task_id)
    if legacy and legacy.get("status") != "failed" and "engineering_review" not in legacy.get("result", {}):
        raise RevisionError("ITEM_REVIEW_UNAVAILABLE", "该历史任务需要以真实识别模式重新处理原图。", 422)
    payload = revise_snapshot(
        _output_folder(), task_id, body["result_version"],
        lambda current: apply_engineering_patch(current, body), legacy=legacy,
    )
    return jsonify(payload)


@app.errorhandler(RevisionError)
def handle_revision_error(error):
    payload = {"error_code": error.code, "message": str(error), "error": str(error)}
    if error.current_version is not None:
        payload["current_result_version"] = error.current_version
    return jsonify(payload), error.status


@app.get("/api/export/<job_id>")
def export(job_id: str):
    if not job_id or any(char not in "0123456789abcdef" for char in job_id.lower()):
        return jsonify({"error": "无效的任务编号。"}), 400

    payload = _load_job(job_id, _requested_version())
    if not payload:
        return jsonify({"error": "找不到该识别任务，请重新识别。"}), 404
    if payload.get("status") == "failed":
        return jsonify({"error": "识别失败的任务不能导出，请重新识别。", "error_code": "JOB_FAILED", "job_id": job_id}), 409

    result = payload["result"]
    version = payload.get("task", {}).get("result_version", 1)
    response = send_file(
        export_excel_stream(result, snapshot=payload),
        as_attachment=True,
        download_name=f"engineering_drawing_{job_id[:8]}_v{version}.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response.headers["X-Result-Version"] = str(version)
    response.headers["X-Task-Id"] = job_id
    response.headers["X-DrawMind-Artifact"] = REVIEW_ARTIFACT
    return response


@app.errorhandler(RequestEntityTooLarge)
def handle_large_file(_error):
    return jsonify({"error": "图片超过大小限制，请压缩后再上传。"}), 413


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
