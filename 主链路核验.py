"""T13本机HTTP集成验收；预置文本不是云识别或真实图纸效果证据。"""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import tempfile
import threading
from unittest.mock import patch
from urllib.parse import urlparse

from openpyxl import load_workbook
from PIL import Image
import requests
from werkzeug.serving import make_server

from app import app


def 核验():
    证据 = Path("核验记录/T13")
    证据.mkdir(parents=True, exist_ok=True)
    记录 = {"范围": "本机临时HTTP服务，Demo与缺配置失败，不调用云OCR",
            "结论边界": "不是浏览器视觉验收、真实OCR效果或M3整体验收", "检查": [], "导出": []}
    原请求 = requests.sessions.Session.request

    def 本机请求(会话, method, url, **参数):
        if urlparse(url).hostname != "127.0.0.1":
            raise AssertionError("验收脚本禁止外部网络请求")
        return 原请求(会话, method, url, **参数)

    with tempfile.TemporaryDirectory(prefix="drawmind_t13_") as 临时目录:
        app.config.update(UPLOAD_FOLDER=Path(临时目录) / "uploads", OUTPUT_FOLDER=Path(临时目录) / "outputs",
                          HUAWEI_MODE="demo", HUAWEI_AK="", HUAWEI_SK="", HUAWEI_PROJECT_ID="")
        服务 = make_server("127.0.0.1", 0, app, threaded=True)
        线程 = threading.Thread(target=服务.serve_forever, daemon=True)
        线程.start()
        基址 = f"http://127.0.0.1:{服务.server_port}"
        图片 = BytesIO()
        Image.new("RGB", (128, 128), "white").save(图片, "PNG")

        def 请求(方法, 路径, 预期=200, **参数):
            响应 = requests.request(方法, 基址 + 路径, timeout=15, **参数)
            assert 响应.status_code == 预期, (路径, 响应.status_code, 响应.text[:200])
            return 响应

        def 上传(文本):
            return 请求("POST", "/api/recognize", files={"file": ("支架.png", 图片.getvalue(), "image/png")},
                        data={"demo_text": 文本}).json()

        def 修改(快照, **变动):
            字段 = next(f for f in 快照["fields"] if f["type"] == "material")
            内容 = {"result_version": 快照["result_version"], "field_id": 字段["field_id"],
                    "review_status": "confirmed", "reason": "T13对照预置文本复核", **变动}
            return 请求("PATCH", f"/api/tasks/{快照['job_id']}/fields", json=内容).json()

        try:
            with patch("requests.sessions.Session.request", 本机请求):
                assert 请求("GET", "/api/health").json()["ocr_mode"] == "demo"
                原始 = 上传("图纸名称：支架\n图号：DWG-001\n材料：Q235\n尺寸：M8×1.25-6H")
                assert 原始["provider"] == "demo" and 原始["task"]["mode"] == "demo"
                确认 = 修改(原始)
                修订 = 修改(确认, value="45钢", value_origin="manual")
                不适用 = 修改(修订, review_status="not_applicable", value_origin="manual")
                assert 不适用["completeness"]["denominator"] == 2
                恢复 = 修改(不适用, value="45钢", value_origin="manual")
                assert 恢复["completeness"]["denominator"] == 3
                版本组 = [原始, 确认, 修订, 不适用, 恢复]
                assert [p["result_version"] for p in 版本组] == [1, 2, 3, 4, 5]
                记录["检查"].append("正常上传、确认、修订、不适用与恢复实际HTTP产生v1至v5")
                for 快照 in 版本组:
                    实存 = 请求("GET", f"/api/tasks/{原始['job_id']}?result_version={快照['result_version']}").json()
                    assert 实存 == 快照
                assert all(p["blocks"] == 原始["blocks"] and p["result"]["raw_text"] == 原始["result"]["raw_text"] for p in 版本组)
                记录["检查"].append("v1至v5历史读取与保存响应一致，OCR原文与块未被人工值覆盖")
                字段ID = next(f["field_id"] for f in 恢复["fields"] if f["type"] == "material")
                def 并发修改(值):
                    return requests.patch(基址 + f"/api/tasks/{原始['job_id']}/fields", timeout=15,
                                          json={"result_version": 5, "field_id": 字段ID, "value": 值,
                                                "review_status": "confirmed", "reason": "T13双会话并发"})
                with ThreadPoolExecutor(max_workers=2) as 执行器:
                    响应组 = list(执行器.map(并发修改, ["铝合金", "45钢"]))
                assert sorted(r.status_code for r in 响应组) == [200, 409]
                冲突 = next(r.json() for r in 响应组 if r.status_code == 409)
                assert 冲突["error_code"] == "VERSION_CONFLICT" and 冲突["current_result_version"] == 6
                最新 = 请求("GET", f"/api/tasks/{原始['job_id']}").json()
                assert 最新["result_version"] == 6 and len(最新["review_history"]) == 5
                记录["检查"].append("两个真实HTTP会话同时基于v5修改，仅一项成功，另一项409，最终v6")
                for 快照 in [原始, 修订, 不适用, 最新]:
                    版本 = 快照["result_version"]
                    响应 = 请求("GET", f"/api/export/{原始['job_id']}?result_version={版本}")
                    assert 响应.headers["X-Result-Version"] == str(版本)
                    工作簿 = load_workbook(BytesIO(响应.content))
                    assert len(工作簿.sheetnames) == 10
                    for 表 in 工作簿:
                        行组 = list(表.values)
                        表头 = list(行组[0])
                        for 行 in 行组[1:]:
                            assert 行[表头.index("任务编号")] == 原始["job_id"]
                            assert 行[表头.index("结果版本")] == 版本
                        assert all(c.data_type != "f" for row in 表 for c in row)
                    表 = 工作簿["字段复核"]
                    表头 = [c.value for c in 表[1]]
                    材料 = next(row for row in 表.iter_rows(min_row=2, values_only=True) if row[表头.index("字段ID")] == 字段ID)
                    源字段 = next(f for f in 快照["fields"] if f["field_id"] == 字段ID)
                    assert 材料[表头.index("当前值")] == 源字段["value"]
                    assert 材料[表头.index("复核状态")] == 源字段["review_status"]
                    工作簿.close()
                    文件名 = f"结果_v{版本}.xlsx"
                    (证据 / 文件名).write_bytes(响应.content)
                    (证据 / f"快照_v{版本}.json").write_text(json.dumps(快照, ensure_ascii=False, indent=2), encoding="utf-8")
                    记录["导出"].append({"版本": 版本, "文件": 文件名, "字节": len(响应.content), "SHA256": sha256(响应.content).hexdigest()})
                记录["检查"].append("最新已为v6时，v1/v3/v4/v6导出各自十表任务和版本一致，材料与状态逐项匹配")
                疑点 = 上传("图纸名称：待补录支架")
                assert any(i["rule_id"] == "required_field_missing" for i in 疑点["issues"])
                assert 疑点["completeness"]["numerator"] < 疑点["completeness"]["denominator"]
                请求("POST", "/api/recognize", 400, files={"file": ("fake.png", b"not an image")})
                app.config["HUAWEI_MODE"] = "sdk"
                失败 = 请求("POST", "/api/recognize", 502, files={"file": ("valid.png", 图片.getvalue())}).json()
                assert 失败["status"] == "failed" and "result" not in 失败
                assert 请求("GET", f"/api/tasks/{失败['job_id']}").json()["status"] == "failed"
                assert 请求("GET", f"/api/export/{失败['job_id']}", 409).json()["error_code"] == "JOB_FAILED"
                assert not list(app.config["OUTPUT_FOLDER"].glob(f"{失败['job_id']}*.xlsx"))
                请求("GET", f"/api/export/{原始['job_id']}?result_version=999", 404)
                记录["检查"].append("疑点任务保留缺失问题；伪图片400；SDK缺配置502不回退Demo；失败可查且导出409；不存在版本404")
                记录["结果"] = "通过"
        finally:
            服务.shutdown()
            线程.join(timeout=5)
            服务.server_close()
    (证据 / "验收结果.json").write_text(json.dumps(记录, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(记录, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    核验()
