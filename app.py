from __future__ import annotations

import json
import uuid
import warnings
from datetime import datetime
from pathlib import Path

from flask import Flask, jsonify, render_template, request, send_file
from PIL import Image
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.utils import secure_filename

from config import Config
from services.excel_exporter import export_excel
from services.extractor import extract_structured
from services.ocr_provider import DEMO_DRAWING_TEXT, build_ocr_provider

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


def _load_job(job_id: str) -> dict | None:
    path = _json_path(job_id)
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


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
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(file.stream, formats=[image_format]) as image:
                image.verify()
            file.stream.seek(0)
            with Image.open(file.stream, formats=[image_format]) as image:
                image_width, image_height = image.size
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
        provider = build_ocr_provider(app.config)
        image_bytes = upload_path.read_bytes()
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
                if not _coordinates_within_image(block, image_width, image_height):
                    # 越界或非法坐标不截断成假证据；原始响应仍按任务号留存。
                    block.polygon = None
                    block.left = block.top = block.width = block.height = 0.0
        raw_response = getattr(provider, "raw_response", None)
        if raw_response is not None:
            # 云识别正文仅在服务端关联留存，不向页面返回原始云响应。
            (_output_folder() / f"{job_id}.ocr.json").write_text(
                json.dumps(raw_response, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        stage = "结构化解析"
        result = extract_structured(blocks, filename=file.filename)
        result.update(
            {
                "job_id": job_id,
                "provider": provider.name,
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

    payload = {
        "job_id": job_id,
        "task": {
            "task_id": job_id,
            # provider/mode 必须随 task 下发：前端一旦看到 task 就不再回填默认值。
            "provider": provider.name,
            "mode": "demo" if provider.name == "demo" else "live",
            "image_width": image_width,
            "image_height": image_height,
            "coordinate_space": "original_pixels",
        },
        "provider": provider.name,
        "result": result,
        "blocks": [block.to_dict() for block in blocks],
    }
    _json_path(job_id).write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return jsonify(payload)


@app.get("/api/export/<job_id>")
def export(job_id: str):
    if not job_id or any(char not in "0123456789abcdef" for char in job_id.lower()):
        return jsonify({"error": "无效的任务编号。"}), 400

    payload = _load_job(job_id)
    if not payload:
        return jsonify({"error": "找不到该识别任务，请重新识别。"}), 404
    if payload.get("status") == "failed":
        return jsonify({"error": "识别失败的任务不能导出，请重新识别。", "error_code": "JOB_FAILED", "job_id": job_id}), 409

    result = payload["result"]
    _ensure_storage_dirs()
    output_path = _output_folder() / f"{job_id}.xlsx"
    export_excel(result, output_path)
    return send_file(
        output_path,
        as_attachment=True,
        download_name=f"engineering_drawing_{job_id[:8]}.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@app.errorhandler(RequestEntityTooLarge)
def handle_large_file(_error):
    return jsonify({"error": "图片超过大小限制，请压缩后再上传。"}), 413


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
