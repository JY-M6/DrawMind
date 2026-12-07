"""System76 MGAALU-001001 的 AI 预标注草案（已按人工复核意见修订）。

性质：agent_vision_draft，不是真值；框为目视粗估（coarse），不能用于 IoU。
产出可直接导入「标注工作台.html」逐条回看原图核对。

2026-11-05 人工复核结论（用户逐条给出）：
  * 通用公差表 4 行各算独立条目；表头不单列，移到 extra_observations。
  * Part Number 不是图号、项目名不是 title；图上没有的字段留空（value=null / status=absent）。
  * Ø19.5 是孔径；框位置无异议；没有漏标。
  * 缺失字段的「候选代填」属于后续识别 UI 的用户选择，不在本草案里自动代替。
"""
from __future__ import annotations

import base64
import hashlib
import html
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageEnhance

HERE = Path(__file__).resolve().parent
IMG = next(
    (
        p
        for p in (
            HERE / "sample_2400.png",
            HERE.parent / "truth" / "img" / "MGAALU-001001.png",
            HERE.parent / "screen" / "batch" / "img" / "MGAALU-001001.png",
        )
        if p.exists()
    ),
    HERE / "sample_2400.png",
)
DRAFT = HERE / "AI预标注草案.jsonl"          # 单行 JSONL，给工作台导入
READABLE = HERE / "AI预标注草案_可读.json"     # pretty，给人看
OVERLAY = HERE / "AI预标注_叠加.png"
PAGE = HERE / "AI预标注对照.html"

sha = hashlib.sha256(IMG.read_bytes()).hexdigest()
with Image.open(IMG) as _im:
    IW, IH = _im.size

# (raw_text, type, box, confidence, region, value, note)
# 人工复核确认：公差表 4 行各算独立条目；表头不单列。框坐标一个都没改。
ITEMS = [
    ("174", "linear", [0.290, 0.150, 0.312, 0.169], "high", "drawing_area", 174,
     "主视图顶部宽度尺寸，水平链；框按像素投影实测文字边界定位；人工复核确认框无误"),
    ("Ø19.5", "diameter", [0.146, 0.328, 0.198, 0.364], "high", "drawing_area", 19.5,
     "人工复核确认：孔径（引线指向主视图圆孔），不是带公差的孔注记；"
     "按 annotation.md「孔轴属性不标」，只保留 diameter 类型，不新增评分维度"),
    ("477", "linear", [0.425, 0.482, 0.440, 0.515], "high", "drawing_area", 477,
     "主视图右侧竖向高度尺寸（文字竖排）；人工复核确认框无误"),
    ("X ±1.0", "tolerance", [0.487, 0.899, 0.567, 0.917], "medium", "technical_notes", 1.0,
     "通用公差表第 1 行：无小数位尺寸 ±1.0；人工复核确认 4 行各算独立条目，本行是第 1 条"),
    (".X ±.50", "tolerance", [0.487, 0.917, 0.567, 0.934], "medium", "technical_notes", 0.5,
     "通用公差表第 2 行：1 位小数 ±0.50；原文首列带点，不要写成 XX"),
    (".XX ±.15", "tolerance", [0.487, 0.934, 0.567, 0.949], "medium", "technical_notes", 0.15,
     "通用公差表第 3 行：2 位小数 ±0.15"),
    ("ANGLE ±2.0", "tolerance", [0.487, 0.947, 0.567, 0.968], "medium", "technical_notes", 2.0,
     "通用公差表第 4 行：角度 ±2.0 度"),
]

