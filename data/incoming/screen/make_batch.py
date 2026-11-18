"""System76 25 张图纸的批量 AI 预标注草案生成器。

方法（与 B 侧被测解析器完全独立，避免「真值与预测同源」）：
  1. pdftotext -bbox 取矢量 PDF 的**文字层**逐词坐标（不是 OCR、不是被评测的解析器）；
  2. 按 y 中心线聚行、按 x 间隙聚簇，合并被字体切开的 token（Ø19 + .5、X + ±1.0）；
  3. 按版面位置 + 文本形态分出 engineering_items / fields / extra_observations；
  4. pdftoppm 渲染 2400px 底图；画编号叠加图；生成索引页与 manifest。

诚实边界：
  - 产物是 **agent_textlayer_draft（机器草案）**，不是视觉核验、不是真值；
  - 全部框标 coarse，即使来自文字层 bbox，未经人工回看也不能用于 IoU；
  - 文字层是 CAD 源数据，比云 OCR 干净；用它做真值会高估 OCR 成绩，
    因此只能当「预标注校准」，独立成绩仍需真实授权图 + 人工交叉标注 + 真实云输出；
  - 小整数 / 折弯表 / 表头一律放 extra_observations 由人工定夺，不硬猜成尺寸。
"""
from __future__ import annotations

import base64
import hashlib
import html
import json
import re
import subprocess
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageEnhance

HERE = Path(__file__).resolve().parent
POOL = HERE / "candidate_pool.json"
PDFS = HERE / "pdfs"
OUT = HERE / "batch"
IMG_DIR = OUT / "img"
DRAFT_DIR = OUT / "drafts"
OVER_DIR = OUT / "overlay"
PAGE = OUT / "index.html"
MANIFEST = OUT / "manifest.json"
for d in (OUT, IMG_DIR, DRAFT_DIR, OVER_DIR):
    d.mkdir(parents=True, exist_ok=True)

GROUP = "s76-thelio-mega-r1"
SOURCE = "System76 / Thelio Mega R1 production drawings (2020)"
LICENSE = "CC BY-SA 4.0"
LICENSE_URL = "https://creativecommons.org/licenses/by-sa/4.0/"
FIELD_KEYS = ("drawing_number", "part_number", "title", "material", "scale")
REGIONS = ("title_block", "technical_notes", "drawing_area")

NUM = r"[-+]?(?:\d+(?:[.,]\d+)?|\.\d+)"
NUM_ONLY = re.compile(rf"^(?:Ø|Φ|φ|⌀)?\s*{NUM}\s*(?:±\s*{NUM})?\s*°?$")
TABLE_ROW_RE = re.compile(r"(Bend\s*Table|ID\s+Direction|\b(Up|Down)\b\s+\d+\.\d+)", re.I)
DIA_RE = re.compile(r"^(?:Ø|Φ|φ|⌀)")
PART_RE = re.compile(r"\b(MGA[A-Z]*-\d{6})\b")
SCALE_RE = re.compile(r"\b(\d+:\d+)\b")
TOL_LEFT = {"X", ".X", ".XX", "ANGLE"}
BORDER_RE = re.compile(r"^[1-8A-F]$")
VIEW_RE = re.compile(r"(VIEW|PATTERN|BEND|TABLE|HISTORY|RELEASE|TOLERANCE|SPECIFIED|PROJECT|PART|NUMER|NUMBER|SCALE|SHEET|SIZE|DATE|REV|DRAWN|APPROVED|DESCRIPTION|INITIAL|MM|ID|DIRECTION|ANGLE|RADIUS|UP|DOWN)", re.I)


@dataclass
class Word:
    x0: float
    y0: float
    x1: float
    y1: float
    text: str

    @property
    def yc(self) -> float:
        return (self.y0 + self.y1) / 2


@dataclass
class Cluster:
    words: list[Word] = field(default_factory=list)
    text: str = ""
    box: list[float] = field(default_factory=list)
    region: str = "drawing_area"
    xc: float = 0.0
    yc: float = 0.0
    line_text: str = ""      # 整行原文，用于识别折弯表 / 修订历史
    in_table: bool = False


