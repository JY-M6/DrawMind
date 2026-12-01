"""固定版本导出核验的工作簿回归。"""

from io import BytesIO
from unittest.mock import Mock

import pytest
from openpyxl import Workbook

from tools import check_export_version as checker


TASK_ID = "a" * 32


@pytest.mark.parametrize(
    ("workbook_task_id", "workbook_version", "expected"),
    [(TASK_ID, 2, 0), (TASK_ID, 1, 1), ("b" * 32, 2, 1), (TASK_ID, None, 1)],
)
def test_checks_workbook_cells_even_when_headers_match(monkeypatch, workbook_task_id, workbook_version, expected):
    workbook = Workbook()
    workbook.active.title = "字段明细"
    sheet = workbook.create_sheet("任务信息")
    sheet.append(["项目", "内容", "任务编号", "结果版本"])
    sheet.append(["处理状态", "success", TASK_ID, 2])
    sheet.append(["坐标空间", "original_pixels", workbook_task_id, workbook_version])
    result = BytesIO()
    workbook.save(result)
    workbook.close()

    headers = {
        "X-Task-Id": TASK_ID,
        "X-Result-Version": "2",
        "Content-Type": checker.XLSX_MIME,
    }
    response = Mock(side_effect=[
        ({}, f'{{"job_id": "{TASK_ID}", "result_version": 2}}'.encode()),
        (headers, result.getvalue()),
    ])
    monkeypatch.setattr(checker, "request", response)

    assert checker.main(["http://127.0.0.1:8000", TASK_ID, "2"]) == expected
    assert response.call_count == 2
