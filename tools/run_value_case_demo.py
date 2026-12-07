"""可复现价值对照案例：基于真图 MGAALU-002001.png 的端到端纠错演示。

本脚本严格按真实 Flask HTTP 接口跑通闭环：
1. 上传真实签发底图 `data/incoming/truth/img/MGAALU-002001.png`（2400×1755），
   通过本地注入的「离线模拟 OCR 文字块夹具」（真实测量原图文字像素坐标，
   但明确标注为离线模拟输入、**非实时华为云 OCR 调用**）触发 `POST /api/recognize` 生成 v1；
2. DrawMind 依据原图像素坐标划分区域、定位标题栏 `Part Number` 证据框，
   对置信度 `0.74 < 0.9` 的混淆识别结果 `MGAALU-OO2OO1`（字母 O 混作数字 0）与
   视图区截断公差 `1.6 ±.8`（`conf=0.81`）发出 `low_confidence` 告警，
   同时对图上缺失的 `drawing_number` / `title` / `material` 发出 `required_field_missing`；
3. 模拟人工复核员点击证据定位框回看原图，经 `PATCH /api/tasks/<task_id>/fields`
   先后修正 `part_number`（保留 `original_value="MGAALU-OO2OO1"`）并将 3 项缺席字段标为 `not_applicable`（v1 → v5）；
4. 通过 `GET /api/export/<job_id>?result_version=1` 与 `result_version=5` 导出两版
   10 工作表 Excel，写入 gitignored 的 `核验记录/case_study/` 供逐行对照。
"""
from __future__ import annotations

import argparse
import io
import json
import shutil
import sys
from pathlib import Path
from typing import Any

from openpyxl import load_workbook
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import app as app_module  # noqa: E402
from services.ocr_provider import _parse_ocr_payload  # noqa: E402

DEFAULT_IMAGE = ROOT / "data" / "incoming" / "truth" / "img" / "MGAALU-002001.png"
DEFAULT_OUT_DIR = ROOT / "核验记录" / "case_study"


def _box_entry(words: str, box: list[int], confidence: float) -> dict[str, Any]:
    l, t, r, b = box
    return {
        "words": words,
        "location": [[l, t], [r, t], [r, b], [l, b]],
        "confidence": confidence,
    }


def build_offline_ocr_payload() -> dict[str, Any]:
    """构造贴合 MGAALU-002001.png 真实印刷像素框的离线 OCR 模拟块列表（含典型字符混淆）。"""
    return {
        "source": "offline_simulated_fixture",
        "disclaimer": "离线坐标文字块模拟输入（非真实华为云OCR调用），仅用于演示证据定位与人工纠错闭环",
        "words_result": [
            _box_entry("263", [660, 300, 712, 333], 0.99),
            _box_entry("438", [1070, 835, 1102, 889], 0.98),
            # 视图区紧凑公差标注：当前规则抽取 1.6，且低置信度 0.81 会继续保留待人工核对
            _box_entry("1.6 ±.8", [1658, 1244, 1731, 1278], 0.81),
            # 原图标题栏真实印字位置：Part Numer + MGAALU-002001，此处模拟常见 O/0 混淆且置信度偏低
            _box_entry("Part Number MGAALU-OO2OO1", [1372, 1602, 1705, 1668], 0.74),
            _box_entry("Scale 1:3", [1872, 1650, 1988, 1682], 0.97),
            _box_entry("Project: Thelio Mega", [1375, 1524, 1637, 1580], 0.96),
            # 左下角通用公差表（位于右下区域/技术说明位置）
            _box_entry("X ±1.0", [1207, 1580, 1347, 1614], 0.95),
            _box_entry(".X ±.50", [1202, 1610, 1347, 1643], 0.95),
            _box_entry(".XX ±.15", [1193, 1639, 1347, 1673], 0.95),
            _box_entry("ANGLE ±2.0", [1170, 1669, 1347, 1703], 0.95),
        ],
    }


def _sheet_rows(book, sheet_name: str) -> list[dict[str, Any]]:
    ws = book[sheet_name]
    rows = list(ws.values)
    if not rows:
        return []
    headers = list(rows[0])
    return [dict(zip(headers, r)) for r in rows[1:]]