# 图上看得见、但不属于 engineering_items 契约的文字：单独列出供人工核对，不导入工作台
OBSERVATIONS = [
    ("TOLERANCES UNLESS OTHERWISE SPECIFIED / MM", [0.487, 0.866, 0.567, 0.899],
     "technical_notes", "通用公差表表头；人工复核确认：不单独计工程条目，4 行才是独立条目"),
    ("Project Thelio Mega", [0.567, 0.888, 0.745, 0.915], "title_block",
     "项目名，不是零件名；人工复核确认不得当作 title"),
    ("Part Number MGAALU-001001", [0.567, 0.918, 0.775, 0.945], "title_block",
     "与 fields.part_number 同源，此处是原文整行；不是图号"),
    ("Drawn Lindsey Cross", [0.780, 0.888, 0.940, 0.912], "title_block", "绘制人；契约五个字段里没有对应项"),
    ("Approved", [0.780, 0.912, 0.860, 0.930], "title_block", "只有栏名、值为空"),
    ("Date 09/11/20", [0.780, 0.925, 0.860, 0.948], "title_block", "日期，契约外字段"),
    ("Rev. 1", [0.875, 0.925, 0.955, 0.948], "title_block", "版本号，契约外字段"),
    ("Scale 1:3", [0.780, 0.948, 0.850, 0.970], "title_block", "与 fields.scale 同源"),
    ("Sheet 1", [0.850, 0.948, 0.920, 0.970], "title_block", "契约外字段"),
    ("Size A", [0.945, 0.940, 0.980, 0.975], "title_block", "图幅代号，契约外字段"),
    ("Revision History", [0.720, 0.035, 0.835, 0.060], "technical_notes", "右上修订历史表标题"),
    ("Rev. / Description / Date / Approved", [0.567, 0.062, 0.969, 0.082],
     "technical_notes", "修订历史表头四列合并"),
    ("1 / Initial Release", [0.567, 0.085, 0.700, 0.108], "technical_notes", "唯一一条修订记录"),
    ("FRONT VIEW", [0.257, 0.805, 0.350, 0.827], "drawing_area", "视图标签，不是尺寸"),
]

FIELDS = {
    "drawing_number": {"value": None, "status": "absent",
                       "note": "图上没有独立图号栏。Part Number MGAALU-001001 是零件号，不是图号，不自动代填；"
                               "后续识别若要用候选值代替，须由用户在界面显式选择"},
    "part_number": {"value": "MGAALU-001001", "status": "present", "note": "标题栏 Part Number 行；与图号分开保存"},
    "title": {"value": None, "status": "absent",
              "note": "图上只有 Project: Thelio Mega（项目名），没有零件名称；项目名不是 title，留空不代填"},
    "material": {"value": None, "status": "absent", "note": "图上无材料牌号"},
    "scale": {"value": "1:3", "status": "present", "note": "标题栏 Scale 行"},
}

# 只作为「候选」记录，不是字段值；给后续识别 UI / A、C 的接口用。
# 约定：不得自动写入 fields；是否代替必须由用户逐项显式选择，且要留痕。
FIELD_CANDIDATES = [
    {"field": "drawing_number", "candidate": "MGAALU-001001",
     "source": "title_block / Part Number 行", "why_not": "零件号 ≠ 图号，语义不同"},
    {"field": "title", "candidate": "Thelio Mega",
     "source": "title_block / Project 行", "why_not": "项目名 ≠ 零件名称"},
]

HUMAN_FEEDBACK = [
    "通用公差表 4 行各算独立工程条目；表头不单列，移到「其它文字观察」。已按此重排：7 条工程条目。",
    "不把 Part Number 当图号：`drawing_number` 留空（value=null / status=absent）。",
    "不把项目名当 `title`：`title` 留空（value=null / status=absent），Thelio Mega 是 Project 名。",
    "图上没有的字段一律留空（none），不自动代填；`part_number`、`scale` 照原文填 present。",
    "`Ø19.5` 是孔径：保留 `type=diameter`，备注写明引线指向圆孔；按 annotation.md 孔轴属性不作为评分维度。",
    "框没有问题：8 处框坐标一个都没改；人工复核未发现漏标。",
    "「这个标记的不错」是整体可用性评价，不是两人签字真值：review_status 仍为 unreviewed、签字 0 人、label_version=0。",
]

TO_CONFIRM = [
    "后续识别 UI（A 的识别链路 / C 的展示层）：缺失字段的候选值只能并列展示，"
    "由用户自己选择「要不要代替」，不得默认代填；本草案的 field_candidates 就是给这个交互的数据样例。",
    "框虽经目视确认无异议，导入工作台后仍保持 coarse：需逐条勾选「已回看原图校准此框」才能变 manual。",
    "仍是单人单张：按 docs/annotation.md 还需两名不同复核人签字、promote 签发，且要凑够 20 张 + 第二来源才谈得上数据集。",
]


