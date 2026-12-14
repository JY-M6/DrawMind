"""从标题栏相邻单元格补充有证据的字段候选，不填充占位文字。"""

import re

from services.annotation_zones import PLAN_LABEL


_FORMAT = re.compile(
    r"(?:A[0-6]|[A-Z]|图纸\s*\d.*|比例.*|重量.*|共\d+张.*|图样.*|"
    r"材料|材质|名称|标题|图名|件号|零件号|版次|签名|签字|日期|设计|绘制|校核|审核|检查|批准|单位)"
)
_DRAWING_CODE = re.compile(r"(?!ISO|DIN|GB|ASTM|EN\b)[A-Z]{2,8}(?:[.-]\d{1,5}){3,}(?:[-_][A-Z0-9]+)?", re.I)
_SHEET = re.compile(r"(Sheet)\s*(\d+(?:[.,]\d+)?)\s*(Steel|Aluminium|Aluminum)\s*(EN|DIN|ISO)\s*([\d.]+)", re.I)
_ALLOY = re.compile(
    r"(?:(?:AISI|ASTM|SUS|EN|DIN)\s*[A-Z]?[\d.]+[A-Za-z]*|"
    r"(?:Steel|Aluminium|Aluminum)\s*[\dA-Za-z.-]+|"
    r"[\dA-Za-z.-]*(?:铝合金|不锈钢(?:管)?|碳纤维片|号钢|黄铜|铝板|铝材|钢板)|"
    r"(?:PTFE|ABS|POM|PEEK|PLA\+?|PETG|尼龙)(?:\([\u4e00-\u9fff]+\))?|"
    r"(?:[1-9]\d{3}-T\d+(?:\s*\([A-Z]{1,4}\))?|Q\d{3}[A-Z]?|\d{2,3}钢|\d{4}\s*合金))", re.I,
)
_RATIO = re.compile(r"\d+(?:\.\d+)?\s*:\s*\d+(?:\.\d+)?")


def _middle(b):
    return b["left"] + b["width"] / 2


def _material(text):
    if row := _SHEET.fullmatch(re.sub(r"^(Sheet\s*)O(?=[.,]\d)", r"\g<1>0", text, flags=re.I)):
        return " ".join(row.groups())
    if _ALLOY.fullmatch(text):
        return re.sub(r"^(AISI|ASTM|EN|DIN)(?=[A-Z]?\d)", r"\1 ", text)
    return None


_GRADE_NOTE = re.compile(r"(\d{4})\s*(?:铝(?:合金)?|钢)\s*\d+\s*件")
_CODE_NAME = re.compile(r"(?=[A-Z0-9_-]*\d)[A-Z][A-Z0-9]{1,11}(?:[-_][A-Z0-9]+){1,4}", re.I)
_PART_NAME = re.compile(r"[A-Z]{1,8}\d{2,10}[-_][A-Z0-9]{1,5}[-_][\w()（）.\-]{2,40}", re.I)


def grade_options(label, blocks):
    """标题栏里的独立牌号与带件数的材料说明同时出现时，保留两处证据。"""
    h = label["height"]
    if h <= 0:
        return []
    grades = [
        b for b in blocks if re.fullmatch(r"[1-9]\d{3}", b["text"])
        and 0.55 * h <= b["top"] - label["top"] <= 2.25 * h
        and -h < b["left"] - label["left"] <= label["width"] + 1.5 * h
    ]
    notes = [
        (b, m[1]) for b in blocks if (m := _GRADE_NOTE.fullmatch(b["text"]))
        and abs(b["top"] - label["top"]) <= 1.5 * h
        and 0 < b["left"] - label["left"] <= 14 * h
    ]
    if len(grades) != 1 or len(notes) != 1:
        return []
    grade, (note, value) = grades[0], notes[0]
    if grade["text"] == value:
        return [(value, [label, grade, note])]
    return [(grade["text"], [label, grade]), (value, [note])]


def _signed_title(group):
    """英文标题格位于制图者与编辑日期上方，材料和图幅在比例行分列。"""
    makers = [b for b in group if re.fullmatch(r"Created\s+by\s*:?", b["text"], re.I)]
    scales = [b for b in group if re.match(r"SCALE\s*:\s*\d", b["text"], re.I)]
    if len(makers) != 1 or len(scales) != 1:
        return
    maker, scale = makers[0], scales[0]
    h = maker["height"]
    if not (0 < scale["top"] - maker["top"] < 6 * h and any(
        re.fullmatch(r"Last\s+edited\s*:?", b["text"], re.I)
        and b["left"] > maker["left"] and abs(b["top"] - maker["top"]) < h for b in group
    )):
        return
    names = [b for b in group if 0.7 * h < maker["top"] - b["top"] < 3 * h
             and abs(b["left"] - maker["left"]) < 4 * h and b["height"] >= h
             and re.fullmatch(r"[A-Za-z][A-Za-z0-9 -]{2,42}", b["text"])]
    if len(names) == 1:
        yield "title", names[0]["text"], [maker, *names]
    materials = [b for b in group if abs(scale["top"] - b["top"]) < h
                 and 0 < scale["left"] - b["left"] < 14 * h
                 and re.fullmatch(r"\d{3,4}(?:-T\d+)?\s+(?:Alumini?um|Stainless Steel)", b["text"], re.I)]
    if len(materials) == 1:
        yield "material", materials[0]["text"], materials