def pdf_words(pdf: Path) -> tuple[list[Word], float, float]:
    xml = subprocess.run(["pdftotext", "-bbox", str(pdf), "-"],
                         capture_output=True, text=True, encoding="utf-8", errors="replace").stdout
    root = ET.fromstring(xml)
    pg = root.find(".//{*}page")
    W, H = float(pg.get("width")), float(pg.get("height"))
    words = []
    for w in pg.findall("{*}word"):
        words.append(Word(float(w.get("xMin")), float(w.get("yMin")),
                          float(w.get("xMax")), float(w.get("yMax")), w.text or ""))
    return words, W, H


def cluster_words(words: list[Word], W: float, H: float) -> list[Cluster]:
    words = sorted(words, key=lambda w: (w.yc, w.x0))
    lines: list[list[Word]] = []
    for w in words:
        # 8pt：Ø19 与 .5 因字体不同 y 中心差 5.3pt，5pt 容差会把它们拆成两行
        if lines and abs(w.yc - sum(x.yc for x in lines[-1]) / len(lines[-1])) <= 8.0:
            lines[-1].append(w)
        else:
            lines.append([w])
    out: list[Cluster] = []
    for line in lines:
        line.sort(key=lambda w: w.x0)
        line_text = " ".join(x.text for x in line)
        in_table = bool(TABLE_ROW_RE.search(line_text))
        groups: list[list[Word]] = [[line[0]]]
        for prev, w in zip(line, line[1:]):
            if w.x0 - prev.x1 <= 0.012 * W:
                groups[-1].append(w)
            else:
                groups.append([w])
        # 通用公差表：左列 X/.X/.XX/ANGLE 与右列 ±值 合并成一条独立条目
        merged: list[list[Word]] = []
        i = 0
        while i < len(groups):
            g = groups[i]
            txt = "".join(x.text for x in g)
            if (i + 1 < len(groups) and txt in TOL_LEFT
                    and "".join(x.text for x in groups[i + 1]).startswith("±")
                    and groups[i + 1][0].x0 - g[-1].x1 <= 0.06 * W):
                g = g + groups[i + 1]
                i += 2
            else:
                i += 1
            merged.append(g)
        for g in merged:
            g.sort(key=lambda w: w.x0)
            # 字体切开的两个词（Ø19 + .5、19 + .5）之间没有间隙，原文不能插空格；
            # 有明显间隙的（X + ±1.0、1.6 + ±.8）保留空格。
            text = g[0].text
            for prev, w in zip(g, g[1:]):
                # ± 是独立公差符号，即使与尺寸贴得很近也要留空格（原文 1.6 ±.8）
                sep = "" if (w.x0 - prev.x1 <= 1.0 and not w.text.startswith("±")) else " "
                text += sep + w.text
            x0 = min(x.x0 for x in g) / W
            y0 = min(x.y0 for x in g) / H
            x1 = max(x.x1 for x in g) / W
            y1 = max(x.y1 for x in g) / H
            # 文字层 bbox 很紧，给 1.5pt 余量，方便人工看清
            pad_x, pad_y = 1.5 / W, 1.5 / H
            box = [round(max(0, x0 - pad_x), 5), round(max(0, y0 - pad_y), 5),
                   round(min(1, x1 + pad_x), 5), round(min(1, y1 + pad_y), 5)]
            xc, yc = (x0 + x1) / 2, (y0 + y1) / 2
            region = ("title_block" if yc > 0.86 and xc > 0.63 else
                      "technical_notes" if yc > 0.86 and xc > 0.46 else
                      "drawing_area")
            out.append(Cluster(words=g, text=text, box=box, region=region,
                               xc=xc, yc=yc, line_text=line_text, in_table=in_table))
    return out


def is_border(c: Cluster) -> bool:
    return bool(BORDER_RE.match(c.text)) and (c.yc < 0.035 or c.yc > 0.96 or c.xc < 0.06 or c.xc > 0.96)


