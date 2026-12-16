"""工程文本归一化。

只做“可还原”的符号统一：保留原文，不删除信息。归一化结果用于规则匹配，
原文另行保存在各字段与条目的 raw_text 中，评测时以规范化值比较。
"""

from __future__ import annotations

import re
import unicodedata

# 直径符号的常见 OCR 变体，统一归一到 Ø。
# ⌀（U+2300 DIAMETER SIGN）是 CAD/机械制图的常用写法，与 Ø（U+00D8）同义但不同码位；
# 漏掉它会让「⌀3」既不被识别为直径，符号也会在 raw_text 里丢失。
DIAMETER_SYMBOLS = ("Φ", "φ", "∅", "ø", "Ø", "⌀", "Ɑ", "%%c", "%%C")

# 全角减号、短横等归一为半角减号，便于公差拆分。
_DASH_VARIANTS = ("－", "–", "—", "−")


def normalize_line(line: str) -> str:
    """归一单行文本：全半角、直径符号、数字间乘号、空白。"""

    line = str(line or "")
    # Preserve the whole-part boundary in an explicitly quoted mixed fraction.
    line = re.sub(r"(?<=[0-9])([¼½¾⅐⅑⅒⅓⅔⅕⅖⅗⅘⅙⅚⅛⅜⅝⅞])(?=\s*[\"″”′'])", r" \1", line)
    line = unicodedata.normalize("NFKC", line)
    for symbol in DIAMETER_SYMBOLS:
        line = line.replace(symbol, "Ø")
    for dash in _DASH_VARIANTS:
        line = line.replace(dash, "-")
    # 只在数字之间把 x/X/* 归一化为乘号，避免破坏图号、材料号中的字母。
    # 小写 x / * 允许两侧有空格（Φ20 x 30）；大写 X 分两种情形，见下两行。
    line = re.sub(r"(?<=\d)\s*[x*]\s*(?=\d)", "×", line)
    # 大写 X 两侧都带空格时才是乘号（`30 X 40`、`SLOT 3 X 7.5`）；
    # `50 X7` 这类配合代号 X 后没有空格，不能被改成 `50×7`。
    line = re.sub(r"(?<=\d)\s+X\s+(?=\d)", "×", line)
    line = re.sub(r"(?<=\d)X(?=\d)", "×", line)
    line = re.sub(r"[ \t]+", " ", line)
    return line.strip()


def normalize_text(text: str) -> str:
    return "\n".join(normalize_line(line) for line in str(text or "").splitlines())
