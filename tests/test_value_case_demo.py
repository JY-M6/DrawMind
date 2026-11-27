"""MGAALU-002001 端到端价值对照案例脚本的回归测试（离线坐标块模拟输入）。"""
from __future__ import annotations

import json
from pathlib import Path

from openpyxl import load_workbook

from tools.run_value_case_demo import run_case_study


def test_value_case_demo_end_to_end(tmp_path):
    summary = run_case_study(out_dir=tmp_path / "case")
    assert summary["input_kind"] == "offline_simulated_ocr_blocks_on_real_image"
    assert summary["v1_version"] == 1
    assert summary["final_version"] == 5
    assert len(summary["sheets_final"]) == 10

    cmp_data = summary["excel_comparison"]
    assert cmp_data["v1_结构化结果_零件号"] == "MGAALU-OO2OO1"
    assert cmp_data["final_结构化结果_零件号"] == "MGAALU-002001"
    assert len(cmp_data["v1_校核问题"]) == 5
    assert len(cmp_data["final_校核问题"]) == 2
    assert {r["规则ID"] for r in cmp_data["final_校核问题"]} == {"low_confidence"}
    assert len(cmp_data["final_复核记录"]) == 4

    v5_pn = next(r for r in cmp_data["final_字段复核"] if r["字段类型"] == "part_number")
    assert v5_pn["当前值"] == "MGAALU-002001"
    assert v5_pn["OCR原值"] == "MGAALU-OO2OO1"
    assert v5_pn["当前值来源"] == "manual"
    assert v5_pn["复核状态"] == "confirmed"
    assert json.loads(v5_pn["当前来源块"]) == []
    assert json.loads(v5_pn["原始来源块"]) == ["b004"]

    # 直接读取两个工作簿确认结构化结果与证据留痕真实写入 Excel
    wb1 = load_workbook(summary["v1_excel_path"], data_only=False)
    wb5 = load_workbook(summary["final_excel_path"], data_only=False)
    try:
        assert "复核记录" in wb5.sheetnames
        assert wb1["结构化结果"]["C2"].value == "MGAALU-OO2OO1"
        assert wb5["结构化结果"]["C2"].value == "MGAALU-002001"
    finally:
        wb1.close()
        wb5.close()
    assert Path(summary["evidence_crop_path"]).is_file()
