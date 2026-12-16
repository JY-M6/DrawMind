"""在本机回环用固定 OCR 响应复测真实交互、HTTP、SQLite 和 Excel。

从仓库根目录执行 python tests/browser/engineering_fixture.py（已装 Playwright）。
不使用云端 OCR、凭据或任何授权图纸。
"""

import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from PIL import Image, ImageDraw
from werkzeug.serving import make_server

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from test_item_review import HEIGHT, WIDTH, FixedOCR

import app as web


def main():
    with TemporaryDirectory(prefix="engineering-review-") as folder:
        base = Path(folder)
        web.app.config.update(
            TESTING=True, HUAWEI_MODE="demo", UPLOAD_FOLDER=base / "uploads",
            OUTPUT_FOLDER=base / "outputs",
        )
        web.build_ocr_provider = lambda _: FixedOCR()
        drawing = Image.new("RGB", (WIDTH, HEIGHT), "white")
        pen = ImageDraw.Draw(drawing)
        for block in FixedOCR().recognize():
            if block.width > 0:
                pen.text((block.left, block.top), block.text, fill="black")
        file = base / "fixed.png"
        drawing.save(file)
        with make_server("127.0.0.1", 0, web.app, threaded=True) as server:
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                env = os.environ | {
                    "BASE_URL": f"http://127.0.0.1:{server.server_port}", "FIXTURE_PNG": str(file),
                }
                subprocess.run(
                    ["node", "tests/browser/engineering-review.cjs"], cwd=ROOT, env=env, check=True
                )
            finally:
                server.shutdown()
                worker.join()


if __name__ == "__main__":
    main()
