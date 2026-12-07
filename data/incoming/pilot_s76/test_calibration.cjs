/* 回归：人工导出草案 → 导入工作台 → 显式批量校准 → 重导出。
   覆盖 2026-11-05 人工复核发现的三个真问题：
   1) 7 条框仍是 coarse，gate 第 5 项阻断；
   2) AI 草案备注里的「人工复核确认」字样不能当签字证据；
   3) 手动导入草案时来源链丢失、被写成「人工从零抄录」。
   用系统 Edge + playwright；产出为工具自测样例，不是真值。 */
const { chromium } = require('playwright');
const path = require('path');
const fs = require('fs');
const { pathToFileURL } = require('url');

const HERE = __dirname;
const HTML = path.join(HERE, '标注工作台.html');
const USER_EXPORT = path.join(HERE, 'MGAALU-001001_标注草案.jsonl');
const OUT = path.join(HERE, '校准后_工具自测.jsonl');
const EDGE = 'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe';

(async () => {
  const browser = await chromium.launch({
    executablePath: fs.existsSync(EDGE) ? EDGE : undefined, headless: true,
  });
  const ctx = await browser.newContext({ acceptDownloads: true, viewport: { width: 1600, height: 1100 } });
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(String(e)));
  let dialogs = 0;
  page.on('dialog', async d => { dialogs++; await d.accept(); });

  await page.goto(pathToFileURL(HTML).href, { waitUntil: 'load' });
  await page.waitForTimeout(250);

  // 1) 导入人工导出的那份文件（模拟「重开工作台接着改」）
  await page.setInputFiles('#file', USER_EXPORT);
  await page.waitForTimeout(300);
  await page.fill('#annotator', 'calibration-test-A');
  const before = await page.evaluate(() => ({
    items: window.__workbench.state.items.length,
    coarse: window.__workbench.state.items.filter(i => i.box_precision === 'coarse').length,
    src: window.__workbench.state.prelabel_source,
    badge: document.getElementById('prelabel-badge').textContent,
  }));
  console.log('[1] 导入后:', before);

  // 2) 来源链必须写进文件，且不能谎称「AI 草案」（这份是 human_draft）
  const draftBefore = await page.evaluate(() => window.__workbench.buildDraft());
  const chainOK = !!draftBefore.prelabel_source
    && draftBefore.prelabel_source.file === 'MGAALU-001001_标注草案.jsonl'
    && draftBefore.prelabel_source.annotation_source === 'human_draft'
    && draftBefore.notes.some(n => n.includes('已有草案') && n.includes('不是从零抄录'))
    && !draftBefore.notes.some(n => n.includes('人工抄录，框为人工拖拽'));
  console.log('[2] 来源链如实:', chainOK, '｜notes 首条:', draftBefore.notes[0]);

  // 3) 未校准时导出：报告必须明说 gate 会拦，不能只写「校验通过」
  let dl = page.waitForEvent('download');
  await page.click('#export-draft');
  await (await dl).saveAs(path.join(HERE, '_tmp_before.jsonl'));
  const tagBefore = await page.locator('#report-tag').textContent();
  const reportBefore = await page.locator('#report-body').innerText();
  console.log('[3] 校准前标签:', tagBefore, '｜报告含粗框警告:', /coarse 框|条 coarse/.test(reportBefore));

  // 4) 显式批量校准：必须弹二次确认、必须署名、必须留痕
  await page.click('#calibrate-all');
  await page.waitForTimeout(250);
  const after = await page.evaluate(() => ({
    pending: window.__workbench.state.items.filter(i => i.box_precision === 'coarse').length,
    cal: window.__workbench.state.calibration,
    btnDisabled: document.getElementById('calibrate-all').disabled,
  }));
  console.log('[4] 校准后:', after, '｜确认框次数:', dialogs);

  // 5) 重导出：coarse 归零、留痕写入文件、报告标签回到「校验通过」
  dl = page.waitForEvent('download');
  await page.click('#export-draft');
  await (await dl).saveAs(OUT);
  const tagAfter = await page.locator('#report-tag').textContent();
  const reportAfter = await page.locator('#report-body').innerText();
  const row = JSON.parse(fs.readFileSync(OUT, 'utf8').trim().split('\n')[0]);
  console.log('[5] 重导出:', { tag: tagAfter, coarse: row.engineering_items.filter(i => i.box_precision === 'coarse').length,
    cal: row.calibration, hasChain: !!row.prelabel_source,
    reportHasCalOK: /框校准状态：全部已人工确认/.test(reportAfter) });

  fs.unlinkSync(path.join(HERE, '_tmp_before.jsonl'));
  await browser.close();

  const ok = before.items === 7 && before.coarse === 7
    && chainOK && dialogs === 1
    && /仍有粗框/.test(tagBefore) && /coarse 框|条 coarse/.test(reportBefore)
    && after.pending === 0 && after.btnDisabled
    && after.cal && after.cal.count === 7 && after.cal.by === 'calibration-test-A'
    && row.engineering_items.length === 7
    && row.engineering_items.every(i => i.box_precision === 'manual')
    && row.calibration && row.calibration.count === 7
    && row.notes.some(n => n.includes('校准留痕'))
    && !row.notes.some(n => n.includes('仍有') && n.includes('coarse'))
    && /校验通过/.test(tagAfter)
    && errors.length === 0;
  console.log('\nJS 错误数:', errors.length);
  errors.slice(0, 5).forEach(e => console.log('  ', e));
  console.log('批量校准 / 来源链 / 重导出:', ok ? 'PASS' : 'FAIL');
  process.exit(ok ? 0 : 1);
})().catch(e => { console.error('测试异常:', e); process.exit(1); });