def classify(c: Cluster) -> dict | None:
    """返回 engineering_item 字典，或 None（放 extra_observations）。"""
    t = c.text.strip()
    # 通用公差表 4 行：人工复核已确认「每行独立」
    if c.region == "technical_notes" and 0.86 < c.yc < 0.97 and re.match(r"^(X|\.X|\.XX|ANGLE)\s*±", t):
        m = re.search(r"±\s*(\d*\.\d+|\d+)", t)
        left = t.split("±")[0].strip()
        return {"type": "tolerance", "raw_text": t,
                "value": float(m.group(1)) if m else None,
                "note": f"通用公差表独立行（{left}）；来自 PDF 文字层，人工核对原文与框"}
    # 折弯表行（Angle / Radius 列）与修订历史不硬猜成尺寸；
    # 但同一高度上的独立尺寸标注（如 13.3）不在表行内，要保留。
    if c.in_table and c.xc < 0.28:
        return None
    if c.yc < 0.12 or c.region in ("title_block", "technical_notes"):
        return None
    if VIEW_RE.search(t):
        return None
    # 纯数字 / 直径 / 带对称公差
    if not NUM_ONLY.match(t):
        return None
    body = t.replace(" ", "")
    # 小整数很可能是气泡号 / 折弯序号，交人工定夺
    m = re.match(r"^(?:Ø|Φ|φ|⌀)?\s*(\d+(?:[.,]\d+)?)", body)
    if not m:
        return None
    first = float(m.group(1).replace(",", "."))
    if not DIA_RE.match(body) and "±" not in body and "." not in m.group(1) and "," not in m.group(1) and first < 10:
        return None
    typ = "diameter" if DIA_RE.match(body) else "linear"
    note = "来自 PDF 文字层 bbox，未经人工回看原图校准；框标 coarse，不能用于 IoU"
    if "±" in body:
        note = "带对称公差；" + note
    return {"type": typ, "raw_text": t, "value": first, "note": note}


def build_fields(clusters: list[Cluster], part: str) -> tuple[dict, list[dict]]:
    all_text = " ".join(c.text for c in clusters)
    m = PART_RE.search(all_text) or re.search(re.escape(part), all_text)
    part_value = m.group(1) if m and m.lastindex else (m.group(0) if m else None)
    sm = SCALE_RE.search(all_text)
    fields = {
        "drawing_number": {"value": None, "status": "absent",
                           "note": "图上无独立图号栏；Part Number 是零件号不是图号，不自动代填"},
        "part_number": {"value": part_value, "status": "present" if part_value else "absent",
                        "note": "标题栏 Part Number 行；与图号分开保存"},
        "title": {"value": None, "status": "absent",
                  "note": "图上只有 Project: Thelio Mega（项目名），不是零件名称；留空不代填"},
        "material": {"value": None, "status": "absent", "note": "图上无材料牌号"},
        "scale": {"value": sm.group(1) if sm else None, "status": "present" if sm else "absent",
                  "note": "标题栏 Scale 行" if sm else
                          ("图上 Scale 栏本身为空（已放大原图目视确认，仅有 MM 单位小字）；标 absent 不是漏识别"
                           if part == "MGAALU-022002" else "文字层未取到比例值，标 absent")},
    }
    candidates = [
        {"field": "drawing_number", "candidate": part_value or part,
         "source": "title_block / Part Number 行", "why_not": "零件号 ≠ 图号，语义不同"},
        {"field": "title", "candidate": "Thelio Mega",
         "source": "title_block / Project 行", "why_not": "项目名 ≠ 零件名称"},
    ]
    return fields, candidates


