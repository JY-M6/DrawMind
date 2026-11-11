/* DrawMind 页面与证据视图验收（需要 Playwright + 已启动的应用）
 *
 * 运行：
 *   npm install --no-save playwright
 *   node tests/browser/ui.cjs
 * 环境变量：
 *   BASE_URL        默认 http://127.0.0.1:5000
 *   BROWSER_CHANNEL 默认空（用 Playwright 自带 chromium）；本机未装时可设 msedge
 */
const { chromium } = require("playwright");

const BASE = process.env.BASE_URL || "http://127.0.0.1:5000";
const OUT = process.env.SHOT_DIR || "";
const results = [];

function check(name, ok, extra) {
  results.push({ name, ok: !!ok });
  console.log((ok ? "PASS  " : "FAIL  ") + name + (extra !== undefined ? "  :: " + extra : ""));
}

async function launch() {
  const channel = process.env.BROWSER_CHANNEL || "";
  if (channel) return chromium.launch({ channel, headless: true });
  try {
    return await chromium.launch({ headless: true });
  } catch (error) {
    console.log("（未找到 Playwright 自带浏览器，回退到系统 Edge）");
    return chromium.launch({ channel: "msedge", headless: true });
  }
}

async function recognize(page) {
  await page.click(".sample-card");
  await page.waitForSelector("#preview-wrap:not(.hidden)");
  await page.waitForFunction(() => {
    const name = document.getElementById("file-name");
    return !!name && /mechanical_shaft/.test(name.textContent);
  }, { timeout: 15000 });
  await page.click("#submit-button");
  await page.waitForSelector("#result-content:not(.hidden)", { timeout: 20000 });
  await page.waitForFunction(() => document.querySelectorAll("#evidence-list .evidence-item").length > 0,
                             { timeout: 10000 });
  await page.waitForTimeout(400);
}