def build() -> dict:
    items = []
    for text, typ, box, conf, region, value, note in ITEMS:
        items.append({
            "type": typ, "raw_text": text, "value": value, "unit": None,
            "confidence": conf, "box": box, "box_precision": "coarse",
            "region": region, "note": note, "review_status": "unreviewed",
        })
    return {
        "sample_id": "s76-MGAALU-001001-prelabel",
        "image": IMG.name, "image_width": IW, "image_height": IH,
        "box_space": "normalized", "file_sha256": sha,
        "annotation_source": "agent_vision_draft",
        "annotator": "workbuddy-agent",
        "review_status": "unreviewed", "reviewers": [], "label_version": 0,
        "kind": "real",
        "source": "System76 / Thelio Mega R1 production drawings (2020)",
        "license": "CC BY-SA 4.0",
        "license_url": "https://creativecommons.org/licenses/by-sa/4.0/",
        "commons_page": "https://commons.wikimedia.org/wiki/File:Thelio_Mega_R1_drawing_MGAALU-001001_R1.pdf",
        "pdf_sha256": "9ad7b856623bffcf5df49337e176166fe6dd2a93cd8272f0a31b7699bc25a591",
        "group": "s76-thelio-mega-r1", "split": "dev",
        "fields": FIELDS,
        "engineering_items": items,
        # 信息性字段，不属于标注契约：不进评分、不进 dataset_seal、不自动写入 fields
        "field_candidates": FIELD_CANDIDATES,
        "extra_observations": [
            {"raw_text": t, "box": b, "region": r, "note": n} for t, b, r, n in OBSERVATIONS
        ],
        "human_feedback": HUMAN_FEEDBACK,
        "to_confirm": TO_CONFIRM,
        "notes": [
            "AI 识图预标注草案，不是真值：annotation_source=agent_vision_draft、review_status=unreviewed、签字 0 人、label_version=0。",
            "框先用归一化刻度尺目视定位，再用二值化像素投影测出公差表各行与三处尺寸的文字行 y 区间做了校准："
            "7 条框对目标文字行的纵向覆盖率均为 100%（verify_boxes.py 可复跑）。"
            "2026-11-05 人工复核确认框位置无误、无漏标；但仍标 coarse：未经逐条人工边界签字，不能用于 IoU。",
            "engineering_items 只放 3 处尺寸 + 通用公差表 4 行（每行独立）；表头、标题栏其它文字、修订历史、"
            "视图标签列在 extra_observations，不污染条目口径。",
            "图上没有的字段留空（value=null / status=absent）：Part Number 不是图号、Project 名不是 title。"
            "field_candidates 仅记录候选，是否代替由用户在后续识别界面显式选择。",
            "导入「标注工作台.html」后，请把标注者改成人工核对者自己的名字，并逐条确认/改错；AI 不对最终真值负责。",
            "本图 25 张同产品同模板同绘制人，按 dataset_seal 同源规则须整批归同一 group，不能拆 train/test。",
        ],
    }


