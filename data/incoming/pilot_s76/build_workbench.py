"""生成 System76 人工标注工作台（单文件 HTML，图片内嵌，离线可用）。

用法：python build_workbench.py
产出：标注工作台.html  —— 双击用浏览器打开即可标，无需服务器、无需联网。
"""
from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
IMG = HERE / "sample_2400.png"
OUT = HERE / "标注工作台.html"


def default_pilot_image() -> Path:
    """单图试点工作台默认底图：优先兼容旧试点图，移出生成物后回退到签发原版底图。"""
    for candidate in (
        IMG,
        HERE.parent / "truth" / "img" / "MGAALU-001001.png",
        HERE.parent / "screen" / "batch" / "img" / "MGAALU-001001.png",
    ):
        if candidate.exists():
            return candidate
    return IMG

HTML = r"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>__PAGE_TITLE__</title>
<style>
:root{--bg:#f5f6f8;--card:#fff;--line:#e2e6eb;--ink:#1b2330;--muted:#6b7480;
--blue:#175cd3;--blue-bg:#eff4ff;--green:#16794f;--green-bg:#e7f6ee;
--amber:#a35c00;--amber-bg:#fff2dc;--red:#b42318;--red-bg:#fef0ee}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:13.5px/1.6 "Microsoft YaHei","PingFang SC",system-ui,sans-serif}
header{background:#fff;border-bottom:1px solid var(--line);padding:14px 20px}
header h1{font-size:19px;margin:0 0 3px}
header .meta{color:var(--muted);font-size:12.5px}
.wrap{max-width:1700px;margin:0 auto;padding:16px 18px 40px}
.guide{background:var(--blue-bg);border:1px solid #c9dbff;border-radius:10px;padding:0 16px;margin-bottom:14px}
.guide summary{cursor:pointer;padding:12px 0;font-weight:700;color:#123a86;font-size:14px}
.guide .body{padding:0 0 14px}
.guide h3{font-size:13.5px;margin:12px 0 5px}
.guide ol,.guide ul{margin:5px 0;padding-left:20px}.guide li{margin:4px 0}
.grid{display:grid;grid-template-columns:minmax(0,1fr) 430px;gap:14px;align-items:start}
.card{background:var(--card);border:1px solid var(--line);border-radius:11px;box-shadow:0 1px 2px rgba(16,24,40,.04)}
.card h2{font-size:14px;margin:0;padding:11px 14px;border-bottom:1px solid var(--line)}
.pad{padding:13px 14px}
.toolbar{display:flex;gap:7px;align-items:center;flex-wrap:wrap;padding:9px 12px;border-bottom:1px solid var(--line);background:#fafbfc}
button,select,input,textarea{font:inherit;color:var(--ink)}
button{border:1px solid var(--line);background:#fff;border-radius:7px;padding:5px 11px;cursor:pointer;font-size:12.5px}
button:hover{background:#f0f3f8}button.primary{background:var(--blue);color:#fff;border-color:var(--blue)}
button.primary:hover{background:#1249b0}button.danger{color:var(--red)}
button:disabled{opacity:.45;cursor:not-allowed}
input[type=text],input[type=number],select,textarea{width:100%;border:1px solid var(--line);border-radius:6px;padding:5px 8px;background:#fff;font-size:12.5px}
textarea{resize:vertical;min-height:46px}
label{display:block;color:var(--muted);font-size:11.5px;margin:0 0 3px}
.canvas-scroll{overflow:auto;max-height:76vh;background:#eef0f3;padding:12px}
#canvas{position:relative;display:inline-block;line-height:0;cursor:crosshair;user-select:none;box-shadow:0 2px 10px rgba(16,24,40,.12);background:#fff}
#canvas img{display:block;width:100%;height:auto;pointer-events:none}
.bx{position:absolute;border:2px solid var(--blue);background:rgba(23,92,211,.09);pointer-events:auto;cursor:move;touch-action:none}
.bx .n{position:absolute;top:-19px;left:-2px;background:var(--blue);color:#fff;border-radius:3px;font:700 11px/17px Consolas,monospace;min-width:17px;text-align:center;padding:0 3px;line-height:17px;height:17px}
.bx.sel{border-color:var(--red);background:rgba(180,35,24,.12);box-shadow:0 0 0 2px rgba(180,35,24,.25)}
/* 选中框的 8 个缩放手柄：拖动边/角直接改框范围，不用删了重画 */
.bx .h{position:absolute;width:9px;height:9px;background:#fff;border:1.5px solid var(--red);border-radius:2px;display:none;z-index:4}
.bx.sel .h{display:block}
.bx .h[data-h="nw"]{left:-5px;top:-5px;cursor:nwse-resize}
.bx .h[data-h="n"]{left:50%;top:-5px;margin-left:-4.5px;cursor:ns-resize}
.bx .h[data-h="ne"]{right:-5px;top:-5px;cursor:nesw-resize}
.bx .h[data-h="e"]{right:-5px;top:50%;margin-top:-4.5px;cursor:ew-resize}
.bx .h[data-h="se"]{right:-5px;bottom:-5px;cursor:nwse-resize}
.bx .h[data-h="s"]{left:50%;bottom:-5px;margin-left:-4.5px;cursor:ns-resize}
.bx .h[data-h="sw"]{left:-5px;bottom:-5px;cursor:nesw-resize}
.bx .h[data-h="w"]{left:-5px;top:50%;margin-top:-4.5px;cursor:ew-resize}
.bx.sel:hover{background:rgba(180,35,24,.16)}
/* 小框（如公差表单行，高约 14px）：4 角手柄缩到 6px，避免互相盖住 */
.bx.tiny .h{width:6px;height:6px;border-width:1px}
.bx.tiny .h[data-h="nw"]{left:-3px;top:-3px}
.bx.tiny .h[data-h="ne"]{right:-3px;top:-3px}
.bx.tiny .h[data-h="se"]{right:-3px;bottom:-3px}
.bx.tiny .h[data-h="sw"]{left:-3px;bottom:-3px}
.bx.unc{border-color:var(--amber);border-style:dashed;background:rgba(163,92,0,.09)}
#rubber{position:absolute;border:2px dashed var(--green);background:rgba(22,121,79,.10);display:none;pointer-events:none}
.hint{color:var(--muted);font-size:12px;padding:7px 12px;border-top:1px solid var(--line)}
table{width:100%;border-collapse:collapse;font-size:12px}
th,td{text-align:left;padding:6px 7px;border-bottom:1px solid var(--line);vertical-align:middle}
th{color:var(--muted);font-size:11.5px;background:#fafbfc}
tr.row{cursor:pointer}tr.row:hover{background:#f6f9ff}tr.row.sel{background:var(--blue-bg)}
td.idx{width:28px;font-weight:700;color:var(--muted)}
.list{max-height:230px;overflow:auto}
.frow{display:grid;grid-template-columns:112px 1fr 96px;gap:7px;align-items:center;margin-bottom:6px}
.frow label{margin:0;font-size:12px;color:var(--ink)}
.erow{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-bottom:7px}
.erow.full{grid-template-columns:1fr}
.chk{display:flex;align-items:center;gap:6px;color:var(--ink);font-size:12.5px}
.chk input{width:auto}
.stats{display:grid;grid-template-columns:repeat(4,1fr);gap:7px;margin:10px 0}
.stats div{background:#fafbfc;border:1px solid var(--line);border-radius:7px;padding:7px 9px;text-align:center}
.stats b{display:block;font-size:18px;color:var(--blue)}
.stats span{font-size:11px;color:var(--muted)}
.msg{border-radius:7px;padding:8px 11px;font-size:12px;margin-top:9px}
.msg.warn{background:var(--amber-bg);color:#7a4600}.msg.ok{background:var(--green-bg);color:#0f5c3c}
.actions{display:flex;gap:7px;flex-wrap:wrap;margin-top:11px}
code{background:#f1f3f6;border-radius:4px;padding:1px 5px;font-family:Consolas,monospace;font-size:12px}
.tag{display:inline-block;padding:1px 7px;border-radius:999px;font-size:11px;font-weight:600}
.tag.blue{background:var(--blue-bg);color:var(--blue)}.tag.amber{background:var(--amber-bg);color:var(--amber)}
code.path{word-break:break-all;white-space:normal;display:inline}
.save{display:inline-block;margin-left:8px;padding:2px 9px;border-radius:999px;font-size:11.5px;font-weight:600;vertical-align:middle}
.save.good{background:var(--green-bg);color:var(--green)}.save.warn{background:var(--amber-bg);color:var(--amber)}
.save.bad{background:var(--red-bg);color:var(--red)}
.report{border-left:4px solid var(--green);background:#fbfdfc;border-radius:8px;padding:10px 13px;margin:9px 0}
.report.bad{border-left-color:var(--red);background:#fffafa}
.report h3{font-size:12.5px;margin:8px 0 3px;color:var(--muted)}
.report ul{margin:3px 0;padding-left:20px}.report li{margin:2px 0;font-size:12.5px}
.report .ok{color:var(--green)}.report .bad{color:var(--red)}.report .warn{color:var(--amber)}
.report pre{white-space:pre-wrap;word-break:break-all;background:#f5f7fa;border:1px solid var(--line);border-radius:6px;
padding:8px 10px;font:11.5px/1.6 Consolas,monospace;max-height:230px;overflow:auto}
.imgbar{display:flex;gap:8px;align-items:center;flex-wrap:wrap;font-size:12px;margin:0 0 9px;
  padding:8px 10px;border-radius:8px;border:1px solid #c9dbff;background:#eff4ff}
.imgbar.bad{border-color:#f3c1c1;background:#fff4f4}
.imgbar .name{font-weight:700;color:var(--ink);font-family:Consolas,monospace}
.imgbar .sha{color:var(--muted);font-family:Consolas,monospace;font-size:11px}
.imgbar .flag{font-weight:700}
.imgbar .flag.ok{color:var(--green)}.imgbar .flag.bad{color:var(--red)}
.imgbar .spacer{flex:1}
@media(max-width:1150px){.grid{grid-template-columns:1fr}}
</style></head><body>
<header>
  <h1>__HEADING__<span id="heading-part"></span></h1>
  <div class="meta">底图 <code id="header-img">__IMG_NAME__</code> ·
  <span id="license-note">许可 CC BY-SA 4.0</span> · 框坐标归一化 0—1
  · <b>纯本地，不联网、不上传任何内容</b>
  <span id="save-status" class="save warn">检查自动保存…</span></div>
</header>
<div class="wrap">

<details class="guide" __GUIDE_OPEN__><summary>怎么标？（先看这里，3 分钟）</summary><div class="body">
  <h3>要做什么</h3>
  <ol>
    <li>右上填<b>标注者名字</b>（真实标识，复核人不能和你同名）。进度<b>自动保存</b>，看标题右侧状态条；
        切换标签页、刷新、重开都不会丢。若显示「仅网址备份 / 未能自动保存」，请点一次「导出进度」留底。</li>
    <li>在左图上<b>按住鼠标左键拖框</b>，框住一处标注文字；松开后右侧会出现一条新条目。</li>
    <li>填 <code>raw_text</code>：<b>逐字照抄原图</b>，不能改写、不能只写解析值。例如 <code>Ø19.5</code> 就抄 <code>Ø19.5</code>，
        <code>8X M3X0.5</code> 的数量前缀和螺纹代号都不能丢。</li>
    <li>选 <code>type</code>，必要时填 <code>value</code>（归一化数值）/ <code>unit</code> / 备注。</li>
    <li>标题栏 5 个字段逐个填：图上有就写值 + <code>present</code>；图上确实没有，<b>值留空（none）并选 <code>absent</code></b>。
        <b>不把 Part Number 当图号、不把项目名当 title</b>；这两者只是候选，是否代替要由用户自己选，工作台不会自动代填。</li>
    <li>读不清就勾 <b>uncertain</b> 并在备注写原因 —— 不确定项要计入分母，不能静默删掉。
        <b>注意</b>：复核人必须逐条定夺这些项（确认后取消勾选），否则 <code>promote</code> 会拒绝给带 uncertain 的草案签字。</li>
    <li><b>若导入了 AI 预标注草案</b>：每条框默认是 <code>coarse</code>（未校准）。
        逐条回看原图、确认边界后，可以逐条勾选「已回看原图校准此框」，也可以在<b>确实逐条看完之后</b>
        点统计区下方的 <b>「全部标记为已校准」</b> 一次处理（会弹二次确认，并记录谁在何时声明校准了多少条）。
        没校准的框导出后会被 <code>gate</code> 拦住，不会让 AI 粗框自动变成人工框。
        <b>框偏了可以直接改</b>：在图上<b>拖动框</b>整体移动，拖动<b>边/角的小方块</b>缩放范围，
        改完自动记为 <code>manual</code>，并把原框/新框/时间/操作者写进 <code>box_adjustments</code>；
        按 <code>Esc</code> 可取消本次调整。只有真的拖过（超过 3px）才算，点一下选中不会洗白粗框。</li>
    <li><b>来源链会如实写进文件</b>：只要导入/预载了 AI 草案，导出的 JSONL 就带 <code>prelabel_source</code>
        （来源文件、原始 <code>annotation_source</code>、条数）与 <code>calibration</code> 留痕；
        notes 会写明「由人工逐条回看原图核对，<b>不是从零抄录</b>」。
        <b>AI 草案备注里出现的「人工复核确认」字样不算签字证据</b>，只认你在工作台里的显式勾选动作。</li>
    <li>标完点 <b>导出标注草案</b>：<b>校验在导出时一次做完</b>，报告直接显示在下方，
        导出的 JSONL 已是最终单行格式，<b>不用再运行任何脚本</b>。</li>
    <li><b>找不到导出的文件？</b> 先在「导出路径」点 <b>「选择文件夹…」</b>，选下面显示的<b>建议目录</b>
        （可复制那行路径粘到系统对话框），以后导出会直接写进这个文件夹、不再走浏览器下载；
        页面会显示并允许复制本次保存路径。若当前环境不允许选目录，用 <b>「另存为…」</b> 或
        <b>「复制 JSONL 内容」</b> 兜底。<b>想让我直接读到你导出的文件，就选建议目录。</b></li>
  </ol>
  __S76_ONLY__
  <h3>口径要点（docs/annotation.md）</h3>
  <ul>
    <li>一条标注一个框；同一数值在图上出现多次，按<b>实例分别成条</b>。</li>
    <li>框是 <code>[left, top, right, bottom]</code> 归一化坐标；<code>raw_text</code> 是比对基准。</li>
    <li><code>absent</code> = 原图确实没有；<code>ocr_miss</code> = 图上有但 OCR 漏了；两者不要混。</li>
    <li>直径符号 <code>Ø/Φ/φ/⌀</code> 统一写 <code>Ø</code>，乘号 <code>x/X/*</code> 统一写 <code>×</code>；原文照抄放在 <code>raw_text</code>，归一值放 <code>value</code>。</li>
    <li>校核真值只标「信息有没有、表达残不残缺」，<b>不判设计对不对</b>。</li>
  </ul>
  <h3>标完之后：你还不是「定稿」</h3>
  <p style="margin:5px 0">按 <code>docs/annotation.md</code> 三人交叉复核（A→B→C 轮换），你只是标注者 A。
  还需要 <b>两名与你不同的复核人</b> 回看原图、校准框、定争议并签字；
  然后由复核人执行 <code>python tools/annotation_draft.py promote --draft 标注草案.jsonl --reviewer B --reviewer C --out 真值.jsonl</code>。
  <b>这是下一个人工环节，不是导出后的补丁脚本。</b>一张图也不是数据集：还要凑够 20 张、引入第二来源划独立 test split。</p>
  <h3>这张图上有东西可核对（不代你标，仅供自查）</h3>
  __DRAWING_HINT__
</div></details>

<div class="grid">
  <div class="card">
    <h2>① 图纸 · 拖拽画框</h2>
    <div id="queue-bar" class="imgbar" style="display:none;border-color:#d8d8e6;background:#f7f7fb">
      <span>通用模式</span>
      <button id="pick-images" style="padding:3px 9px">选择图纸…</button>
      <select id="lib-pick" style="display:none;max-width:230px" title="内置图纸：直接切换，不用导入草案"></select>
      <span class="name" id="queue-name">未选择</span>
      <span class="spacer"></span>
      <label style="margin:0;font-size:12px;white-space:nowrap">本图 sample_id</label>
      <input id="sample-id" style="width:200px" placeholder="从文件名自动填，可改">
      <input type="file" id="image-files" accept=".png,.jpg,.jpeg,image/png,image/jpeg" hidden>
    </div>
    <div id="image-bar" class="imgbar">
      <span>当前底图</span><span class="name" id="img-name">读取中…</span>
      <span class="sha" id="img-sha"></span>
      <span class="flag ok" id="img-flag">图文一致</span>
      <span class="spacer"></span>
      <button id="pick-image" style="padding:3px 9px">更换底图…</button>
      <input type="file" id="image-file" accept=".png,.jpg,.jpeg,image/png,image/jpeg" hidden>
    </div>
    <div id="image-alert" style="display:none;border-radius:8px;padding:9px 11px;font-size:12.5px;margin:0 0 9px;
         border:1px solid #f3c1c1;background:#fff4f4;color:#8a1c1c">
      <b>⚠ 图文不一致，已暂停导出</b><br>
      当前显示的是 <code id="alert-cur">?</code>，但导入的草案属于 <code id="alert-want">?</code>。
      在这张图上判断标注正误没有意义。请点「更换底图…」选对应 PNG，
      或一次同时选中 <b>草案 JSONL + 对应 PNG</b> 导入；若用「25 图通用工作台」，会自动切图。
      <div style="margin-top:6px"><button id="adopt-want" style="display:none;padding:3px 9px">
        本图就是这张，采用草案的 sample_id</button></div>
    </div>
    <div class="toolbar">
      <button id="zoom-out">缩小</button><button id="zoom-in">放大</button>
      <button id="zoom-fit">适应宽度</button>
      <span id="zoom-label" style="color:var(--muted);font-size:12px">100%</span>
      <span style="flex:1"></span>
      <label class="chk"><input type="checkbox" id="toggle-boxes" checked> 显示框</label>
      <button id="delete-sel" class="danger" disabled>删除选中</button>
    </div>
    <div class="canvas-scroll" id="scroll">
      <div id="empty-hint" style="display:none;padding:36px 20px;text-align:center;color:var(--muted);font-size:13px;line-height:1.9">
        <b style="color:var(--ink);font-size:15px">还没有图纸</b><br>
        点上方 <b>「选择图纸…」</b> 选一张或多张 PNG/JPG（可一次选一批），
        也可以把图片直接<b>拖进这个区域</b>。<br>
        有 AI/他人草案就再导入 JSONL：同一张图的草案会自动配对；
        没有草案就从空白开始拖框。<br>
        <span style="font-size:12px">所有内容只在本机浏览器里处理，不上传、不联网。</span>
      </div>
      <div id="canvas">
        <img id="sheet" src="data:image/png;base64,__IMG__" alt="工程图纸">
        <div id="boxes"></div><div id="rubber"></div>
      </div>
    </div>
    <div class="hint">在图上按住左键拖出矩形 → 生成一条标注。点条目可选中/编辑；<code>Esc</code> 取消拖拽，<code>Delete</code> 删除选中。
    进度自动保存到本机 + 当前网址，切换标签页 / 刷新 / 重开都可恢复；状态见标题右侧。</div>
  </div>

  <div class="card">
    <h2>② 填写</h2>
    <div class="pad">
      <details id="dataset-box" class="guide" open style="display:none;margin:0 0 12px">
        <summary>数据集信息（本批次共用，填一次）</summary>
        <div class="body" style="display:grid;gap:7px">
          <div><label style="margin:0">source 来源</label>
            <input id="ds-source" placeholder="例如：XX 公司授权图纸 / 某公开数据集"></div>
          <div><label style="margin:0">license 许可</label>
            <input id="ds-license" placeholder="例如：CC BY-SA 4.0 / 内部授权 / CC0"></div>
          <div><label style="margin:0">license_url（可选）</label>
            <input id="ds-license-url" placeholder="https://…"></div>
          <div><label style="margin:0">group 同源分组（同产品/同模板必须同组）</label>
            <input id="ds-group" placeholder="例如：acme-pump-a"></div>
          <div><label style="margin:0">kind</label>
            <select id="ds-kind"><option value="real">real（真实授权图）</option>
              <option value="synthetic">synthetic（合成/生成）</option>
              <option value="dev">dev（开发验证）</option></select></div>
          <div style="color:var(--muted);font-size:11.5px">
            这些值会写进每一份导出；<b>同产品/同模板/同绘制人的图必须填同一个 group</b>，
            否则封存时会被当成独立样本人为泄漏。<br>
            填完自动保存在本机，队友之间可导出/导入「进度」传递。
          </div>
        </div>
      </details>
      <label>标注者（必填，真实标识）</label>
      <input type="text" id="annotator" placeholder="例如：zhangsan-A">

      <h3 style="font-size:13px;margin:15px 0 8px">标题栏字段</h3>
      <div id="fields"></div>

      <h3 style="font-size:13px;margin:15px 0 7px">工程条目 <span id="item-count" class="tag blue">0</span></h3>
      <div class="list"><table><thead><tr><th>#</th><th>原文</th><th>类型</th><th></th></tr></thead>
      <tbody id="item-rows"></tbody></table></div>

      <div id="editor" style="margin-top:11px;border-top:1px solid var(--line);padding-top:11px">
        <div style="color:var(--muted);font-size:12.5px">在图上拖一个框，或点上面某条开始编辑。</div>
      </div>

      <div class="stats">
        <div><b id="st-items">0</b><span>条目</span></div>
        <div><b id="st-missing">0</b><span>缺原文</span></div>
        <div><b id="st-unc">0</b><span>uncertain</span></div>
        <div><b id="st-pending">0</b><span>框待校准</span></div>
      </div>
      <div class="actions" style="margin-top:7px">
        <button id="calibrate-all" title="逐条回看原图确认过框之后，一次性把 coarse 框记为已校准">全部标记为已校准（须已逐条回看原图）</button>
        <span id="prelabel-badge" style="font-size:11.5px;color:var(--muted)"></span>
      </div>
      <div id="msg"></div>

      <div class="actions" style="margin-top:9px;background:#fafbfc;border:1px solid var(--line);border-radius:8px;padding:9px">
        <label style="margin:0;font-size:12px;white-space:nowrap;color:var(--ink)">导出文件名</label>
        <input type="text" id="export-name" style="flex:1;min-width:190px" value="__EXPORT_NAME_ATTR__">
        <button id="reset-name" title="恢复默认文件名">默认名</button>
      </div>
      <div style="margin-top:6px;background:#fafbfc;border:1px solid var(--line);border-radius:8px;padding:9px">
        <div style="display:flex;gap:8px;align-items:center;margin-bottom:7px">
          <label style="margin:0;font-size:12px;white-space:nowrap;color:var(--ink)">导出路径</label>
          <span id="dir-label" style="font-size:12px;flex:1">未选择 → 浏览器默认下载目录</span>
        </div>
        <div style="display:flex;gap:6px;flex-wrap:wrap">
          <button id="pick-dir" title="选一个文件夹，之后导出直接写进去">选择文件夹…</button>
          <button id="save-as" title="一次性另存到指定文件">另存为…</button>
          <button id="clear-dir">清除</button>
        </div>
      </div>
      <div style="color:var(--muted);font-size:11.5px;margin:5px 0 0">
        建议目录（可复制后粘到系统对话框）：<code id="suggest-dir" class="path">读取中…</code>
        <button id="copy-dir" style="padding:2px 7px">复制</button><br>
        选了文件夹/文件后，导出会<b>直接写进去</b>，不再走浏览器下载；浏览器出于隐私只告诉网页名字、
        不给完整路径，所以上面这行是给你和系统对话框用的查找提示。<b id="suggest-why">想让我直接看到文件，就选这个建议目录。</b><br>
        本工作台文件：<code id="html-path" class="path">读取中…</code> <button id="copy-html" style="padding:2px 7px">复制</button>
        —— 若预览面板里「选择文件夹」提示不支持，请在资源管理器里双击这个 HTML 打开，系统对话框才可用。
      </div>
      <div id="export-path" style="font-size:12px;margin:7px 0 0;padding:7px 9px;background:#eff4ff;border:1px solid #c9dbff;border-radius:7px;word-break:break-all">
        尚未导出
      </div>
      <div class="actions" style="margin-top:7px">
        <button id="copy-path">复制本次保存路径</button>
        <button id="copy-json">复制 JSONL 内容</button>
      </div>
      <div style="color:var(--muted);font-size:11.5px;margin:5px 0 0">
        文件名可随便改（默认带零件号，方便 25 张图导出的文件互相区分）；只改文件名，不改文件内容。
      </div>

      <div class="actions">
        <button class="primary" id="export-draft">导出标注草案 JSONL（含完整校验）</button>
        <button id="export-progress">导出进度</button>
        <button id="import">导入进度 / 草案（可同时选 PNG）</button>
        <button id="restore-progress">恢复上次进度</button>
        <button id="export-intake" title="可选：给入库工具看的格式预览，人工流程不需要">另存入库格式预览（可选）</button>
        <button id="reset-progress" class="danger">清空进度</button>
        <input type="file" id="file" accept=".json,.jsonl,.png,.jpg,.jpeg" multiple hidden>
      </div>
      <div style="color:var(--muted);font-size:11.5px;margin-top:9px">
        <b>导出即完成全部校验</b>：结构不合格会被拦下并列出原因，合格的 JSONL 是最终单行格式，
        校验报告直接显示在下方，<b>不需要再运行任何脚本</b>。<br>
        <b>换草案会校验底图</b>：导入的草案属于另一张图时会自动切图（通用工作台）或<b>拦下导出</b>，
        不会让你把 B 图的标注判在 A 图上。也可以一次选中「草案 + 对应 PNG」两个文件一起导入。<br>
        草案为 <code>human_draft</code>、<code>label_version=0</code>、未签字，这是正常的 —— 待两名复核人签发后才会变成真值。
      </div>
    </div>
  </div>
</div>

<div class="card" id="report-card" style="margin-top:14px">
  <h2>③ 导出校验报告 <span id="report-tag" class="tag blue">未导出</span></h2>
  <div class="pad" id="report-body">
    <div style="color:var(--muted);font-size:12.5px">点「导出标注草案 JSONL」后，完整校验结论会直接显示在这里；
    结构有问题会拦下导出并逐条列出原因。<b>不需要再运行任何脚本。</b></div>
  </div>
  <div class="pad" style="border-top:1px solid var(--line);display:flex;gap:8px;align-items:center;flex-wrap:wrap">
    <button id="copy-report">复制校验报告</button>
    <span style="color:var(--muted);font-size:11.5px">报告只在本页显示，不写入导出的 JSONL —— 交付文件保持契约要求的干净结构。</span>
  </div>
  <div class="pad" style="border-top:1px solid var(--line)">
    <details><summary style="cursor:pointer;font-size:12.5px;color:var(--muted)">文件实在找不到？展开这里直接复制 JSONL 原文，自己粘贴保存</summary>
      <textarea id="last-json" readonly style="width:100%;height:130px;margin-top:8px;font:11.5px/1.5 Consolas,monospace;border:1px solid var(--line);border-radius:6px;padding:7px"
        placeholder="导出一次后，完整的单行 JSONL 会出现在这里"></textarea>
      <div style="color:var(--muted);font-size:11.5px;margin-top:4px">这是最后兜底：即使系统对话框/浏览器下载都被限制，内容也还在页面上，复制出去就是可交付文件。</div>
    </details>
  </div>
</div>

</div>

<script>
"use strict";
const META = __META__;
const PRELOAD = __PRELOAD__;          // 预载入的草案（机器预标注或人工导出，null = 从空白开始标）
const IMAGE_LIBRARY = __IMAGE_LIBRARY__;  // 25 图通用工作台内置图库；普通工作台为 {}
const GENERIC = __GENERIC__;              // 通用模式：不绑定数据集，任意图纸 + 多图队列
const EXPORT_DEFAULT = __EXPORT_NAME__;
const SUGGEST_DIR = __SUGGEST_DIR__;  // 建议保存目录（本工作台所在目录的绝对路径）
const HTML_PATH = __HTML_PATH__;      // 本工作台 HTML 的绝对路径，便于双击打开
const FIELD_KEYS = ["drawing_number","part_number","title","material","scale"];
const TYPES = ["linear","diameter","thread","tolerance","roughness","chamfer","fit","quantity","other"];
const STATUSES = ["present","absent","uncertain","ocr_miss","not_applicable"];
const REGIONS = ["drawing_area","title_block","technical_notes"];
// 每张图独立存：25 个工作台都是 file:// 同源，共用 key 会互相覆盖进度
// 通用工作台会动态换图，必须用独立作用域，否则与单图工作台共用 key 会串进度
const LS_KEY = "drawmind_s76_workbench_v1" + __STORAGE_SCOPE__ + "::" + META.sample_id;
const LEGACY_MIGRATE = __LEGACY_MIGRATE__;   // 只给原试点工作台迁移旧 key，批量工作台不捡别人的进度

let state = {
  annotator: "",
  fields: Object.fromEntries(FIELD_KEYS.map(k => [k, {value:"", status:"absent", note:""}])),
  items: [],
  selected: null,
  seq: 1,
  saved_at: 0,
  // 来源链：导入/预载 AI 草案时记录，绝不把机器草案洗成「人工从零抄录」
  prelabel_source: null,
  // 批量校准动作留痕：谁、什么时候、声明校准了多少条框
  calibration: null,
  // 逐条框调整留痕：人工拖动/拉伸过的原框与新框，导出时写进 box_adjustments
  box_adjustments: [],
  // 当前底图的零件号：刷新后据此恢复，避免「条目是 B 图、底图回到 A 图」
  image_key: "",
  // 通用模式：本批次共用的数据集信息 + 本图 sample_id（任意来源都能用）
  dataset: {source:"", license:"", license_url:"", group:"", kind:"real"},
  sample_id: "",
};
let zoom = 1;

const $ = id => document.getElementById(id);
const canvas = $("canvas"), boxesEl = $("boxes"), rubber = $("rubber");
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));

/* ---------- 底图与草案必须绑定 ----------
   旧版把底图写死在 HTML 里，导入另一张图的 JSONL 时只换条目不换图，
   结果 B 图的框叠在 A 图上，人工根本无法判断正误。这里做三件事：
   1) 内置图库（通用工作台）按零件号自动切图；2) 没有图库时手动换图/一次选两个文件；
   3) 图文不一致直接拦下导出，并把状态显著显示出来。 */
function normPart(s){
  let v=String(s||"").trim();
  // 直接从任意字符串里抽零件号（兼容 s76- 前缀、-prelabel 后缀、.png 扩展名）
  const m=v.toUpperCase().match(/\b([A-Z]{3,}[A-Z0-9]*-\d{3,})\b/);
  if(m) return m[1];
  if(/^s76-/i.test(v)) v=v.slice(4);
  v=v.replace(/\.(png|jpe?g)$/i,"");
  if(/^sample_/i.test(v)) return "";   // 试点底图名推不出零件号，交给 sample_id
  return v.toUpperCase();
}
function partOf(o){
  if(!o) return "";
  return normPart(o.sample_id) || normPart(o.image);
}
let CURRENT = {
  sample_id: META.sample_id || "",
  image: META.image || "",
  image_width: META.image_width || 0,
  image_height: META.image_height || 0,
  file_sha256: META.file_sha256 || "",
  box_space: META.box_space || "normalized",
  part: normPart(META.sample_id) || normPart(META.image),
  image_source: "builtin",
};
let imageMismatch = null;   // {want, cur}；非 null 时禁止导出
const INITIAL_PART = CURRENT.part;
let exportDefault = EXPORT_DEFAULT;
let exportNameEdited = false;   // 用户手动改过名就不再随图纸自动改
function defaultNameForPart(){
  if(GENERIC){
    // 通用模式：文件名带 sample_id + 标注者，队友之间导出的文件不会互相覆盖
    const sid=(CURRENT.sample_id || state.sample_id || "sample").trim() || "sample";
    const who=(state.annotator||"").trim();
    return sid + (who ? "_" + who : "") + "_标注草案.jsonl";
  }
  return (CURRENT.part || String(EXPORT_DEFAULT).replace(/_标注草案\.jsonl$/i,""))
    + "_标注草案.jsonl";
}

function updateImageBar(){
  // 页头静态文案也要跟着切图变，否则状态条写 003001、页头还写 001001 会误导
  $("header-img").textContent = (CURRENT.image || "（未指定）")
    + "（" + (CURRENT.image_width||"?") + "×" + (CURRENT.image_height||"?") + "）";
  $("heading-part").textContent = (CURRENT.part && CURRENT.part !== INITIAL_PART)
    ? " · 当前图：" + CURRENT.part : "";
  document.title = "标注工作台 · " + (CURRENT.part || "System76");
  $("img-name").textContent = CURRENT.image || "（未指定）";
  $("img-sha").textContent = (CURRENT.file_sha256
      ? "sha256 " + CURRENT.file_sha256.slice(0,12) + "…" : "sha256 未计算")
    + " · " + (CURRENT.image_width||"?") + "×" + (CURRENT.image_height||"?")
    + (CURRENT.image_source==="manual" ? " · 手动指定" : "");
  const bad=!!imageMismatch;
  $("image-bar").classList.toggle("bad", bad);
  $("img-flag").className = "flag " + (bad?"bad":"ok");
  $("img-flag").textContent = bad ? "图文不一致 · 导出已暂停" : "图文一致";
  $("image-alert").style.display = bad ? "block" : "none";
  if(bad){ $("alert-cur").textContent=imageMismatch.cur||"（未知）";
           $("alert-want").textContent=imageMismatch.want; }
}
function setCurrentImage(entry){
  if(entry.src) $("sheet").src = entry.src;
  CURRENT.image = entry.image || CURRENT.image;
  CURRENT.image_width = entry.w || CURRENT.image_width;
  CURRENT.image_height = entry.h || CURRENT.image_height;
  CURRENT.file_sha256 = entry.sha256 || "";
  CURRENT.part = (entry.part || normPart(entry.image) || CURRENT.part || "").toUpperCase();
  CURRENT.sample_id = entry.sample_id
    || (GENERIC ? (state.sample_id || CURRENT.part || "")
                : (CURRENT.part ? "s76-" + CURRENT.part : META.sample_id));
  CURRENT.image_source = entry.source || "builtin";
  imageMismatch = null;
  state.image_key = CURRENT.part;   // 刷新后据此恢复（内置图库可用时自动切回）
  // 导出文件名跟着图纸走，避免 25 张都导成第一张的名字（用户手动改过则尊重用户）
  exportDefault = defaultNameForPart();
  if(!exportNameEdited) $("export-name").value = exportDefault;
  updateImageBar();
  if(GENERIC) syncGenericUi();
  render();
}
/* 通用模式：图纸是用户现选的，没有内置图库；界面要明确显示「有没有图 / 当前 sample_id」 */
function syncGenericUi(){
  if(!GENERIC) return;
  $("queue-name").textContent = CURRENT.image || "未选择";
  $("sample-id").value = state.sample_id || CURRENT.sample_id || "";
  const hasImage = !!(CURRENT.image && CURRENT.image_width);
  $("empty-hint").style.display = hasImage ? "none" : "block";
  $("canvas").style.display = hasImage ? "block" : "none";
  $("adopt-want").style.display = imageMismatch ? "inline-block" : "none";
  const lic = (state.dataset||{}).license || "";
  $("license-note").textContent = lic ? "许可 " + lic : "许可未填（见右侧数据集信息）";
}
/* 内置图纸选择器：有图库时直接切图，不必先导入草案（盲标必须能空手切图） */
function initLibPicker(){
  const sel = $("lib-pick");
  if(!sel) return;
  const keys = Object.keys(IMAGE_LIBRARY || {});
  if(!keys.length){ sel.style.display = "none"; return; }
  sel.innerHTML = keys.map(k=>`<option value="${k}">${k}</option>`).join("");
  sel.style.display = "inline-block";
  sel.value = (CURRENT.part || keys[0]).toUpperCase();
  sel.onchange = ()=>{
    const want = sel.value, entry = IMAGE_LIBRARY[want];
    if(!entry) return;
    if(state.items.length && !confirm("切到 " + want + " 会替换当前未导出的 " + state.items.length
        + " 条，继续？\n（建议先点「导出进度」留底）")){
      sel.value = (CURRENT.part || "").toUpperCase();
      return;
    }
    state.items = []; state.selected = null;
    state.prelabel_source = null; state.calibration = null; state.box_adjustments = [];
    setCurrentImage(entry);
    syncGenericUi(); save(); render();
    flash("已切到 " + want + "：从空白开始，未载入任何草案","ok");
  };
  // 盲标页没有任何预载，启动时先把第一张摆上来，否则画布是空的
  if(!CURRENT.image && keys.length){
    setCurrentImage(IMAGE_LIBRARY[keys[0]]);
    syncGenericUi();
  }
}
function initGeneric(){
  if(!GENERIC) return;
  $("queue-bar").style.display = "flex";
  $("dataset-box").style.display = "block";
  $("image-bar").style.display = "none";   // 通用模式用「选择图纸」，不显示内置底图条
  initLibPicker();

  const d = state.dataset || {};
  $("ds-source").value = d.source || "";
  $("ds-license").value = d.license || "";
  $("ds-license-url").value = d.license_url || "";
  $("ds-group").value = d.group || "";
  $("ds-kind").value = d.kind || "real";
  const readDataset = ()=>{
    state.dataset = {
      source:$("ds-source").value.trim(), license:$("ds-license").value.trim(),
      license_url:$("ds-license-url").value.trim(), group:$("ds-group").value.trim(),
      kind:$("ds-kind").value,
    };
    syncGenericUi(); save();
  };
  ["ds-source","ds-license","ds-license-url","ds-group","ds-kind"]
    .forEach(id=>{ $(id).onchange = readDataset; });
  $("pick-images").onclick = ()=>$("image-files").click();
  $("image-files").onchange = async e=>{
    const f=e.target.files[0]; e.target.value="";
    if(!f) return;
    // 换图会清空当前标注（轻量版不做多图队列）：必须让用户明确知道并确认
    if(state.items.length && !confirm("换图会清空当前 " + state.items.length
      + " 条标注（本页一次只标一张）。已导出或确认不需要就点「确定」；想保留请先「导出进度」。")) return;
    try{
      await applyImageFile(f, "");
      state.sample_id = f.name.replace(/\.[^.]+$/,"");
      CURRENT.sample_id = state.sample_id;
      CURRENT.part = normPart(state.sample_id) || CURRENT.part;
      state.image_key = CURRENT.part;
      state.items = []; state.seq = 1;
      state.fields = Object.fromEntries(FIELD_KEYS.map(k=>[k,{value:"",status:"absent",note:""}]));
      state.prelabel_source = null; state.calibration = null;
      state.selected = null; imageMismatch = null;
      syncGenericUi(); save(); render();
      flash("已载入 " + f.name + "：旧条目已清空，sample_id=" + state.sample_id,"ok");
    }catch(err){ flash("载入图纸失败："+err.message,"warn"); }
  };
  $("sample-id").onchange = e=>{
    state.sample_id = e.target.value.trim();
    CURRENT.sample_id = state.sample_id;
    CURRENT.part = normPart(state.sample_id) || CURRENT.part;
    state.image_key = CURRENT.part;
    if(!exportNameEdited) $("export-name").value = defaultNameForPart();
    syncGenericUi(); save(); render();
  };
  $("adopt-want").onclick = ()=>{
    if(!imageMismatch) return;
    state.sample_id = imageMismatch.want;
    CURRENT.sample_id = state.sample_id;
    CURRENT.part = normPart(state.sample_id) || CURRENT.part;
    state.image_key = CURRENT.part;
    imageMismatch = null;
    if(!exportNameEdited) $("export-name").value = defaultNameForPart();
    syncGenericUi(); save(); render();
    flash("已采用草案的 sample_id：" + state.sample_id,"ok");
  };
  syncGenericUi();
}
function syncImageForDraft(obj){
  const want = (partOf(obj)||"").toUpperCase();
  if(!want) return;                       // 进度文件 / 无法判定，不拦
  const entry = IMAGE_LIBRARY && IMAGE_LIBRARY[want];
  if(entry && CURRENT.part !== want) setCurrentImage(entry);
  imageMismatch = (CURRENT.part === want) ? null
    : {want, cur:CURRENT.part || CURRENT.image || "（默认底图）"};
  state.image_key = CURRENT.part;
  updateImageBar();
}
async function applyImageFile(f, wantPart){
  const dataUrl = await new Promise((res,rej)=>{
    const r=new FileReader(); r.onload=()=>res(String(r.result)); r.onerror=()=>rej(r.error||new Error("读图失败"));
    r.readAsDataURL(f);
  });
  const dims = await new Promise(res=>{
    const im=new Image(); im.onload=()=>res([im.naturalWidth,im.naturalHeight]);
    im.onerror=()=>res([0,0]); im.src=dataUrl;
  });
  let sha="";
  try{
    const buf=await f.arrayBuffer();
    sha=[...new Uint8Array(await crypto.subtle.digest("SHA-256",buf))]
      .map(b=>b.toString(16).padStart(2,"0")).join("");
  }catch(e){ sha=""; }   // 算不出就如实留空，不伪造
  const want=(wantPart||"").toUpperCase() || normPart(f.name) || CURRENT.part;
  setCurrentImage({src:dataUrl, image:f.name, w:dims[0], h:dims[1], sha256:sha,
                   part:want, source:"manual"});
  flash("已更换底图：" + f.name + (wantPart ? "（按草案配对为 " + want + "）" : "")
        + (sha ? "" : "；当前环境无法计算 sha256，已留空"), "ok");
}

/* ---------- 进度持久化：本机存储 + 网址快照 + 多标签同步 ----------
   旧版只写 localStorage 且把异常静默吞掉：在预览面板 / 沙箱 iframe 里 localStorage
   会抛 SecurityError，切换标签页或刷新后进度就没了。这里做三层兜底并把状态显示出来。 */
const HASH_PREFIX = "#p=";
let storageMode = "none", lastSavedAt = 0, restoredFrom = "";

function toB64(str){
  const bytes = new TextEncoder().encode(str);
  let bin = "";
  for (let i=0; i<bytes.length; i+=0x8000) bin += String.fromCharCode.apply(null, bytes.subarray(i, i+0x8000));
  return btoa(bin).replace(/\+/g,"-").replace(/\//g,"_").replace(/=+$/,"");
}
function fromB64(s){
  s = s.replace(/-/g,"+").replace(/_/g,"/");
  while (s.length % 4) s += "=";
  const bin = atob(s), bytes = new Uint8Array(bin.length);
  for (let i=0; i<bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return new TextDecoder().decode(bytes);
}
function readHash(){
  try {
    if (!location.hash.startsWith(HASH_PREFIX)) return null;
    return JSON.parse(fromB64(location.hash.slice(HASH_PREFIX.length)));
  } catch(e) { return null; }
}
function readStore(kind){
  try {
    const s = (kind === "local" ? window.localStorage : window.sessionStorage);
    const raw = s && s.getItem(LS_KEY);
    return raw ? JSON.parse(raw) : null;
  } catch(e) { return null; }
}
function legacySnapshot(){
  // 旧版工作台用不带图号的 key；改版后要能接着用，否则已有进度会「凭空消失」
  if(!LEGACY_MIGRATE) return null;
  try {
    const raw = window.localStorage.getItem("drawmind_s76_workbench_v1");
    return raw ? JSON.parse(raw) : null;
  } catch(e) { return null; }
}
function validSnapshot(s){ return !!(s && Array.isArray(s.items) && s.fields && typeof s.fields === "object"); }
function fmtTime(t){
  if (!t) return "—";
  const d = new Date(t);
  return [d.getHours(), d.getMinutes(), d.getSeconds()].map(v => String(v).padStart(2,"0")).join(":");
}
function updateSaveStatus(){
  const el = $("save-status"); if (!el) return;
  const label = {local:"本机存储", session:"仅本标签存储", hash:"仅网址备份", none:"未能自动保存"}[storageMode];
  el.className = "save " + (storageMode === "local" ? "good" : storageMode === "none" ? "bad" : "warn");
  el.textContent = "自动保存 " + fmtTime(lastSavedAt) + " · " + label + (restoredFrom ? " · " + restoredFrom : "");
  el.title = storageMode === "local"
    ? "进度已写入本机浏览器存储；切换标签页、刷新、重开都能恢复。"
    : "本机存储不可用，进度已写进当前网址（请勿改网址）；建议点「导出进度」留底。";
}
function persist(){
  const ts = Date.now();
  const payload = JSON.stringify({...state, selected:null, saved_at: ts});
  let mode = "none";
  try { window.localStorage.setItem(LS_KEY, payload); mode = "local"; } catch(e) {}
  if (mode === "none") { try { window.sessionStorage.setItem(LS_KEY, payload); mode = "session"; } catch(e) {} }
  // 网址快照：本机存储被禁、或换端口/换打开方式时，只要网址保留就能恢复
  try {
    const compact = toB64(payload);
    if (compact.length <= 24000) {
      const hash = HASH_PREFIX + compact;
      try { history.replaceState(null, "", hash); }
      catch(e) { if (location.hash !== hash) location.hash = hash; }
      if (mode === "none") mode = "hash";
    }
  } catch(e) { /* 网址也写不进：只靠状态条告警，并提示导出进度 */ }
  storageMode = mode; lastSavedAt = ts; state.saved_at = ts;
  updateSaveStatus();
}
function save(){ persist(); }   // 保留全部原有调用点
function restore(fromClick){
  const hasWork = s => !!(s && ((s.items && s.items.length) || (s.annotator && String(s.annotator).trim())));
  const modern = [readHash(), readStore("local"), readStore("session")].filter(validSnapshot);
  const legacy = legacySnapshot();
  // 旧 key 迁移：新版 init 会先写一份空快照到新 key，时间戳比旧进度新；
  // 因此不能只按时间排序，必须在「新 key 里没有实际内容、旧 key 有」时强制用旧进度。
  const forceLegacy = !!(legacy && validSnapshot(legacy) && hasWork(legacy) && !modern.some(hasWork));
  const cands = forceLegacy ? [legacy] : modern;
  if (!cands.length) { if (fromClick) flash("没有找到可恢复的进度","warn"); return false; }
  cands.sort((a,b) => (b.saved_at||0) - (a.saved_at||0));
  const s = cands[0];
  if (!fromClick && !forceLegacy && (s.saved_at||0) <= (state.saved_at||0)) return false;
  state = {...state, ...s, selected:null};
  lastSavedAt = s.saved_at || 0;
  restoredFrom = "已恢复进度";
  render(); updateSaveStatus();
  if (fromClick) flash("已恢复最近一次保存的进度（" + fmtTime(lastSavedAt) + "）","ok");
  return true;
}
// 多标签页：另一标签写入了更新的快照就同步过来，避免旧标签把新进度覆盖掉
window.addEventListener("storage", e => {
  if (e.key !== LS_KEY || !e.newValue) return;
  let s; try { s = JSON.parse(e.newValue); } catch(_) { return; }
  if (!validSnapshot(s) || (s.saved_at||0) <= (state.saved_at||0)) return;
  const editing = document.activeElement && /input|textarea|select/i.test(document.activeElement.tagName);
  if (editing) {
    const el = $("save-status");
    if (el) el.textContent += " · 另一标签页有更新，编辑结束后点「恢复上次进度」";
    return;
  }
  state = {...state, ...s, selected:null}; lastSavedAt = s.saved_at||0;
  restoredFrom = "已同步其它标签页";
  render(); updateSaveStatus(); flash("已同步另一标签页的最新进度","ok");
});
document.addEventListener("visibilitychange", () => { if (document.visibilityState === "hidden") persist(); });
window.addEventListener("pagehide", persist);
window.addEventListener("beforeunload", persist);
window.addEventListener("pageshow", e => { if (e.persisted) restore(false); });
window.addEventListener("hashchange", () => {
  const s = readHash();
  if (validSnapshot(s) && (s.saved_at||0) > (state.saved_at||0)) restore(false);
});

function norm(v){ const n = Math.max(0, Math.min(1, v)); return Math.round(n*10000)/10000; }

/* ---------- 画框 / 调整已有框 ---------- */
let drag = null;    // 在空白处拖新框
let edit = null;    // 拖动已有框：移动 or 拉边/角缩放
const BOX_MIN = 0.006;

function canvasXY(e){
  const r = canvas.getBoundingClientRect();   // 每次取实时 rect，滚动/缩放后仍准
  return { x: norm((e.clientX-r.left)/r.width), y: norm((e.clientY-r.top)/r.height) };
}
function setBoxStyle(el, box){
  const [a,b,c,d] = box;
  el.style.left=(a*100)+"%"; el.style.top=(b*100)+"%";
  el.style.width=((c-a)*100)+"%"; el.style.height=((d-b)*100)+"%";
}

// 按住已有框：选中 + 进入调整；靠近边/角：缩放。
// 命中用坐标判定而不是 DOM 命中：小框上手柄会铺满整个框，靠 DOM 会把「移动」抢成「缩放」。
function handleAt(it, p){
  const r = canvas.getBoundingClientRect();
  const [a,b,c,d] = it.box;
  const wpx = (c-a)*r.width, hpx = (d-b)*r.height;
  // 容差随框大小自适应：大框 8px，小框按 28% 缩，保证框内还留得出「移动」区域
  const tx = Math.min(8, Math.max(3, wpx*0.28)) / Math.max(1, r.width);
  const ty = Math.min(8, Math.max(3, hpx*0.28)) / Math.max(1, r.height);
  const nearL = Math.abs(p.x-a) <= tx, nearR = Math.abs(p.x-c) <= tx;
  const nearT = Math.abs(p.y-b) <= ty, nearB = Math.abs(p.y-d) <= ty;
  const inX = p.x >= a-tx && p.x <= c+tx, inY = p.y >= b-ty && p.y <= d+ty;
  if (nearT && nearL) return "nw";
  if (nearT && nearR) return "ne";
  if (nearB && nearL) return "sw";
  if (nearB && nearR) return "se";
  if (nearT && inX) return "n";
  if (nearB && inX) return "s";
  if (nearL && inY) return "w";
  if (nearR && inY) return "e";
  return null;
}
function pickBox(p){
  for (let i=state.items.length-1; i>=0; i--) {          // 后加的在上层
    const h = handleAt(state.items[i], p);
    if (h) return { it: state.items[i], handle: h };
  }
  for (let i=state.items.length-1; i>=0; i--) {
    const it = state.items[i], [a,b,c,d] = it.box;
    if (p.x>=a && p.x<=c && p.y>=b && p.y<=d) return { it, handle: null };
  }
  return null;
}

boxesEl.addEventListener("mousedown", e => {
  if (e.button !== 0) return;
  const p = canvasXY(e);
  const hit = pickBox(p);
  if (!hit) return;                   // 空白处不拦截，冒泡给 canvas 画新框
  e.stopPropagation();
  e.preventDefault();
  const id = hit.it.id;
  if (state.selected !== id) { state.selected = id; render(); }
  const item = state.items.find(x => x.id === id);
  if (!item) return;
  edit = {
    id, item,
    handle: hit.handle,
    orig: item.box.slice(),
    startX: e.clientX, startY: e.clientY,
    start: p,
    moved: false,
    el: boxesEl.querySelector('.bx[data-id="'+id+'"]'),
  };
});

canvas.addEventListener("mousedown", e => {
  if (e.button !== 0) return;
  const p = canvasXY(e);
  drag = { x: p.x, y: p.y };
  rubber.style.display = "block";
  drawRubber(p.x, p.y, p.x, p.y);
  e.preventDefault();
});
window.addEventListener("mousemove", e => {
  if (edit) {
    // 3px 死区：只点一下选中不算调整，避免把粗框误标成人工框
    if (!edit.moved && Math.hypot(e.clientX-edit.startX, e.clientY-edit.startY) < 3) return;
    edit.moved = true;
    const p = canvasXY(e);
    const dx = p.x - edit.start.x, dy = p.y - edit.start.y;
    let [a,b,c,d] = edit.orig;
    if (edit.handle) {
      if (edit.handle.includes("w")) a = Math.min(Math.max(0, a+dx), c-BOX_MIN);
      if (edit.handle.includes("e")) c = Math.max(Math.min(1, c+dx), a+BOX_MIN);
      if (edit.handle.includes("n")) b = Math.min(Math.max(0, b+dy), d-BOX_MIN);
      if (edit.handle.includes("s")) d = Math.max(Math.min(1, d+dy), b+BOX_MIN);
    } else {
      const w = c-a, h = d-b;
      a = Math.max(0, Math.min(1-w, a+dx));
      b = Math.max(0, Math.min(1-h, b+dy));
      c = a+w; d = b+h;
    }
    edit.box = [norm(a), norm(b), norm(c), norm(d)];
    if (edit.el) setBoxStyle(edit.el, edit.box);
    e.preventDefault();
    return;
  }
  if (!drag) return;
  const p = canvasXY(e);
  drawRubber(drag.x, drag.y, p.x, p.y);
});
function drawRubber(x1,y1,x2,y2){
  const a=Math.min(x1,x2), b=Math.min(y1,y2), c=Math.max(x1,x2), d=Math.max(y1,y2);
  rubber.style.left=(a*100)+"%"; rubber.style.top=(b*100)+"%";
  rubber.style.width=((c-a)*100)+"%"; rubber.style.height=((d-b)*100)+"%";
}
window.addEventListener("mouseup", e => {
  if (edit) {
    if (edit.moved && edit.box) {
      const it = edit.item;
      const before = it.box.slice();
      it.box = edit.box;
      it.box_precision = "manual";     // 人工动过框，不再是机器粗框
      it.box_adjusted_at = new Date().toISOString();
      state.box_adjustments = (state.box_adjustments || []).concat([{
        sample_id: CURRENT.sample_id,
        raw_text: it.raw_text || "",
        mode: edit.handle ? ("resize:" + edit.handle) : "move",
        from: before, to: it.box.slice(),
        at: it.box_adjusted_at, by: state.annotator || "",
      }]);
      save();
      flash("框已" + (edit.handle ? "缩放" : "移动") + "并记为 manual；原框/新框已留痕", "ok");
    }
    edit = null; render();
    return;
  }
  if (!drag) return;
  const p = canvasXY(e);
  const box = [Math.min(drag.x,p.x), Math.min(drag.y,p.y), Math.max(drag.x,p.x), Math.max(drag.y,p.y)];
  rubber.style.display = "none"; drag = null;
  if (box[2]-box[0] < 0.004 || box[3]-box[1] < 0.004) { flash("框太小了，请拖大一点","warn"); return; }
  const item = { id: state.seq++, raw_text:"", type:"linear", value:"", unit:"",
                 confidence:"high", uncertain:false, note:"", region:"drawing_area",
                 box_precision:"manual", box };
  state.items.push(item); state.selected = item.id;
  save(); render(); focusRaw();
});
window.addEventListener("keydown", e => {
  if (e.key === "Escape" && edit) {
    if (edit.el && edit.orig) setBoxStyle(edit.el, edit.orig);
    edit = null; render(); flash("已取消框调整，坐标已还原","warn"); return;
  }
  if (e.key === "Escape" && drag) { drag=null; rubber.style.display="none"; }
  if ((e.key === "Delete" || e.key === "Backspace") && state.selected !== null
      && !/input|textarea|select/i.test(document.activeElement.tagName)) {
    deleteSelected();
  }
  if ((e.ctrlKey||e.metaKey) && e.key.toLowerCase()==="s") { e.preventDefault(); exportProgress(); }
});

/* ---------- 渲染 ---------- */
function render(){
  // 标题栏字段
  $("fields").innerHTML = FIELD_KEYS.map(k => {
    const f = state.fields[k];
    return `<div class="frow"><label>${esc(k)}</label>
      <input type="text" data-f="${k}" data-p="value" value="${esc(f.value)}" placeholder="图上有就抄原文">
      <select data-f="${k}" data-p="status">${STATUSES.map(s=>`<option ${f.status===s?"selected":""}>${s}</option>`).join("")}</select></div>`;
  }).join("");
  $("annotator").value = state.annotator;

  // 框：带 data-id 与 8 个缩放手柄；选中后可直接拖动/拉伸改范围
  const HANDS = ["nw","n","ne","e","se","s","sw","w"];
  const cw = canvas.clientWidth || CURRENT.image_width || 1000;
  const ch = canvas.clientHeight || CURRENT.image_height || 700;
  boxesEl.innerHTML = state.items.map((it,i) => {
    const [a,b,c,d] = it.box;
    // 太小的框：只给 4 个角手柄并缩小，否则 8 个手柄会把框糊满；边仍可拖（坐标判定）
    const tiny = (c-a)*cw < 40 || (d-b)*ch < 14;
    const cls = "bx" + (it.id===state.selected?" sel":"") + (it.uncertain?" unc":"") + (tiny?" tiny":"");
    const hands = (tiny ? ["nw","ne","se","sw"] : HANDS).map(h=>`<span class="h" data-h="${h}"></span>`).join("");
    return `<div class="${cls}" data-id="${it.id}" style="left:${a*100}%;top:${b*100}%;width:${(c-a)*100}%;height:${(d-b)*100}%">
      <span class="n">${i+1}</span>${hands}</div>`;
  }).join("");
  boxesEl.style.display = $("toggle-boxes").checked ? "block" : "none";

  // 列表
  $("item-rows").innerHTML = state.items.map((it,i) =>
    `<tr class="row ${it.id===state.selected?"sel":""}" data-id="${it.id}">
      <td class="idx">${i+1}</td><td>${it.raw_text?`<code>${esc(it.raw_text)}</code>`:'<span style="color:var(--red)">未填</span>'}</td>
      <td>${esc(it.type)}</td>
      <td><button class="danger" data-del="${it.id}" style="padding:2px 7px">×</button></td></tr>`).join("")
    || `<tr><td colspan="4" style="color:var(--muted);text-align:center;padding:14px">还没有条目，在左图拖框开始</td></tr>`;

  renderEditor();
  $("item-count").textContent = state.items.length;
  $("st-items").textContent = state.items.length;
  $("st-missing").textContent = state.items.filter(i=>!i.raw_text.trim()).length;
  $("st-unc").textContent = state.items.filter(i=>i.uncertain).length;
  const pending=state.items.filter(i=>i.box_precision==="coarse").length;
  $("st-pending").textContent = pending;
  $("calibrate-all").disabled = pending===0;
  $("calibrate-all").textContent = pending
    ? `全部标记为已校准（${pending} 条待校准）` : "全部框均已校准";
  const src=state.prelabel_source;
  $("prelabel-badge").textContent = src
    ? "来源链：" + src.file + " / " + src.annotation_source : "来源链：本图从空白人工标注";
  updateImageBar();
  $("delete-sel").disabled = state.selected === null;
}
function renderEditor(){
  const it = state.items.find(x=>x.id===state.selected);
  if(!it){ $("editor").innerHTML = '<div style="color:var(--muted);font-size:12.5px">在图上拖一个框，或点上面某条开始编辑。</div>'; return; }
  $("editor").innerHTML = `
    <div class="erow"><div><label>raw_text 原文（必填，逐字照抄）</label>
      <input type="text" id="e-raw" value="${esc(it.raw_text)}" placeholder="例如 Ø19.5"></div>
      <div><label>type 类型</label><select id="e-type">${TYPES.map(t=>`<option ${it.type===t?"selected":""}>${t}</option>`).join("")}</select></div></div>
    <div class="erow"><div><label>value 归一数值</label><input type="text" id="e-value" value="${esc(it.value)}" placeholder="例如 19.5"></div>
      <div><label>unit 单位</label><input type="text" id="e-unit" value="${esc(it.unit)}" placeholder="图上写了才填"></div></div>
    <div class="erow"><div><label>confidence</label><select id="e-conf">${["high","medium","low"].map(t=>`<option ${it.confidence===t?"selected":""}>${t}</option>`).join("")}</select></div>
      <div><label>region 区域</label><select id="e-region">${REGIONS.map(t=>`<option ${it.region===t?"selected":""}>${t}</option>`).join("")}</select></div></div>
    <div class="erow full"><div><label>备注 / 依据</label><textarea id="e-note" placeholder="争议、符号、位置说明">${esc(it.note)}</textarea></div></div>
    <div class="erow full"><label class="chk"><input type="checkbox" id="e-unc" ${it.uncertain?"checked":""}> uncertain：读不清或存疑（计入分母，不静默删除）</label></div>
    <div class="erow full"><label class="chk"><input type="checkbox" id="e-cal" ${it.box_precision!=="coarse"?"checked":""}> 已回看原图校准此框（导入的 AI 框默认未校准，会标 coarse 并被 gate 拦）</label></div>
    <div style="color:var(--muted);font-size:11.5px">框：[${it.box.map(v=>v.toFixed(4)).join(", ")}]　精度：${esc(it.box_precision||"manual")}<br>
      <b>改框范围</b>：在图上直接<b>拖动框</b>可整体移动，拖动<b>边/角的小方块</b>可缩放；改完自动记为 manual 并留痕。按 <code>Esc</code> 取消本次调整。</div>`;
  $("e-raw").oninput = e => { it.raw_text=e.target.value; save(); renderListOnly(); };
  ["type","value","unit","confidence","region","note"].forEach(k=>{
    const el = $("e-"+({type:"type",value:"value",unit:"unit",confidence:"conf",region:"region",note:"note"}[k]));
    el.oninput = el.onchange = e => { it[k]=e.target.value; save(); if(k==="type") renderListOnly(); };
  });
  $("e-unc").onchange = e => { it.uncertain=e.target.checked; save(); render(); };
  $("e-cal").onchange = e => { it.box_precision = e.target.checked ? "manual" : "coarse"; save(); render(); };
}
function renderListOnly(){
  $("st-missing").textContent = state.items.filter(i=>!i.raw_text.trim()).length;
  $("st-unc").textContent = state.items.filter(i=>i.uncertain).length;
  $("st-pending").textContent = state.items.filter(i=>i.box_precision==="coarse").length;
  $("item-count").textContent = state.items.length;
  $("item-rows").innerHTML = state.items.map((it,i) =>
    `<tr class="row ${it.id===state.selected?"sel":""}" data-id="${it.id}">
      <td class="idx">${i+1}</td><td>${it.raw_text?`<code>${esc(it.raw_text)}</code>`:'<span style="color:var(--red)">未填</span>'}</td>
      <td>${esc(it.type)}</td><td><button class="danger" data-del="${it.id}" style="padding:2px 7px">×</button></td></tr>`).join("");
}
function focusRaw(){ const el=$("e-raw"); if(el) el.focus(); }
function flash(text, kind){
  $("msg").className = "msg " + (kind||"ok"); $("msg").textContent = text;
  setTimeout(()=>{ if($("msg").textContent===text) $("msg").textContent=""; }, 6000);
}
function deleteSelected(){
  if(state.selected===null) return;
  state.items = state.items.filter(x=>x.id!==state.selected);
  state.selected=null; save(); render();
}

/* ---------- 事件 ---------- */
$("fields").addEventListener("input", e=>{
  const k=e.target.dataset.f, p=e.target.dataset.p; if(!k||!p) return;
  state.fields[k][p]=e.target.value; save();
});
$("fields").addEventListener("change", e=>{
  const k=e.target.dataset.f, p=e.target.dataset.p; if(!k||!p) return;
  state.fields[k][p]=e.target.value; save();
});
$("annotator").addEventListener("input", e=>{
  state.annotator=e.target.value.trim();
  if(!exportNameEdited) $("export-name").value = defaultNameForPart();
  save();
});
$("item-rows").addEventListener("click", e=>{
  const del=e.target.dataset.del;
  if(del){ state.items=state.items.filter(x=>String(x.id)!==String(del)); state.selected=null; save(); render(); return; }
  const tr=e.target.closest("tr.row"); if(!tr) return;
  state.selected=Number(tr.dataset.id); render(); focusRaw();
});
boxesEl.addEventListener("click", e=>{ e.stopPropagation(); });
$("delete-sel").onclick = deleteSelected;
$("toggle-boxes").onchange = render;
$("zoom-in").onclick = ()=>setZoom(zoom+0.25);
$("zoom-out").onclick = ()=>setZoom(zoom-0.25);
$("zoom-fit").onclick = ()=>setZoom(1);
function setZoom(z){
  zoom=Math.max(0.5,Math.min(3,z));
  canvas.style.width = Math.round($("scroll").clientWidth*0.96*zoom)+"px";
  $("zoom-label").textContent = Math.round(zoom*100)+"%";
}
setZoom(1);

/* ---------- 导出 / 导入 ---------- */
function download(name, text){
  const blob=new Blob([text],{type:"application/x-ndjson;charset=utf-8"});
  const a=document.createElement("a"); a.href=URL.createObjectURL(blob); a.download=name;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(()=>URL.revokeObjectURL(a.href),2000);
}
/* 下载名：去掉路径与非法字符、必须 .jsonl 结尾，避免同名覆盖或找不到文件 */
function safeAny(raw, fallback){
  const s=String(raw||"").trim().replace(/[\\/:*?"<>|\r\n\t]/g,"_").replace(/^\.+/, "").trim();
  return s || fallback;
}
function safeName(raw, fallback){
  let s=safeAny(raw, fallback);
  if(!/\.jsonl$/i.test(s)) s+=".jsonl";
  return s;
}
function currentExportName(){
  // 通用模式下文件名要带 sample_id + 标注者，且随填写动态变化（用户手动改过则尊重）
  if(!exportNameEdited) return safeName(defaultNameForPart(), exportDefault);
  return safeName($("export-name").value, exportDefault);
}
function siblingName(suffix){
  return safeAny(currentExportName().replace(/\.jsonl$/i,"") + suffix, exportDefault);
}
$("export-name").addEventListener("input", ()=>{ exportNameEdited=true; });
$("reset-name").onclick = ()=>{
  exportNameEdited=false;
  $("export-name").value=defaultNameForPart();
  flash("已恢复当前图纸的默认文件名：" + defaultNameForPart(),"ok");
};

/* ---------- 导出路径：真正选目录写入；权限不足时给出明确降级 ---------- */
let dirHandle=null, fileHandle=null, lastExportedText="", lastExportPath="";
$("suggest-dir").textContent = SUGGEST_DIR || "（通用版没有固定目录，请自选一个）";
$("html-path").textContent = GENERIC ? "（以你实际打开这个文件的位置为准）" : HTML_PATH;
if(GENERIC){
  $("suggest-why").textContent = "通用版没有内置建议目录：选一个你自己找得到的文件夹即可，页面会显示本次保存位置。";
}
$("copy-html").onclick = async ()=>{
  const ok=await copyText(HTML_PATH);
  flash(ok?"工作台文件路径已复制，可粘到资源管理器地址栏":"复制失败，请手动选中上面的路径", ok?"ok":"warn");
};
function targetInfo(){
  if(dirHandle) return {mode:"dir", label:"已选文件夹："+dirHandle.name};
  if(fileHandle) return {mode:"file", label:"已选文件："+fileHandle.name};
  return {mode:"download", label:"未选择 → 浏览器默认下载目录"};
}
function updateDirLabel(){ $("dir-label").textContent = targetInfo().label; }
function fullSuggestPath(fname){ return SUGGEST_DIR + "\\" + fname; }
async function copyText(s){
  try{ await navigator.clipboard.writeText(s); return true; }
  catch(e){
    try{
      const ta=document.createElement("textarea"); ta.value=s;
      ta.style.position="fixed"; ta.style.left="-9999px";
      document.body.appendChild(ta); ta.select();
      const ok=document.execCommand("copy"); ta.remove(); return ok;
    }catch(_){ return false; }
  }
}
$("copy-dir").onclick = async ()=>{
  const ok=await copyText(SUGGEST_DIR);
  flash(ok?"建议目录已复制，可粘到系统对话框定位":"复制失败，请手动选中上面的路径", ok?"ok":"warn");
};
$("copy-path").onclick = async ()=>{
  if(!lastExportPath){ flash("还没有导出过，先点「导出标注草案」","warn"); return; }
  const ok=await copyText(lastExportPath);
  flash(ok?"本次保存路径已复制":"复制失败，请手动选中下方路径文本", ok?"ok":"warn");
};
$("copy-json").onclick = async ()=>{
  if(!lastExportedText){ flash("还没有导出过；先点「导出标注草案」","warn"); return; }
  const ok=await copyText(lastExportedText);
  flash(ok?"JSONL 内容已复制，可直接粘贴保存":"复制失败，请展开报告卡片手动选中文本框", ok?"ok":"warn");
};
$("pick-dir").onclick = async ()=>{
  if(!window.showDirectoryPicker){
    flash("当前环境不允许选择文件夹（预览面板 / iframe 常限制此权限）：请试「另存为…」或「复制 JSONL 内容」","warn"); return;
  }
  try{
    dirHandle=await window.showDirectoryPicker({mode:"readwrite"});
    fileHandle=null; updateDirLabel(); saveDirHandle(dirHandle);
    flash("已选文件夹："+dirHandle.name+"。之后导出会直接写进去，文件名取上面的输入框","ok");
  }catch(e){ if(e.name!=="AbortError") flash("选择文件夹失败："+e.message,"warn"); }
};
$("save-as").onclick = async ()=>{
  if(!window.showSaveFilePicker){ flash("当前环境不允许另存为：请用「复制 JSONL 内容」兜底","warn"); return; }
  try{
    fileHandle=await window.showSaveFilePicker({suggestedName:currentExportName()});
    dirHandle=null; updateDirLabel();
    flash("已选文件："+fileHandle.name,"ok");
  }catch(e){ if(e.name!=="AbortError") flash("另存为失败："+e.message,"warn"); }
};
$("clear-dir").onclick = ()=>{
  dirHandle=null; fileHandle=null; updateDirLabel();
  flash("已清除，导出回到浏览器默认下载","ok");
};
async function writeOut(fname, text){
  if(dirHandle){
    const fh=await dirHandle.getFileHandle(fname,{create:true});
    const w=await fh.createWritable(); await w.write(text); await w.close();
    return {mode:"dir", path:dirHandle.name+"\\"+fname,
            detail:"已直接写入你选择的文件夹（浏览器不提供其完整路径；查找提示见「建议目录」）"};
  }
  if(fileHandle){
    const w=await fileHandle.createWritable(); await w.write(text); await w.close();
    return {mode:"file", path:fileHandle.name,
            detail:"已直接写入你选择的文件（浏览器不提供其完整路径）"};
  }
  download(fname,text);
  return {mode:"download", path:fullSuggestPath(fname),
          detail:"走浏览器默认下载；网页读不到浏览器设置的真实下载目录，上面是按「建议目录」拼出的查找提示，不保证一致"};
}
/* 目录句柄跨刷新保留（浏览器允许时）；失败则只在本次会话有效 */
function openIDB(){
  return new Promise((resolve,reject)=>{
    try{
      const r=indexedDB.open("drawmind_wb_handles",1);
      r.onupgradeneeded=()=>{ try{ r.result.createObjectStore("h"); }catch(_){} };
      r.onsuccess=()=>resolve(r.result); r.onerror=()=>reject(r.error);
    }catch(e){ reject(e); }
  });
}
async function saveDirHandle(h){
  try{
    const db=await openIDB();
    await new Promise((res,rej)=>{ const tx=db.transaction("h","readwrite");
      tx.objectStore("h").put(h,"dir"); tx.oncomplete=res; tx.onerror=()=>rej(tx.error); });
    db.close();
  }catch(_){}
}
async function loadDirHandle(){
  try{
    const db=await openIDB();
    const h=await new Promise((res,rej)=>{ const tx=db.transaction("h","readonly");
      const q=tx.objectStore("h").get("dir"); q.onsuccess=()=>res(q.result); q.onerror=()=>rej(q.error); });
    db.close();
    if(h && h.queryPermission && await h.queryPermission({mode:"readwrite"})==="granted"){
      dirHandle=h; updateDirLabel();
    }
  }catch(_){}
}
loadDirHandle();

function buildDraft(){
  const fields={};
  FIELD_KEYS.forEach(k=>{ const f=state.fields[k]; fields[k]={value:f.value.trim()||null,status:f.status,note:f.note||""}; });
  const engineering_items = state.items.map(it=>{
    let v = null;
    if(it.value !== "" && it.value !== null){
      v = (it.value !== "" && !isNaN(Number(it.value))) ? Number(it.value) : it.value;
    }
    const o={ ...(it.structured||{}), type:it.type, raw_text:it.raw_text, value:v,
      unit:(it.unit.trim()||null), confidence:it.confidence, box:it.box,
      // 人工确认过才写 manual；导入的 AI 粗框保持 coarse，避免自动「洗白」
      box_precision:(it.box_precision||"manual"), region:it.region, note:it.note||"" };
    if(it.uncertain){ o.uncertain=true; o.uncertain_reason=it.note||"人工标注时判为存疑，需复核定稿"; }
    return o;
  });
  const src=state.prelabel_source, cal=state.calibration;
  const adj = state.box_adjustments || [];
  const coarse=engineering_items.filter(i=>i.box_precision==="coarse").length;
  const notes=[];
  if(src){
    const isAI=/agent/i.test(String(src.annotation_source||""));
    notes.push("本图初始条目来自" + (isAI ? "AI 预标注" : "已有") + "草案（文件：" + src.file
      + "，annotation_source=" + src.annotation_source + "，导入 " + src.items
      + " 条），由人工逐条回看原图核对原文/类型/字段后署名；不是从零抄录，"
      + "草案原有的备注文字不构成人工签字证据。");
    if(isAI) notes.push("该草案由 AI 生成，人工核对不等于独立重新标注；真值仍需两名不同复核人签字。");
  }else{
    notes.push("本文件由人工从空白工作台拖拽标注产生，原文由人工抄录，框为人工拖拽；仍需复核人回看原图确认边界。");
  }
  if(cal){
    notes.push("校准留痕：" + cal.at + " 由 " + cal.by + " 声明已逐条回看原图，批量把 "
      + cal.count + " 条框从 coarse 记为 manual；这是人工动作记录，不代替两名复核人签字。");
  }
  if(coarse){
    notes.push("仍有 " + coarse + " 条框标 coarse（未经人工校准），gate 会据此阻断；"
      + "定位真值不可用，须逐条回看原图确认边界后再导出。");
  }
  if(adj.length){
    const mv = adj.filter(a=>a.mode==="move").length, rs = adj.length - mv;
    notes.push("框调整留痕：人工在图上直接拖动/拉伸了 " + adj.length + " 条框（移动 " + mv
      + " / 缩放 " + rs + "），调整后自动记为 manual；每条的原框、新框、时间、操作者见 box_adjustments。");
  }
  notes.push("图上没有的标题栏字段留空（value=null / status=absent）：Part Number 不是图号、项目名不是 title，不自动代填。");
  notes.push("未经复核签字，不是真值，不进 test split、不计入成绩。");
  // 底图名必须跟当前实际显示的图，不能写死成模板初始图（024001 曾写成 001001）
  notes.push("底图为 " + (CURRENT.image || META.image || "sample_2400.png") + "；正式入库若换更高清底图，归一化坐标比例一致、无需重标。");
  const ds = state.dataset || {};
  return {
    ...META,
    // 通用模式：来源/许可/分组由「数据集信息」统一填，任意图纸都能用
    ...(GENERIC ? {
      source: ds.source || "", license: ds.license || "",
      license_url: ds.license_url || "", group: ds.group || "",
      kind: ds.kind || "real",
    } : {}),
    // 底图信息跟随「当前真正显示的那张图」，而不是写死在 HTML 里的初始图
    sample_id:CURRENT.sample_id, image:CURRENT.image,
    image_width:CURRENT.image_width, image_height:CURRENT.image_height,
    file_sha256:CURRENT.file_sha256, box_space:CURRENT.box_space,
    ...(src ? {prelabel_source:src} : {}),
    ...(cal ? {calibration:cal} : {}),
    ...(adj.length ? {box_adjustments:adj} : {}),
    annotation_source:"human_draft", annotator:state.annotator||"(未填标注者)",
    review_status:"unreviewed", reviewers:[], label_version:0, split:"dev",
    fields, engineering_items, notes,
  };
}
/* ---------- 导出前校验：把 check_submission.py 的结构检查搬进页面 ----------
   目标：一次点击就产出可直接交付的文件，并在页面给出完整报告，不再要求导出后跑脚本。 */
function validateDraft(row){
  const blocking=[], warnings=[], info=[];
  const items=row.engineering_items||[], fields=row.fields||{};
  if(imageMismatch) blocking.push("底图与草案不一致：当前显示 " + (imageMismatch.cur||"?")
    + "，草案属于 " + imageMismatch.want + " —— 请更换底图或导入对应草案；"
    + "在错图上核对标注没有意义，导出已暂停");
  if(GENERIC){
    if(!CURRENT.image || !CURRENT.image_width)
      blocking.push("还没有选择图纸：请先点「选择图纸…」选一张 PNG/JPG");
    if(!String(row.sample_id||"").trim())
      blocking.push("sample_id 为空：请在「本图 sample_id」填一个唯一标识（会写进 JSONL）");
    if(!String((state.dataset||{}).source||"").trim())
      warnings.push("source 为空：入库追溯会缺来源，建议在「数据集信息」里填一次");
    if(!String((state.dataset||{}).license||"").trim())
      warnings.push("license 为空：授权不明，真正入库前必须补");
    if(!String((state.dataset||{}).group||"").trim())
      warnings.push("group 为空：同产品/同模板的图必须同组，否则封存会误判独立样本");
  }
  if(!row.annotator || row.annotator==="(未填标注者)")
    blocking.push("没填标注者名字（复核时无法判断谁不能复核自己）");
  if(!items.length) blocking.push("没有任何工程条目");
  items.forEach((it,i)=>{
    const n=i+1;
    if(!String(it.raw_text||"").trim()) blocking.push(`条目 ${n} 缺 raw_text（原文必须逐字抄录）`);
    const b=it.box;
    if(!(Array.isArray(b) && b.length===4 && b.every(v=>typeof v==="number" && isFinite(v))
        && b[0]<b[2] && b[1]<b[3] && b.every(v=>v>=0 && v<=1)))
      blocking.push(`条目 ${n} 的 box 不是合法归一化框`);
    if(it.region && !REGIONS.includes(it.region)) blocking.push(`条目 ${n} 的 region=${it.region} 不在契约枚举`);
    if(it.uncertain && !String(it.uncertain_reason||"").trim()) blocking.push(`条目 ${n} 标了 uncertain 却没写原因`);
    if(it.box_precision==="coarse") warnings.push(`条目 ${n} 的框仍是 coarse：gate 会拦，不能当定位真值`);
  });
  FIELD_KEYS.forEach(k=>{
    const f=fields[k];
    if(!f){ blocking.push(`标题栏字段 ${k} 缺失（图上没有也要显式标 absent）`); return; }
    if(!String(f.status||"").trim()) blocking.push(`标题栏字段 ${k} 没填 status`);
    if(f.status==="present" && (f.value===null || f.value==="")) blocking.push(`标题栏字段 ${k} 标了 present 却没有值`);
    if(f.status==="absent" && f.value!==null && f.value!=="") warnings.push(`标题栏字段 ${k} 标了 absent 却填了值：图上没有应留空`);
  });
  if(fields.drawing_number && fields.part_number && fields.drawing_number.value
     && fields.drawing_number.value===fields.part_number.value)
    warnings.push("drawing_number 与 part_number 相同：确认没有把 Part Number 当图号");
  if(fields.title && fields.title.value && /thelio\s*mega/i.test(String(fields.title.value)))
    warnings.push("title 填了项目名 Thelio Mega：项目名不是零件名，应留空");
  const absent=FIELD_KEYS.filter(k=>fields[k] && fields[k].status==="absent");
  const coarse=items.filter(i=>i.box_precision==="coarse").length;
  const unc=items.filter(i=>i.uncertain).length;
  info.push(`标题栏留空字段 ${absent.length} 个：${absent.join("、")||"—"}（图上没有就留空，不自动代填）`);
  info.push(`草案身份：annotation_source=${row.annotation_source}、review_status=${row.review_status}、签字 ${row.reviewers.length} 人、label_version=${row.label_version} —— 正常草案，不是真值`);
  info.push(`统计：条目 ${items.length} 条、粗框 ${coarse} 条、uncertain ${unc} 条`);
  return {blocking,warnings,info,stats:{items:items.length,coarse,unc,absent:absent.length}};
}
let lastReportText = "";
function reportText(v, digest, bytes, exported, fname, saveInfo){
  const L=[];
  L.push("标注草案导出校验报告 · " + (META.sample_id || "System76"));
  L.push("时间：" + new Date().toLocaleString("zh-CN"));
  L.push("文件：" + fname + "（单行 JSONL，UTF-8，" + bytes + " 字节）");
  L.push("当前底图：" + CURRENT.image + "（" + (CURRENT.part||"未指定") + "，"
    + (CURRENT.image_width||"?") + "×" + (CURRENT.image_height||"?") + "，sha256 "
    + (CURRENT.file_sha256 ? CURRENT.file_sha256.slice(0,16) + "…" : "未计算") + "）"
    + (imageMismatch ? " ⚠ 与草案不一致" : " · 与草案一致"));
  L.push("保存位置：" + (saveInfo ? saveInfo.path + " —— " + saveInfo.detail : "未导出"));
  L.push("建议目录（网页可给的完整路径提示）：" + SUGGEST_DIR);
  L.push("SHA256：" + (digest || "当前环境不支持计算（不影响文件可用性）"));
  L.push("结果：" + (exported ? "结构校验全部通过，已导出最终文件" : "结构校验未通过，已拦下导出")
    + (exported && v.stats.coarse ? "；但仍有 " + v.stats.coarse
       + " 条 coarse 框，gate 会据此阻断（结构合格 ≠ 可作真值）" : ""));
  L.push("");
  L.push("【1】结构自检：" + (v.blocking.length ? "阻塞 " + v.blocking.length + " 项" : "通过（0 阻塞）"));
  v.blocking.forEach(x=>L.push("  [阻塞] " + x));
  L.push("  逐条校验了原文、归一化框、region 枚举、uncertain 原因、5 个标题栏字段的状态与值。");
  L.push("");
  L.push("【2】提醒：" + v.warnings.length + " 项");
  (v.warnings.length?v.warnings:["无"]).forEach(x=>L.push("  [提醒] " + x));
  L.push("");
  L.push("【3】口径确认：" + v.info.length + " 项");
  v.info.forEach(x=>L.push("  · " + x));
  L.push("");
  L.push("【4】下一步（不需要再运行任何脚本）");
  L.push("  导出的 JSONL 已是最终格式：单行、必填字段齐全、框与字段状态合法，可直接交给复核人。");
  L.push(v.stats.coarse
    ? "  ⚠ 还有 " + v.stats.coarse + " 条 coarse 框：回看原图后点「全部标记为已校准」或逐条勾选，再导出一次；否则 gate 会拦。"
    : "  框校准状态：全部已人工确认，gate 的「粗框」阻断项已消除。");
  L.push("  仍缺的是人：两名与标注者不同的复核人回看原图、校准/定稿，再由复核人签发真值。");
  L.push("  复核人命令（下一人工环节，非导出后必跑）：");
  L.push("    python tools/annotation_draft.py promote --draft 标注草案.jsonl --reviewer B --reviewer C --out 真值.jsonl");
  L.push("    python tools/annotation_draft.py gate --draft 真值.jsonl");
  L.push("  单张图仍不是数据集：还需 20 张规模 + 第二个独立来源才能划 test split。");
  return L.join("\n");
}
function renderReport(v, digest, bytes, exported){
  const tag=$("report-tag");
  tag.className = "tag " + (exported ? "blue" : "amber");
  tag.textContent = exported ? (v.stats.coarse ? "已导出 · 仍有粗框" : "已导出 · 校验通过") : "已拦下导出";
  const ul = arr => arr.length ? arr.map(x=>"<li>"+esc(x)+"</li>").join("") : "<li>无</li>";
  $("report-body").innerHTML =
    "<div class='report " + (exported?"":"bad") + "'>"
    + "<h3>【1】结构自检 · " + (v.blocking.length?"<span class='bad'>阻塞 "+v.blocking.length+" 项</span>":"<span class='ok'>通过</span>") + "</h3>"
    + "<ul>" + ul(v.blocking) + "</ul>"
    + "<h3>【2】提醒 · " + v.warnings.length + " 项</h3><ul class='warn'>" + ul(v.warnings) + "</ul>"
    + "<h3>【3】口径确认</h3><ul>" + ul(v.info) + "</ul>"
    + "<h3>【4】交付状态</h3><ul>" + ul(exported
        ? ["已导出最终单行 JSONL（" + bytes + " 字节），SHA256：" + (digest||"当前环境不支持计算"),
           "无需再运行任何脚本；报告只在本页显示，不污染交付文件",
           "剩余工作属于下一人工环节：两名不同复核人签字 + promote 签发"]
        : ["结构未通过，未生成文件；请按上面阻塞项改完再导出"]) + "</ul>"
    + "</div><pre id='report-pre'>" + esc(lastReportText) + "</pre>";
}
$("export-draft").onclick = async ()=>{
  const draft=buildDraft();
  // JSONL 必须一行一条；annotation_draft.py 按行解析，pretty-print 会失败。
  const text=JSON.stringify(draft)+"\n";
  const bytes=new TextEncoder().encode(text).length;
  const fname=currentExportName();
  const v=validateDraft(draft);
  let digest=null;
  try{
    if(window.crypto && crypto.subtle)
      digest=[...new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text)))]
        .map(b=>b.toString(16).padStart(2,"0")).join("");
  }catch(e){ digest=null; }
  // 内容先落到页面，就算后面写文件失败也不会丢
  lastExportedText=text; $("last-json").value=text;
  if(v.blocking.length){
    lastReportText=reportText(v,digest,bytes,false,fname,null);
    renderReport(v,digest,bytes,false);
    $("report-card").scrollIntoView({behavior:"smooth",block:"nearest"});
    flash("导出被拦下："+v.blocking.length+" 项结构问题，见下方校验报告","warn");
    return;
  }
  let saveInfo;
  try{ saveInfo=await writeOut(fname,text); }
  catch(e){
    lastReportText=reportText(v,digest,bytes,false,fname,null);
    renderReport(v,digest,bytes,false);
    flash("写入失败："+e.message+"；可点「复制 JSONL 内容」手动保存","warn");
    return;
  }
  window.__lastDraft=draft;
  lastExportPath=saveInfo.path;
  $("export-path").innerHTML = "<b>本次保存：</b>" + esc(saveInfo.path)
    + "<br><span style='color:var(--muted)'>" + esc(saveInfo.detail) + "</span>";
  lastReportText=reportText(v,digest,bytes,true,fname,saveInfo);
  renderReport(v,digest,bytes,true);
  $("report-card").scrollIntoView({behavior:"smooth",block:"nearest"});
  flash("已导出 "+fname+"（"+v.stats.items+" 条）→ "+saveInfo.path
    + (v.stats.coarse ? "；仍有 "+v.stats.coarse+" 条粗框，gate 会拦，请先校准再重导" : ""),
    v.stats.coarse ? "warn" : "ok");
};
async function exportProgress(){
  const name=siblingName("_进度.json");
  const info=await writeOut(name, JSON.stringify(state,null,2)+"\n");
  flash("进度已导出到 "+info.path+"，下次用「导入进度」接着标。","ok");
}
$("export-progress").onclick = exportProgress;
function buildIntakePreview(row){
  const out={...row};
  // dataset_seal 要 fields 列表，且 FIELD_STATUSES 不含 "present"：有值就留空 status
  out.fields=FIELD_KEYS.filter(k=>row.fields[k]).map(k=>({
    type:k, value:row.fields[k].value,
    status:row.fields[k].status==="present"?"":row.fields[k].status }));
  out.engineering_items=row.engineering_items.map(it=>({...it,
    region:REGIONS.includes(it.region)?it.region:"drawing_area"}));
  out.label_version=1; out.split="dev"; out.box_space="normalized";
  out.notes=[...(row.notes||[]),"仅格式预览：fields 转列表、status 口径转换；未经两名复核人签字，不可用于入库。"];
  return out;
}
$("export-intake").onclick = async ()=>{
  const v=validateDraft(buildDraft());
  if(v.blocking.length){ flash("草案还有 "+v.blocking.length+" 项结构问题，先导出主草案看报告","warn"); return; }
  const name=siblingName("_入库格式预览.jsonl");
  const info=await writeOut(name, JSON.stringify(buildIntakePreview(buildDraft()))+"\n");
  flash("已另存入库格式预览到 "+info.path+"（仅格式，未签字前不可入库）。","ok");
};
$("copy-report").onclick = async ()=>{
  if(!lastReportText){ flash("还没有报告，先点「导出标注草案」","warn"); return; }
  try{ await navigator.clipboard.writeText(lastReportText); }
  catch(e){
    const ta=document.createElement("textarea"); ta.value=lastReportText;
    document.body.appendChild(ta); ta.select(); document.execCommand("copy"); ta.remove();
  }
  flash("校验报告已复制","ok");
};
$("restore-progress").onclick = ()=>restore(true);
/* 批量校准：只做「人工显式声明 + 留痕」，不根据备注文字或导入来源自动升级框。
   用户已逐条回看原图后仍需亲手点一次，避免逐条点 7 次的机械劳动，也避免一键洗白。 */
$("calibrate-all").onclick = ()=>{
  const pending=state.items.filter(i=>i.box_precision==="coarse");
  if(!pending.length){ flash("没有待校准的框","ok"); return; }
  if(!state.annotator.trim()){ flash("请先填标注者：校准声明要署名","warn"); return; }
  if(!confirm("声明：你已逐条回看原图，确认这 " + pending.length + " 条框的边界都无误？\n\n"
    + "这会把它们从 coarse 记为 manual，并写入「谁、何时、声明校准几条」的留痕。\n"
    + "仅在确实逐条核对过之后点击；这不是一键通过，也不代替两名复核人签字。")) return;
  pending.forEach(i=>{ i.box_precision="manual"; });
  state.calibration={ at:new Date().toLocaleString("zh-CN"), by:state.annotator.trim(),
                      count:pending.length, action:"declared_visual_recheck" };
  save(); render();
  flash("已记录：" + state.calibration.by + " 声明逐条回看原图并校准 " + pending.length + " 条框（已留痕）","ok");
};
$("reset-progress").onclick = ()=>{
  if(!confirm("清空当前进度？建议先点「导出进度」留底。此操作不可撤销。")) return;
  state={ annotator:"", fields:Object.fromEntries(FIELD_KEYS.map(k=>[k,{value:"",status:"absent",note:""}])),
          items:[], selected:null, seq:1, saved_at:0, prelabel_source:null, calibration:null,
          box_adjustments:[], image_key:CURRENT.part,
          // 清空条目不该抹掉这一批的许可/来源，否则通用模式要重填
          dataset: state.dataset, sample_id: state.sample_id };
  restoredFrom=""; lastReportText=""; save(); render();
  flash("进度已清空","ok");
};
$("import").onclick = ()=>$("file").click();
function applyDraft(obj, preloadMode, sourceName){
  syncImageForDraft(obj);   // 先把底图切到草案所属那张，再载入条目/框
  // 记录来源链：无论预载还是手动导入，都不能把机器草案写成「人工从零抄录」
  state.prelabel_source = {
    file: sourceName || (preloadMode ? "工作台内预载草案" : "导入的草案文件"),
    annotation_source: obj.annotation_source || "unknown",
    items: (obj.engineering_items||[]).length,
    imported_at: new Date().toLocaleString("zh-CN"),
  };
  state.calibration = null;   // 换了一份草案，旧的校准声明不再有效
  state.box_adjustments = []; // 旧草案的框调整记录也不能挂到新草案上
  // 必须人工署名：预载 AI 草案一律清空；手动导入时保留当前操作者，不被草案署名覆盖。
  // 只有在当前还没署名、且草案署名是机器标识时才清空，避免机器替人签字。
  const machineName = /^(workbuddy-agent|agent|ai|bot|machine|prelabel|system)$/i
    .test(String(obj.annotator||"").trim());
  const hadOwnName = !!String(state.annotator||"").trim();
  if(preloadMode) state.annotator = "";
  else if(!hadOwnName) state.annotator = machineName ? "" : (obj.annotator || "");
  if(obj.fields) FIELD_KEYS.forEach(k=>{ if(obj.fields[k])
    state.fields[k]={value:obj.fields[k].value||"",status:obj.fields[k].status||"absent",note:obj.fields[k].note||""}; });
  state.items = obj.engineering_items.map(it=>({
    id:state.seq++, raw_text:it.raw_text||"", type:it.type||"linear", value:it.value??"", unit:it.unit||"",
    // 保留草案已有的结构化字段（数量/公差/螺纹/配合/深度等），改框或刷新后导出时原样带回。
    structured:Object.fromEntries(
      ["quantity", "tolerance", "thread", "fit_code", "depth", "through", "roughness", "tolerance_grade", "extra_values", "structured_fields"]
        .filter(key=>Object.hasOwn(it,key))
        .map(key=>[key,it[key]])),
    confidence:it.confidence||"high", uncertain:!!it.uncertain, note:it.note||it.uncertain_reason||"",
    region:REGIONS.includes(it.region)?it.region:"drawing_area",
    // 导入/预载的 AI 框未经人工确认，保留 coarse；不能默认升级成 manual
    box_precision:it.box_precision||"coarse",
    box:it.box||[0,0,0.01,0.01] }));
  state.selected=null;
  flash(preloadMode
    ? `已预载草案 ${state.items.length} 条（${obj.annotation_source||"来源未标"}）：请填标注者、逐条回看原图并勾选框校准`
    : `已导入草案 ${state.items.length} 条，请逐条回看原图核对`
      + (!hadOwnName && machineName ? "；草案原署名是机器标识，已清空，请填人工标注者" : ""), "ok");
}
function readDoc(f){
  return new Promise((res,rej)=>{
    const r=new FileReader();
    r.onload=()=>{
      try{
        const raw=String(r.result).trim();
        res(raw.startsWith("[") ? JSON.parse(raw)[0]
          : (raw.includes("\n")&&raw.includes("{") ? JSON.parse(raw.split("\n")[0]) : JSON.parse(raw)));
      }catch(e){ rej(e); }
    };
    r.onerror=()=>rej(r.error||new Error("读文件失败"));
    r.readAsText(f,"utf-8");
  });
}
function restoreImageKey(key){
  const k=(key||"").toUpperCase();
  if(!k || k===CURRENT.part) return;
  const entry=IMAGE_LIBRARY && IMAGE_LIBRARY[k];
  if(entry){ setCurrentImage(entry); return; }
  // 手动选过的图无法跨刷新恢复（dataURL 不入库），如实提示重选，不假装一致
  imageMismatch={want:k, cur:CURRENT.part||CURRENT.image||"（默认底图）"};
  updateImageBar();
  if(GENERIC) syncGenericUi();
  flash("上次用的是 " + k + " 的图，刷新后浏览器无法自动恢复图片：请点「"
        + (GENERIC ? "选择图纸" : "更换底图") + "…」重新选择","warn");
}
$("file").onchange = async e=>{
  const files=Array.from(e.target.files||[]);
  e.target.value="";
  if(!files.length) return;
  const doc=files.find(f=>/\.(json|jsonl)$/i.test(f.name));
  const img=files.find(f=>/\.(png|jpe?g)$/i.test(f.name));
  try{
    const obj = doc ? await readDoc(doc) : null;
    // 多选「草案 + 图片」时以草案所属零件号为准配对，图片名可以随意
    if(img) await applyImageFile(img, obj ? (partOf(obj)||"").toUpperCase() : "");
    if(obj){
      if(obj.items && obj.fields){
        state={...state,...obj,selected:null};
        // 旧版进度文件没有来源链字段，别把当前工作台的来源误挂上去
        state.prelabel_source = obj.prelabel_source ?? null;
        state.calibration = obj.calibration ?? null;
        state.box_adjustments = obj.box_adjustments ?? [];
        restoreImageKey(obj.image_key);
        flash("进度已导入","ok");
      }
      else if(obj.engineering_items){ applyDraft(obj, false, doc.name); }
      else throw new Error("不认识的文件格式");
    }else if(!img){ throw new Error("请选择 .jsonl 草案或 .png 底图"); }
    save(); render();
  }catch(err){ flash("导入失败："+err.message,"warn"); }
};
$("pick-image").onclick = ()=>$("image-file").click();
$("image-file").onchange = async e=>{
  const f=e.target.files[0]; e.target.value="";
  if(!f) return;
  try{ await applyImageFile(f, imageMismatch?imageMismatch.want:""); save(); render(); }
  catch(err){ flash("换图失败："+err.message,"warn"); }
};

const hadProgress = restore(false);
if(!hadProgress && PRELOAD) applyDraft(PRELOAD, true, "工作台内预载 AI 文字层草案");
else if(hadProgress) restoreImageKey(state.image_key);
render();
initGeneric();
persist();
if(hadProgress) flash("已恢复上次进度（" + fmtTime(lastSavedAt) + "）","ok");
if(storageMode === "none") flash("本机自动保存不可用：进度已写进网址，建议点「导出进度」留底","warn");
window.__workbench = { get state(){return state;}, buildDraft, exportProgress,
                       validateDraft, restore, persist, applyDraft,
                       get exportName(){return currentExportName();},
                       get lastExportPath(){return lastExportPath;},
                       get lastExportedText(){return lastExportedText;},
                       get suggestDir(){return SUGGEST_DIR;},
                       setDirHandle(h){ dirHandle=h; fileHandle=null; updateDirLabel(); },
                       setFileHandle(h){ fileHandle=h; dirHandle=null; updateDirLabel(); },
                       get targetMode(){return targetInfo().mode;},
                       get currentImage(){return {...CURRENT};},
                       get imageMismatch(){return imageMismatch;},
                       get libraryKeys(){return Object.keys(IMAGE_LIBRARY||{});},
                       librarySrcInfo(part){ const e=IMAGE_LIBRARY[(part||"").toUpperCase()];
                         return e ? {len:e.src.length, tail:e.src.slice(-120), sha256:e.sha256} : null; },
                       setImage(entry){ setCurrentImage(entry); },
                       get storageMode(){return storageMode;} };
</script></body></html>
"""

import argparse
import html as html_lib
from PIL import Image

SOURCE = "System76 / Thelio Mega R1 production drawings (2020)"
LICENSE_URL = "https://creativecommons.org/licenses/by-sa/4.0/"
GROUP = "s76-thelio-mega-r1"
# 统一的建议导出目录：25 个工作台都提示这里，导出的文件集中、我也能直接读到
EXPORTS_DIR = HERE.parent / "exports"

PILOT_HINT = """<p style="margin:5px 0">主视图 <code>174</code> / <code>477</code> / <code>Ø19.5</code>；左下通用公差表
  <code>X ±1.0 / .X ±.50 / .XX ±.15 / ANGLE ±2.0</code>（单位 MM）；标题栏
  <code>Part Number MGAALU-001001</code>、<code>Scale 1:3</code>、<code>Date 09/11/20</code>、
  <code>Rev. 1</code>、<code>Sheet 1</code>、<code>Drawn Lindsey Cross</code>、Revision History <code>Initial Release</code>。
  <b>注意</b>：图上没有单独的「图号」栏、没有材料牌号、<code>Thelio Mega</code> 是 Project 名 —— 这些字段一律留空。</p>"""


# 只对 System76 这张图成立的口径，通用工作台生成时直接剔除（不是靠 CSS 隐藏）
S76_ONLY_BLOCK = """<h3>这张图已定口径（2026-11-05 人工复核结论）</h3>
  <ul>
    <li>通用公差表 <b>4 行各算独立条目</b>（<code>X ±1.0</code> / <code>.X ±.50</code> / <code>.XX ±.15</code> / <code>ANGLE ±2.0</code>）；表头不单列。</li>
    <li><code>Ø19.5</code> 是<b>孔径</b>，类型仍记 <code>diameter</code>（按 annotation.md 孔轴属性不作为评分维度）。</li>
    <li>标题栏：<code>drawing_number</code> / <code>title</code> / <code>material</code> 图上没有 → 留空 absent；
        <code>part_number=MGAALU-001001</code>、<code>scale=1:3</code> 照原文填 present。</li>
    <li>AI 草案的框经人工复核<b>位置无异议、无漏标</b>，但导入后仍保持 coarse，需要逐条确认才升级 manual。</li>
  </ul>"""


GENERIC_HINT = """<p style="margin:5px 0"><b>队友怎么用</b>：这一个 HTML 文件就能标任意工程图，
  不需要项目环境、不联网、不上传任何内容。<br>
  1) 点「选择图纸…」选一张 PNG/JPG；2) 填「本图 sample_id」（默认取文件名，可改）；
  3) 在「数据集信息」里填一次 source / license / group（本批次共用，自动记住）；
  4) 有 AI/他人草案就「导入草案」自动配对，没有就从空白拖框；5) 导出 —— 文件名自动带
  <code>sample_id_标注者</code>，多人各自导出的文件不会互相覆盖。<br>
  <b>多人协作</b>：换机器继续用「导出进度 / 导入进度」接力；进度按 sample_id 分开保存。<br>
  <b>和项目内工作台同一套校验</b>：AI 草案的框默认 <code>coarse</code>、必须逐条回看原图校准；
  图文不一致会拦下导出；来源链（<code>prelabel_source</code> / <code>calibration</code>）如实写入。<br>
  <b>它不是真值工具</b>：导出的仍是 <code>human_draft</code>，需要两名不同复核人签字才成真值。</p>"""


LIBRARY_HINT = """<p style="margin:5px 0"><b>这是 25 图通用工作台</b>：内嵌全部 25 张底图，
  导入任意一张的 <code>.jsonl</code> 草案时，会按零件号<b>自动切换到对应图纸</b>再载入条目与框，
  不会把 B 图的标注叠在 A 图上。当前显示第 1 张，导出文件名也会随图纸自动改成对应零件号。<br>
  顶部「当前底图」条会显示图片名、尺寸与 sha256；一旦图文不一致，页面会红条警示并<b>拦下导出</b>。
  若导入的图不在内置 25 张里，可点「更换底图…」选本地 PNG，或一次选中「草案 + PNG」两个文件一起导入。<br>
  <b>本页一次标一张</b>：导入另一张的草案会<b>替换当前未导出的条目</b>（底图与导出名随之切换），
  换图前请先点「导出进度」留底；本页进度与单图工作台分开保存，不会互相串台。<br>
  <b>注意</b>：25 张同产品同模板同绘制人必须整批归一个 group，不能拆 train/test。</p>"""


def pick_preload(part: str, out_dir: Path, preload_dir: Path | None) -> tuple[dict, str]:
    """优先用人工导出的草案预载（标注end 优先于 标注草案），没有才回退机器草案。

    2026-11-08 复核口径定案：复核人看到的工作台必须是人工核对过的那一版，
    不能是 screen/batch/drafts 里条目数更少的机器文字层草案。
    """
    candidates: list[Path] = []
    if preload_dir is not None:
        candidates += [preload_dir / f"{part}_标注end.jsonl",
                       preload_dir / f"{part}_标注草案.jsonl"]
    candidates.append(out_dir / "drafts" / f"{part}.jsonl")
    for path in candidates:
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8").splitlines()[0]), path.name
    raise FileNotFoundError(f"{part}: 找不到任何可用草案，查过 {[str(p) for p in candidates]}")


def batch_hint(part: str, draft: dict, preload_name: str = "") -> str:
    n = len(draft["engineering_items"])
    obs = len(draft.get("extra_observations", []))
    dims = " / ".join(f"<code>{html_lib.escape(i['raw_text'])}</code>"
                      for i in draft["engineering_items"] if i["type"] != "tolerance")[:600]
    src = str(draft.get("annotation_source", "unknown"))
    provenance = (f"<p style=\"margin:5px 0;background:#eff4ff;padding:7px 10px;border-radius:6px\">"
                  f"<b>预载来源：<code>{html_lib.escape(preload_name)}</code></b> · "
                  f"<code>annotation_source={html_lib.escape(src)}</code> · 共 <b>{n} 条</b>。"
                  f"若与总览页的条数不同，<b>以本工作台预载为准</b>（B 侧 113 条定稿口径）。</p>")
    if src == "human_draft":
        caution = ("<b>注意</b>：这是 B 侧 113 条定稿候选，原文由人工逐条抄录，但<b>还不是真值</b>；"
                   "请复核人<b>本人</b>对照原图逐条确认原文 / 类型 / 数量 / 单位 / 框，"
                   "不要用 AI、OCR 或文字层比对代查。"
                   "单位：线性 / 直径 / 螺纹 / 线性公差为 <code>mm</code>，"
                   "角度公差（ANGLE）为 <code>deg</code>。")
    else:
        caution = ("<b>注意</b>：机器草案来自 PDF 嵌入文字层，<b>不是视觉核验</b>；"
                   "请逐条回看原图确认原文与框。单位：线性 / 直径为 <code>mm</code>，"
                   "角度公差为 <code>deg</code>。")
    return (provenance
            + f"<p style=\"margin:5px 0\">本图已预载 <b>{n} 条</b>条目"
            f"（另有 {obs} 条其它文字观察，<b>不导入工作台</b>，见总览页），其中 4 行通用公差表各自独立。"
            f"尺寸原文：{dims or '—'}。<br>{caution}<br>"
            f"图上没有图号 / 名称 / 材料，一律留空，"
            f"Part Number 不是图号、Project 名不是 title。</p>")


# 1×1 透明 PNG：通用模式尚无图纸时占位，避免 <img src=""> 触发对当前页的请求
BLANK_PNG = ("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==")


def render_html(img_path: Path | None, out_path: Path, meta: dict, preload: dict | None,
                export_name: str, heading: str, hint: str, guide_open: bool = True,
                legacy_migrate: bool = True, library: dict | None = None,
                storage_scope: str = "", generic: bool = False,
                suggest_dir: str | None = None, s76_only: str = "") -> None:
    EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
    if img_path is None:
        img_b64, img_name, sha, w, h = BLANK_PNG, "", "", 0, 0
    else:
        raw = img_path.read_bytes()
        img_b64 = base64.b64encode(raw).decode("ascii")
        img_name, sha = img_path.name, hashlib.sha256(raw).hexdigest()
        with Image.open(img_path) as im:
            w, h = im.size
    meta = {**meta, "image": img_name, "image_width": w, "image_height": h,
            "file_sha256": sha, "box_space": "normalized"}
    parts = [
        ("__IMG__", img_b64),
        ("__META__", json.dumps(meta, ensure_ascii=False)),
        ("__PRELOAD__", json.dumps(preload, ensure_ascii=False) if preload else "null"),
        ("__EXPORT_NAME__", json.dumps(export_name, ensure_ascii=False)),
        ("__EXPORT_NAME_ATTR__", html_lib.escape(export_name, quote=True)),
        ("__PAGE_TITLE__", html_lib.escape(heading)),
        ("__HEADING__", html_lib.escape(heading)),
        ("__IMG_NAME__", html_lib.escape(img_name)),
        ("__DRAWING_HINT__", hint),
        ("__GUIDE_OPEN__", "open" if guide_open else ""),
        ("__LEGACY_MIGRATE__", "true" if legacy_migrate else "false"),
        ("__SUGGEST_DIR__", json.dumps(str(EXPORTS_DIR.resolve()) if suggest_dir is None
                                        else suggest_dir, ensure_ascii=False)),
        ("__HTML_PATH__", json.dumps(str(out_path.resolve()), ensure_ascii=False)),
        ("__IMAGE_LIBRARY__", json.dumps(library or {}, ensure_ascii=False)),
        ("__STORAGE_SCOPE__", json.dumps(storage_scope, ensure_ascii=False)),
        ("__GENERIC__", "true" if generic else "false"),
        ("__S76_ONLY__", s76_only),
    ]
    out = HTML
    for key, value in parts:
        assert key in out, f"模板缺占位符 {key}"
        out = out.replace(key, value)
    leftovers = [k for k in ("__IMG__", "__META__", "__PRELOAD__", "__EXPORT_NAME__",
                             "__EXPORT_NAME_ATTR__", "__PAGE_TITLE__", "__HEADING__",
                             "__IMG_NAME__", "__DRAWING_HINT__", "__GUIDE_OPEN__",
                             "__LEGACY_MIGRATE__", "__SUGGEST_DIR__", "__HTML_PATH__",
                             "__IMAGE_LIBRARY__", "__STORAGE_SCOPE__", "__GENERIC__",
                             "__S76_ONLY__") if k in out]
    assert not leftovers, f"占位符未替换干净：{leftovers}"
    out_path.write_text(out, encoding="utf-8")
    print(f"已生成 {out_path.name}，{len(out.encode('utf-8'))} 字节，"
          f"预载 {len(preload['engineering_items']) if preload else 0} 条")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--manifest", type=Path, help="批量 manifest.json；不给则只生成试点单图工作台")
    ap.add_argument("--out-dir", type=Path, help="批量输出目录（含 img/ drafts/）")
    ap.add_argument("--preload-dir", type=Path,
                    help="优先用该目录下 <零件号>_标注end.jsonl / <零件号>_标注草案.jsonl 作为预载（人工导出）")
    ap.add_argument("--generic", action="store_true", help="生成不绑定数据集的通用工作台（任意图纸/多人协作）")
    args = ap.parse_args()

    if args.generic:
        out = HERE.parent / "generic" / "通用标注工作台.html"
        out.parent.mkdir(parents=True, exist_ok=True)
        meta = {"sample_id": "", "kind": "real", "source": "", "license": "",
                "license_url": "", "group": "", "pdf_sha256": ""}
        render_html(None, out, meta, None, "标注草案.jsonl",
                    "通用标注工作台 · 任意图纸 / 多人协作", GENERIC_HINT,
                    guide_open=True, legacy_migrate=False,
                    storage_scope="::generic", generic=True, suggest_dir="")
        return 0

    if not args.manifest:
        meta = {
            "sample_id": "s76-MGAALU-001001", "kind": "real", "source": SOURCE,
            "license": "CC BY-SA 4.0", "license_url": LICENSE_URL,
            "commons_page": "https://commons.wikimedia.org/wiki/File:Thelio_Mega_R1_drawing_MGAALU-001001_R1.pdf",
            "pdf_sha256": "9ad7b856623bffcf5df49337e176166fe6dd2a93cd8272f0a31b7699bc25a591",
            "group": GROUP,
        }
        render_html(default_pilot_image(), OUT, meta, None, "MGAALU-001001_标注草案.jsonl",
                    "人工标注工作台 · System76 Thelio Mega R1 / MGAALU-001001", PILOT_HINT,
                    s76_only=S76_ONLY_BLOCK)
        return 0

    assert args.out_dir, "批量模式需要 --out-dir"
    data = json.loads(args.manifest.read_text(encoding="utf-8"))
    preload_counts: dict[str, int] = {}
    for m in data["items"]:
        part = m["part_number"]
        img = args.out_dir / "img" / f"{part}.png"
        draft, preload_name = pick_preload(part, args.out_dir, args.preload_dir)
        preload_counts[part] = len(draft["engineering_items"])
        meta = {
            "sample_id": f"s76-{part}", "kind": "real", "source": SOURCE,
            "license": "CC BY-SA 4.0", "license_url": LICENSE_URL,
            "commons_page": m.get("commons_page", ""),
            "pdf_sha256": m.get("pdf_sha256", ""),
            "group": GROUP,
        }
        render_html(img, args.out_dir / f"工作台_{part}.html", meta, draft,
                    f"{part}_标注草案.jsonl",
                    f"人工标注工作台 · System76 / {part}",
                    batch_hint(part, draft, preload_name),
                    guide_open=False, legacy_migrate=False, s76_only=S76_ONLY_BLOCK)

    # 通用工作台：内嵌 25 张底图，导入任意草案自动切图（解决「换 jsonl 不换图纸」）
    lib: dict = {}
    for m in data["items"]:
        part = m["part_number"]
        p = args.out_dir / "img" / f"{part}.png"
        raw = p.read_bytes()
        with Image.open(p) as im:
            w, h = im.size
        lib[part.upper()] = {
            "src": "data:image/png;base64," + base64.b64encode(raw).decode("ascii"),
            "image": p.name, "sha256": hashlib.sha256(raw).hexdigest(),
            "w": w, "h": h, "part": part.upper(), "sample_id": f"s76-{part}",
        }
    first = data["items"][0]["part_number"]
    first_draft, first_preload_name = pick_preload(first, args.out_dir, args.preload_dir)
    first_meta = {
        "sample_id": f"s76-{first}", "kind": "real", "source": SOURCE,
        "license": "CC BY-SA 4.0", "license_url": LICENSE_URL,
        "commons_page": data["items"][0].get("commons_page", ""),
        "pdf_sha256": data["items"][0].get("pdf_sha256", ""),
        "group": GROUP,
    }
    render_html(args.out_dir / "img" / f"{first}.png",
                args.out_dir / "通用工作台_25图.html", first_meta, first_draft,
                f"{first}_标注草案.jsonl",
                "通用标注工作台 · System76 25 张图纸（导入草案自动切图）",
                LIBRARY_HINT
                + f"<p style=\"margin:5px 0;background:#eff4ff;padding:7px 10px;border-radius:6px\">"
                  f"首张预载来源：<code>{html_lib.escape(first_preload_name)}</code>"
                  f"（{len(first_draft['engineering_items'])} 条）；导入任意一份草案时会自动切到对应图纸。</p>",
                guide_open=False, legacy_migrate=False, library=lib,
                storage_scope="::lib25")
    print(f"\n批量完成 {len(data['items'])} 个工作台 + 1 个 25 图通用工作台 → {args.out_dir}")
    if args.preload_dir:
        print(f"预载来源：{args.preload_dir}（优先人工导出）；"
              f"各图条目数：{preload_counts}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
