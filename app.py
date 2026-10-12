from __future__ import annotations

import json
import uuid
from datetime import datetime
from pathlib import Path

from flask import Flask, jsonify, render_template, request, send_file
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
            "id": "electrical_control",
            "name": "电机启停控制回路",
            "kind": "电路图",
            "url": "/static/samples/electrical_control.png",
            "filename": "electrical_control.png",
            "text": "设备编号：EL-2024-018\n图纸名称：电机启停控制回路\n额定电压：AC220V\n导线规格：BV2.5 mm²\n功能：正反转控制\n技术要求\n1. 导线颜色和线径按电气规范执行。\n2. 接线端子编号必须清晰、牢固。\n3. 通电前检查绝缘和接地电阻。\n备注：必须可靠接地。\nDWG-EL-018-A",
        },
    ]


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

    safe_name = secure_filename(file.filename) or "drawing"
    job_id = uuid.uuid4().hex
    _ensure_storage_dirs()
    upload_path = _upload_folder() / f"{job_id}_{safe_name}"
    file.save(upload_path)

    try:
        provider = build_ocr_provider(app.config)
        image_bytes = upload_path.read_bytes()
        blocks = provider.recognize(
            image_bytes=image_bytes,
            filename=file.filename,
            demo_text=request.form.get("demo_text", ""),
        )
        result = extract_structured(blocks, filename=file.filename)
        result.update(
            {
                "job_id": job_id,
                "provider": provider.name,
                "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            }
        )
    except Exception as exc:
        return jsonify({"error": str(exc), "job_id": job_id}), 502

    payload = {
        "job_id": job_id,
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
