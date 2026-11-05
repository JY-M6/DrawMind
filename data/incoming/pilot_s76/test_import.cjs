/* 验证 AI 预标注草案能导入工作台、且粗框不会被「洗白」成人工框。
   用系统 Edge + playwright；产出为工具自测样例，不是真值。 */
const { chromium } = require('playwright');
const path = require('path');
const fs = require('fs');
const { pathToFileURL } = require('url');

const HERE = __dirname;
const HTML = path.join(HERE, '标注工作台.html');
const DRAFT = path.join(HERE, 'AI预标注草案.jsonl');
const OUT = path.join(HERE, '人工核对起点_工具自测.jsonl');
const EDGE = 'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe';

(async () => {
  const browser = await chromium.launch({
    executablePath: fs.existsSync(EDGE) ? EDGE : undefined, headless: true,
  });
  const ctx = await browser.newContext({ acceptDownloads: true, viewport: { width: 1600, height: 1000 } });
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(String(e)));
  await page.goto(pathToFileURL(HTML).href, { waitUntil: 'load' });
  await page.waitForTimeout(300);

  console.log('导入前条目数:', await page.locator('#item-count').textContent());
  await page.setInputFiles('#file', DRAFT);
  await page.waitForTimeout(400);
  console.log('导入后条目数:', await page.locator('#item-count').textContent());
  console.log('框待校准数:', await page.locator('#st-pending').textContent());
  console.log('标注者(导入值):', await page.inputValue('#annotator'));
  console.log('part_number:', await page.locator('input[data-f="part_number"][data-p="value"]').inputValue());
  console.log('scale:', await page.locator('input[data-f="scale"][data-p="value"]').inputValue());

  // 导出前不校准 → 应全部仍是 coarse
  let dl = page.waitForEvent('download');
  await page.fill('#annotator', 'human-reviewer-A');
  await page.click('#export-draft');
  await (await dl).saveAs(OUT);
  let row = JSON.parse(fs.readFileSync(OUT, 'utf8').trim().split('\n')[0]);
  const coarse1 = row.engineering_items.filter(i => i.box_precision === 'coarse').length;
  console.log('\n[未校准就导出] coarse 框数:', coarse1, '/', row.engineering_items.length);

  // 逐条勾选「已回看原图校准此框」
  const ids = await page.evaluate(() => window.__workbench.state.items.map(i => i.id));
  for (const id of ids) {
    await page.locator(`tr.row[data-id="${id}"]`).click();
    await page.check('#e-cal');
  }
  await page.waitForTimeout(200);
  console.log('逐条确认后框待校准数:', await page.locator('#st-pending').textContent());

  dl = page.waitForEvent('download');
  await page.click('#export-draft');
  await (await dl).saveAs(OUT);
  row = JSON.parse(fs.readFileSync(OUT, 'utf8').trim().split('\n')[0]);
  const coarse2 = row.engineering_items.filter(i => i.box_precision === 'coarse').length;
  console.log('[全部确认后导出] coarse 框数:', coarse2, '/', row.engineering_items.length);
  console.log('导出字段:', {
    annotation_source: row.annotation_source, annotator: row.annotator,
    review_status: row.review_status, label_version: row.label_version,
    items: row.engineering_items.length, fields: Object.keys(row.fields).length,
  });

  console.log('\nJS 错误数:', errors.length);
  errors.slice(0, 4).forEach(e => console.log('  ', e));
  await browser.close();

  // 人工复核后：公差表 4 行各自独立、表头不单列 → 3 尺寸 + 4 行 = 7 条
  const ok = row.engineering_items.length === 7 && coarse1 === 7 && coarse2 === 0
    && row.annotator === 'human-reviewer-A' && row.annotation_source === 'human_draft'
    && errors.length === 0;
  console.log('\n导入与校准回路:', ok ? 'PASS' : 'FAIL');
  process.exit(ok ? 0 : 1);
})().catch(e => { console.error('测试异常:', e); process.exit(1); });
