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

  // ===== C. 改框 + 刷新后导出仍保留数量、公差、深度与螺纹字段 =====
  const os = require('os');
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'dm_drag_struct_'));
  const pickImg = part => {
    for (const rel of [`../screen/batch/img/${part}.png`, `../truth/img/${part}.png`]) {
      const p = path.resolve(HERE, rel);
      if (fs.existsSync(p)) return p;
    }
    throw new Error(`找不到 ${part} 测试底图`);
  };
  try {
    const ctx3 = await browser.newContext({ acceptDownloads: true, viewport: { width: 1500, height: 1000 } });
    const p3 = await ctx3.newPage();
    p3.on('pageerror', e => errors.push('C:' + String(e)));

    // 1) 真实定稿 MGAALU-026001（含 quantity / thread）+ MGAALU-002001（含 tolerance）+ 显式 depth/through/fit_code 用例
    const img26 = pickImg('MGAALU-026001');
    const draft26Raw = JSON.parse(fs.readFileSync(path.resolve(HERE, '../batch1-final-113/MGAALU-026001_标注草案.jsonl'), 'utf8').trim());
    const draft02Raw = JSON.parse(fs.readFileSync(path.resolve(HERE, '../batch1-final-113/MGAALU-002001_标注草案.jsonl'), 'utf8').trim());
    const tolItem = draft02Raw.engineering_items.find(i => i.tolerance);
    // 补充一条同时携带 quantity + tolerance + depth + through + fit_code 的条目做完整覆盖
    const synthStructItem = {
      type: 'diameter',
      raw_text: '2X Ø9.0 +0.05/-0.02 ↧7.0',
      value: 9.0,
      unit: 'mm',
      confidence: 'high',
      box: [0.32, 0.32, 0.42, 0.36],
      box_precision: 'coarse',
      region: 'drawing_area',
      note: '改框结构化保留回归样例',
      quantity: 2,
      tolerance: { upper: 0.05, lower: -0.02 },
      depth: 7.0,
      through: false,
      fit_code: 'H7',
    };
    const combinedDraft = {
      ...draft26Raw,
      engineering_items: [
        draft26Raw.engineering_items[0], // 9X M3-0.5 TAPPED HOLE ↧7.0 (quantity=9, thread={pitch:0.5})
        { ...tolItem, box: [0.20, 0.22, 0.28, 0.26] }, // 1.6 ±.8 (tolerance={upper:0.8,lower:-0.8})
        synthStructItem,
        ...draft26Raw.engineering_items.slice(1),
      ],
    };
    const combinedDraftPath = path.join(tmpDir, 'MGAALU-026001_struct_test.jsonl');
    fs.writeFileSync(combinedDraftPath, JSON.stringify(combinedDraft) + '\n', 'utf8');

    await p3.goto(pathToFileURL(PAGE).href, { waitUntil: 'load' });
    await p3.waitForTimeout(300);
    await p3.setInputFiles('#image-files', img26);
    await p3.waitForTimeout(350);
    await p3.setInputFiles('#file', combinedDraftPath);
    await p3.waitForTimeout(450);
    await p3.fill('#annotator', 'drag-struct-C');

    // 分别拖动前 3 条（0: quantity+thread, 1: tolerance, 2: quantity+tolerance+depth+through+fit_code）并拉伸第 3 条右边手柄
    const ids3 = await p3.evaluate(() => window.__workbench.state.items.slice(0, 3).map(x => x.id));
    for (let idx = 0; idx < ids3.length; idx++) {
      const targetId = ids3[idx];
      await p3.evaluate(id => {
        const el = document.querySelector(`.bx[data-id="${id}"]`);
        if (el) el.scrollIntoView({ block: 'center', inline: 'center' });
      }, targetId);
      await p3.waitForTimeout(150);
      const rc = await boxRect(p3, targetId);
      await p3.mouse.move(rc.x + rc.w / 2, rc.y + rc.h / 2);
      await p3.mouse.down();
      await p3.mouse.move(rc.x + rc.w / 2 + 22, rc.y + rc.h / 2 + 14, { steps: 4 });
      await p3.mouse.up();
      await p3.waitForTimeout(150);
      if (idx === 2) {
        const rc2 = await boxRect(p3, targetId);
        await p3.mouse.move(rc2.x + rc2.w - 2, rc2.y + rc2.h / 2);
        await p3.mouse.down();
        await p3.mouse.move(rc2.x + rc2.w - 2 + 30, rc2.y + rc2.h / 2, { steps: 4 });
        await p3.mouse.up();
        await p3.waitForTimeout(150);
      }
    }

    // 刷新页面验证 localStorage 持久化和恢复后仍保留 structured 字段（用 #file 补选底图以保留已标条目）
    await p3.reload({ waitUntil: 'load' });
    await p3.waitForTimeout(350);
    await p3.setInputFiles('#file', img26);
    await p3.waitForTimeout(400);

    const dl3Promise = p3.waitForEvent('download', { timeout: 8000 }).catch(() => null);
    await p3.click('#export-draft');
    const dl3 = await dl3Promise;
    let row3 = null;
    if (dl3) {
      const outPath = path.join(tmpDir, 'exported_struct.jsonl');
      await dl3.saveAs(outPath);
      row3 = JSON.parse(fs.readFileSync(outPath, 'utf8').trim());
    }
    const it0 = row3 && row3.engineering_items[0];
    const it1 = row3 && row3.engineering_items[1];
    const it2 = row3 && row3.engineering_items[2];
    console.log('[C] 改框+刷新导出保留结构化字段:', row3 ? {
      it0_qty: it0.quantity, it0_thread: it0.thread, it0_prec: it0.box_precision,
      it1_tol: it1.tolerance, it1_prec: it1.box_precision,
      it2_qty: it2.quantity, it2_tol: it2.tolerance, it2_depth: it2.depth, it2_through: it2.through, it2_fit: it2.fit_code, it2_prec: it2.box_precision,
      adj: (row3.box_adjustments || []).length,
    } : '未导出');
    checks.c_exported = !!row3;
    checks.c_keeps_quantity_and_thread = !!it0 && it0.quantity === 9 && JSON.stringify(it0.thread) === JSON.stringify({ pitch: 0.5 }) && it0.box_precision === 'manual';
    checks.c_keeps_tolerance = !!it1 && JSON.stringify(it1.tolerance) === JSON.stringify({ upper: 0.8, lower: -0.8 }) && it1.box_precision === 'manual';
    checks.c_keeps_depth_and_all = !!it2
      && it2.quantity === 2
      && JSON.stringify(it2.tolerance) === JSON.stringify({ upper: 0.05, lower: -0.02 })
      && it2.depth === 7.0
      && it2.through === false
      && it2.fit_code === 'H7'
      && it2.box_precision === 'manual'
      && JSON.stringify(it2.box) !== JSON.stringify(synthStructItem.box);
    checks.c_has_all_adjustments = !!row3 && (row3.box_adjustments || []).length === 4;

    // 2) 批量单图预载工作台（工作台_MGAALU-026001.html）：改框第 1 条（含 quantity=9, thread.pitch=0.5）后刷新再导出
    const wb26 = path.resolve(HERE, '../screen/batch/工作台_MGAALU-026001.html');
    if (fs.existsSync(wb26)) {
      const ctx4 = await browser.newContext({ acceptDownloads: true, viewport: { width: 1500, height: 1000 } });
      const p4 = await ctx4.newPage();
      p4.on('pageerror', e => errors.push('D:' + String(e)));
      await p4.goto(pathToFileURL(wb26).href, { waitUntil: 'load' });
      await p4.waitForTimeout(350);
      await p4.fill('#annotator', 'drag-struct-D');
      const id4 = await p4.evaluate(() => window.__workbench.state.items[0].id);
      await p4.evaluate(id => {
        const el = document.querySelector(`.bx[data-id="${id}"]`);
        if (el) el.scrollIntoView({ block: 'center', inline: 'center' });
      }, id4);
      await p4.waitForTimeout(200);
      const rc4 = await boxRect(p4, id4);
      await p4.mouse.move(rc4.x + rc4.w / 2, rc4.y + rc4.h / 2);
      await p4.mouse.down();
      await p4.mouse.move(rc4.x + rc4.w / 2 + 18, rc4.y + rc4.h / 2 + 12, { steps: 4 });
      await p4.mouse.up();
      await p4.waitForTimeout(200);
      await p4.reload({ waitUntil: 'load' });
      await p4.waitForTimeout(350);
      const dl4Promise = p4.waitForEvent('download', { timeout: 8000 }).catch(() => null);
      await p4.click('#export-draft');
      const dl4 = await dl4Promise;
      let row4 = null;
      if (dl4) {
        const out4 = path.join(tmpDir, 'exported_wb26.jsonl');
        await dl4.saveAs(out4);
        row4 = JSON.parse(fs.readFileSync(out4, 'utf8').trim());
      }
      const d0 = row4 && row4.engineering_items[0];
      console.log('[D] 预载工作台改框+刷新导出:', d0 ? { raw: d0.raw_text, qty: d0.quantity, thread: d0.thread, prec: d0.box_precision } : '未导出');
      checks.d_preloaded_wb_keeps_struct = !!d0 && d0.quantity === 9 && JSON.stringify(d0.thread) === JSON.stringify({ pitch: 0.5 }) && d0.box_precision === 'manual';
      await ctx4.close();
    }
  } finally {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }

  checks.no_js_errors = errors.length === 0;

  console.log('\n未通过项:', Object.entries(checks).filter(([, v]) => !v).map(([k]) => k));
  console.log('JS 错误:', errors.length, errors.slice(0, 3));
  console.log(Object.values(checks).every(Boolean) ? '\n框调整测试 PASS' : '\n框调整测试 FAIL');

  await browser.close();
  process.exit(Object.values(checks).every(Boolean) ? 0 : 1);
})();
