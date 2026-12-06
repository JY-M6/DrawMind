"""核对 DrawMind 固定版本的任务快照和 Excel 导出。"""

import argparse
import http.client
import io
import json
import posixpath
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile

TIMEOUT_SECONDS = 5
MAX_TASK_BYTES = 1 << 20
MAX_EXPORT_BYTES = 64 << 20
MAX_WORKBOOK_BYTES = 4 << 20
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
WORKBOOK_PATH = "xl/workbook.xml"
REQUIRED_SHEET = "任务信息"


class CheckError(Exception):
    """校验失败时使用不含响应正文的错误信息。"""


class RejectRedirect(urllib.request.HTTPRedirectHandler):
    """阻止重定向，避免把任务请求转发到其他地址。"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def validate_args(base_url, task_id, version):
    try:
        parts = urllib.parse.urlsplit(base_url)
        port = parts.port
    except ValueError:
        raise CheckError("服务地址格式非法") from None
    if (parts.scheme not in {"http", "https"} or not parts.hostname
            or parts.username is not None or parts.password is not None
            or "?" in base_url or "#" in base_url
            or port == 0 or any(char.isspace() for char in base_url)):
        raise CheckError("请输入有效的 HTTP 或 HTTPS 服务地址，地址不得包含凭据、查询串或片段")
    if not re.fullmatch(r"[0-9a-f]{32}", task_id):
        raise CheckError("任务 ID 必须为 32 位小写十六进制字符")
    if not re.fullmatch(r"[1-9][0-9]{0,18}", version):
        raise CheckError("结果版本必须为正整数")
    return urllib.parse.urlunsplit(parts).rstrip("/"), task_id, int(version)


def request(opener, url, accept, limit, label):
    req = urllib.request.Request(url, method="GET", headers={"Accept": accept})
    try:
        with opener.open(req, timeout=TIMEOUT_SECONDS) as response:
            if response.status != 200:
                raise CheckError(f"{label}接口返回 HTTP {response.status}")
            body = response.read(limit + 1)
            if len(body) > limit:
                raise CheckError(f"{label}响应超过大小上限")
            return response.headers, body
    except urllib.error.HTTPError as exc:
        status = exc.code
        exc.close()
        raise CheckError(f"{label}接口返回 HTTP {status}") from None
    except (http.client.HTTPException, OSError, ValueError):
        raise CheckError(f"{label}接口请求失败或超时") from None


def check_task(body, task_id, version):
    try:
        payload = json.loads(body.decode("utf-8-sig"))
    except (ValueError, RecursionError):
        raise CheckError("任务响应无法解析为 JSON") from None
    if (not isinstance(payload, dict) or payload.get("job_id") != task_id
            or type(payload.get("result_version")) is not int
            or payload["result_version"] != version):
        raise CheckError("任务响应的编号或结果版本不匹配")


def read_workbook_xml(archive, path):
    member = archive.getinfo(path)
    if member.file_size > MAX_WORKBOOK_BYTES:
        raise CheckError("工作簿元数据超过大小上限")
    return ET.fromstring(archive.read(member))


def check_workbook(archive, task_id, version):
    root = read_workbook_xml(archive, WORKBOOK_PATH)
    sheets = root.findall("./{*}sheets/{*}sheet")
    matches = [sheet for sheet in sheets if sheet.get("name") == REQUIRED_SHEET]
    if root.tag.rsplit("}", 1)[-1] != "workbook" or len(matches) != 1:
        raise CheckError(f"导出文件必须包含一张“{REQUIRED_SHEET}”工作表")

    sheet_id = matches[0].get(
        "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
    )
    relations = read_workbook_xml(archive, "xl/_rels/workbook.xml.rels")
    linked = [relation for relation in relations.findall("{*}Relationship")
              if sheet_id and relation.get("Id") == sheet_id]
    if (len(linked) != 1 or linked[0].get("TargetMode") == "External"
            or not linked[0].get("Type", "").endswith("/worksheet")):
        raise CheckError("工作簿的任务信息表关系无效")
    target = linked[0].get("Target", "")
    sheet_path = posixpath.normpath(target.lstrip("/") if target.startswith("/") else f"xl/{target}")
    if not target or not sheet_path.startswith("xl/"):
        raise CheckError("工作簿的任务信息表路径无效")

    sheet = read_workbook_xml(archive, sheet_path)
    strings = []
    if "xl/sharedStrings.xml" in archive.namelist():
        shared = read_workbook_xml(archive, "xl/sharedStrings.xml")
        strings = ["".join(node.text or "" for node in entry.findall(".//{*}t"))
                   for entry in shared.findall("{*}si")]

    def cell_text(cell):
        if cell.find("{*}f") is not None:
            return None
        kind = cell.get("t", "n")
        if kind == "inlineStr":
            return "".join(node.text or "" for node in cell.findall(".//{*}t"))
        value = cell.findtext("{*}v")
        if kind == "s":
            if value is None or not value.isascii() or not value.isdecimal():
                raise ValueError("无效的共享字符串引用")
            return strings[int(value)]
        return value if kind in {"n", "str"} else None

    rows = sheet.findall("./{*}sheetData/{*}row")
    if len(rows) < 2:
        raise CheckError("工作簿任务信息缺少数据行")

    def cells_by_column(row):
        return {cell.get("r", "").rstrip("0123456789"): cell for cell in row.findall("{*}c")}

    label_columns = {}
    for label in ("任务编号", "结果版本"):
        columns = [column for column, cell in cells_by_column(rows[0]).items()
                   if column and cell_text(cell) == label]
        if len(columns) != 1:
            raise CheckError(f"工作簿任务信息缺少唯一的“{label}”列")
        label_columns[label] = columns[0]

    for row in rows[1:]:
        cells = cells_by_column(row)
        for label, expected in (("任务编号", task_id), ("结果版本", str(version))):
            cell = cells.get(label_columns[label])
            if cell is None or cell_text(cell) != expected:
                raise CheckError(f"工作簿任务信息中的{label}与请求不一致")
    return len(sheets)


def check_export(headers, body, task_id, version):
    if headers.get("X-Task-Id") != task_id or headers.get("X-Result-Version") != str(version):
        raise CheckError("导出响应头的任务编号或结果版本不匹配")
    mime = (headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
    if mime != XLSX_MIME:
        raise CheckError("导出响应类型不是 XLSX")
    try:
        with zipfile.ZipFile(io.BytesIO(body)) as archive:
            return check_workbook(archive, task_id, version)
    except (zipfile.BadZipFile, LookupError, OSError, RuntimeError, EOFError, ValueError,
            ET.ParseError, NotImplementedError):
        raise CheckError("导出文件无法读取 XLSX 工作簿元数据") from None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base_url", metavar="BASE_URL", help="已授权的 DrawMind 服务基地址")
    parser.add_argument("task_id", metavar="TASK_ID")
    parser.add_argument("version", metavar="VERSION")
    args = parser.parse_args(argv)
    try:
        base_url, task_id, version = validate_args(args.base_url, args.task_id, args.version)
    except CheckError as exc:
        print(f"参数错误：{exc}", file=sys.stderr)
        return 2

    query = urllib.parse.urlencode({"result_version": version})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), RejectRedirect())
    try:
        _, task_body = request(opener, f"{base_url}/api/tasks/{task_id}?{query}",
                               "application/json", MAX_TASK_BYTES, "任务")
        check_task(task_body, task_id, version)
        headers, excel = request(opener, f"{base_url}/api/export/{task_id}?{query}",
                                 XLSX_MIME, MAX_EXPORT_BYTES, "导出")
        sheets = check_export(headers, excel, task_id, version)
    except CheckError as exc:
        print(f"核验失败：{exc}", file=sys.stderr)
        return 1

    print(f"任务与导出版本一致：v{version}，工作表数：{sheets}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