def _render_evidence_crop(image_path: Path, out_path: Path) -> None:
    """裁出 MGAALU-002001.png 标题栏并标红 Part Number 证据框，方便对照检查。"""
    with Image.open(image_path).convert("RGB") as im:
        draw = ImageDraw.Draw(im)
        # 标题栏 Part Number 证据框（b004）
        draw.rectangle([1372, 1602, 1705, 1668], outline=(220, 38, 38), width=4)
        # Scale 证据框（b005）
        draw.rectangle([1872, 1650, 1988, 1682], outline=(37, 99, 235), width=3)
        crop = im.crop((1150, 1495, 2365, 1735))
        crop.save(out_path)


def run_case_study(
    image_path: Path = DEFAULT_IMAGE,
    out_dir: Path = DEFAULT_OUT_DIR,
) -> dict[str, Any]:
    image_path = image_path.resolve()
    out_dir = out_dir.resolve()
    if not image_path.is_file():
        raise SystemExit(f"缺少案例原图：{image_path}")

    work_dir = out_dir / "work"
    if work_dir.exists():
        shutil.rmtree(work_dir)
    (work_dir / "uploads").mkdir(parents=True, exist_ok=True)
    (work_dir / "outputs").mkdir(parents=True, exist_ok=True)

    raw_ocr = build_offline_ocr_payload()

    class OfflineReplayFixtureProvider:
        name = "offline_replay_fixture"

        def __init__(self) -> None:
            self.raw_response = raw_ocr

        def recognize(self, image_bytes: bytes, filename: str = "", demo_text: str = ""):
            return _parse_ocr_payload(raw_ocr)

    saved_config = {
        key: app_module.app.config.get(key)
        for key in ("UPLOAD_FOLDER", "OUTPUT_FOLDER", "HUAWEI_MODE", "HUAWEI_AK", "HUAWEI_SK", "HUAWEI_PROJECT_ID")
    }
    saved_builder = app_module.build_ocr_provider

    try:
        app_module.app.config.update(
            {
                "UPLOAD_FOLDER": work_dir / "uploads",
                "OUTPUT_FOLDER": work_dir / "outputs",
                "HUAWEI_MODE": "demo",
                "HUAWEI_AK": "",
                "HUAWEI_SK": "",
                "HUAWEI_PROJECT_ID": "",
            }
        )
        app_module.build_ocr_provider = lambda _cfg: OfflineReplayFixtureProvider()

        client = app_module.app.test_client()
        with image_path.open("rb") as fh:
            resp_v1 = client.post(
                "/api/recognize",
                data={"file": (fh, image_path.name)},
                content_type="multipart/form-data",
            )
        assert resp_v1.status_code == 200, resp_v1.get_data(as_text=True)
        v1 = resp_v1.get_json()
        job_id = v1["job_id"]

        # 导出 v1（修正前）Excel
        exp_v1 = client.get(f"/api/export/{job_id}?result_version=1")
        assert exp_v1.status_code == 200
        v1_xlsx = out_dir / "MGAALU-002001_v1_ocr.xlsx"
        v1_xlsx.write_bytes(exp_v1.data)

        fields_by_type = {f["type"]: f for f in v1["fields"]}
        patches = [
            {
                "field_id": fields_by_type["part_number"]["field_id"],
                "value": "MGAALU-002001",
                "value_origin": "manual",
                "review_status": "confirmed",
                "reason": "[离线坐标块模拟] 点击标题栏证据框 b004 (1372,1602)-(1705,1668) 放大核对原图，修正 OCR 字母 O 误识为数字 0：MGAALU-OO2OO1 -> MGAALU-002001",
            },
            {
                "field_id": fields_by_type["drawing_number"]["field_id"],
                "value_origin": "manual",
                "review_status": "not_applicable",
                "reason": "回看 MGAALU-002001.png 标题栏：仅有 Part Number，无独立图号栏，不自动代填",
            },
            {
                "field_id": fields_by_type["title"]["field_id"],
                "value_origin": "manual",
                "review_status": "not_applicable",
                "reason": "回看 MGAALU-002001.png 标题栏：Project: Thelio Mega 为项目名非零件名称，无零件标题",
            },
            {
                "field_id": fields_by_type["material"]["field_id"],
                "value_origin": "manual",
                "review_status": "not_applicable",
                "reason": "回看 MGAALU-002001.png 全图：未标注材料牌号",
            },
        ]

        current_payload = v1
        for idx, patch in enumerate(patches, start=1):
            body = {"result_version": idx, **patch}
            p_resp = client.patch(f"/api/tasks/{job_id}/fields", json=body)
            assert p_resp.status_code == 200, p_resp.get_data(as_text=True)
            current_payload = p_resp.get_json()

        final_ver = current_payload["task"]["result_version"]
        exp_final = client.get(f"/api/export/{job_id}?result_version={final_ver}")
        assert exp_final.status_code == 200
        final_xlsx = out_dir / f"MGAALU-002001_v{final_ver}_revised.xlsx"
        final_xlsx.write_bytes(exp_final.data)
    finally:
        app_module.build_ocr_provider = saved_builder
        for key, val in saved_config.items():
            app_module.app.config[key] = val

    book_v1 = load_workbook(io.BytesIO(v1_xlsx.read_bytes()), data_only=False)
    book_v5 = load_workbook(io.BytesIO(final_xlsx.read_bytes()), data_only=False)
    try:
        sheets_v1 = list(book_v1.sheetnames)
        sheets_v5 = list(book_v5.sheetnames)
        v1_summary_rows = _sheet_rows(book_v1, "结构化结果")
        v5_summary_rows = _sheet_rows(book_v5, "结构化结果")
        v1_field_rows = _sheet_rows(book_v1, "字段复核")
        v5_field_rows = _sheet_rows(book_v5, "字段复核")
        v1_issue_rows = _sheet_rows(book_v1, "校核问题")
        v5_issue_rows = _sheet_rows(book_v5, "校核问题")
        v5_history_rows = _sheet_rows(book_v5, "复核记录")
        v5_evidence_rows = _sheet_rows(book_v5, "OCR证据")
        v5_item_rows = _sheet_rows(book_v5, "工程条目")
    finally:
        book_v1.close()
        book_v5.close()

    crop_path = out_dir / "MGAALU-002001_title_evidence_crop.png"
    _render_evidence_crop(image_path, crop_path)

    summary = {
        "input_kind": "offline_simulated_ocr_blocks_on_real_image",
        "disclaimer": raw_ocr["disclaimer"],
        "image": str(image_path),
        "job_id": job_id,
        "v1_version": v1["task"]["result_version"],
        "final_version": final_ver,
        "sheets_v1": sheets_v1,
        "sheets_final": sheets_v5,
        "v1_excel_path": str(v1_xlsx),
        "final_excel_path": str(final_xlsx),
        "evidence_crop_path": str(crop_path),
        "v1_snapshot": {
            "regions": v1["result"]["regions"],
            "region_meta": v1["result"]["region_meta"],
            "fields": v1["fields"],
            "issues": v1["issues"],
            "engineering_items": v1["result"]["engineering_items"],
        },
        "final_snapshot": {
            "fields": current_payload["fields"],
            "issues": current_payload["issues"],
            "completeness": current_payload["result"]["completeness"],
            "review_history": current_payload.get("review_history", []),
        },
        "excel_comparison": {
            "v1_结构化结果_零件号": v1_summary_rows[0]["零件号"],
            "final_结构化结果_零件号": v5_summary_rows[0]["零件号"],
            "v1_字段复核": v1_field_rows,
            "final_字段复核": v5_field_rows,
            "v1_校核问题": v1_issue_rows,
            "final_校核问题": v5_issue_rows,
            "final_复核记录": v5_history_rows,
            "final_OCR证据": v5_evidence_rows,
            "final_工程条目": v5_item_rows,
        },
    }
    summary_path = out_dir / "case_summary.json"
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    summary["summary_json_path"] = str(summary_path)
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="运行 MGAALU-002001 端到端纠错对照案例（离线模拟 OCR 块输入）")
    parser.add_argument("--image", type=Path, default=DEFAULT_IMAGE, help="输入工程图路径")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR, help="产物输出目录（默认 核验记录/case_study）")
    args = parser.parse_args(argv)

    res = run_case_study(args.image, args.out_dir)
    cmp_data = res["excel_comparison"]
    print(f"[离线坐标块模拟，非实时云OCR] job_id={res['job_id']}, sheets={len(res['sheets_final'])}")
    print(f"v1 结构化结果.零件号 = {cmp_data['v1_结构化结果_零件号']!r} (issues={len(cmp_data['v1_校核问题'])})")
    print(f"v{res['final_version']} 结构化结果.零件号 = {cmp_data['final_结构化结果_零件号']!r} (issues={len(cmp_data['final_校核问题'])}, review_history={len(cmp_data['final_复核记录'])})")
    print(f"v1 Excel : {res['v1_excel_path']}")
    print(f"v{res['final_version']} Excel : {res['final_excel_path']}")
    print(f"证据截图  : {res['evidence_crop_path']}")
    print(f"汇总 JSON : {res['summary_json_path']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
