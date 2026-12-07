/* 回归：通用工作台（不绑定数据集）——任意图纸、任意草案、团队元数据、多人署名。
   覆盖：无图时拦下导出 / 选图后 sample_id 自动填 / 导入草案自动配对 /
   团队元数据写入每一份导出 / 导出文件名带标注者 / 换图清空并确认 / JS 错误。
   用系统 Edge + playwright；产出为工具自测样例，不是真值。 */
const { chromium } = require('playwright');
const path = require('path');
const fs = require('fs');
const { pathToFileURL } = require('url');

const HERE = __dirname;
const GEN = path.resolve(HERE, '../generic/通用标注工作台.html');
const BATCH = path.resolve(HERE, '../screen/batch');
const IMG3 = path.join(BATCH, 'img/MGAALU-003001.png');
const IMG9 = path.join(BATCH, 'img/MGAALU-009005.png');
const D3 = path.join(BATCH, 'drafts/MGAALU-003001.jsonl');
const OUT = path.join(HERE, '通用版_工具自测.jsonl');
const EDGE = 'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe';

(async () => {
  const browser = await chromium.launch({
    executablePath: fs.existsSync(EDGE) ? EDGE : undefined, headless: true,
  });
  const ctx = await browser.newContext({ acceptDownloads: true, viewport: { width: 1500, height: 1000 } });
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(String(e)));
  let dialogs = 0;
  page.on('dialog', async d => { dialogs++; await d.accept(); });

  await page.goto(pathToFileURL(GEN).href, { waitUntil: 'load' });
  await page.waitForTimeout(300);

  const s0 = await page.evaluate(() => ({
    queue: getComputedStyle(document.getElementById('queue-bar')).display,
    imgbar: getComputedStyle(document.getElementById('image-bar')).display,
    hint: getComputedStyle(document.getElementById('empty-hint')).display,
    canvas: getComputedStyle(document.getElementById('canvas')).display,
    ds: getComputedStyle(document.getElementById('dataset-box')).display,
  }));
  console.log('[1] 初始界面:', s0);

  // 无图直接导出 → 必须被拦
  await page.fill('#annotator', 'generic-A');
  let leaked = false;
  const leak = () => { leaked = true; };
  page.on('download', leak);
  await page.click('#export-draft');
  await page.waitForTimeout(300);
  page.off('download', leak);
  const noImgReport = await page.locator('#report-body').innerText();
  console.log('[2] 无图导出被拦:', !leaked, '｜报告:', /还没有选择图纸/.test(noImgReport));

  // 选图 → sample_id 自动填、图显示
  await page.setInputFiles('#image-files', IMG3);
  await page.waitForTimeout(500);
  const s1 = await page.evaluate(() => ({
    sid: document.getElementById('sample-id').value,
    name: document.getElementById('queue-name').textContent,
    hint: getComputedStyle(document.getElementById('empty-hint')).display,
    canvas: getComputedStyle(document.getElementById('canvas')).display,
    w: window.__workbench.currentImage.image_width,
    srcTail: document.getElementById('sheet').src.slice(-80),
  }));
  console.log('[3] 选图后:', s1);

  // 团队元数据 + 导入草案
  await page.fill('#ds-source', 'Acme 授权图纸 2026');
  await page.dispatchEvent('#ds-source', 'change');
  await page.fill('#ds-license', 'CC BY-SA 4.0');
  await page.dispatchEvent('#ds-license', 'change');
  await page.fill('#ds-group', 'acme-pump-a');
  await page.dispatchEvent('#ds-group', 'change');
  await page.setInputFiles('#file', D3);
  await page.waitForTimeout(400);
  const s2 = await page.evaluate(() => ({
    items: window.__workbench.state.items.length,
    mismatch: window.__workbench.imageMismatch,
    source: window.__workbench.state.dataset.source,
  }));
  console.log('[4] 导入草案:', s2);

  // 批量校准 + 导出
  await page.click('#calibrate-all');
  await page.waitForTimeout(250);
  let dl = page.waitForEvent('download');
  await page.click('#export-draft');
  const d1 = await dl;
  await d1.saveAs(OUT);
  const row = JSON.parse(fs.readFileSync(OUT, 'utf8').trim().split('\n')[0]);
  console.log('[5] 导出:', { name: d1.suggestedFilename(), lines: fs.readFileSync(OUT, 'utf8').trim().split('\n').length,
    sample_id: row.sample_id, image: row.image, annotator: row.annotator,
    source: row.source, license: row.license, group: row.group,
    items: row.engineering_items.length,
    manual: row.engineering_items.every(i => i.box_precision === 'manual'),
    cal: !!row.calibration });

  // 换图：确认后应清空旧条目、sample_id 跟着换
  await page.setInputFiles('#image-files', IMG9);
  await page.waitForTimeout(600);
  const s3 = await page.evaluate(() => ({
    sid: document.getElementById('sample-id').value,
    name: document.getElementById('queue-name').textContent,
    items: window.__workbench.state.items.length,
    w: window.__workbench.currentImage.image_width,
    srcTail: document.getElementById('sheet').src.slice(-80),
  }));
  console.log('[6] 换图后:', s3, '｜确认框次数:', dialogs);

  const report = await page.locator('#report-body').innerText();
  await browser.close();

  const checks = {
    queue_visible: s0.queue === 'flex', imgbar_hidden: s0.imgbar === 'none',
    hint_visible: s0.hint === 'block', canvas_hidden: s0.canvas === 'none',
    dataset_visible: s0.ds === 'block',
    no_img_blocked: !leaked && /还没有选择图纸/.test(noImgReport),
    auto_sid: s1.sid === 'MGAALU-003001', img_shown: s1.hint === 'none' && s1.canvas === 'block' && s1.w > 1000,
    draft_matched: s2.items === 6 && !s2.mismatch,
    export_name: d1.suggestedFilename() === 'MGAALU-003001_generic-A_标注草案.jsonl',
    export_meta: row.sample_id === 'MGAALU-003001' && row.image === 'MGAALU-003001.png'
      && row.annotator === 'generic-A' && row.source === 'Acme 授权图纸 2026'
      && row.license === 'CC BY-SA 4.0' && row.group === 'acme-pump-a',
    export_items: row.engineering_items.length === 6 && row.engineering_items.every(i => i.box_precision === 'manual'),
    export_cal: !!row.calibration,
    switch_clears: s3.sid === 'MGAALU-009005' && s3.name === 'MGAALU-009005.png'
      && s3.items === 0 && s3.srcTail !== s1.srcTail,
    one_confirm: dialogs === 2,   // 批量校准 + 换图
    no_js_errors: errors.length === 0,
  };
  console.log('\n未通过项:', Object.entries(checks).filter(([,v])=>!v).map(([k])=>k));
  console.log('JS 错误数:', errors.length);
  errors.slice(0, 5).forEach(e => console.log('  ', e));
  const ok = Object.values(checks).every(Boolean);
  console.log('通用工作台（任意图 / 多人 / 元数据）:', ok ? 'PASS' : 'FAIL');
  process.exit(ok ? 0 : 1);
})().catch(e => { console.error('测试异常:', e); process.exit(1); });
