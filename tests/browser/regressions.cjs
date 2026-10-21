/* DrawMind 证据链路回归（对应 PR #2 评审提出的 3 个问题 + 旋转四点）
 *
 * 覆盖：
 *   R1 等待识别期间换图：A 的框不能画到 B 上          （评审 P1）
 *   R2 异步标注返回过期：旧请求不能覆盖新结果          （评审 P1 的异步部分）
 *   R3 换图后复用旧尺寸 / 新图解码失败                 （评审 P2）
 *   R4 旋转四点（菱形）不能被排序退化成三角形          （评审 P2）
 *
 * 运行：
 *   npm install --no-save playwright
 *   node tests/browser/regressions.cjs
 * 环境变量：BASE_URL、BROWSER_CHANNEL
 */
const { chromium } = require("playwright");

const BASE = process.env.BASE_URL || "http://127.0.0.1:5000";
const SAMPLE = "**/static/samples/mechanical_shaft.png";
const BOXES = "**/static/samples/mechanical_shaft.boxes.json";

// 1×1 PNG：用于模拟"等待期间换成另一张图"
const ONE_PX = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Y9Z17sAAAAASUVORK5CYII=",
  "base64"
);

const results = [];
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function check(name, ok, extra) {
  results.push({ name, ok: !!ok });
  console.log((ok ? "PASS  " : "FAIL  ") + name + (extra !== undefined ? "  :: " + extra : ""));
}

function rowsOf(fields) {
  return fields.map(([field, value]) => ({ field, value }));
}

const DEMO_PAYLOAD = {
  job_id: "a".repeat(32),
  provider: "demo",
  result: {
    file_name: "mechanical_shaft.png", title: "传动轴组件",
    part_numbers: ["JX-2024-001"], dimensions: ["Ø32×120"], materials: ["45钢"],
    remarks: ["去除毛刺"], confidence: 1.0, raw_text: "（桩数据）",
    rows: rowsOf([["标题", "传动轴组件"], ["零件号", "JX-2024-001"], ["尺寸", "Ø32×120"],
                  ["材料", "45钢"], ["备注/技术要求", "去除毛刺"]]),
  },
  blocks: [{ text: "零件号：JX-2024-001", left: 72, top: 176, width: 380, height: 30, confidence: 1.0 }],
};

function ocrPayload(blocks) {
  return {
    job_id: "b".repeat(32),
    provider: "huaweicloud-ocr",
    result: {
      file_name: "s.png", title: "支撑轴", part_numbers: ["A102"], dimensions: [],
      materials: [], remarks: [], confidence: null, raw_text: "（桩数据）",
      rows: rowsOf([["标题", "支撑轴"], ["零件号", "A102"]]),
    },
    blocks,
  };
}

const THREE_BLOCKS = [
  { block_id: "b001", text_raw: "材料 SUS304", confidence: 0.96,
    polygon: [{ x: 120, y: 120 }, { x: 420, y: 118 }, { x: 421, y: 158 }, { x: 119, y: 160 }] },
  { block_id: "b002", text_raw: "4-Φ10", confidence: null,
    polygon: [{ x: 900, y: 520 }, { x: 1010, y: 522 }, { x: 1008, y: 566 }, { x: 898, y: 564 }] },
  { block_id: "b003", text_raw: "M8×1.25-6H", confidence: 0.41,
    polygon: [{ x: 300, y: 880 }, { x: 560, y: 878 }, { x: 562, y: 918 }, { x: 302, y: 920 }] },
];

const DIAMOND = [
  { block_id: "b001", text_raw: "菱形四点", confidence: 0.9,
    polygon: [{ x: 850, y: 500 }, { x: 950, y: 560 }, { x: 850, y: 620 }, { x: 750, y: 560 }] },
];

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

async function newPage(browser) {
  const page = await browser.newPage({ viewport: { width: 1500, height: 1000 } });
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
  await page.goto(BASE);
  return { page, errors };
}

async function loadSample(page) {
  await page.click(".sample-card");
  await page.waitForSelector("#preview-wrap:not(.hidden)");
  // 必须等文件名真的切到示例图：只等「预览图已加载」会命中上一张已加载的图。
  await page.waitForFunction(() => {
    const name = document.getElementById("file-name");
    const img = document.getElementById("preview");
    return !!name && /mechanical_shaft/.test(name.textContent) &&
           !!img && img.complete && img.naturalWidth > 0;
  }, { timeout: 15000 });
}

