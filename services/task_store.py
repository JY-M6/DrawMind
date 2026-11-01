"""用SQLite事务保存不可变结果快照，版本检查与写入不可分离。"""

import json
import sqlite3
from pathlib import Path


class RevisionError(Exception):
    def __init__(self, code, message, status=400, current_version=None):
        super().__init__(message)
        self.code = code
        self.status = status
        self.current_version = current_version


def _connect(folder):
    Path(folder).mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(Path(folder) / "tasks.sqlite3", timeout=10)
    connection.execute("""CREATE TABLE IF NOT EXISTS revisions (
        task_id TEXT NOT NULL, version INTEGER NOT NULL, payload TEXT NOT NULL,
        PRIMARY KEY (task_id, version))""")
    return connection


def _insert(connection, payload):
    connection.execute(
        "INSERT INTO revisions VALUES (?, ?, ?)",
        (payload["job_id"], payload["task"]["result_version"],
         json.dumps(payload, ensure_ascii=False, allow_nan=False)),
    )


def create_snapshot(folder, payload):
    connection = _connect(folder)
    try:
        with connection:
            _insert(connection, payload)
    finally:
        connection.close()


def load_snapshot(folder, task_id, version=None):
    if not (Path(folder) / "tasks.sqlite3").exists():
        return None
    connection = _connect(folder)
    try:
        if version is None:
            row = connection.execute(
                "SELECT payload FROM revisions WHERE task_id=? ORDER BY version DESC LIMIT 1",
                (task_id,),
            ).fetchone()
        else:
            row = connection.execute(
                "SELECT payload FROM revisions WHERE task_id=? AND version=?", (task_id, version)
            ).fetchone()
        return json.loads(row[0]) if row else None
    finally:
        connection.close()


def revise_snapshot(folder, task_id, base_version, mutate, legacy=None):
    connection = _connect(folder)
    try:
        # 写锁覆盖读取、检查及保存；多进程也只能有一个请求基于相同版本成功。
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT payload FROM revisions WHERE task_id=? ORDER BY version DESC LIMIT 1", (task_id,)
        ).fetchone()
        payload = json.loads(row[0]) if row else legacy
        if payload is None:
            raise RevisionError("TASK_NOT_FOUND", "找不到该任务。", 404)
        if payload.get("status") == "failed":
            raise RevisionError("JOB_FAILED", "失败任务不能人工修订。", 409)
        current = payload["task"]["result_version"]
        if current != base_version:
            raise RevisionError("VERSION_CONFLICT", "结果已更新，请重新加载后再提交。", 409, current)
        if row is None:
            _insert(connection, payload)
        payload = mutate(payload)
        payload["task"]["result_version"] = current + 1
        payload["result_version"] = current + 1
        _insert(connection, payload)
        connection.commit()
        return payload
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()
