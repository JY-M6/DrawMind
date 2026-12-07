/* 回归：导出一步到位（页面内校验 + 报告 + 最终单行 JSONL），不再需要导出后跑脚本。
   用系统 Edge + playwright。产出为工具自测样例，不是真值。 */
const { chromium } = require('playwright');
const path = require('path');
const fs = require('fs');
const { pathToFileURL } = require('url');

const HERE = __dirname;
const HTML = path.join(HERE, '标注工作台.html');
const DRAFT = path.join(HERE, 'AI预标注草案.jsonl');
const OUT = path.join(HERE, '导出一步到位_工具自测.jsonl');
const INTAKE = path.join(HERE, '入库预览_工具自测.jsonl');
const EDGE = 'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe';

(async () => {
  const browser = await chromium.launch({
    executablePath: fs.existsSync(EDGE) ? EDGE : undefined, headless: true,
  });
  const ctx = await browser.newContext({ acceptDownloads: true, viewport: { width: 1600, height: 1100 } });
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(String(e)));
  await page.goto(pathToFileURL(HTML).href, { waitUntil: 'load' });
  await page.waitForTimeout(250);

  // 导入 AI 草案并填标注者
  await page.setInputFiles('#file', DRAFT);
  await page.waitForTimeout(300);
  await page.fill('#annotator', 'export-test-A');
  console.log('导入条目:', await page.locator('#item-count').textContent());

  // 界面不该再要求导出后跑脚本
  const bodyText = await page.locator('body').innerText();
  const noScriptHint = !/导出后运行|接着运行：python check_submission/.test(bodyText);
  console.log('页面不再要求导出后跑脚本:', noScriptHint);

  // 正常导出
  let dl = page.waitForEvent('download');
  await page.click('#export-draft');
  const d1 = await dl;
  await d1.saveAs(OUT);
  await page.waitForTimeout(200);
  const report = await page.locator('#report-body').innerText();
  const tag = await page.locator('#report-tag').textContent();
  console.log('报告标签:', tag);
  console.log('报告含"结构自检/口径确认/无需再运行任何脚本":',
    /结构自检/.test(report), /口径确认/.test(report), /无需再运行任何脚本|不需要再运行任何脚本/.test(report));
  const text = fs.readFileSync(OUT, 'utf8');
  const row = JSON.parse(text.trim().split('\n')[0]);
  console.log('导出:', { lines: text.trim().split('\n').length, items: row.engineering_items.length,
    fields: Object.keys(row.fields).length, annotator: row.annotator });
  console.log('来源链:', row.prelabel_source, '｜不是从零抄录:',
    row.notes.some(n => n.includes('不是从零抄录')), '｜粗框警告:', /coarse 框|条 coarse/.test(report));
  console.log('留空字段:', { drawing_number: row.fields.drawing_number, title: row.fields.title,
    material: row.fields.material });

  // 入库格式预览（可选按钮）：fields 必须是列表
  dl = page.waitForEvent('download');
  await page.click('#export-intake');
  await (await dl).saveAs(INTAKE);
  const intake = JSON.parse(fs.readFileSync(INTAKE, 'utf8').trim().split('\n')[0]);
  console.log('入库预览 fields 是列表:', Array.isArray(intake.fields), '长度', intake.fields.length);

  // 破坏一条原文 → 导出必须被拦下且不产生下载
  await page.evaluate(() => { window.__workbench.state.items[0].raw_text = ''; });
  let downloaded = false;
  page.once('download', () => { downloaded = true; });
  await page.click('#export-draft');
  await page.waitForTimeout(350);
  const blockedTag = await page.locator('#report-tag').textContent();
  const blockedText = await page.locator('#report-body').innerText();
  console.log('破坏后:', { tag: blockedTag, downloaded,
    hasBlocker: /缺 raw_text/.test(blockedText), flash: await page.locator('#msg').textContent() });

  await browser.close();
  const ok = noScriptHint && /已导出/.test(tag) && /不需要再运行任何脚本/.test(report)
    && /coarse 框|条 coarse/.test(report)
    && row.prelabel_source && row.prelabel_source.annotation_source === 'agent_vision_draft'
    && row.notes.some(n => n.includes('不是从零抄录'))
    && text.trim().split('\n').length === 1 && row.engineering_items.length === 7
    && row.engineering_items.every(i => i.box_precision === 'coarse')
    && row.fields.drawing_number.value === null && row.fields.drawing_number.status === 'absent'
    && row.fields.title.value === null && row.fields.title.status === 'absent'
    && row.fields.material.value === null
    && Array.isArray(intake.fields) && intake.fields.length === 5
    && !downloaded && /拦下/.test(blockedTag) && /缺 raw_text/.test(blockedText)
    && errors.length === 0;
  console.log('\nJS 错误数:', errors.length);
  errors.slice(0, 5).forEach(e => console.log('  ', e));
  console.log('导出一步到位:', ok ? 'PASS' : 'FAIL');
  process.exit(ok ? 0 : 1);
})().catch(e => { console.error('测试异常:', e); process.exit(1); });
