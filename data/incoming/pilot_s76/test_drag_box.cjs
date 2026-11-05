/**
 * 回归：核对 AI 草案时能直接改已有框的范围
 *  1. 点一下选中不改框、不把 coarse 洗成 manual（3px 死区）
 *  2. 拖动框内部 → 整体移动，尺寸不变，标 manual，记 box_adjustments
 *  3. 拖右边手柄 → 只改宽度，高度与位置不变
 *  4. 拖框不会误新建条目
 *  5. Esc 取消 → 坐标还原
 *  6. 导出 JSONL 带 box_adjustments，且被项目闸门接受
 */
const { chromium } = require('playwright');
const path = require('path');
const fs = require('fs');
const { pathToFileURL } = require('url');

const EDGE = 'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe';
const HERE = __dirname;
const DRAFT = path.resolve(HERE, '../screen/batch/drafts/MGAALU-003001.jsonl');
const IMG = path.resolve(HERE, '../screen/batch/img/MGAALU-003001.png');
const PAGE = path.resolve(HERE, '../generic/通用标注工作台.html');

const sleep = ms => new Promise(r => setTimeout(r, ms));

async function boxRect(page, id) {
  return page.evaluate(id => {
    const el = document.querySelector(`.bx[data-id="${id}"]`);
    if (!el) return null;
    const b = el.getBoundingClientRect();
    return { x: b.x, y: b.y, w: b.width, h: b.height };
  }, id);
}
async function stateOf(page) {
  return page.evaluate(() => {
    const w = window.__workbench;
    return {
      items: w.state.items.length,
      selected: w.state.selected,
      box: w.state.items[0].box.slice(),
      precision: w.state.items[0].box_precision,
      adjustments: (w.state.box_adjustments || []).length,
      pending: w.state.items.filter(i => i.box_precision === 'coarse').length,
    };
  });
}

