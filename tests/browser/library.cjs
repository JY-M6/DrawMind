/* 图纸库页面回归：查询、筛选、同版本载入与历史快照边界。 */
const { chromium } = require('playwright');
const results = [];
function check(name, ok, extra) {
  results.push({ name, ok: !!ok });
  console.log((ok ? 'PASS  ' : 'FAIL  ') + name + (extra !== undefined ? '  :: ' + extra : ''));
}
(async () => {
  const browser = await chromium.launch({ channel: 'msedge', headless: true });
  const page = await browser.newPage({ viewport: { width: 1500, height: 1000 } });
  const errors = [];
  page.on('pageerror', e => errors.push(String(e)));

  await page.goto('http://127.0.0.1:5000/');
  await page.locator('.sample-card').first().click();
  await page.waitForSelector('#preview-wrap:not(.hidden)');
  await page.click('#submit-button');
  await page.waitForSelector('#result-content:not(.hidden)', { timeout: 20000 });

  await page.click('#library-button');
  await page.waitForSelector('#library-dialog:not([hidden])');
  await page.waitForSelector('.library-open', { timeout: 10000 });
  await page.waitForFunction(() => document.activeElement?.id === 'library-drawing-number');
  const dialogFocus = await page.evaluate(() => {
    const nodes = [...document.querySelectorAll('#library-dialog button:not(:disabled), #library-dialog input:not(:disabled)')]
      .filter(node => node.offsetWidth || node.offsetHeight || node.getClientRects().length);
    nodes[nodes.length - 1].focus();
    return nodes[0].id;
  });
  await page.keyboard.press('Tab');
  const trapped = await page.evaluate(() => document.activeElement?.id || '');
  check('图纸库打开聚焦筛选框且 Tab 循环', dialogFocus === 'library-close' && trapped === 'library-close',
    dialogFocus + ' / ' + trapped);
  await page.focus('#library-drawing-number');
  const initial = await page.evaluate(() => ({
    rows: document.querySelectorAll('#library-body tr').length,
    total: document.getElementById('library-total').textContent,
    prevDisabled: document.getElementById('library-prev').disabled,
    firstMode: document.querySelector('#library-body tr:first-child td:nth-child(5)')?.textContent || '',
    firstTask: document.querySelector('.library-open')?.dataset.taskId || '',
    firstVersion: document.querySelector('.library-open')?.dataset.version || '',
  }));
  check('图纸库可查询并显示任务', initial.rows >= 1 && initial.total.includes('共'), JSON.stringify(initial));
  check('图纸库模式与结果页使用相同中文标识', initial.firstMode === '演示样例', initial.firstMode);
  check('载入与导出携带同一任务版本', initial.firstTask.length === 32 && /^\d+$/.test(initial.firstVersion),
    initial.firstTask + ' / v' + initial.firstVersion);

  await page.selectOption('#library-page-size', '50');
  await page.waitForTimeout(450);
  const pageSize = await page.evaluate(() => ({
    value: document.getElementById('library-page-size').value,
    rows: document.querySelectorAll('#library-body tr').length,
  }));
  check('图纸库每页条数可切换', pageSize.value === '50' && pageSize.rows <= 50, JSON.stringify(pageSize));

  await page.fill('#library-material', '45钢');
  await page.click('#library-filters button[type="submit"]');
  await page.waitForTimeout(500);
  const filtered = await page.evaluate(() => ({
    rows: [...document.querySelectorAll('#library-body tr')].map(tr => tr.innerText),
    status: document.getElementById('library-status').textContent,
  }));
  check('材料筛选生效', filtered.rows.length >= 1 && filtered.rows.every(text => text.includes('45钢')),
    filtered.rows.slice(0, 2).join(' | '));

  await page.click('#library-reset');
  await page.waitForTimeout(400);
  const row = page.locator('#library-body tr').filter({ has: page.locator('.library-open') }).first();
  const taskId = await row.locator('.library-open').getAttribute('data-task-id');
  const version = await row.locator('.library-open').getAttribute('data-version');
  await row.locator('.library-open').press('Enter');
  await page.waitForSelector('#library-dialog', { state: 'hidden' });
  await page.waitForSelector('#result-content:not(.hidden)');
  const archived = await page.evaluate(() => ({
    taskId: document.getElementById('result-task-id').title,
    version: document.getElementById('result-version').textContent,
    status: document.getElementById('result-status').textContent,
    evidence: document.getElementById('evidence-source').textContent,
    image: document.getElementById('evidence-image').getAttribute('src'),
    exportDisabled: document.getElementById('export-button').disabled,
    tab: document.querySelector('.tab.active').textContent.trim(),
    focus: document.activeElement?.id || '',
  }));
  check('历史任务按条目版本载入', archived.taskId === taskId && archived.version === 'v' + version,
    JSON.stringify({ task: archived.taskId, version: archived.version }));
  check('历史快照明确标注原图未载入', archived.status.includes('历史快照') &&
    archived.evidence.includes('原图未载入') && !archived.image, JSON.stringify(archived));
  check('历史快照仍可指定版本导出', archived.exportDisabled === false, String(archived.exportDisabled));
  check('载入历史任务后页签复位到结构化数据', archived.tab.includes('结构化数据'), archived.tab);
  check('键盘载入历史任务后焦点移入结果页', archived.focus === 'tab-structured', archived.focus);

  await page.click('#library-button');
  await page.waitForSelector('#library-dialog:not([hidden])');
  await page.keyboard.press('Escape');
  await page.waitForSelector('#library-dialog', { state: 'hidden' });
  const restoredFocus = await page.evaluate(() => document.activeElement?.id || '');
  check('Esc 可关闭图纸库并恢复焦点', restoredFocus === 'library-button', restoredFocus);
  check('无 JS 运行时错误', errors.length === 0, errors.join(' | ').slice(0, 160));

  await browser.close();
  const bad = results.filter(item => !item.ok);
  console.log('\n===== ' + (results.length - bad.length) + '/' + results.length + ' 图纸库回归通过 =====');
  process.exit(bad.length ? 1 : 0);
})().catch(error => { console.error(error); process.exit(2); });