def _name_cells(group):
    """查找紧靠名称标签的代号，或与阶段、重量、比例栏对齐的单一复合名称。"""
    anchors = [[b] for b in group if b["text"].strip(" :") in {"名称", "图名", "零件名称"}]
    for first in group:
        if first["text"] != "名":
            continue
        anchors.extend(
            [first, b] for b in group if b["text"] == "称"
            and 0 < b["left"] - first["left"] <= 1.5 * first["height"]
            and abs(b["top"] - first["top"]) < 0.5 * first["height"]
        )
    for label in anchors:
        anchor = label[0]
        h = anchor["height"]
        names = [
            b for b in group if _CODE_NAME.fullmatch(b["text"])
            and -0.4 * h < b["top"] - anchor["top"] < 1.5 * h
            and 0 < b["left"] - anchor["left"] < 7 * h
        ]
        if len(names) == 1:
            yield "title", names[0]["text"], [*label, *names]
            return
    tags = {b["text"] for b in group}
    if not (tags & {"重量", "质量"} and tags & {"阶段标记", "图样标记"}):
        return
    names = [
        b for b in group if (_PART_NAME.fullmatch(b["text"]) or (
            re.fullmatch(r"[\u4e00-\u9fff][\u4e00-\u9fff\d-]{1,24}", b["text"])
            and not _FORMAT.fullmatch(b["text"]) and not _material(b["text"])
            and not re.search(r"审核|更改|签名|标记|替代|版本|工艺|日期|批准|标准化|校对|处数", b["text"])
            and any(a["text"] == "比例" and 0 < b["top"] - a["top"] < 1.35 * a["height"]
                    and b["left"] > a["left"] + a["width"] for a in group)
        )) and re.search(r"[\u4e00-\u9fff]", b["text"])
        and any(a["text"] == "比例" and 0 < b["left"] - a["left"] < 12 * a["height"]
                and abs(a["top"] - b["top"]) < 3 * a["height"] for a in group)
    ]
    if len(names) == 1:
        yield "title", names[0]["text"], names


def panel_cells(panel, read_cell):
    """用会签行、图号格和材料表头取候选；不从装配图号、签名或打印参数推断零件。"""
    sign = next(b for b in panel if b["text"].upper() == "FIRMA")
    names = [
        b for b in panel if b["left"] >= sign["left"] + sign["width"]
        and abs(b["top"] - sign["top"]) < 0.75 * sign["height"]
        and b["height"] >= sign["height"] and re.fullmatch(r"[A-ZÁÉÍÓÚÑ][A-ZÁÉÍÓÚÑ \d()./-]{3,55}", b["text"])
    ]
    if len(names) == 1:
        title = names[0]
        yield "title", read_cell(title) if read_cell else title["text"], [sign, title]
    for label in panel:
        h = label["height"]
        if PLAN_LABEL.fullmatch(label["text"]):
            codes = [
                b for b in panel if 0 < b["top"] - label["top"] <= 3 * h
                and abs(b["left"] - label["left"]) < 2 * h
                and re.fullmatch(r"[A-Z0-9]+(?:[-_.][A-Z0-9]+)+", b["text"], re.I)
                and re.search(r"\d", b["text"])
            ]
            if len(codes) == 1:
                yield "drawing_number", codes[0]["text"], [label, *codes]
        elif re.fullmatch(r"Esc(?:ala)?\.?\s*:?", label["text"], re.I):
            values = [
                b for b in panel if _RATIO.fullmatch(b["text"]) and abs(b["top"] - label["top"]) < 1.4 * h
                and 0 < b["left"] - label["left"] - label["width"] <= 4 * h
            ]
            if len(values) == 1:
                yield "scale", values[0]["text"].replace(" ", ""), [label, *values]
        elif "MATERIAL" in label["text"].upper() and label["top"] < sign["top"]:
            materials = [
                (b, m) for b in panel if label["top"] < b["top"] < sign["top"]
                and label["left"] - h <= _middle(b) <= label["left"] + label["width"] + h
                and (m := _material(b["text"]))
            ]
            if len(materials) == 1:
                value, material = materials[0]
                yield "material", material, [label, value]


def cells(blocks, image_meta, read_cell=None, panel=()):
    """仅考虑原图右下方具有多个标题栏标签的区域，保留每个候选的来源块。"""
    w, h = image_meta.get("image_width", 0), image_meta.get("image_height", 0)
    if not w or not h:
        return
    if panel:
        yield from panel_cells(panel, read_cell)
        return
    group = [b for b in blocks if b["left"] > 0.45 * w and b["top"] > 0.58 * h and b["height"] > 0]
    yield from _signed_title(group)
    tags = {b["text"].strip(" :") for b in group}
    scales = [b for b in group if b["text"].strip(" :").upper() in ("比例", "SCALE")]
    for b in scales:
        values = []
        for v in group:
            if not (0 < v["top"] - b["top"] <= 3.2 * b["height"]
                    and abs(_middle(v) - _middle(b)) <= max(v["width"], b["width"]) * 0.6
                    and (_RATIO.fullmatch(v["text"]) or re.fullmatch(r"\d+\.\s*\d+", v["text"]))):
                continue
            value = read_cell(v) if read_cell else v["text"]
            if _RATIO.fullmatch(value):
                values.append((v, value))
        if len(values) == 1:
            cell, value = values[0]
            yield "scale", value.replace(" ", ""), [b, cell]

    if len(tags & {"材料", "标题", "工程图号", "件号", "重量", "质量", "图号", "版次", "比例", "零件号"}) >= 2:
        yield from _name_cells(group)
        materials = [(v, _material(v["text"])) for v in group if _material(v["text"])]
        if not materials and "比例" in tags and "阶段标记" in tags:
            # 纯数字铝牌号只在重量栏正上方识别，不影响视图中的同值尺寸。
            weights = [b for b in group if b["text"] in ("重量", "质量")]
            materials = [(v, v["text"]) for v in group if v["text"] in ("6061", "7075") and any(
                0 < b["top"] - v["top"] <= 4.5 * b["height"] and abs(_middle(v) - _middle(b)) < v["width"]
                for b in weights)]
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