async function submitAndWait(page) {
  await page.click("#submit-button");
  await page.waitForSelector("#result-content:not(.hidden)", { timeout: 20000 });
}

(async () => {
  const browser = await launch();

  // ---------- R1：等待识别期间换图 ----------
  {
    const { page, errors } = await newPage(browser);
    await page.route("**/api/recognize", async (route) => {
      await sleep(1200);
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(DEMO_PAYLOAD) });
    });
    await loadSample(page);
    await page.click("#submit-button");
    // 请求还在路上时，切换到另一张（1×1）图片
    await page.setInputFiles("#file-input", { name: "B.png", mimeType: "image/png", buffer: ONE_PX });
    await page.waitForTimeout(150);
    const switched = await page.evaluate(() => document.getElementById("preview").naturalWidth);
    await page.waitForSelector("#result-content:not(.hidden)", { timeout: 20000 });
    await page.waitForTimeout(600);
    const out = await page.evaluate(() => ({
      metric: document.getElementById("metric-image").textContent,
      evidenceWidth: document.getElementById("evidence-image").naturalWidth,
      boxes: document.querySelectorAll(".ev-layer--base polygon").length,
    }));
    check("R1 换图确实生效（预览已变成 1×1）", switched === 1, switched + "px");
    check("R1 结果仍绑定本次请求的原图（1700×1200）", out.metric === "1700×1200", out.metric);
    check("R1 证据画布加载的是请求快照而非当前预览", out.evidenceWidth === 1700, out.evidenceWidth + "px");
    check("R1 证据框仍来自 A 的标注", out.boxes === 31, out.boxes + " 个");
    check("R1 无 JS 运行时错误", errors.length === 0, errors.join(" | ").slice(0, 120));
    await page.close();
  }

  // ---------- R2：异步标注返回过期，不得覆盖新结果 ----------
  {
    const { page, errors } = await newPage(browser);
    let call = 0;
    await page.route("**/api/recognize", async (route) => {
      call += 1;
      const body = call === 1 ? DEMO_PAYLOAD : ocrPayload(THREE_BLOCKS);
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) });
    });
    // 第一次请求的标注故意慢返回
    await page.route(BOXES, async (route) => {
      await sleep(1500);
      await route.continue();
    });
    await loadSample(page);
    await submitAndWait(page);
    // 此时第一次的标注请求仍在路上，发起第二次识别
    await page.waitForFunction(() => !document.getElementById("submit-button").disabled, { timeout: 10000 });
    await page.click("#submit-button");
    await page.waitForTimeout(2200);
    const out = await page.evaluate(() => ({
      kind: document.getElementById("evidence-source").dataset.kind,
      metric: document.getElementById("metric-evidence").textContent,
      boxes: document.querySelectorAll(".ev-layer--base polygon").length,
    }));
    check("R2 最终结果来自第二次请求", out.kind === "ocr" && out.metric.indexOf("OCR 输出") >= 0,
      out.kind + " | " + out.metric);
    check("R2 过期标注没有覆盖新结果", out.boxes === 3, out.boxes + " 个");
    check("R2 无 JS 运行时错误", errors.length === 0, errors.join(" | ").slice(0, 120));
    await page.close();
  }

  // ---------- R3a：换图后不得复用上一张的尺寸 ----------
  {
    const { page, errors } = await newPage(browser);
    await page.route("**/api/recognize", (route) =>
      route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(ocrPayload([])) }));
    await page.setInputFiles("#file-input", { name: "B.png", mimeType: "image/png", buffer: ONE_PX });
    await page.waitForTimeout(200);
    await submitAndWait(page);
    const first = await page.evaluate(() => document.getElementById("metric-image").textContent);

    // 换成示例图（服务端延迟返回，模拟解码较慢）
    await page.route(SAMPLE, async (route) => {
      await sleep(900);
      await route.continue();
    });
    await loadSample(page);
    await page.waitForFunction(() => !document.getElementById("submit-button").disabled, { timeout: 10000 });
    await page.click("#submit-button");
    await page.waitForTimeout(1500);
    const second = await page.evaluate(() => document.getElementById("metric-image").textContent);
    check("R3a 第一张图尺寸为 1×1", first === "1×1", first);
    check("R3a 换图后重新量取为 1700×1200（未复用旧值）", second === "1700×1200", second);
    check("R3a 无 JS 运行时错误", errors.length === 0, errors.join(" | ").slice(0, 120));
    await page.close();
  }

  // ---------- R3b：新图解码失败 -> 显示不可用，不画框 ----------
  {
    const { page, errors } = await newPage(browser);
    await page.route("**/api/recognize", (route) =>
      route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(ocrPayload(THREE_BLOCKS)) }));
    await page.route(SAMPLE, (route) =>
      route.fulfill({ status: 200, contentType: "image/png", body: Buffer.from("not-a-png") }));
    await page.click(".sample-card").catch(() => {});
    await page.waitForTimeout(1200);
    const hasFile = await page.evaluate(() => !!document.getElementById("preview").src);
    if (hasFile) {
      await page.click("#submit-button");
      await page.waitForTimeout(1200);
    }
    const out = await page.evaluate(() => ({
      metric: document.getElementById("metric-image").textContent,
      kind: document.getElementById("evidence-source").dataset.kind,
      boxes: document.querySelectorAll(".ev-layer--base polygon").length,
      note: document.getElementById("evidence-note").textContent,
    }));
    check("R3b 解码失败显示「解码失败」", out.metric === "解码失败", out.metric);
    check("R3b 来源标记为不可用且不画框",
      out.kind === "none" && out.boxes === 0 && out.note.indexOf("未能解码") >= 0,
      out.kind + " | " + out.boxes + " | " + out.note.slice(0, 30));
    check("R3b 无 JS 运行时错误", errors.length === 0, errors.join(" | ").slice(0, 120));
    await page.close();
  }

  // ---------- R4：菱形四点不得丢顶点 ----------
  {
    const { page, errors } = await newPage(browser);
    await page.route("**/api/recognize", (route) =>
      route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(ocrPayload(DIAMOND)) }));
    await loadSample(page);
    await submitAndWait(page);
    await page.waitForTimeout(400);
    const out = await page.evaluate(() => {
      const poly = document.querySelector('.ev-layer--base polygon[data-index="0"]');
      const pts = poly.getAttribute("points").trim().split(/\s+/);
      const uniq = new Set(pts);
      const r = poly.getBoundingClientRect();
      return { count: pts.length, uniq: uniq.size, w: r.width, h: r.height, points: poly.getAttribute("points") };
    });
    check("R4 菱形保留 4 个独立顶点", out.uniq === 4, out.points);
    check("R4 证据框未退化成线（宽高均 > 2px）", out.w > 2 && out.h > 2, out.w.toFixed(1) + "×" + out.h.toFixed(1));
    check("R4 无 JS 运行时错误", errors.length === 0, errors.join(" | ").slice(0, 120));
    await page.close();
  }

  // ---------- R5：已有结果后再识别，等待期间不得残留上一轮证据 ----------
  {
    const { page, errors } = await newPage(browser);
    let call = 0;
    await page.route("**/api/recognize", (route) => {
      call += 1;
      const body = call === 1 ? ocrPayload(THREE_BLOCKS) : DEMO_PAYLOAD;
      route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) });
    });
    await loadSample(page);
    await submitAndWait(page);
    await page.waitForTimeout(500);
    const firstState = await page.evaluate(() => ({
      kind: document.getElementById("evidence-source").dataset.kind,
      boxes: document.querySelectorAll(".ev-layer--base polygon").length,
    }));

    // 第二次识别：标注故意慢返回，检查"请求挂起期间"的中间态
    await page.route(BOXES, async (route) => { await sleep(1500); await route.continue(); });
    await page.waitForFunction(() => !document.getElementById("submit-button").disabled, { timeout: 10000 });
    await page.click("#submit-button");
    await page.waitForTimeout(400);
    const mid = await page.evaluate(() => {
      const img = document.getElementById("evidence-image");
      return {
        boxes: document.querySelectorAll(".ev-layer--base polygon").length,
        imgSrc: img.getAttribute("src"),
        listText: document.getElementById("evidence-list").textContent,
        kind: document.getElementById("evidence-source").dataset.kind,
        metricEvidence: document.getElementById("metric-evidence").textContent,
        metricImage: document.getElementById("metric-image").textContent,
        statusHidden: document.getElementById("evidence-status").hidden,
      };
    });

    check("R5 上一轮为 OCR 结果（3 个框）", firstState.kind === "ocr" && firstState.boxes === 3,
      firstState.kind + " | " + firstState.boxes);
    check("R5 等待期间旧框已清空", mid.boxes === 0, mid.boxes + " 个");
    check("R5 等待期间画布不再显示旧图", !mid.imgSrc, String(mid.imgSrc).slice(0, 30));
    check("R5 等待期间列表与来源进入准备中",
      mid.listText.indexOf("正在准备证据") >= 0 && mid.kind === "loading" &&
      mid.metricEvidence === "准备中" && mid.metricImage === "—",
      mid.kind + " | " + mid.metricEvidence + " | " + mid.metricImage);
    check("R5 等待期间显示加载遮罩", mid.statusHidden === false);

    await page.waitForTimeout(1700);
    const fin = await page.evaluate(() => {
      const el = document.getElementById("evidence-status");
      return {
        kind: document.getElementById("evidence-source").dataset.kind,
        boxes: document.querySelectorAll(".ev-layer--base polygon").length,
        statusHidden: el.hidden,
        statusDisplay: getComputedStyle(el).display,
      };
    });
    check("R5 标注返回后原子发布为新证据",
      fin.kind === "annotation" && fin.boxes === 31, fin.kind + " | " + fin.boxes);
    check("R5 发布后遮罩真正隐藏（display:none）",
      fin.statusHidden === true && fin.statusDisplay === "none",
      "hidden=" + fin.statusHidden + " display=" + fin.statusDisplay);
    check("R5 无 JS 运行时错误", errors.length === 0, errors.join(" | ").slice(0, 120));
    await page.close();
  }

  // ---------- R6：标注请求失败 -> 发布图片但不画框 ----------
  {
    const { page, errors } = await newPage(browser);
    await page.route("**/api/recognize", (route) =>
      route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(DEMO_PAYLOAD) }));
    await page.route(BOXES, (route) => route.fulfill({ status: 404, contentType: "application/json", body: "{}" }));
    await loadSample(page);
    await submitAndWait(page);
    await page.waitForTimeout(900);
    const out = await page.evaluate(() => ({
      kind: document.getElementById("evidence-source").dataset.kind,
      boxes: document.querySelectorAll(".ev-layer--base polygon").length,
      imgWidth: document.getElementById("evidence-image").naturalWidth,
      metricImage: document.getElementById("metric-image").textContent,
      note: document.getElementById("evidence-note").textContent,
      statusHidden: document.getElementById("evidence-status").hidden,
      statusDisplay: getComputedStyle(document.getElementById("evidence-status")).display,
    }));
    check("R6 标注失败时不画框并标记不可用",
      out.kind === "none" && out.boxes === 0, out.kind + " | " + out.boxes);
    check("R6 仍显示原图并给出真实像素",
      out.imgWidth === 1700 && out.metricImage === "1700×1200",
      out.imgWidth + " | " + out.metricImage);
    check("R6 说明未返回对应坐标并真正退出加载态",
      out.note.indexOf("没有返回与本图对应的坐标") >= 0 &&
      out.statusHidden === true && out.statusDisplay === "none",
      "hidden=" + out.statusHidden + " display=" + out.statusDisplay);
    // 本用例故意让标注请求 404，这类资源加载错误属预期，只排查真正的脚本异常
    const unexpected = errors.filter((e) => !/404|Failed to load resource/.test(e));
    check("R6 无脚本运行时异常（忽略用例制造的 404）", unexpected.length === 0,
      unexpected.join(" | ").slice(0, 120));
    await page.close();
  }

  await browser.close();
  const failed = results.filter((r) => !r.ok);
  console.log("\n===== " + (results.length - failed.length) + "/" + results.length + " 通过 =====");
  process.exit(failed.length ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(2); });