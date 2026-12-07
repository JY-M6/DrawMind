/* 端到端验证标注工作台：真实拖拽画框 → 填表 → 导出 JSONL。
   用系统 Edge（playwright 自带的 chromium 未下载）。仅用于验证工具可用，产出为测试样例，不是真值。 */
const { chromium } = require('playwright');
const path = require('path');
const fs = require('fs');
const { pathToFileURL } = require('url');

const HERE = __dirname;
const HTML = path.join(HERE, '标注工作台.html');
const OUT = path.join(HERE, '标注草案_工具自测.jsonl');
const EDGE = 'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe';

(async () => {
  const browser = await chromium.launch({
    executablePath: fs.existsSync(EDGE) ? EDGE : undefined,
    headless: true,
  });
  const ctx = await browser.newContext({ acceptDownloads: true, viewport: { width: 1600, height: 1000 } });
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(String(e)));
  page.on('console', m => { if (m.type() === 'error') errors.push('console: ' + m.text()); });

  await page.goto(pathToFileURL(HTML).href, { waitUntil: 'load' });
  await page.waitForTimeout(400);
  console.log('标题:', await page.title());
  console.log('初始条目数:', await page.locator('#item-count').textContent());

  // 标注者
  await page.fill('#annotator', 'test-annotator-A');

  // 标题栏字段：part_number 有值、material absent
  await page.locator('input[data-f="part_number"][data-p="value"]').fill('MGAALU-001001');
  await page.locator('select[data-f="part_number"][data-p="status"]').selectOption('present');
  await page.locator('input[data-f="scale"][data-p="value"]').fill('1:3');
  await page.locator('select[data-f="scale"][data-p="status"]').selectOption('present');

  const canvas = page.locator('#canvas');
  const box = await canvas.boundingBox();
  console.log('画布:', Math.round(box.width) + 'x' + Math.round(box.height));

  async function drag(x1, y1, x2, y2) {
    // 每次重新取实时 boundingBox：填表可能让页面滚动，缓存的视口坐标会失效
    await canvas.scrollIntoViewIfNeeded();
    const b = await canvas.boundingBox();
    await page.mouse.move(b.x + b.width * x1, b.y + b.height * y1);
    await page.mouse.down();
    await page.mouse.move(b.x + b.width * x2, b.y + b.height * y2, { steps: 8 });
    await page.mouse.up();
    await page.waitForTimeout(150);
    console.log(`  拖拽 (${x1},${y1})→(${x2},${y2}) 后条目数 =`,
      await page.locator('#item-count').textContent(),
      '｜提示 =', (await page.locator('#msg').textContent()) || '(无)');
  }

  // 第 1 个框：宽度尺寸 174
  await drag(0.23, 0.145, 0.37, 0.185);
  await page.fill('#e-raw', '174');
  await page.selectOption('#e-type', 'linear');
  await page.fill('#e-value', '174');
  await page.fill('#e-note', '主视图顶部宽度尺寸');

  // 第 2 个框：直径 Ø19.5（勾 uncertain 演示）
  await drag(0.13, 0.29, 0.20, 0.35);
  await page.fill('#e-raw', 'Ø19.5');
  await page.selectOption('#e-type', 'diameter');
  await page.fill('#e-value', '19.5');
  await page.check('#e-unc');
  await page.fill('#e-note', '引线旁手写风格，需复核符号');

  console.log('拖拽后条目数:', await page.locator('#item-count').textContent());
  console.log('缺原文:', await page.locator('#st-missing').textContent());
  console.log('uncertain:', await page.locator('#st-unc').textContent());
  console.log('框元素数:', await page.locator('.bx').count());

  // 导出
  const dlPromise = page.waitForEvent('download');
  await page.click('#export-draft');
  const dl = await dlPromise;
  await dl.saveAs(OUT);
  console.log('下载文件名:', dl.suggestedFilename());

  const text = fs.readFileSync(OUT, 'utf8').trim();
  console.log('导出行数:', text.split('\n').length);
  const row = JSON.parse(text.split('\n')[0]);
  console.log('字段:', {
    sample_id: row.sample_id, annotation_source: row.annotation_source,
    annotator: row.annotator, review_status: row.review_status,
    label_version: row.label_version, items: row.engineering_items.length,
    fields: Object.keys(row.fields).length, box0: row.engineering_items[0].box,
    value0: row.engineering_items[0].value, unc1: !!row.engineering_items[1].uncertain,
  });

  // 导入回路：重新加载后导入导出的草案，检查条目数
  await page.reload({ waitUntil: 'load' });
  await page.waitForTimeout(200);
  await page.setInputFiles('#file', OUT);
  await page.waitForTimeout(300);
  console.log('导入后条目数:', await page.locator('#item-count').textContent());

  console.log('\nJS 错误数:', errors.length);
  errors.slice(0, 5).forEach(e => console.log('  ', e));
  await browser.close();

  const ok = row.engineering_items.length === 2 && row.annotator === 'test-annotator-A'
    && text.split('\n').length === 1 && errors.length === 0;
  console.log('\n端到端结果:', ok ? 'PASS' : 'FAIL');
  process.exit(ok ? 0 : 1);
})().catch(e => { console.error('测试异常:', e); process.exit(1); });
