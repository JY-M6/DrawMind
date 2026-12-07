/* 回归：换 JSONL 必须换图纸（2026-11-05 用户报的真缺陷）。
   旧版底图写死在 HTML 里，导入另一张图的草案时只换条目不换图，
   B 图的框叠在 A 图上，人工无法判断正误。
   覆盖：图文不一致拦下导出 / 一次多选「草案+PNG」自动配对 / 手动换图 /
   25 图通用工作台自动切图 / 导出文件名跟随 / 刷新后恢复 / 导出内容底图字段正确。
   用系统 Edge + playwright；产出为工具自测样例，不是真值。 */
const { chromium } = require('playwright');
const path = require('path');
const fs = require('fs');
const { pathToFileURL } = require('url');

const HERE = __dirname;
const BATCH = path.resolve(HERE, '../screen/batch');
const PILOT = path.join(HERE, '标注工作台.html');
const LIB = path.join(BATCH, '通用工作台_25图.html');
const D3 = path.join(BATCH, 'drafts/MGAALU-003001.jsonl');
const I3 = path.join(BATCH, 'img/MGAALU-003001.png');
const D9 = path.join(BATCH, 'drafts/MGAALU-009005.jsonl');
const OUT1 = path.join(HERE, '图文配对_工具自测.jsonl');
const OUT2 = path.join(HERE, '通用自动切图_工具自测.jsonl');
const EDGE = 'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe';
const url = p => pathToFileURL(p).href;

