/* 契约消费测试：页面必须吃 task/blocks/fields/issues 结构，并按 source_block_ids 精确关联。
 *
 * 数据来自 tests/fixtures/contract/*.json（与 tests/contract 的机检同一份）。
 * 运行：node tests/browser/contract.cjs
 */
const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");

const BASE = process.env.BASE_URL || "http://127.0.0.1:5000";
const FIX = path.resolve(__dirname, "../fixtures/contract");
const results = [];

function check(name, ok, extra) {
  results.push({ name, ok: !!ok });
  console.log((ok ? "PASS  " : "FAIL  ") + name + (extra !== undefined ? "  :: " + extra : ""));
}
const fixture = (name) => JSON.parse(fs.readFileSync(path.join(FIX, name), "utf-8"));

async function launch() {
  const channel = process.env.BROWSER_CHANNEL || "";
  if (channel) return chromium.launch({ channel, headless: true });
  try {
    return await chromium.launch({ headless: true });
  } catch (error) {
    return chromium.launch({ channel: "msedge", headless: true });
  }
}

async function submitWith(page, payload) {
  await page.unroute("**/api/recognize").catch(() => {});
  await page.route("**/api/recognize", (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(payload) }));
  await page.click("#submit-button");
  await page.waitForSelector("#result-content:not(.hidden)", { timeout: 20000 });
  await page.waitForTimeout(500);
}

(async () => {
  const browser = await launch();
  const page = await browser.newPage({ viewport: { width: 1500, height: 1000 } });
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });

  await page.goto(BASE);
  await page.click(".sample-card");
  await page.waitForSelector("#preview-wrap:not(.hidden)");
  await page.waitForFunction(() => /mechanical_shaft/.test(document.getElementById("file-name").textContent));

  // ---------- 正常样例：字段来自 fields[]，来源精确 ----------
  await submitWith(page, fixture("normal.json"));
  const normal = await page.evaluate(() => {
    const rows = Array.from(document.querySelectorAll("#field-list .field-row"));
    return {
      fieldRows: rows.length,
      names: rows.map((r) => r.querySelector(".field-row-name").textContent),
      statuses: rows.map((r) => r.querySelector(".field-row-status").textContent),
      boxes: document.querySelectorAll(".ev-layer--base polygon").length,
      sourceKind: document.getElementById("evidence-source").dataset.kind,
    };
  });
  check("字段数量取自 fields[]（2 条，而非旧的 result.rows）", normal.fieldRows === 2, normal.fieldRows);
  check("字段名取自 type_label", normal.names.join("/") === "零件号/孔径", normal.names.join("/"));
  check("review_status 渲染为状态标签", normal.statuses.join("/") === "已确认/未复核", normal.statuses.join("/"));
  check("provider 取自 task.provider，走 OCR 坐标分支",
    normal.sourceKind === "ocr" && normal.boxes === 3, normal.sourceKind + " | " + normal.boxes);

  // F02：source_block_ids = ["b003"]，应精确高亮第 3 个块
  await page.evaluate(() => {
    const rows = Array.from(document.querySelectorAll("#field-list .field-row"));
    rows.find((r) => r.textContent.indexOf("孔径") >= 0).click();
  });
  await page.waitForTimeout(300);
  const one = await page.evaluate(() => ({
    hints: Array.from(document.querySelectorAll(".ev-box--hint.is-on")).map((n) => n.dataset.index),
    note: document.getElementById("evidence-note").textContent,
  }));
  check("单来源字段精确高亮 1 个块（b003 → index 2）", one.hints.length === 1 && one.hints[0] === "2", JSON.stringify(one.hints));
  check("提示写明是 source_block_ids 精确关联", one.note.indexOf("精确关联") >= 0, one.note.slice(0, 40));

  // F01：source_block_ids = ["b001","b002"]
  await page.evaluate(() => {
    const rows = Array.from(document.querySelectorAll("#field-list .field-row"));
    rows.find((r) => r.textContent.indexOf("零件号") >= 0).click();
  });
  await page.waitForTimeout(300);
  const two = await page.evaluate(() =>
    Array.from(document.querySelectorAll(".ev-box--hint.is-on")).map((n) => n.dataset.index));
  check("多来源字段精确高亮 2 个块（b001,b002 → index 0,1）",
    two.length === 2 && two.join(",") === "0,1", JSON.stringify(two));

  // ---------- 待复核样例 ----------
  await submitWith(page, fixture("needs_review.json"));
  const review = await page.evaluate(() => ({
    statuses: Array.from(document.querySelectorAll("#field-list .field-row-status")).map((n) => n.textContent),
    missing: document.querySelectorAll(".evidence-conf.is-missing").length,
    evidenceText: document.getElementById("evidence-list").textContent,
  }));
  check("待复核样例出现「待复核」标签", review.statuses.indexOf("待复核") >= 0, review.statuses.join("/"));
  check("confidence 为 null 的文字块显示「未提供」",
    review.missing >= 1 && review.evidenceText.indexOf("未提供") >= 0, review.missing + " 项");

  // ---------- 真实接口形态：fields/issues 在 result 内 ----------
  const adoc = fixture("normal.json");
  const nested = {
    job_id: adoc.task.task_id,
    provider: adoc.task.provider,
    result: {
      schema_version: adoc.task.schema_version,
      rule_version: adoc.task.rule_version,
      file_name: "mechanical_shaft.png",
      title: "传动轴组件",
      rows: [],
      fields: adoc.fields,
      issues: adoc.issues,
      completeness: adoc.completeness,
      raw_text: "（桩数据）",
    },
    blocks: adoc.blocks,
  };
  await submitWith(page, nested);
  const nestedState = await page.evaluate(() => ({
    fields: document.querySelectorAll("#field-list .field-row").length,
    statuses: Array.from(document.querySelectorAll(".field-row-status")).map((n) => n.textContent),
  }));
  check("兼容 result.fields 形态：字段仍取自 fields[]", nestedState.fields === 2, nestedState.fields);
  check("result.fields 形态下 review_status 正常",
    nestedState.statuses.join("/") === "已确认/未复核", nestedState.statuses.join("/"));

  await page.evaluate(() => {
    const rows = Array.from(document.querySelectorAll("#field-list .field-row"));
    rows.find((r) => r.textContent.indexOf("零件号") >= 0).click();
  });
  await page.waitForTimeout(300);
  const nestedHints = await page.evaluate(() =>
    Array.from(document.querySelectorAll(".ev-box--hint.is-on")).map((n) => n.dataset.index));
  check("result.fields 形态下多来源精确高亮 2 块",
    nestedHints.length === 2 && nestedHints.join(",") === "0,1", JSON.stringify(nestedHints));

  check("无 JS 运行时错误", errors.length === 0, errors.join(" | ").slice(0, 180));
  await browser.close();
  const failed = results.filter((r) => !r.ok);
  console.log("\n===== " + (results.length - failed.length) + "/" + results.length + " 通过 =====");
  process.exit(failed.length ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(2); });