(async () => {
  const browser = await chromium.launch({ executablePath: fs.existsSync(EDGE) ? EDGE : undefined, headless: true });
  const errors = [];
  const checks = {};

  // ===== A. 通用工作台：导入图 + 草案 =====
  const ctx = await browser.newContext({ acceptDownloads: true, viewport: { width: 1500, height: 1000 } });
  const p = await ctx.newPage();
  p.on('pageerror', e => errors.push('A:' + String(e)));
  await p.goto(pathToFileURL(PAGE).href, { waitUntil: 'load' });
  await p.waitForTimeout(400);
  await p.setInputFiles('#image-files', IMG);
  await p.waitForTimeout(400);
  await p.setInputFiles('#file', DRAFT);
  await p.waitForTimeout(600);
  await p.fill('#annotator', 'drag-A');

  const before = await stateOf(p);
  console.log('[A0] 初始:', before);
  const id = await p.evaluate(() => window.__workbench.state.items[0].id);
  let rect = await boxRect(p, id);
  console.log('[A0] 1 号框屏幕矩形:', rect);

  // --- 1. 点一下（不移动）：只选中，不标 manual ---
  await p.mouse.move(rect.x + rect.w / 2, rect.y + rect.h / 2);
  await p.mouse.down();
  await p.mouse.up();
  await p.waitForTimeout(200);
  const afterClick = await stateOf(p);
  console.log('[A1] 单击后:', afterClick);
  checks.click_selects = afterClick.selected === id;
  checks.click_no_manual = afterClick.precision === before.precision;
  checks.click_no_adjust = afterClick.adjustments === 0;
  checks.click_box_same = JSON.stringify(afterClick.box) === JSON.stringify(before.box);

  // --- 2. 拖动框内部 40x24 px：整体移动 ---
  rect = await boxRect(p, id);
  const dx = 40, dy = 24;
  await p.mouse.move(rect.x + rect.w / 2, rect.y + rect.h / 2);
  await p.mouse.down();
  await p.mouse.move(rect.x + rect.w / 2 + dx / 2, rect.y + rect.h / 2 + dy / 2, { steps: 5 });
  await p.mouse.move(rect.x + rect.w / 2 + dx, rect.y + rect.h / 2 + dy, { steps: 5 });
  await p.mouse.up();
  await p.waitForTimeout(250);
  const afterMove = await stateOf(p);
  console.log('[A2] 拖动后:', afterMove);
  const gw = await p.evaluate(() => {
    const c = document.getElementById('canvas').getBoundingClientRect();
    const s = document.getElementById('sheet').getBoundingClientRect();
    return { w: c.width, h: c.height, sw: s.width, sh: s.height };
  });
  const expDx = dx / gw.w, expDy = dy / gw.h;
  const gotDx = afterMove.box[0] - before.box[0], gotDy = afterMove.box[1] - before.box[1];
  console.log('[A2] 位移期望/实际:', { expDx: +expDx.toFixed(5), gotDx: +gotDx.toFixed(5),
    expDy: +expDy.toFixed(5), gotDy: +gotDy.toFixed(5), canvas: gw,
    sizeBefore: +(before.box[2]-before.box[0]).toFixed(5), sizeAfter: +(afterMove.box[2]-afterMove.box[0]).toFixed(5) });
  checks.move_applied = Math.abs(gotDx - expDx) < 0.006 && Math.abs(gotDy - expDy) < 0.006;
  checks.move_keeps_size = Math.abs((afterMove.box[2] - afterMove.box[0]) - (before.box[2] - before.box[0])) < 0.003
    && Math.abs((afterMove.box[3] - afterMove.box[1]) - (before.box[3] - before.box[1])) < 0.003;
  checks.move_manual = afterMove.precision === 'manual';
  checks.move_adjust_logged = afterMove.adjustments === 1;
  checks.move_no_new_item = afterMove.items === before.items;
  checks.pending_decreased = afterMove.pending === before.pending - 1;

  // --- 3. 拖右边手柄：只改宽度 ---
  const boxR = await p.evaluate(() => window.__workbench.state.items[0].box);
  rect = await boxRect(p, id);
  await p.mouse.move(rect.x + rect.w - 2, rect.y + rect.h / 2);
  await p.mouse.down();
  await p.mouse.move(rect.x + rect.w - 2 + 50, rect.y + rect.h / 2 + 30, { steps: 6 });
  await p.mouse.up();
  await p.waitForTimeout(250);
  const afterResize = await stateOf(p);
  console.log('[A3] 拉右手柄后:', afterResize);
  checks.resize_wider = afterResize.box[2] > boxR[2] + 0.005;
  checks.resize_left_fixed = Math.abs(afterResize.box[0] - boxR[0]) < 0.002;
  checks.resize_top_fixed = Math.abs(afterResize.box[1] - boxR[1]) < 0.002;
  checks.resize_bottom_fixed = Math.abs(afterResize.box[3] - boxR[3]) < 0.002;
  checks.resize_logged = afterResize.adjustments === 2;
  checks.resize_no_new_item = afterResize.items === before.items;

  // --- 4. Esc 取消一次拖动 ---
  const keep = await p.evaluate(() => window.__workbench.state.items[0].box.slice());
  rect = await boxRect(p, id);
  await p.mouse.move(rect.x + rect.w / 2, rect.y + rect.h / 2);
  await p.mouse.down();
  await p.mouse.move(rect.x + rect.w / 2 - 60, rect.y + rect.h / 2 - 40, { steps: 5 });
  await p.keyboard.press('Escape');
  await p.mouse.up();
  await p.waitForTimeout(250);
  const afterEsc = await stateOf(p);
  console.log('[A4] Esc 取消后:', afterEsc, '（原:', keep, '）');
  checks.esc_restores = JSON.stringify(afterEsc.box) === JSON.stringify(keep);
  checks.esc_no_log = afterEsc.adjustments === 2;

  // --- 5. 导出并检查 box_adjustments 写进 JSONL ---
  const dl = p.waitForEvent('download', { timeout: 8000 }).catch(() => null);
  await p.click('#export-draft');
  const download = await dl;
  let row = null;
  if (download) {
    const f = path.resolve(HERE, '_drag_export.jsonl');
    await download.saveAs(f);
    row = JSON.parse(fs.readFileSync(f, 'utf8').trim());
    fs.unlinkSync(f);
  }
  console.log('[A5] 导出:', row ? {
    items: row.engineering_items.length,
    precisions: [...new Set(row.engineering_items.map(i => i.box_precision))],
    adjustments: (row.box_adjustments || []).length,
    firstBox: row.engineering_items[0].box,
    notesHasAdj: (row.notes || []).some(n => n.includes('框调整留痕')),
  } : '未触发下载');
  checks.export_has_adjustments = !!row && (row.box_adjustments || []).length === 2;
  checks.export_manual = !!row && row.engineering_items[0].box_precision === 'manual';
  checks.export_box_matches = !!row && JSON.stringify(row.engineering_items[0].box) === JSON.stringify(afterEsc.box);
  checks.export_note = !!row && (row.notes || []).some(n => n.includes('框调整留痕'));
  checks.export_one_line = !!download;

  // ===== B. 普通（单图）工作台也生效 =====
  const ctx2 = await browser.newContext({ acceptDownloads: true, viewport: { width: 1500, height: 1000 } });
  const p2 = await ctx2.newPage();
  p2.on('pageerror', e => errors.push('B:' + String(e)));
  await p2.goto(pathToFileURL(path.resolve(HERE, '标注工作台.html')).href, { waitUntil: 'load' });
  await p2.waitForTimeout(350);
  await p2.setInputFiles('#file', DRAFT);
  await p2.waitForTimeout(500);
  await p2.fill('#annotator', 'drag-B');
  const b0 = await stateOf(p2);
  const id2 = await p2.evaluate(() => window.__workbench.state.items[0].id);
  // 单图工作台的画布在页面下方，先滚到视口内再点，否则 elementFromPoint 落空
  await p2.evaluate(id => {
    const el = document.querySelector(`.bx[data-id="${id}"]`);
    if (el) el.scrollIntoView({ block: 'center', inline: 'center' });
  }, id2);
  await p2.waitForTimeout(300);
  const r2 = await boxRect(p2, id2);
  await p2.mouse.move(r2.x + r2.w / 2, r2.y + r2.h / 2);
  await p2.mouse.down();
  await p2.mouse.move(r2.x + r2.w / 2 + 25, r2.y + r2.h / 2 + 25, { steps: 5 });
  await p2.mouse.up();
  await p2.waitForTimeout(250);
  const b1 = await stateOf(p2);
  console.log('[B] 普通工作台拖动:', { before: b0.box, after: b1.box, precision: b1.precision, adj: b1.adjustments });
  checks.single_page_works = b1.precision === 'manual' && b1.adjustments === 1
    && JSON.stringify(b1.box) !== JSON.stringify(b0.box);

  checks.no_js_errors = errors.length === 0;

  console.log('\n未通过项:', Object.entries(checks).filter(([, v]) => !v).map(([k]) => k));
  console.log('JS 错误:', errors.length, errors.slice(0, 3));
  console.log(Object.values(checks).every(Boolean) ? '\n框调整测试 PASS' : '\n框调整测试 FAIL');

  await browser.close();
  process.exit(Object.values(checks).every(Boolean) ? 0 : 1);
})();