def make_overlay(row: dict) -> None:
    im = Image.open(IMG).convert("RGB")
    scale = 1600 / im.width
    base = im.resize((1600, int(im.height * scale)), Image.LANCZOS)
    base = ImageEnhance.Contrast(base).enhance(1.08)
    legend_h = 132
    canvas = Image.new("RGB", (base.width, base.height + legend_h), "white")
    canvas.paste(base, (0, 0))
    d = ImageDraw.Draw(canvas)
    f = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 15)
    fs = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 13)
    bf = ImageFont.truetype("C:/Windows/Fonts/consolab.ttf", 12)
    W, H = base.width, base.height
    n_items = len(row["engineering_items"])
    obs_start = n_items + 1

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

    def badge(box, text, color, align="left"):
        x1, y1, x2 = box[0]*W, box[1]*H, box[2]*W
        w = max(17, int(d.textlength(str(text), font=bf)) + 8)
        if align == "left_outside":
            # 公差表行距只有约 19px，徽章放框上方会落进上一行、看起来像框错位
            bx, by = max(0, x1 - w - 2), y1
        elif align == "right":
            bx, by = (x2 - w), max(0, y1 - 17)
        else:
            bx, by = x1, max(0, y1 - 17)
        d.rectangle((bx, by, bx+w, by+17), fill=color)
        d.text((bx+3, by), str(text), fill="white", font=bf)

    for i, it in enumerate(row["engineering_items"], 1):
        col = (22, 121, 79) if it["confidence"] == "high" else (163, 92, 0)
        rect(it["box"], col)
        badge(it["box"], i, col, "left_outside" if i >= 4 else "left")
    for i, ob in enumerate(row["extra_observations"], obs_start):
        col = (90, 80, 190)
        rect(ob["box"], col, width=1, dash=True)
        badge(ob["box"], i, col, align="right")

    y = base.height + 10
    d.text((14, y), "AI 预标注草案 · 编号对应右侧网页表格（图上只放编号，不遮挡原文）", fill="#1b2330", font=f)
    y += 24
    d.text((14, y), f"绿实线 1–3 高置信尺寸   橙实线 4–{n_items} 通用公差表 4 行（每行独立）   "
                     f"紫虚线 {obs_start}+ 其它文字观察（不导入工作台）", fill="#16794f", font=fs)
    y += 22
    d.text((14, y), "全部框为目视粗估（coarse），人工复核确认位置无误、无漏标，但仍未逐条签字，不是真值、不进评分。",
           fill="#b42318", font=fs)
    y += 22
    d.text((14, y), "图号 / 名称 / 材料图上没有 → 留空；Part Number 不是图号、项目名不是 title，不自动代填。",
           fill="#6b7480", font=fs)
    canvas.save(OVERLAY)
    print(f"叠加图 {OVERLAY.name} {canvas.size}")


def esc(v) -> str:
    return html.escape(str(v), quote=True)


def make_page(row: dict) -> None:
    def b64(p):
        return base64.b64encode(Path(p).read_bytes()).decode("ascii")
    n_items = len(row["engineering_items"])
    n_obs = len(row["extra_observations"])
    rows = "".join(
        f"<tr><td class='num'>{i}</td><td><code>{esc(it['raw_text'])}</code></td>"
        f"<td class='note'>{esc(it['type'])}</td><td class='note'>{esc(it['region'])}</td>"
        f"<td class='note'>{esc(it['box'])}</td><td class='note'>{esc(it['note'])}</td></tr>"
        for i, it in enumerate(row["engineering_items"], 1))
    obs = "".join(
        f"<tr><td class='num'>{i}</td><td><code>{esc(o['raw_text'])}</code></td>"
        f"<td class='note'>{esc(o['region'])}</td><td class='note'>{esc(o['box'])}</td>"
        f"<td class='note'>{esc(o['note'])}</td></tr>"
        for i, o in enumerate(row["extra_observations"], n_items + 1))
    frows = "".join(
        f"<tr><td><code>{esc(k)}</code></td><td>{esc(v['value'])}</td>"
        f"<td><span class='tag {'ok' if v['status']=='present' else 'warn'}'>{esc(v['status'])}</span></td>"
        f"<td class='note'>{esc(v['note'])}</td></tr>" for k, v in row["fields"].items())
    feedback = "".join(f"<li>{esc(x)}</li>" for x in row["human_feedback"])
    todo = "".join(f"<li>{esc(x)}</li>" for x in row["to_confirm"])
    candidates = "".join(
        f"<tr><td><code>{esc(c['field'])}</code></td><td><code>{esc(c['candidate'])}</code></td>"
        f"<td class='note'>{esc(c['source'])}</td><td class='note'>{esc(c['why_not'])}</td></tr>"
        for c in row["field_candidates"])

    tpl = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>AI 预标注草案 · System76</title>
