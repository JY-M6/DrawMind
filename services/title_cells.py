"""从标题栏相邻单元格补充有证据的字段候选，不填充占位文字。"""

import re


_FORMAT = re.compile(
    r"(?:A[0-6]|[A-Z]|图纸\s*\d.*|比例.*|重量.*|共\d+张.*|图样.*|"
    r"材料|材质|名称|标题|图名|件号|零件号|版次|签名|签字|日期|设计|绘制|校核|审核|检查|批准|单位)"
)
_DRAWING_CODE = re.compile(r"(?!ISO|DIN|GB|ASTM|EN\b)[A-Z]{2,8}(?:[.-]\d{1,5}){3,}(?:[-_][A-Z0-9]+)?", re.I)
_SHEET = re.compile(r"(Sheet)\s*(\d+(?:[.,]\d+)?)\s*(Steel|Aluminium|Aluminum)\s*(EN|DIN|ISO)\s*([\d.]+)", re.I)
_ALLOY = re.compile(
    r"(?:(?:AISI|ASTM|SUS|EN|DIN)\s*[\d.]+[A-Za-z]*|"
    r"(?:Steel|Aluminium|Aluminum)\s*[\dA-Za-z.-]+|"
    r"[\dA-Za-z.-]*(?:铝合金|不锈钢(?:管)?|碳纤维片|号钢|黄铜|铝板|铝材|钢板)|"
    r"(?:PTFE|ABS|POM|PEEK|尼龙)(?:\([\u4e00-\u9fff]+\))?|"
    r"(?:[1-9]\d{3}-T\d+|Q\d{3}[A-Z]?))", re.I,
)
_RATIO = re.compile(r"\d+(?:\.\d+)?\s*:\s*\d+(?:\.\d+)?")


def _middle(b):
    return b["left"] + b["width"] / 2


def _material(text):
    if row := _SHEET.fullmatch(re.sub(r"^(Sheet\s*)O(?=[.,]\d)", r"\g<1>0", text, flags=re.I)):
        return " ".join(row.groups())
    if _ALLOY.fullmatch(text):
        return re.sub(r"^(AISI|ASTM|EN|DIN)(?=\d)", r"\1 ", text)
    return None


def cells(blocks, image_meta, read_cell=None):
    """仅考虑原图右下方具有多个标题栏标签的区域，保留每个候选的来源块。"""
    w, h = image_meta.get("image_width", 0), image_meta.get("image_height", 0)
    if not w or not h:
        return
    group = [b for b in blocks if b["left"] > 0.45 * w and b["top"] > 0.58 * h and b["height"] > 0]
    tags = {b["text"].strip(" :") for b in group}
    scales = [b for b in group if b["text"].strip(" :").upper() in ("比例", "SCALE")]
    for b in scales:
        values = []
        for v in group:
            if not (0 < v["top"] - b["top"] <= 3.2 * b["height"]
                    and abs(_middle(v) - _middle(b)) <= max(v["width"], b["width"]) * 0.6
                    and (_RATIO.fullmatch(v["text"]) or re.fullmatch(r"\d+\.\d+", v["text"]))):
                continue
            value = read_cell(v) if read_cell else v["text"]
            if _RATIO.fullmatch(value):
                values.append((v, value))
        if len(values) == 1:
            cell, value = values[0]
            yield "scale", value.replace(" ", ""), [b, cell]

    if len(tags & {"材料", "标题", "工程图号", "件号", "重量", "图号", "版次", "比例", "零件号"}) >= 2:
        materials = [(v, _material(v["text"])) for v in group if _material(v["text"])]
        if len(materials) == 1:
            block, value = materials[0]
            yield "material", value, [block]
        elif not materials and "材料" in tags:
            # 图上单列的板材、管材说明必须和厚度同行列，且全页只有一种材料。
            alloys = [v for v in blocks if _material(v["text"])]
            specs = [v for v in blocks if re.fullmatch(r"(?:壁?厚|厚度)\s*\d+(?:\.\d+)?\s*mm", v["text"], re.I)]
            if len({v["text"] for v in alloys}) == 1 and any(
                0 < a["top"] - s["top"] <= 2.6 * s["height"]
                and abs(_middle(a) - _middle(s)) <= 1.7 * max(a["width"], s["width"])
                for a in alloys for s in specs
            ):
                yield "material", _material(alloys[0]["text"]), alloys
        # 有的图纸将名称填在图号格中。只给出可核对的中文候选，不把料号当名称。
        if "标题" in tags:
            for anchor in group:
                if anchor["text"].strip(" :") not in ("工程图号", "图名", "标题"):
                    continue
                ch = anchor["height"]
                names = [
                    v for v in group if 0 < v["top"] - anchor["top"] <= 2.4 * ch
                    and -0.2 * ch < v["left"] - anchor["left"] <= 12 * ch
                    and re.fullmatch(r"[\u4e00-\u9fffA-Za-z0-9()（）-]{2,28}", v["text"])
                    and re.search(r"[\u4e00-\u9fff]", v["text"])
                    and not _FORMAT.fullmatch(v["text"]) and not _material(v["text"])
                    and not re.match(r"图样|图号|工程图号|修订|签字|不调整", v["text"])
                ]
                if len(names) == 1:
                    yield "title", names[0]["text"], [anchor, names[0]]
                    break

    # 英文分格标题栏常把独立图号印在大字名称上方，比例和重量分列在名称右侧。
    codes = [v for v in group if _DRAWING_CODE.fullmatch(v["text"])]
    if len(codes) != 1 or not any(re.match(r"Sheet|Date|Weight|Rev\.", s, re.I) for s in tags):
        return
    code = codes[0]
    yield "drawing_number", code["text"], [code]
    if not scales:
        return
    strip = [
        b for b in group if code["top"] + code["height"] <= b["top"]
        and abs(_middle(b) - _middle(code)) <= max(0.68 * code["width"], 0.1 * w)
        and b["left"] + b["width"] < min(v["left"] for v in scales)
    ]
    materials = [(b, _material(b["text"])) for b in strip if _material(b["text"])]
    if len(materials) == 1:
        b, material = materials[0]
        yield "material", material, [b]
    names = sorted([
        v for v in strip if v["height"] >= 0.75 * code["height"]
        and re.fullmatch(r"[A-Za-z][A-Za-z0-9 ()/-]{2,40}", v["text"])
        and not re.search(r"Weight|Scale|Sheet|Title|Date|Rev|Signed|Approved|Checked|Drawn|Material", v["text"], re.I)
        and not _material(v["text"])
    ], key=lambda b: b["top"])
    if len(names) == 1 or (len(names) == 2 and
            0.7 < (names[1]["top"] - names[0]["top"]) / names[0]["height"] < 1.8
            and abs(_middle(names[1]) - _middle(names[0])) <= names[0]["height"]):
        yield "title", " ".join(read_cell(v) if read_cell else v["text"] for v in names), names