(async () => {
  const browser = await launch();
  const page = await browser.newPage({ viewport: { width: 1600, height: 1100 } });
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
  await page.goto(BASE);

  const shell = await page.evaluate(() => ({
    appbar: !!document.querySelector(".appbar"),
    cols: getComputedStyle(document.querySelector(".layout")).gridTemplateColumns.split(" ").length,
    panes: document.querySelectorAll(".layout > .pane").length,
    statusbar: !!document.querySelector(".statusbar .metric-strip"),
    metrics: document.querySelectorAll(".metric-strip .metric").length,
    docHead: !!document.querySelector(".doc-head"),
  }));
  check("顶部应用栏存在", shell.appbar);
  check("宽屏为三栏工作区（任务 / 图纸 / 检查器）", shell.cols === 3 && shell.panes === 3, shell.cols + " 列");
  check("底部状态栏承载指标", shell.statusbar);
  check("结果区有文档头与 8 项指标", shell.docHead && shell.metrics === 8, shell.metrics);

  await recognize(page);

  const st = await page.evaluate(() => {
    const g = (id) => (document.getElementById(id) || {}).textContent;
    const fs = (sel) => getComputedStyle(document.querySelector(sel)).fontSize;
    return {
      provider: g("metric-provider"), mode: g("metric-mode"), blocks: g("metric-blocks"),
      conf: g("metric-confidence"), fields: g("metric-fields"), image: g("metric-image"),
      evidence: g("metric-evidence"), completeness: g("quality-score"),
      bar: document.querySelector(".meter i").style.width,
      fieldRows: document.querySelectorAll("#field-list .field-row").length,
      fieldCount: g("field-count"),
      evItems: document.querySelectorAll("#evidence-list .evidence-item").length,
      evCount: g("evidence-count"),
      h2Font: fs(".pane-head h2"), docTitleFont: fs(".doc-title strong"),
      tdFont: fs(".table-wrap td"), valueFont: fs(".field-row-value"), metricFont: fs(".metric dd"),
      sourceKind: document.getElementById("evidence-source").dataset.kind,
      status: g("result-status"),
    };
  });
  // 提供方在界面上显示为中文名（内置样例 / 华为云 OCR），不再直接暴露 provider id
  const providerLabelOk = st.provider === "内置样例" || st.provider === "demo";
  check("指标条回填真实数据", providerLabelOk && st.mode.indexOf("演示") >= 0 &&
    Number(st.blocks) > 0 && st.image === "1700×1200" && st.evidence.indexOf("示例标注") >= 0,
    [st.provider, st.mode, st.blocks, st.image, st.evidence].join(" | "));
  // 完整度取决于实际解析结果（B 的解析器上线后不再固定 5/5），这里校验进度条与数值一致
  check("完整度用进度条呈现且与数值一致",
    /^\d+%$/.test(st.completeness) && st.bar === st.completeness, st.bar + " / " + st.completeness);
  check("字段清单与计数一致", st.fieldRows === Number(st.fieldCount) && st.fieldRows > 0, st.fieldRows);
  check("证据块与计数一致", st.evItems === 31 && st.evCount === "31", st.evItems + "/" + st.evCount);
  // 新版式按工业软件密度设计（正文 12px），这里校验层级关系而非绝对字号
  const size = (v) => parseFloat(v);
  check("字号层级：文档标题 > 字段值 > 正文 > 状态栏指标",
    size(st.docTitleFont) > size(st.valueFont) && size(st.valueFont) > size(st.tdFont) &&
    size(st.tdFont) > size(st.metricFont) && size(st.h2Font) > size(st.tdFont),
    [st.docTitleFont, st.valueFont, st.tdFont, st.metricFont].join(" / "));
  check("结果头状态位已回填", st.status.indexOf("完整度") >= 0, st.status);
  check("演示路径来源标注为示例自带标注", st.sourceKind === "annotation", st.sourceKind);

  // 遮罩必须真正隐藏：只读 hidden 属性会被作者样式里的 display:grid 骗过
  const overlay = await page.evaluate(() => {
    const el = document.getElementById("evidence-status");
    const vp = document.getElementById("evidence-viewport").getBoundingClientRect();
    const top = document.elementFromPoint(vp.left + vp.width / 2, vp.top + vp.height / 2);
    return {
      hidden: el.hidden,
      display: getComputedStyle(el).display,
      detached: el.offsetParent === null,
      topClass: top ? (top.getAttribute("class") || top.tagName) : null,
    };
  });
  check("成功结果后遮罩真正隐藏（display:none 且不占位）",
    overlay.hidden && overlay.display === "none" && overlay.detached,
    overlay.display + " | detached=" + overlay.detached);
  check("画布中心命中的不是遮罩层", overlay.topClass !== "ev-status", String(overlay.topClass).slice(0, 30));

  // 原图坐标 -> 屏幕坐标
  const worst = await page.evaluate(async () => {
    const doc = await (await fetch("/static/samples/mechanical_shaft.boxes.json")).json();
    const stage = document.getElementById("evidence-stage");
    const vp = document.getElementById("evidence-viewport");
    const read = () => {
      const m = new DOMMatrixReadOnly(getComputedStyle(stage).transform);
      const r = vp.getBoundingClientRect();
      return { s: m.a, tx: m.e, ty: m.f, ox: r.left + vp.clientLeft, oy: r.top + vp.clientTop };
    };
    let w = 0;
    const scan = () => {
      const v = read();
      [0, 5, 15, 30].forEach((i) => {
        const el = document.querySelector('.ev-layer--base polygon[data-index="' + i + '"]');
        const r = el.getBoundingClientRect();
        const xs = doc.blocks[i].polygon.map((p) => p.x);
        const ys = doc.blocks[i].polygon.map((p) => p.y);
        w = Math.max(w,
          Math.abs(r.left - (v.ox + v.tx + Math.min(...xs) * v.s)),
          Math.abs(r.right - (v.ox + v.tx + Math.max(...xs) * v.s)),
          Math.abs(r.top - (v.oy + v.ty + Math.min(...ys) * v.s)),
          Math.abs(r.bottom - (v.oy + v.ty + Math.max(...ys) * v.s)));
      });
    };
    scan();
    document.querySelector('[data-ev="one"]').click();
    await new Promise((r) => setTimeout(r, 200));
    scan();
    document.querySelector('[data-ev="fit"]').click();
    return w;
  });
  check("原图坐标→屏幕坐标误差 < 1.5px", worst < 1.5, "worst=" + worst.toFixed(3) + "px");

  // 真实点击画布上的文字块（不使用 force，也不用元素选择器：
  // 相邻 ev-hit 的宽描边会互相遮挡，用户实际点的就是坐标处最上层的那个）
  const hitPoint = await page.evaluate(() => {
    const poly = document.querySelector('.ev-layer--base polygon[data-index="3"]');
    const r = poly.getBoundingClientRect();
    const x = r.left + r.width / 2;
    const y = r.top + r.height / 2;
    const el = document.elementFromPoint(x, y);
    return { x, y, topClass: el ? (el.getAttribute("class") || el.tagName) : null };
  });
  check("文字块位置命中的是可点击文字块而非遮罩", hitPoint.topClass === "ev-hit", String(hitPoint.topClass));
  await page.mouse.click(hitPoint.x, hitPoint.y);
  await page.waitForTimeout(250);
  const picked = await page.evaluate(() => ({
    selected: document.querySelectorAll(".ev-box--select.is-on").length,
    inspector: document.getElementById("evidence-inspector").textContent,
  }));
  check("真实点击画布文字块可选中（遮罩未拦截）",
    picked.selected === 1 && picked.inspector.indexOf("原图像素") >= 0,
    picked.selected + " 个选中");

  await page.click("#field-list .field-row:not(:disabled)");
  await page.waitForTimeout(350);
  const link = await page.evaluate(() => ({
    hints: document.querySelectorAll(".ev-box--hint.is-on").length,
    note: document.getElementById("evidence-note").textContent,
  }));
  check("点字段行联动高亮证据", link.hints >= 1 && link.note.length > 0, link.hints + " 处");

  await page.click("#evidence-list .evidence-item:nth-child(12)");
  await page.waitForTimeout(350);
  const sel = await page.evaluate(() => ({
    on: document.querySelectorAll(".ev-box--select.is-on").length,
    active: document.querySelectorAll("#evidence-list .evidence-item.is-active").length,
    inspector: document.getElementById("evidence-inspector").textContent,
  }));
  check("点证据块定位并高亮", sel.on === 1 && sel.active === 1 && sel.inspector.indexOf("原图像素") >= 0);

  if (OUT) await page.screenshot({ path: OUT + "/ui.png", fullPage: true });
  check("无 JS 运行时错误", errors.length === 0, errors.join(" | ").slice(0, 180));
  await page.close();

  // 同时覆盖窄窗口和高度不足的桌面窗口。
  for (const [width, height] of [[1600, 900], [1280, 680], [1024, 900], [900, 900], [630, 667], [390, 640]]) {
    const p = await browser.newPage({ viewport: { width, height } });
    await p.goto(BASE);
    await recognize(p);
    const o = await p.evaluate(() => {
      const de = document.documentElement;
      const bad = [];
      document.querySelectorAll("body *").forEach((el) => {
        const r = el.getBoundingClientRect();
        if (r.width > 0 && r.right > window.innerWidth + 2) bad.push(el.className || el.tagName);
      });
      const pane = document.querySelector(".center-body");
      const toolbar = document.querySelector(".evidence-toolbar");
      const dock = document.querySelector(".dock");
      const region = document.getElementById("region-bar");
      return {
        over: Math.max(de.scrollWidth - window.innerWidth, pane.scrollWidth - pane.clientWidth),
        bad: bad.slice(0, 4),
        gap: dock.getBoundingClientRect().top - toolbar.getBoundingClientRect().bottom,
        regionDisplay: getComputedStyle(region).display,
      };
    });
    check(width + "px 无横向溢出", o.over <= 2, o.over + "px " + JSON.stringify(o.bad));
    check(width + "×" + height + " 工具栏不盖住结果且隐藏区域操作", o.gap >= 0 && o.regionDisplay === "none",
      "间距 " + o.gap + "px / " + o.regionDisplay);
    if (width <= 700) {
      await p.locator("#library-button").click();
      await p.locator(".library-open").first().waitFor({ state: "visible" });
      const library = await p.evaluate(() => {
        const table = document.querySelector(".library-table-wrap");
        const controls = ["#library-close", "#library-next", ".library-open", ".library-export"];
        return {
          scrolls: table.scrollWidth > table.clientWidth,
          visible: controls.every(selector => {
            const rect = document.querySelector(selector).getBoundingClientRect();
            return rect.width > 0 && rect.left >= 0 && rect.right <= window.innerWidth + 1;
          }),
        };
      });
      check(width + "px 图纸库仅表格横向滚动，关键按钮不被裁掉", library.scrolls && library.visible,
        JSON.stringify(library));
      await p.locator(".library-open").first().click();
      await p.locator("#library-dialog").waitFor({ state: "hidden" });
    }
    await p.close();
  }

  await browser.close();
  const failed = results.filter((r) => !r.ok);
  console.log("\n===== " + (results.length - failed.length) + "/" + results.length + " 通过 =====");
  process.exit(failed.length ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(2); });