<style>
:root{--bg:#f6f7f9;--card:#fff;--line:#e3e6eb;--ink:#1b2330;--muted:#6b7480;
--green:#16794f;--green-bg:#e7f6ee;--amber:#a35c00;--amber-bg:#fff2dc;--red:#b42318;--red-bg:#fef0ee;--blue:#175cd3;--blue-bg:#eff4ff}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.7 "Microsoft YaHei","PingFang SC",system-ui,sans-serif}
.wrap{max-width:1240px;margin:0 auto;padding:26px 20px 70px}
h1{font-size:24px;margin:0 0 5px}h2{font-size:17px;margin:0 0 13px}.sub{color:var(--muted);margin:0 0 20px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:19px;margin-bottom:17px;box-shadow:0 1px 2px rgba(16,24,40,.04)}
.banner{border-radius:10px;padding:13px 17px;margin-bottom:17px}
.banner.warn{background:var(--amber-bg);border:1px solid #f2d9a8;color:#7a4600}
.banner.info{background:var(--blue-bg);border:1px solid #c9dbff;color:#123a86}
.banner.ok{background:var(--green-bg);border:1px solid #b7e3cb;color:#0f5c3c}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:15px}
img{width:100%;border:1px solid var(--line);border-radius:8px;display:block;background:#fff}
figcaption{color:var(--muted);font-size:12.5px;margin-top:6px}
table{width:100%;border-collapse:collapse;font-size:12.5px}
th,td{text-align:left;padding:7px 9px;border-bottom:1px solid var(--line);vertical-align:top}
th{color:var(--muted);font-size:12px;background:#fafbfc}td.num{width:32px;font-weight:700;color:var(--muted)}td.note{color:var(--muted);font-size:12px}
code{background:#f1f3f6;border-radius:4px;padding:1px 5px;font-family:Consolas,monospace;font-size:12.5px}
.tag{display:inline-block;padding:1px 8px;border-radius:999px;font-size:11.5px;font-weight:600}
.tag.ok{background:var(--green-bg);color:var(--green)}.tag.warn{background:var(--amber-bg);color:var(--amber)}
ol,ul{margin:6px 0 0;padding-left:20px}li{margin:6px 0}
.kpi{display:grid;grid-template-columns:repeat(4,1fr);gap:11px;margin:4px 0}
.kpi div{background:#fafbfc;border:1px solid var(--line);border-radius:9px;padding:11px 13px}
.kpi b{display:block;font-size:21px;color:var(--blue)}.kpi span{color:var(--muted);font-size:12px}
.foot{color:var(--muted);font-size:12.5px;text-align:center;margin-top:25px}
@media(max-width:900px){.grid2{grid-template-columns:1fr}.kpi{grid-template-columns:repeat(2,1fr)}}
</style></head><body><div class="wrap">
<h1>AI 预标注草案 · System76 MGAALU-001001</h1>
<p class="sub">供人工回看原图核对 · 2026-11-05 已按人工复核意见修订 · 底图由 CC BY-SA 4.0 矢量 PDF 渲染</p>
<div class="banner ok"><b>人工复核结论已落地：</b>公差表 4 行各算独立条目（表头不单列）、
Part Number 不当图号、项目名不当 title、缺失字段留空、<code>Ø19.5</code> 是孔径、框无误、无漏标。
框坐标一个都没改，工程条目由 8 条重排为 __N_ITEMS__ 条。</div>
<div class="banner warn"><b>这仍是 AI 草案，不是真值。</b> __N_ITEMS__ 条工程条目 + __N_OBS__ 条其它文字观察，
全部框为目视粗估（coarse，不能用于 IoU），未签字、<code>label_version=0</code>。
「标记得不错」不等于两人交叉复核通过。</div>

<div class="card"><h2>1 · 怎么接着做</h2>
<div class="banner info" style="margin:0">
<ol>
<li>打开 <code>标注工作台.html</code>（双击用浏览器打开），点右侧 <b>「导入进度 / 草案」</b>，选 <code>AI预标注草案.jsonl</code>。</li>
<li><b>把「标注者」改成你自己的名字</b> —— AI 只出草案，核对后的标注责任人是人；复核人也不能和你同名。</li>
<li>逐条点条目，回看原图核对 <code>raw_text</code>、类型、数值；框已确认无误，但导入后仍是 coarse，需逐条勾「已回看原图校准此框」。</li>
<li>按第 6 节已定口径：图号 / 名称 / 材料留空（absent），<code>part_number</code> 与 <code>scale</code> 照原文填。</li>
<li>紫虚线 __OBS_START__+ 的其它文字<b>不会</b>被导入工作台（不属于工程条目契约）。</li>
<li>点 <b>「导出标注草案」</b>：工作台会在导出时做完全部校验并直接显示报告，<b>不用再运行任何脚本</b>。</li>
</ol></div></div>

<div class="card"><h2>2 · 全标效果</h2>
<div class="kpi"><div><b>__N_ITEMS__</b><span>工程条目（可导入）</span></div><div><b>__N_OBS__</b><span>其它文字观察</span></div>
<div><b>__N_FIELDS__</b><span>标题栏字段（3 个留空）</span></div><div><b>0</b><span>能用于 IoU 的框</span></div></div>
<div class="grid2" style="margin-top:14px">
<figure><img src="data:image/png;base64,__ORIG__" alt="原图"><figcaption>原图（2400px 缩放）</figcaption></figure>
<figure><img src="data:image/png;base64,__OVER__" alt="AI 预标注叠加"><figcaption>绿=高置信尺寸 / 橙=公差表 4 行 / 紫虚线=其它文字观察</figcaption></figure>
</div></div>

<div class="card"><h2>3 · 工程条目 __N_ITEMS__ 条</h2>
<table><thead><tr><th>#</th><th>原文</th><th>类型</th><th>区域</th><th>框（归一化）</th><th>备注</th></tr></thead><tbody>__ROWS__</tbody></table></div>

<div class="card"><h2>4 · 标题栏 __N_FIELDS__ 字段</h2>
<table><thead><tr><th>字段</th><th>值</th><th>状态</th><th>判断依据</th></tr></thead><tbody>__FIELDS__</tbody></table>
<div class="banner warn" style="margin:12px 0 0"><b>候选 ≠ 字段值。</b> 下面只是「图上有哪些相近文字」的记录，
<b>没有写进 fields</b>。后续识别界面要把它们做成用户可选项，由用户自己决定要不要代替，不能自动代填。
<table style="margin-top:9px"><thead><tr><th>字段</th><th>候选</th><th>来源</th><th>为什么不能自动代替</th></tr></thead>
<tbody>__CANDIDATES__</tbody></table></div></div>

<div class="card"><h2>5 · 其它文字观察（__OBS_START__+，不导入工作台）</h2>
<table><thead><tr><th>#</th><th>原文</th><th>区域</th><th>框（归一化）</th><th>说明</th></tr></thead><tbody>__OBS__</tbody></table></div>

<div class="card"><h2>6 · 人工复核结论（已定）</h2><ol>__FEEDBACK__</ol>
<h2 style="margin-top:18px">仍待办（流程，不是识别问题）</h2><ol>__TODO__</ol></div>

<div class="card"><div class="banner warn" style="margin:0"><b>别忘了后半程。</b> 你核对完仍是标注者 A：
按 <code>docs/annotation.md</code> 还要 B、C 两名不同复核人签字，用
<code>annotation_draft.py promote</code> 签发成 <code>label_version=1</code> 才是真值。
而且这 25 张 System76 图同产品、同模板、同绘制人，按同源分组规则必须整批归一个 group，
<b>不能拆 train/test</b> —— 单张图也仍不是数据集。</div></div>
<p class="foot">本地未跟踪文件，未改动任何分支与待复审 PR · 草案为 agent_vision_draft，不计入成绩</p>
</div></body></html>"""
    out = (tpl.replace("__ORIG__", b64(IMG))
              .replace("__OVER__", b64(OVERLAY))
              .replace("__ROWS__", rows).replace("__FIELDS__", frows)
              .replace("__OBS__", obs).replace("__FEEDBACK__", feedback)
              .replace("__TODO__", todo).replace("__CANDIDATES__", candidates)
              .replace("__N_ITEMS__", str(n_items)).replace("__N_OBS__", str(n_obs))
              .replace("__N_FIELDS__", str(len(row["fields"])))
              .replace("__OBS_START__", str(n_items + 1)))
    PAGE.write_text(out, encoding="utf-8")
    print(f"对照页 {PAGE.name} {len(out.encode('utf-8'))} 字节")


if __name__ == "__main__":
    row = build()
    DRAFT.write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")
    READABLE.write_text(json.dumps(row, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"草案 {DRAFT.name}：{len(row['engineering_items'])} 条 + {len(row['extra_observations'])} 观察 + {len(row['fields'])} 字段")
    make_overlay(row)
    make_page(row)
