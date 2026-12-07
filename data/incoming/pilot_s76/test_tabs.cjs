/* 回归：切换标签页 / 刷新 / 新开同页，进度是否还在；以及存储被禁用时的降级。
   用系统 Edge + playwright。仅验证工具行为，产出不是真值。 */
const { chromium } = require('playwright');
const path = require('path');
const fs = require('fs');
const { pathToFileURL } = require('url');

const HERE = __dirname;
const HTML = path.join(HERE, '标注工作台.html');
const EDGE = 'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe';
const URL = pathToFileURL(HTML).href;

async function snapshot(page) {
  return page.evaluate(() => ({
    annotator: document.getElementById('annotator').value,
    items: window.__workbench.state.items.length,
    raw: window.__workbench.state.items.map(i => i.raw_text),
    title: window.__workbench.state.fields.title,
    saveLabel: (document.getElementById('save-status') || {}).textContent || '(无状态条)',
  }));
}

(async () => {
  const browser = await chromium.launch({
    executablePath: fs.existsSync(EDGE) ? EDGE : undefined, headless: true,
  });
  const ctx = await browser.newContext({ viewport: { width: 1600, height: 1000 } });
  const errors = [];
  const ctxErrors = e => errors.push(String(e));
  const page = await ctx.newPage();
  page.on('pageerror', ctxErrors);
  await page.goto(URL, { waitUntil: 'load' });
  await page.waitForTimeout(250);

  // 造进度：标注者 + 字段 + 一个框
  await page.fill('#annotator', 'tab-switch-user');
  await page.locator('input[data-f="title"][data-p="value"]').fill('');
  await page.locator('select[data-f="title"][data-p="status"]').selectOption('absent');
  await page.locator('input[data-f="part_number"][data-p="value"]').fill('MGAALU-001001');
  const canvas = page.locator('#canvas');
  await canvas.scrollIntoViewIfNeeded();
  const b = await canvas.boundingBox();
  await page.mouse.move(b.x + b.width * 0.25, b.y + b.height * 0.15);
  await page.mouse.down();
  await page.mouse.move(b.x + b.width * 0.33, b.y + b.height * 0.19, { steps: 6 });
  await page.mouse.up();
  await page.waitForTimeout(120);
  await page.fill('#e-raw', '174');
  await page.waitForTimeout(200);
  const before = await snapshot(page);
  console.log('[1] 切换前:', JSON.stringify(before));

  // 切到另一个标签页再切回来
  const other = await ctx.newPage();
  await other.goto('about:blank');
  await other.bringToFront();
  await other.waitForTimeout(400);
  await page.bringToFront();
  await page.waitForTimeout(300);
  const afterSwitch = await snapshot(page);
  console.log('[2] 切回原标签页:', JSON.stringify(afterSwitch));

  // 模拟标签页被浏览器回收：整页重载
  await page.reload({ waitUntil: 'load' });
  await page.waitForTimeout(300);
  const afterReload = await snapshot(page);
  console.log('[3] 整页重载后:', JSON.stringify(afterReload));

  // 同来源新开标签页
  const page2 = await ctx.newPage();
  page2.on('pageerror', ctxErrors);
  await page2.goto(URL, { waitUntil: 'load' });
  await page2.waitForTimeout(300);
  const afterNewTab = await snapshot(page2);
  console.log('[4] 新开同页标签:', JSON.stringify(afterNewTab));
  await page2.close();
  await other.close();

  // 存储被完全禁用（沙箱 iframe / 隐私策略）：必须仍能保住进度
  const ctx2 = await browser.newContext({ viewport: { width: 1600, height: 1000 } });
  await ctx2.addInitScript(() => {
    const deny = () => { throw new Error('SecurityError: storage blocked'); };
    try { Object.defineProperty(window, 'localStorage', { get: deny, configurable: true }); } catch (e) {}
    try { Object.defineProperty(window, 'sessionStorage', { get: deny, configurable: true }); } catch (e) {}
  });
  const p3 = await ctx2.newPage();
  p3.on('pageerror', ctxErrors);
  await p3.goto(URL, { waitUntil: 'load' });
  await p3.waitForTimeout(250);
  await p3.fill('#annotator', 'no-storage-user');
  await p3.waitForTimeout(200);
  const blocked = await p3.evaluate(() => ({
    label: (document.getElementById('save-status') || {}).textContent || '(无状态条)',
    hash: location.hash.length,
  }));
  await p3.reload({ waitUntil: 'load' });
  await p3.waitForTimeout(300);
  const afterBlocked = await p3.evaluate(() => document.getElementById('annotator').value);
  console.log('[5] 存储禁用:', JSON.stringify(blocked), '→ 重载后标注者 =', JSON.stringify(afterBlocked));
  await ctx2.close();

  await browser.close();
  const keep = x => x.annotator === 'tab-switch-user' && x.items === 1 && x.raw[0] === '174';
  const ok = keep(before) && keep(afterSwitch) && keep(afterReload) && keep(afterNewTab)
    && errors.length === 0;
  console.log('\nJS 错误数:', errors.length);
  errors.slice(0, 5).forEach(e => console.log('  ', e));
  console.log('\n标签页 / 刷新 / 多标签 进度保持:', ok ? 'PASS' : 'FAIL');
  console.log('存储禁用降级（网址兜底）:', afterBlocked === 'no-storage-user' ? 'PASS' : 'FAIL/仅提示');
  process.exit(ok ? 0 : 1);
})().catch(e => { console.error('测试异常:', e); process.exit(1); });