(async () => {
  const browser = await chromium.launch({
    executablePath: fs.existsSync(EDGE) ? EDGE : undefined, headless: true,
  });
  const errors = [];
  // 每个场景用独立 context，避免 file:// 同源 localStorage 互相污染而掩盖真实缺陷
  const newPage = async () => {
    const c = await browser.newContext({ acceptDownloads: true, viewport: { width: 1500, height: 1000 } });
    const p = await c.newPage();
    p.on('pageerror', e => errors.push(String(e)));
    return p;
  };
  const snap = p => p.evaluate(() => {
    const w = window.__workbench;
    const src = document.getElementById('sheet').src;
    return {
      part: w.currentImage.part, image: w.currentImage.image,
      srcLen: src.length, srcTail: src.slice(-120),
      mismatch: w.imageMismatch, flag: document.getElementById('img-flag').textContent,
      alert: document.getElementById('image-alert').style.display,
      items: Number(document.getElementById('item-count').textContent),
      exportName: document.getElementById('export-name').value,
    };
  });

  /* ---------- A. 普通工作台：不一致必须拦下 ---------- */
  const p = await newPage();
  await p.goto(url(PILOT), { waitUntil: 'load' }); await p.waitForTimeout(250);
  const a0 = await snap(p);
  await p.setInputFiles('#file', D3); await p.waitForTimeout(350);
  const a1 = await snap(p);
  console.log('[A1] 试点导入 003001:', a1, '｜底图是否被误换:', a0.srcLen !== a1.srcLen);
  await p.fill('#annotator', 'image-switch-A');
  let leaked = false;
  const leakHandler = () => { leaked = true; };
  p.on('download', leakHandler);
  await p.click('#export-draft'); await p.waitForTimeout(300);
  p.off('download', leakHandler);   // 必须摘掉，否则 B 段正常导出会把它置 true
  const leakedAtA2 = leaked;
  const blockedText = await p.locator('#report-body').innerText();
  console.log('[A2] 不一致时下载:', leakedAtA2, '｜报告含阻断:', /底图与草案不一致/.test(blockedText));

  /* ---------- B. 一次多选「草案 + PNG」自动配对 ---------- */
  await p.setInputFiles('#file', [D3, I3]); await p.waitForTimeout(500);
  const bAnnotator = await p.inputValue('#annotator');
  console.log('[B0] 导入后标注者（应保留当前操作者）:', JSON.stringify(bAnnotator));
  await p.fill('#annotator', 'image-switch-A');
  const b1 = await snap(p);
  console.log('[B1] 多选配对后:', b1);
  let dl = p.waitForEvent('download');
  await p.click('#export-draft');
  await (await dl).saveAs(OUT1);
  const row1 = JSON.parse(fs.readFileSync(OUT1, 'utf8').trim().split('\n')[0]);
  console.log('[B2] 导出内容:', { image: row1.image, sample_id: row1.sample_id,
    items: row1.engineering_items.length, sha: (row1.file_sha256 || '').slice(0, 12) });

  /* ---------- C. 通用工作台：内置 25 图自动切图 ---------- */
  const g = await newPage();
  await g.goto(url(LIB), { waitUntil: 'load' }); await g.waitForTimeout(600);
  const c0 = await snap(g);
  const libKeys = await g.evaluate(() => window.__workbench.libraryKeys.length);
  await g.setInputFiles('#file', D3); await g.waitForTimeout(600);
  const c1 = await snap(g);
  const info3 = await g.evaluate(() => window.__workbench.librarySrcInfo('MGAALU-003001'));
  const matched3 = c1.srcLen === info3.len && c1.srcTail === info3.tail;
  const header2 = await g.locator('#header-img').textContent();
  const heading2 = await g.locator('#heading-part').textContent();
  console.log('[C1] 通用初始:', { libKeys, part: c0.part, items: c0.items, name: c0.exportName });
  console.log('    切图后页头:', header2, '｜标题追加:', heading2);
  console.log('[C2] 导入 003001 后:', c1, '｜与图库该图完全一致:', matched3);
  await g.setInputFiles('#file', D9); await g.waitForTimeout(600);
  const c2 = await snap(g);
  const info9 = await g.evaluate(() => window.__workbench.librarySrcInfo('MGAALU-009005'));
  console.log('[C3] 再导入 009005:', { part: c2.part, name: c2.exportName, items: c2.items,
    matched: c2.srcLen === info9.len && c2.srcTail === info9.tail });

  // 刷新后应从 image_key 恢复到 009005，不能回到第一张
  await g.reload({ waitUntil: 'load' }); await g.waitForTimeout(600);
  const c3 = await snap(g);
  console.log('[C4] 刷新恢复:', { part: c3.part, mismatch: c3.mismatch, items: c3.items });

  await g.fill('#annotator', 'image-switch-lib');
  dl = g.waitForEvent('download');
  await g.click('#export-draft');
  await (await dl).saveAs(OUT2);
  const row2 = JSON.parse(fs.readFileSync(OUT2, 'utf8').trim().split('\n')[0]);
  const report2 = await g.locator('#report-body').innerText();
  console.log('[C5] 通用导出:', { image: row2.image, sample_id: row2.sample_id,
    reportHasImage: /当前底图/.test(report2) });

  /* ---------- D. 手动单独换底图 ---------- */
  const h = await newPage();
  await h.goto(url(PILOT), { waitUntil: 'load' }); await h.waitForTimeout(250);
  await h.setInputFiles('#file', D3); await h.waitForTimeout(300);
  const d0 = await snap(h);
  await h.setInputFiles('#image-file', I3); await h.waitForTimeout(500);
  const d1 = await snap(h);
  console.log('[D] 手动换图:', { before: d0.mismatch, after: d1.part,
    flag: d1.flag, srcChanged: d0.srcLen !== d1.srcLen });

  await browser.close();
  const checks = {
    a1_mismatch: !!a1.mismatch && a1.mismatch.want === 'MGAALU-003001',
    a1_alert: a1.alert === 'block', a1_flag: /不一致/.test(a1.flag),
    a0_src_unchanged: a0.srcLen === a1.srcLen,
    no_leak: !leakedAtA2, blocked_report: /底图与草案不一致/.test(blockedText),
    own_name_kept: bAnnotator === 'image-switch-A',
    b1_clear: !b1.mismatch, b1_part: b1.part === 'MGAALU-003001', b1_src: b1.srcLen !== a1.srcLen,
    b1_name: b1.exportName === 'MGAALU-003001_标注草案.jsonl',
    row1_image: row1.image === 'MGAALU-003001.png', row1_sid: row1.sample_id === 's76-MGAALU-003001',
    row1_items: row1.engineering_items.length === 6,
    lib25: libKeys === 25, c0_part: c0.part === 'MGAALU-001001',
    c1_part: c1.part === 'MGAALU-003001', c1_src: matched3, c1_clear: !c1.mismatch,
    header_synced: /MGAALU-003001\.png/.test(header2) && /MGAALU-003001/.test(heading2),
    c1_name: c1.exportName === 'MGAALU-003001_标注草案.jsonl',
    c2_part: c2.part === 'MGAALU-009005', c2_src: c2.srcLen === info9.len && c2.srcTail === info9.tail,
    c3_part: c3.part === 'MGAALU-009005', c3_clear: !c3.mismatch,
    row2_image: row2.image === 'MGAALU-009005.png', row2_sid: row2.sample_id === 's76-MGAALU-009005',
    report_image: /当前底图/.test(report2),
    d0_mismatch: !!d0.mismatch, d1_clear: !d1.mismatch, d1_part: d1.part === 'MGAALU-003001',
    d_src: d0.srcLen !== d1.srcLen,
    no_js_errors: errors.length === 0,
  };
  console.log('未通过项:', Object.entries(checks).filter(([,v])=>!v).map(([k])=>k));
  const ok = Object.values(checks).every(Boolean);
  console.log('\nJS 错误数:', errors.length);
  errors.slice(0, 5).forEach(e => console.log('  ', e));
  console.log('换 JSONL 换图纸 / 图文绑定:', ok ? 'PASS' : 'FAIL');
  process.exit(ok ? 0 : 1);
})().catch(e => { console.error('测试异常:', e); process.exit(1); });