def build_draft(entry: dict, img: Path, clusters: list[Cluster]) -> dict:
    part = entry["part_number"]
    sha = hashlib.sha256(img.read_bytes()).hexdigest()
    with Image.open(img) as im:
        IW, IH = im.size
    items, obs = [], []
    for c in clusters:
        if is_border(c):
            continue
        it = classify(c)
        if it:
            items.append({
                "type": it["type"], "raw_text": it["raw_text"], "value": it["value"],
                "unit": None, "confidence": "medium", "box": c.box,
                "box_precision": "coarse", "box_source": "pdf_text_layer_bbox",
                "region": c.region, "note": it["note"], "review_status": "unreviewed",
            })
        else:
            obs.append({"raw_text": c.text, "box": c.box, "region": c.region,
                        "note": "非工程条目文字（标题栏 / 表头 / 视图标签 / 小整数等），是否收录由人工定"})
    fields, candidates = build_fields(clusters, part)
    return {
        "sample_id": f"s76-{part}",
        "image": img.name, "image_width": IW, "image_height": IH,
        "box_space": "normalized", "file_sha256": sha,
        "annotation_source": "agent_textlayer_draft",
        "draft_method": "poppler pdftotext -bbox 文字层坐标 + 版面规则聚类（未使用被测解析器 / 未使用云 OCR）",
        "annotator": "workbuddy-agent",
        "review_status": "unreviewed", "reviewers": [], "label_version": 0,
        "kind": "real", "source": SOURCE, "license": LICENSE, "license_url": LICENSE_URL,
        "commons_page": entry.get("commons_page", ""),
        "pdf_sha256": entry.get("pdf_sha256", ""),
        "group": GROUP, "split": "dev",
        "fields": fields, "field_candidates": candidates,
        "engineering_items": items, "extra_observations": obs,
        "pilot_conclusions": [
            "公差表 4 行各算独立条目，表头不单列（2026-11-05 人工复核 MGAALU-001001 已定）。",
            "Part Number 不当图号、项目名不当 title，缺失字段留空。",
            "Ø 开头记 diameter；孔轴属性不作为评分维度。",
            "框经人工复核无异议、无漏标的那张是 MGAALU-001001；其余 24 张未经目视核验。",
        ],
        "notes": [
            "机器预标注草案，不是真值：annotation_source=agent_textlayer_draft、未复核、签字 0 人、label_version=0。",
            "条目与框来自矢量 PDF 的嵌入文字层（pdftotext -bbox），不是视觉识别、不是云 OCR；"
            "小整数、折弯表、表头、标题栏文字放入 extra_observations 由人工定夺，未硬猜成尺寸。",
            "文字层比栅格 OCR 干净：用这批草案做真值会高估识别成绩，只能作预标注校准；"
            "独立成绩仍需真实授权图 + 人工交叉标注 + 真实云输出。",
            "全部框标 coarse：即使坐标来自文字层，未经人工逐条回看也不能用于 IoU。",
            "25 张同产品、同模板、同绘制人，按 dataset_seal 同源规则必须整批归一个 group，不能拆 train/test。",
        ],
    }


def _overlay_font(size: int, mono: bool = False):
    """叠加图字体：Windows 中文字体优先，跨平台退回系统字体，最后用 PIL 默认字体。

    非 Windows 上中文图例可能显示成方框，但编号框与尺寸的绘制不受影响；
    不让字体缺失把整批重建卡死（复核人在 ubuntu 上也要能重建）。
    """
    candidates = (
        ["C:/Windows/Fonts/consolab.ttf",
         "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
         "/System/Library/Fonts/Menlo.ttc"] if mono else
        ["C:/Windows/Fonts/msyh.ttc",
         "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
         "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
         "/System/Library/Fonts/PingFang.ttc"]
    )
    for p in candidates:
        if Path(p).exists():
            try:
                return ImageFont.truetype(p, size)
            except OSError:
                continue
    return ImageFont.load_default()


def make_overlay(img: Path, row: dict, dest: Path) -> None:
    im = Image.open(img).convert("RGB")
    scale = 1600 / im.width
    base = im.resize((1600, int(im.height * scale)), Image.LANCZOS)
    base = ImageEnhance.Contrast(base).enhance(1.08)
    legend = 120
    canvas = Image.new("RGB", (base.width, base.height + legend), "white")
    canvas.paste(base, (0, 0))
    d = ImageDraw.Draw(canvas)
    f = _overlay_font(15)
    fs = _overlay_font(13)
    bf = _overlay_font(12, mono=True)
    W, H = base.width, base.height

    def rect(box, color, width=2, dash=False):
        x1, y1, x2, y2 = box[0]*W, box[1]*H, box[2]*W, box[3]*H
        if not dash:
            d.rectangle((x1, y1, x2, y2), outline=color, width=width)
        else:
            for x in range(int(x1), int(x2), 7):
                d.line([(x, y1), (min(x+4, x2), y1)], fill=color, width=width)
                d.line([(x, y2), (min(x+4, x2), y2)], fill=color, width=width)
            for y in range(int(y1), int(y2), 7):
                d.line([(x1, y), (x1, min(y+4, y2))], fill=color, width=width)
                d.line([(x2, y), (x2, min(y+4, y2))], fill=color, width=width)

    def badge(box, text, color, outside=False):
        x1, y1 = box[0]*W, box[1]*H
        w = max(17, int(d.textlength(str(text), font=bf)) + 8)
        bx = max(0, x1 - w - 2) if outside else x1
        by = y1 if outside else max(0, y1 - 17)
        d.rectangle((bx, by, bx+w, by+17), fill=color)
        d.text((bx+3, by), str(text), fill="white", font=bf)

    items = row["engineering_items"]
    for i, it in enumerate(items, 1):
        col = (22, 121, 79) if it["type"] != "tolerance" else (163, 92, 0)
        rect(it["box"], col)
        badge(it["box"], i, col, outside=(it["region"] == "technical_notes"))
    for i, ob in enumerate(row["extra_observations"], len(items) + 1):
        if i > len(items) + 40:
            break
        rect(ob["box"], (150, 150, 190), width=1, dash=True)
        badge(ob["box"], i, (150, 150, 190))
    y = base.height + 8
    d.text((14, y), f"{row['sample_id']} · AI 文字层预标注草案（编号对应网页表格）", fill="#1b2330", font=f)
    y += 23
    d.text((14, y), f"绿=尺寸 / 橙=公差表 4 行 / 紫虚线=其它文字观察（前 40 条）   "
                     f"共 {len(items)} 条目 + {len(row['extra_observations'])} 观察", fill="#16794f", font=fs)
    y += 21
    d.text((14, y), "全部为机器草案、框标 coarse；未经人工逐条回看，不是真值、不进评分。", fill="#b42318", font=fs)
    y += 21
    d.text((14, y), "图号 / 名称 / 材料图上没有 → 留空；Part Number 不是图号、项目名不是 title。", fill="#6b7480", font=fs)
    canvas.save(dest)


