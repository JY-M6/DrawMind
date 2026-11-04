"""在隔离存储演练版本库和原图恢复，真实云调用为零。"""
from copy import deepcopy
import io
import json
import os
import sqlite3
import subprocess
import sys

import pytest
from openpyxl import load_workbook

from app import app
from test_app import SAMPLE_PNG, isolate_app
from tools.backup_restore import backup, restore, verify
import app as app_module


@pytest.fixture(autouse=True)
def storage_root(tmp_path, monkeypatch, isolate_app):
    monkeypatch.setitem(app.config, "UPLOAD_FOLDER", tmp_path / "live/uploads")
    monkeypatch.setitem(app.config, "OUTPUT_FOLDER", tmp_path / "live/outputs")


def original_task():
    response = app.test_client().post("/api/recognize", data={
        "file": (io.BytesIO(SAMPLE_PNG), "drawing.png"),
        "demo_text": "图号：DWG-001\n图纸名称：支架\n材料：Q235"})
    assert response.status_code == 200
    return response.get_json()


def test_backup_verify_and_restore_bytes(tmp_path):
    original = original_task()
    package, target = tmp_path / "package", tmp_path / "restored"
    # 配置、缓存Excel及无关文件不进入备份。
    (tmp_path / "live/.env").write_text("凭证不应复制", encoding="utf-8")
    (tmp_path / "live/outputs/unrelated.json").write_text("{}")
    manifest = backup(tmp_path / "live", package, "offline-test")
    assert manifest == verify(package) == restore(package, target)
    assert ".env" not in manifest["files"] and "outputs/unrelated.json" not in manifest["files"]
    assert (target / f"uploads/{original['job_id']}_drawing.png").read_bytes() == SAMPLE_PNG
    assert json.loads((target / f"outputs/{original['job_id']}.json").read_text(encoding="utf-8")) == original


@pytest.mark.parametrize("damage", ["hash", "missing", "traversal", "database", "sqlite"])
def test_corrupt_backup_never_publishes_destination(tmp_path, damage):
    original_task()
    package, target = tmp_path / "package", tmp_path / "restored"
    manifest = backup(tmp_path / "live", package, "offline-test")
    path = package / "manifest.json"
    if damage == "hash":
        file = next(name for name in manifest["files"] if name.startswith("uploads/"))
        (package / file).write_bytes(b"damaged")
    elif damage == "missing":
        file = next(name for name in manifest["files"] if name.startswith("uploads/"))
        (package / file).unlink()
    elif damage == "traversal":
        manifest["files"]["../outside.json"] = {"bytes": 0, "sha256": ""}
        path.write_text(json.dumps(manifest), encoding="utf-8")
    elif damage == "database":
        manifest["files"].pop("outputs/tasks.sqlite3")
        path.write_text(json.dumps(manifest), encoding="utf-8")
    else:
        from hashlib import sha256
        (package / "outputs/tasks.sqlite3").write_bytes(b"not sqlite")
        manifest["files"]["outputs/tasks.sqlite3"] = {"bytes": 10, "sha256": sha256(b"not sqlite").hexdigest()}
        path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises((ValueError, sqlite3.Error)):
        restore(package, target)
    assert not target.exists()


def test_existing_destination_untouched_and_nested_destination_rejected(tmp_path):
    original_task()
    existing = tmp_path / "existing"
    existing.mkdir()
    sentinel = existing / "keep.txt"
    sentinel.write_text("保留", encoding="utf-8")
    with pytest.raises(ValueError):
        backup(tmp_path / "live", existing, "offline-test")
    with pytest.raises(ValueError):
        backup(tmp_path / "live", tmp_path / "live/uploads/nested", "offline-test")
    assert sentinel.read_text(encoding="utf-8") == "保留"


def workbook_values(response):
    assert response.status_code == 200
    workbook = load_workbook(io.BytesIO(response.data), data_only=False)
    try:
        return {sheet.title: list(sheet.values) for sheet in workbook}
    finally:
        workbook.close()


