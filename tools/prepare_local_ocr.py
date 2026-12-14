"""只从 RapidOCR 发布包中取出已锁定摘要的 PP-OCRv4 识别模型。"""

import argparse
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.ocr_model import DIGIT_PATH, MODEL_NAME, MODEL_PATH, check_digit_weights, check_weights


def prepare(source=None):
    if MODEL_PATH.is_file():
        check_weights(MODEL_PATH.read_bytes())
        return
    with tempfile.TemporaryDirectory() as folder:
        if source:
            data = Path(source).read_bytes()
        else:
            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "pip",
                    "download",
                    "--no-deps",
                    "--only-binary=:all:",
                    "--dest",
                    folder,
                    "rapidocr-onnxruntime==1.4.4",
                ],
                check=True,
            )
            (wheel,) = Path(folder).glob("*.whl")
            with zipfile.ZipFile(wheel) as archive:
                data = archive.read("rapidocr_onnxruntime/models/" + MODEL_NAME)
        check_weights(data)
        MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
        with MODEL_PATH.open("xb") as output:
            output.write(data)


def prepare_digits(source):
    data = Path(source).read_bytes()
    check_digit_weights(data)
    if DIGIT_PATH.exists():
        check_digit_weights(DIGIT_PATH.read_bytes())
        return
    DIGIT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with DIGIT_PATH.open("xb") as output:
        output.write(data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", help="已下载的 ONNX 文件路径，提供后完全离线")
    parser.add_argument("--digit-source", help="可选的本地粘连数字复核模型")
    args = parser.parse_args()
    prepare(args.source)
    if args.digit_source:
        prepare_digits(args.digit_source)
        print(f"数字复核权重校验通过，位置 {DIGIT_PATH}")
    print(f"本地复识权重校验通过，位置 {MODEL_PATH}")
