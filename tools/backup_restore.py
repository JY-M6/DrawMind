"""停服后备份任务存储，并校验恢复到全新目录；不读取配置或云凭证。"""
import argparse
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import sqlite3
import sys
import tempfile


def _allowed(name):
    return bool(re.fullmatch(r"outputs/(?:tasks\.sqlite3|[0-9a-f]{32}(?:\.ocr)?\.json)", name)
                or re.fullmatch(r"uploads/[0-9a-f]{32}_[A-Za-z0-9_.-]+", name))


def _digest(path):
    digest = sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return {"bytes": path.stat().st_size, "sha256": digest.hexdigest()}


def _check_database(root):
    with closing(sqlite3.connect((root / "outputs/tasks.sqlite3").as_uri() + "?mode=ro", uri=True)) as connection:
        if connection.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise ValueError("数据库完整性检查未通过。")
        rows = connection.execute("SELECT DISTINCT task_id FROM revisions").fetchall()
    task_ids = {row[0] for row in rows}
    task_ids.update(path.stem for path in (root / "outputs").glob("*.json")
                    if re.fullmatch(r"[0-9a-f]{32}", path.stem))
    for task_id in task_ids:
        if not re.fullmatch(r"[0-9a-f]{32}", task_id):
            raise ValueError("数据库中存在非法任务编号。")
        if not any((root / "uploads").glob(task_id + "_*")):
            raise ValueError("版本库中的任务缺少关联原图。")


def verify(source):
    """核对清单及所列文件；哈希用于检出损坏，不替代备份来源可信性。"""
    root = Path(source).resolve()
    manifest_path = root / "manifest.json"
    if manifest_path.is_symlink():
        raise ValueError("不接受符号链接清单。")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict) or manifest.get("format_version") != 1:
        raise ValueError("备份清单格式不支持。")
    files = manifest.get("files")
    if not isinstance(files, dict) or "outputs/tasks.sqlite3" not in files:
        raise ValueError("备份清单缺少版本数据库。")
    for name, expected in files.items():
        if not _allowed(name):
            raise ValueError("备份清单含非法路径或非任务文件。")
        path = root / name
        if (path.parent.is_symlink() or path.is_symlink() or not path.is_file()
                or not path.resolve().is_relative_to(root)):
            raise ValueError("备份文件缺失或包含符号链接。")
        if _digest(path) != expected:
            raise ValueError("备份文件大小或哈希不匹配。")
    _check_database(root)
    return manifest


def _new_target(source, destination):
    source, destination = Path(source).resolve(), Path(destination).absolute()
    if destination.exists() or destination.is_symlink():
        raise ValueError("目标必须是不存在的新目录，不覆盖已有数据。")
    destination = destination.resolve()
    if destination.is_relative_to(source):
        raise ValueError("目标不得位于来源目录内部。")
    destination.parent.mkdir(parents=True, exist_ok=True)
    return source, destination


def backup(source, destination, code_version):
    """调用前须停止写入服务；SQLite备份API同时处理已提交的WAL内容。"""
    source, destination = _new_target(source, destination)
    if not isinstance(code_version, str) or not code_version.strip():
        raise ValueError("请记录实际部署代码版本。")
    with tempfile.TemporaryDirectory(prefix=".drawmind-backup-", dir=destination.parent) as temporary:
        stage = Path(temporary) / "data"
        (stage / "outputs").mkdir(parents=True)
        (stage / "uploads").mkdir()
        for folder in ("outputs", "uploads"):
            if (source / folder).is_symlink() or not (source / folder).resolve().is_relative_to(source):
                raise ValueError("不接受符号链接存储目录。")
            for path in (source / folder).iterdir():
                name = f"{folder}/{path.name}"
                if not _allowed(name) or name == "outputs/tasks.sqlite3":
                    continue
                if path.is_symlink() or not path.is_file():
                    raise ValueError("任务文件不能是目录或符号链接。")
                shutil.copy2(path, stage / name)
        database = source / "outputs/tasks.sqlite3"
        if database.is_symlink() or not database.is_file():
            raise ValueError("来源缺少有效版本数据库。")
        with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as original:
            with closing(sqlite3.connect(stage / "outputs/tasks.sqlite3")) as copied:
                original.backup(copied)
        files = {path.relative_to(stage).as_posix(): _digest(path)
                 for folder in ("outputs", "uploads") for path in sorted((stage / folder).iterdir())}
        manifest = {"format_version": 1, "created_at": datetime.now(timezone.utc).isoformat(),
                    "code_version": code_version.strip(), "python_version": sys.version.split()[0], "files": files}
        (stage / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        verify(stage)
        stage.rename(destination)
    return manifest


def restore(source, destination):
    """先验清单，在临时目录复制后复验，通过才发布新目录。"""
    source, destination = _new_target(source, destination)
    manifest = verify(source)
    with tempfile.TemporaryDirectory(prefix=".drawmind-restore-", dir=destination.parent) as temporary:
        stage = Path(temporary) / "data"
        (stage / "outputs").mkdir(parents=True)
        (stage / "uploads").mkdir()
        for name in manifest["files"]:
            shutil.copy2(source / name, stage / name)
        shutil.copy2(source / "manifest.json", stage / "manifest.json")
        verify(stage)
        stage.rename(destination)
    return manifest


def main(argv=None):
    parser = argparse.ArgumentParser(description="DrawMind停服备份与新目录恢复")
    parser.add_argument("action", choices=("backup", "verify", "restore"))
    parser.add_argument("--source", required=True, help="包含outputs/uploads的存储根目录或备份根目录")
    parser.add_argument("--destination", help="不存在的目标目录")
    parser.add_argument("--code-version", help="备份时记录的实际部署提交版本")
    args = parser.parse_args(argv)
    try:
        if args.action == "verify":
            manifest = verify(args.source)
        else:
            if not args.destination:
                raise ValueError("备份或恢复须提供目标目录。")
            manifest = (backup(args.source, args.destination, args.code_version) if args.action == "backup"
                        else restore(args.source, args.destination))
        print(f"{args.action}完成，已核对{len(manifest['files'])}个文件；未调用云服务。")
        return 0
    except (OSError, ValueError, sqlite3.Error):
        print("操作失败：检查存储目录、清单完整性、原图关联和目标是否已存在；未覆盖已有数据。", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