def test_versions_failures_original_response_and_excel_survive_recovery(tmp_path, monkeypatch):
    client = app.test_client()
    first = original_task()
    task_id = first["job_id"]
    material = next(field for field in first["fields"] if field["type"] == "material")
    snapshots = [first]
    for changes in ({"value": "45钢", "review_status": "confirmed"}, {"review_status": "not_applicable"}):
        response = client.patch(f"/api/tasks/{task_id}/fields", json={
            "field_id": material["field_id"], "result_version": len(snapshots),
            "reason": "恢复演练", **changes})
        assert response.status_code == 200
        snapshots.append(response.get_json())
    tables = [workbook_values(client.get(f"/api/export/{task_id}?result_version={version}"))
              for version in (1, 2, 3)]
    assert all(len(table) == 10 for table in tables)
    raw = tmp_path / f"live/outputs/{task_id}.ocr.json"
    raw.write_text(json.dumps({"fixture": "模拟云原响应，非真实识别"}), encoding="utf-8")
    raw_bytes = raw.read_bytes()
    def 失败提供方(config):
        raise RuntimeError("离线失败演练")
    with monkeypatch.context() as context:
        context.setattr(app_module, "build_ocr_provider", 失败提供方)
        response = client.post("/api/recognize", data={"file": (io.BytesIO(SAMPLE_PNG), "failed.png")})
    assert response.status_code == 502
    failed_id = response.get_json()["job_id"]
    failed = client.get(f"/api/tasks/{failed_id}").get_json()
    package, restored = tmp_path / "package", tmp_path / "restored"
    manifest = backup(tmp_path / "live", package, "offline-test")
    assert not any(name.endswith(".xlsx") for name in manifest["files"])
    restore(package, restored)
    # 切换到恢复后的独立存储，旧存储不再参与读取。
    monkeypatch.setitem(app.config, "OUTPUT_FOLDER", restored / "outputs")
    monkeypatch.setitem(app.config, "UPLOAD_FOLDER", restored / "uploads")
    for version, snapshot in enumerate(snapshots, 1):
        assert client.get(f"/api/tasks/{task_id}?result_version={version}").get_json() == snapshot
        assert workbook_values(client.get(f"/api/export/{task_id}?result_version={version}")) == tables[version - 1]
    assert client.get(f"/api/tasks/{task_id}").get_json() == snapshots[-1]
    item = client.get("/api/drawings").get_json()["items"][0]
    assert item["task_id"] == task_id and item["result_version"] == 3 and item["material"] is None
    assert (restored / f"uploads/{task_id}_drawing.png").read_bytes() == SAMPLE_PNG
    assert (restored / f"outputs/{task_id}.ocr.json").read_bytes() == raw_bytes
    assert client.get(f"/api/tasks/{failed_id}").get_json() == failed
    assert client.get(f"/api/export/{failed_id}").status_code == 409
    assert client.patch(f"/api/tasks/{task_id}/fields", json={"field_id": material["field_id"],
        "result_version": 1, "review_status": "confirmed", "reason": "旧版本冲突演练"}).status_code == 409


def test_committed_wal_revision_is_backed_up(tmp_path):
    first = original_task()
    updated = deepcopy(first)
    updated["task"]["result_version"] = updated["result_version"] = 2
    database = tmp_path / "live/outputs/tasks.sqlite3"
    connection = sqlite3.connect(database)
    try:
        assert connection.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
        connection.execute("INSERT INTO revisions VALUES (?, ?, ?)", (first["job_id"], 2, json.dumps(updated)))
        connection.commit()
        package = tmp_path / "package"
        backup(tmp_path / "live", package, "offline-test")
        with sqlite3.connect(package / "outputs/tasks.sqlite3") as copied:
            assert copied.execute("SELECT MAX(version) FROM revisions").fetchone() == (2,)
    finally:
        connection.close()


def test_missing_associated_image_aborts_backup(tmp_path):
    first = original_task()
    (tmp_path / f"live/uploads/{first['job_id']}_drawing.png").unlink()
    with pytest.raises(ValueError, match="原图"):
        backup(tmp_path / "live", tmp_path / "package", "offline-test")
    assert not (tmp_path / "package").exists()


def test_cli_backup_verify_restore_and_existing_target_failure(tmp_path):
    original = original_task()
    package, target = tmp_path / "package", tmp_path / "restored"
    def run(args):
        return subprocess.run([sys.executable, "tools/backup_restore.py", *args],
                              env=dict(os.environ, PYTHONUTF8="1"), capture_output=True,
                              text=True, encoding="utf-8", timeout=15)
    commands = [(["backup", "--source", str(tmp_path / "live"), "--destination", str(package),
                  "--code-version", "offline-test"], 0),
                (["verify", "--source", str(package)], 0),
                (["restore", "--source", str(package), "--destination", str(target)], 0),
                (["restore", "--source", str(package), "--destination", str(target)], 2)]
    for args, expected in commands:
        completed = run(args)
        assert completed.returncode == expected, completed.stderr
        assert "Traceback" not in completed.stdout + completed.stderr
    # 新进程通过正式配置选择恢复目录，原始进程的内存配置不参与读取。
    script = ("import sys; from app import app; client=app.test_client(); "
              "p=client.get('/api/tasks/'+sys.argv[1]).get_json(); "
              "assert p['result_version']==1; "
              "assert client.get('/api/drawings').get_json()['total']==1; "
              "assert client.get('/api/export/'+sys.argv[1]+'?result_version=1').status_code==200; "
              "print('恢复进程读取与导出通过')")
    completed = subprocess.run([sys.executable, "-c", script, original["job_id"]],
        env=dict(os.environ, PYTHONUTF8="1", HUAWEI_MODE="demo", HUAWEI_AK="", HUAWEI_SK="",
                 HUAWEI_PROJECT_ID="", DRAWMIND_STORAGE_ROOT=str(target)),
        capture_output=True, text=True, encoding="utf-8", timeout=15)
    assert completed.returncode == 0, completed.stderr
    assert "恢复进程读取与导出通过" in completed.stdout
