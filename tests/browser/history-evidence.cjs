const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const { readFileSync } = require("node:fs");
const path = require("node:path");
const { chromium } = require("playwright");

const root = path.resolve(__dirname, "../..");
const png = readFileSync(path.join(root, "static/samples/bracket.png"));
const taskId = "1".repeat(32);
const field = { field_id: "F01", type: "part_number", value: "NEW", original_value: "OLD",
  raw_text: "OLD", source_block_ids: [], original_source_block_ids: ["b001"], review_status: "confirmed" };
const payload = {
  job_id: taskId, provider: "huaweicloud-ocr",
  task: { task_id: taskId, provider: "huaweicloud-ocr", mode: "live", result_version: 2,
    coordinate_space: "original_pixels", image_width: png.readUInt32BE(16), image_height: png.readUInt32BE(20),
    image_sha256: createHash("sha256").update(png).digest("hex") },
  result: { fields: [field], rows: [], issues: [] },
  blocks: [{ block_id: "b001", text: "OLD", left: 10, top: 10, width: 50, height: 25 }],
  review_history: [{ result_version: 2, reason: "对照原标题栏", before: { ...field, value: "OLD" }, after: field }],
};

async function main() {
  const browser = await chromium.launch({ channel: "msedge", headless: true });
  try {
    const page = await browser.newPage({ viewport: { width: 1500, height: 1000 } });
    page.setDefaultTimeout(8000);
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    let revision;
    const html = readFileSync(path.join(root, "templates/index.html"), "utf8")
      .replace(/{% for sample in samples %}[\s\S]*?{% endfor %}/, "")
      .replace(/{{ url_for\('static', filename='([^']+)'\) }}/g, "/static/$1")
      .replace("{{ ocr_mode|tojson }}", '"demo"').replace("{{ samples|tojson }}", "[]")
      .replace(/{{[^}]*}}/g, "");
    await page.route("http://localhost:5000/**", async route => {
      const { pathname } = new URL(route.request().url());
      if (pathname === "/") return route.fulfill({ contentType: "text/html", body: html });
      if (pathname.startsWith("/static/")) return route.fulfill({ path: path.join(root, pathname) });
      if (pathname === "/api/drawings") {
        return route.fulfill({ json: { total: 1, items: [{ task_id: taskId, result_version: 2 }] } });
      }
      if (pathname === "/api/tasks/" + taskId || pathname === "/api/tasks/" + taskId + "/fields") {
        if (route.request().method() === "PATCH") {
          revision = route.request().postDataJSON();
          return route.fulfill({ json: { ...payload, task: { ...payload.task, result_version: 3 } } });
        }
        return route.fulfill({ json: payload });
      }
      return route.abort();
    });
    await page.goto("http://localhost:5000/");
    await page.click("#library-button");
    await page.click(".library-open");
    await page.locator("#archive-image-button").waitFor();
    const original = { name: "drawing.png", mimeType: "image/png", buffer: png };
    await page.locator("#archive-image-input").setInputFiles({ ...original, buffer: Buffer.concat([png, Buffer.from("wrong")]) });
    await page.getByText("文件与此任务的原图不一致，请选择识别时使用的文件。").waitFor();
    assert.equal(await page.locator("#evidence-image").getAttribute("src"), null);
    await page.locator("#archive-image-input").setInputFiles(original);
    await page.getByText("历史快照 · v2 · 原图已校验", { exact: true }).waitFor();
    assert.match(await page.locator("#evidence-image").getAttribute("src"), /^blob:/);
    await page.locator("#field-list [data-field-id='F01']").click();
    await page.getByText("字段修订记录", { exact: true }).click();
    assert.match(await page.locator("#field-history-list").innerText(), /OLD.*NEW.*对照原标题栏/);
    await page.getByRole("button", { name: "定位原文" }).click();
    await page.getByText("已定位到 1 处原文。").waitFor();
    await page.fill("#review-value", "NEW-2");
    await page.fill("#review-reason", "原图复核");
    await page.click("#review-save");
    await page.getByText("修订已保存（版本 3）。").waitFor();
    assert.equal(revision.reason, "原图复核");
    assert.deepEqual(errors, []);
    console.log("历史原图、错误文件拒绝、修订记录与理由提交通过");
  } finally {
    await browser.close();
  }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
