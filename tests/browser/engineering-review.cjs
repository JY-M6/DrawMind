/* 真实页面、真实 Flask/SQLite 版本和 Excel；只替换 OCR 响应。 */
const assert = require("node:assert/strict");
const { chromium } = require("playwright");

const origin = process.env.BASE_URL;
const png = process.env.FIXTURE_PNG;
assert.ok(/^http:\/\/127\.0\.0\.1:\d+$/.test(origin) && png);
const enabled = async (locator) => locator.page().waitForFunction(
  (selector) => { const node = document.querySelector(selector); return node && !node.disabled; },
  "#" + await locator.getAttribute("id")
);

(async () => {
  let browser;
  try {
    browser = await chromium.launch({ headless: true, channel: process.env.BROWSER_CHANNEL || "msedge" });
  } catch (err) {
    if (process.env.BROWSER_CHANNEL) throw err;
    browser = await chromium.launch({ headless: true });
  }
  const context = await browser.newContext({ viewport: { width: 1520, height: 1050 }, acceptDownloads: true });
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", (err) => errors.push(err.message));

  async function clickItem(item) {
    await page.locator('#field-list [data-field-id="' + item.item_id + '"]').click();
    await page.locator("#review-block:not([hidden])").waitFor();
  }
  async function review(selector, reason, expectedStatus = 200) {
    await page.fill("#engineering-reason", reason);
    const res = page.waitForResponse((r) => r.request().method() === "PATCH" &&
      new URL(r.url()).pathname.endsWith("/engineering-items"));
    await page.click(selector);
    const response = await res;
    const snapshot = await response.json();
    assert.equal(response.status(), expectedStatus, JSON.stringify(snapshot));
    if (expectedStatus === 200) {
      await page.waitForFunction((version) =>
        document.querySelector("#result-version").textContent === "v" + version, snapshot.result_version);
    }
    return snapshot;
  }
  async function chooseRegion(left, top, right, bottom) {
    await page.click("#engineering-anchor");
    await page.click('[data-ev="fit"]');
    const svg = await page.locator("#evidence-svg").boundingBox();
    const x = (p) => svg.x + p * svg.width / 600;
    const y = (p) => svg.y + p * svg.height / 400;
    await page.mouse.move(x(left), y(top));
    await page.mouse.down();
    await page.mouse.move(x(right), y(bottom), { steps: 6 });
    await page.mouse.up();
    await page.locator("#region-bar:not([hidden])").waitFor();
    assert.equal(await page.locator("#region-submit").isVisible(), false, "框选只绑定当前条目");
  }

  try {
    await page.goto(origin + "/");
    await page.setInputFiles("#file-input", png);
    const recognized = page.waitForResponse((r) => new URL(r.url()).pathname === "/api/recognize");
    await page.click("#submit-button");
    const response = await recognized;
    assert.equal(response.status(), 200);
    const v1 = await response.json();
    await enabled(page.locator("#engineering-add"));
    const item = (id) => v1.engineering_items.find((it) => it.source_block_ids[0] === id);
    const selected = () => page.locator(".ev-layer--select .is-on");
    await clickItem(item("left"));
    assert.equal(await selected().getAttribute("data-index"), "0");
    const v2 = await review("#review-confirm", "核对左视图标注");
    assert.deepEqual(v2.confirmed_engineering_items[0].evidence.block_ids, ["left"]);

    await clickItem(item("right"));
    assert.equal(await selected().getAttribute("data-index"), "1");
    const v3 = await review("#review-confirm", "同值的右视图标注");
    assert.deepEqual(v3.confirmed_engineering_items.map((it) => it.evidence.block_ids), [["left"], ["right"]]);
    assert.deepEqual(v3.confirmed_engineering_items.map((it) => it.raw_text), ["Ø10", "Ø10"]);

    await clickItem(item("double"));
    assert.equal(await selected().count(), 0, "共享框不能选择首个同值位置");
    await page.fill("#engineering-reason", "共享 OCR 框，人工逐一选区");
    assert.equal(await page.locator("#review-confirm").isDisabled(), true);
    await chooseRegion(96, 145, 143, 171);
    await page.fill("#review-value", "Ø12 mm");
    const v4 = await review("#review-save", "框内实际为 Ø12 mm");
    assert.equal(v4.confirmed_engineering_items[2].evidence.kind, "manual_region");
    assert.equal(v4.confirmed_engineering_items[2].raw_text, "Ø12 mm");
    assert.equal(await page.locator(".ev-layer--review polygon").count(), 1);

    await page.click("#engineering-add");
    await chooseRegion(402, 268, 548, 300);
    await page.fill("#review-value", "Ø9 mm Cant. 5 pasantes");
    const v5 = await review("#review-save", "补记独立孔注");
    assert.equal(v5.confirmed_engineering_items.at(-1).quantity, 5);
    const workbook = page.waitForEvent("download");
    await page.click("#export-button");
    assert.match((await workbook).suggestedFilename(), /_v5\.xlsx$/);
    const draftExport = await page.request.get(origin + "/api/export/" + v1.job_id + "?result_version=5");
    assert.equal(draftExport.status(), 200);
    assert.equal(draftExport.headers()["x-drawmind-artifact"], "review_artifact_only");
    assert.equal(draftExport.headers()["x-result-version"], "5");

    const base = "/api/tasks/" + v1.job_id;
    const race = await page.request.patch(origin + base + "/engineering-items", {
      data: { result_version: 5, item_id: item("overlay").item_id, action: "reject", reason: "另一会话核对重复候选" },
    });
    assert.equal(race.status(), 200);
    await clickItem(item("second"));
    const stale = await review("#review-na", "另一个候选，先不采纳", 409);
    assert.equal(stale.current_result_version, 6);
    await page.click("#review-reload");
    await page.waitForFunction(() => document.querySelector("#result-version").textContent === "v6");
    assert.match(await page.locator("#engineering-review-summary").textContent(), /已确认 4.*已排除 1/);
    await page.setViewportSize({ width: 390, height: 900 });
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth > innerWidth);
    assert.equal(overflow, false, "390px 页面不能横向撑破");
    assert.deepEqual(errors, []);
    if (process.env.SHOT_PATH) await page.screenshot({ path: process.env.SHOT_PATH });
    console.log("PASS: 两处同值独立定位、共享框人工修订、补记、同版 Excel、并发冲突和窄屏。");
  } finally {
    await browser.close();
  }
})().catch((e) => { console.error(e); process.exitCode = 1; });
