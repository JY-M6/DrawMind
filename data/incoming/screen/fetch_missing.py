"""重取候选池里 5 份被 Wikimedia 429 限流的 System76 原件。

诚实原则：只写下载成功且校验为 PDF 的文件；失败的保留待补状态并记原因，
不拿预览图、不拿占位文件冒充原件。可重复运行。
"""
from __future__ import annotations

import hashlib
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
POOL = HERE / "candidate_pool.json"
PDFS = HERE / "pdfs"
# 不写死本机代理：需要代理时用 DM_PROXY 环境变量传入，默认直连。
PROXY = os.environ.get("DM_PROXY", "").strip()
UA = "DrawMind-Dataset-Research/1.0 (educational use; contact: local user)"


def fetch(url: str) -> tuple[bytes | None, str]:
    handlers = ([urllib.request.ProxyHandler({"http": PROXY, "https": PROXY})]
                if PROXY else [])
    opener = urllib.request.build_opener(*handlers)
    opener.addheaders = [("User-Agent", UA)]
    for attempt in range(4):
        try:
            with opener.open(url, timeout=45) as r:
                data = r.read()
            if not data.startswith(b"%PDF"):
                return None, f"返回内容不是 PDF（前 8 字节 {data[:8]!r}）"
            return data, "ok"
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code}"
        except Exception as e:  # noqa: BLE001
            last = f"{type(e).__name__}: {e}"
        if attempt < 3:
            time.sleep(3 * (attempt + 1))
    return None, last


def main() -> int:
    pool = json.loads(POOL.read_text(encoding="utf-8"))
    todo = [x for x in pool["tier_a"] if not x.get("pdf_local")]
    print(f"待补 {len(todo)} 份")
    ok = 0
    for x in todo:
        rank, part = x["rank"], x["part_number"]
        local = f"{rank:02d}.pdf"
        dest = PDFS / local
        if dest.exists() and dest.read_bytes()[:4] == b"%PDF":
            print(f"[{rank:02d}] {part} 已存在，跳过")
            x.update(pdf_local=local, pdf_status="已取原件",
                     pdf_sha256=hashlib.sha256(dest.read_bytes()).hexdigest())
            ok += 1
            continue
        data, why = fetch(x["original_url"])
        if data is None:
            print(f"[{rank:02d}] {part} 失败：{why}")
            x["pdf_status"] = f"待补：{why}（直链已记录，可稍后重取）"
            continue
        dest.write_bytes(data)
        sha = hashlib.sha256(data).hexdigest()
        x.update(pdf_local=local, pdf_status="已取原件", pdf_sha256=sha)
        print(f"[{rank:02d}] {part} OK {len(data)} 字节 sha256={sha[:16]}…")
        ok += 1
        time.sleep(2)
    pool["summary"]["original_pdfs_downloaded"] = sum(
        1 for x in pool["tier_a"] if x.get("pdf_local"))
    pool["summary"]["original_pdfs_pending"] = sum(
        1 for x in pool["tier_a"] if not x.get("pdf_local"))
    POOL.write_text(json.dumps(pool, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"完成：可用原件 {pool['summary']['original_pdfs_downloaded']}/25，"
          f"仍缺 {pool['summary']['original_pdfs_pending']} 份")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