def esc(v) -> str:
    return html.escape(str(v), quote=True)


def make_index(rows: list[dict], thumbs: dict[str, str]) -> None:
    cards = []
    for r in rows:
        part = r["sample_id"].replace("s76-", "")
        n = len(r["engineering_items"])
        obs = len(r["extra_observations"])
        tol = sum(1 for i in r["engineering_items"] if i["type"] == "tolerance")
        items = "".join(
            f"<tr><td class='n'>{i}</td><td><code>{esc(it['raw_text'])}</code></td>"
            f"<td>{esc(it['type'])}</td><td>{esc(it['region'])}</td></tr>"
            for i, it in enumerate(r["engineering_items"], 1))
        cards.append(f"""<div class="card" id="{esc(part)}">
<div class="hd"><h3>{esc(part)}</h3><span class="pill">{n} 条目 · {tol} 公差行 · {obs} 观察</span></div>
<div class="bd"><a href="工作台_{esc(part)}.html"><img src="data:image/jpeg;base64,{thumbs[part]}" alt="{esc(part)} 叠加图"></a>
<div class="tools"><a class="btn" href="工作台_{esc(part)}.html">打开标注工作台 →</a>
<a class="lnk" href="drafts/{esc(part)}.jsonl">草案 JSONL</a>
<a class="lnk" href="overlay/{esc(part)}.png">叠加原图</a>
<a class="lnk" href="img/{esc(part)}.png">原图</a></div>
<table><thead><tr><th>#</th><th>原文</th><th>类型</th><th>区域</th></tr></thead><tbody>{items}</tbody></table>
</div></div>""")
    tpl = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>System76 25 张 · AI 预标注草案总览</title>
