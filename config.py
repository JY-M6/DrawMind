from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def _as_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "y", "on"}


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY", "dev-only-change-me")
    MAX_CONTENT_LENGTH = int(os.getenv("MAX_CONTENT_LENGTH_MB", "12")) * 1024 * 1024

    STORAGE_ROOT = Path(os.getenv("DRAWMIND_STORAGE_ROOT", str(BASE_DIR))).expanduser().resolve()
    UPLOAD_FOLDER = STORAGE_ROOT / "uploads"
    OUTPUT_FOLDER = STORAGE_ROOT / "outputs"
    ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "bmp", "tif", "tiff", "webp"}

    HUAWEI_MODE = os.getenv("HUAWEI_MODE", "demo").strip().lower()
    DRAWMIND_OCR_REFINE = _as_bool(os.getenv("DRAWMIND_OCR_REFINE"))
    HUAWEI_AK = os.getenv("HUAWEI_AK", "").strip()
    HUAWEI_SK = os.getenv("HUAWEI_SK", "").strip()
    HUAWEI_PROJECT_ID = os.getenv("HUAWEI_PROJECT_ID", "").strip()
    HUAWEI_REGION = os.getenv("HUAWEI_REGION", "cn-north-4").strip()
    HUAWEI_OCR_ENDPOINT = os.getenv("HUAWEI_OCR_ENDPOINT", "").strip()
    USE_HUAWEI_NLP = _as_bool(os.getenv("USE_HUAWEI_NLP"), False)