<style>
:root{--bg:#f5f6f8;--card:#fff;--line:#e2e6eb;--ink:#1b2330;--muted:#6b7480;--blue:#175cd3;--blue-bg:#eff4ff;--green:#16794f;--green-bg:#e7f6ee;--amber:#a35c00;--amber-bg:#fff2dc;--red:#b42318;--red-bg:#fef0ee}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.65 "Microsoft YaHei","PingFang SC",system-ui,sans-serif}
.wrap{max-width:1180px;margin:0 auto;padding:24px 18px 70px}
h1{font-size:24px;margin:0 0 4px}h2{font-size:16px;margin:22px 0 10px}.sub{color:var(--muted);margin:0 0 18px}
.banner{border-radius:10px;padding:12px 16px;margin-bottom:14px;font-size:13px}
.banner.warn{background:var(--amber-bg);border:1px solid #f2d9a8;color:#7a4600}
.banner.ok{background:var(--green-bg);border:1px solid #b7e3cb;color:#0f5c3c}
.kpi{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin:12px 0 20px}
.kpi div{background:#fff;border:1px solid var(--line);border-radius:9px;padding:11px 13px}
.kpi b{display:block;font-size:22px;color:var(--blue)}.kpi span{font-size:12px;color:var(--muted)}
.card{background:#fff;border:1px solid var(--line);border-radius:11px;margin-bottom:14px;overflow:hidden}
.hd{display:flex;align-items:center;gap:10px;padding:11px 15px;background:#fafbfc;border-bottom:1px solid var(--line)}
.hd h3{margin:0;font-size:15px;font-family:Consolas,monospace}
.pill{font-size:11.5px;color:var(--muted);background:#eef1f5;border-radius:999px;padding:2px 9px}
.bd{padding:13px 15px}.bd img{width:100%;border:1px solid var(--line);border-radius:7px;display:block;background:#fff}
.tools{display:flex;gap:12px;align-items:center;flex-wrap:wrap;margin:9px 0 11px}
.btn{background:var(--blue);color:#fff;text-decoration:none;border-radius:7px;padding:5px 12px;font-size:12.5px}
.lnk{color:var(--blue);font-size:12px;text-decoration:none}.lnk:hover{text-decoration:underline}
table{width:100%;border-collapse:collapse;font-size:12px}
th,td{text-align:left;padding:4px 7px;border-bottom:1px solid var(--line)}th{color:var(--muted);background:#fafbfc;font-size:11.5px}
td.n{width:28px;color:var(--muted);font-weight:700}
code{background:#f1f3f6;border-radius:4px;padding:1px 5px;font-family:Consolas,monospace}
.toc{display:flex;flex-wrap:wrap;gap:6px;margin:10px 0 20px}
.toc a{font:12px Consolas,monospace;background:#fff;border:1px solid var(--line);border-radius:6px;padding:3px 8px;color:var(--blue);text-decoration:none}
.foot{color:var(--muted);font-size:12px;text-align:center;margin-top:26px}
@media(max-width:800px){.kpi{grid-template-columns:repeat(2,1fr)}}
</style></head><body><div class="wrap">
<h1>System76 · 25 张单零件图 AI 预标注草案</h1>
<p class="sub">2026-11-05 批量生成 · 许可 CC BY-SA 4.0 · 全部 25 份矢量 PDF 原件已取齐</p>
<div class="banner ok" style="display:flex;gap:14px;align-items:center;flex-wrap:wrap;border-width:2px">
  <div style="flex:1;min-width:300px"><b>推荐：25 图通用工作台</b><br>
  一个页面内嵌全部 25 张底图；导入任意一张的草案 JSONL 时<b>底图自动切换到对应图纸</b>，
  不会再出现「标注换了、图纸还是第一张」。图文不一致会红条警示并暂停导出，导出文件名也随图纸自动变。</div>
  <a class="btn" href="通用工作台_25图.html"
     style="padding:9px 16px;font-size:14px;font-weight:700;white-space:nowrap">打开通用工作台 →</a>
</div>
<div class="banner warn"><b>这是机器草案，不是真值。</b> 条目与框来自 PDF 嵌入文字层
（<code>pdftotext -bbox</code>），不是视觉识别、不是云 OCR；<b>25 张里只有 MGAALU-001001 经过人工目视复核</b>。
所有框标 <code>coarse</code>，未经人工逐条回看不能用于 IoU；未复核、签字 0 人、<code>label_version=0</code>。<br><b>复核口径（2026-11-18）：</b>第一批 10 张按 <b>113 条</b>（定稿候选 <code>batch1-final-113</code>，A/C 共用）；25 个工作台预载该定稿，另外 15 张没有定稿的图回退机器草案。本页下面的条目数是<b>机器文字层草案</b>口径，仅作追溯，不是复核清单。</div>
<div class="banner ok"><b>已按人工复核口径统一：</b>公差表 4 行各算独立条目、表头不单列；
Part Number 不当图号、项目名不当 title、缺失字段留空；Ø 开头记 diameter。
折弯表 / 小整数 / 视图标签 / 表头一律放「其它文字观察」由人工定夺，不硬猜成尺寸。<br>
每张图的<b>标注工作台已预载草案</b>，导出文件名默认 <code>零件号_标注草案.jsonl</code> 且可在页面上改，
25 张导出的文件不会混在一起；各图进度按零件号分别保存，切换工作台不串台。<br>
<b>找不到导出文件？</b> 工作台里点「选择文件夹…」，把建议目录
<code>data/incoming/exports</code> 粘进系统对话框选它，导出会直接写进去；
不想选目录可用「复制 JSONL 内容」把结果贴给我，我代你写进同一目录。</div>
<div class="kpi"><div><b>25</b><span>图纸 / 25 份原件</span></div><div><b>__N_ITEMS__</b><span>工程条目（机器草案口径）</span></div>
<div><b>__N_OBS__</b><span>其它文字观察</span></div><div><b>1</b><span>经人工目视复核</span></div></div>
<h2>逐张打开</h2><div class="toc">__TOC__</div>
__CARDS__
<div class="card"><div class="bd" style="background:var(--red-bg);color:#7a2219;font-size:13px">
<b>别忘了后半程。</b> 这些是 <code>agent_textlayer_draft</code> 预标注：文字层比栅格 OCR 干净，
拿它直接当真值会高估识别成绩。要出独立成绩，仍需真实授权图 + 人工交叉标注（两名不同复核人）
+ 真实云 OCR 输出。25 张同产品同模板同绘制人，按同源规则必须整批归一个 group，不能拆 train/test。</div></div>
<p class="foot">本地未跟踪文件，未改动任何分支与待复审 PR · 草案不计入成绩</p>
</div></body></html>"""
    toc = "".join(f"<a href='#{esc(r['sample_id'].replace('s76-',''))}'>"
                  f"{esc(r['sample_id'].replace('s76-',''))}</a>" for r in rows)
    out = (tpl.replace("__CARDS__", "".join(cards)).replace("__TOC__", toc)
              .replace("__N_ITEMS__", str(sum(len(r["engineering_items"]) for r in rows)))
              .replace("__N_OBS__", str(sum(len(r["extra_observations"]) for r in rows))))
    PAGE.write_text(out, encoding="utf-8")
    print(f"索引页 {PAGE.name} {len(out.encode('utf-8'))} 字节")


def main() -> int:
    pool = json.loads(POOL.read_text(encoding="utf-8"))
    rows: list[dict] = []
    thumbs: dict[str, str] = {}
    manifest = []
    for entry in pool["tier_a"]:
        part = entry["part_number"]
        pdf = PDFS / entry["pdf_local"]
        img = IMG_DIR / f"{part}.png"
        if not img.exists():
            subprocess.run(["pdftoppm", "-png", "-f", "1", "-singlefile",
                            "-scale-to-x", "2400", str(pdf), str(IMG_DIR / part)],
                           check=True, capture_output=True)
        words, W, H = pdf_words(pdf)
        clusters = cluster_words(words, W, H)
        row = build_draft(entry, img, clusters)
        (DRAFT_DIR / f"{part}.jsonl").write_text(
            json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")
        make_overlay(img, row, OVER_DIR / f"{part}.png")
        # 索引缩略图：叠加图缩到 520px 宽再转 JPEG，控制 HTML 体积
        with Image.open(OVER_DIR / f"{part}.png") as ov:
            th = ov.convert("RGB")
            th.thumbnail((520, 520), Image.LANCZOS)
            import io
            buf = io.BytesIO()
            th.save(buf, "JPEG", quality=72)
            thumbs[part] = base64.b64encode(buf.getvalue()).decode("ascii")
        rows.append(row)
        manifest.append({
            "part_number": part, "rank": entry["rank"],
            "pdf": entry["pdf_local"], "pdf_sha256": entry.get("pdf_sha256"),
            "image": f"img/{part}.png", "image_sha256": row["file_sha256"],
            "image_width": row["image_width"], "image_height": row["image_height"],
            "draft": f"drafts/{part}.jsonl", "overlay": f"overlay/{part}.png",
            "engineering_items": len(row["engineering_items"]),
            "extra_observations": len(row["extra_observations"]),
            "fields": row["fields"],
            "human_visually_reviewed": part == "MGAALU-001001",
            "commons_page": entry.get("commons_page", ""),
        })
        print(f"[{entry['rank']:02d}] {part:18} {len(row['engineering_items']):3} 条目 / "
              f"{len(row['extra_observations']):3} 观察 / 图 {row['image_width']}×{row['image_height']}")
    MANIFEST.write_text(json.dumps({
        "generated_at": "2026-11-05", "method": "poppler pdftotext -bbox + 版面规则聚类",
        "annotation_source": "agent_textlayer_draft", "group": GROUP,
        "source": SOURCE, "license": LICENSE, "license_url": LICENSE_URL,
        "count": len(manifest), "items": manifest,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    make_index(rows, thumbs)
    print(f"\n合计 {sum(m['engineering_items'] for m in manifest)} 条目 / "
          f"{sum(m['extra_observations'] for m in manifest)} 观察，manifest → {MANIFEST.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
