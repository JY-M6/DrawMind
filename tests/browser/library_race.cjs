/* 图纸库与历史载入竞态回归：逆序响应、切任务意图、未保存保护。 */
const { chromium } = require('playwright');
const results = [];
function check(name, ok, extra) {
  results.push({ name, ok: !!ok });
  console.log((ok ? 'PASS  ' : 'FAIL  ') + name + (extra !== undefined ? '  :: ' + extra : ''));
}
function deferred() {
  let resolve;
  const promise = new Promise(done => { resolve = done; });
  return { promise, resolve };
}
function payload(taskId, title) {
  return {
    job_id: taskId,
    provider: 'demo',
    task: { task_id: taskId, provider: 'demo', mode: 'demo', image_width: 1000, image_height: 700, result_version: 1 },
    blocks: [],
    result_version: 1,
    fields: [
      { field_id: 'F01', type: 'title', type_label: '名称', raw_text: title, value: title, review_status: 'unreviewed', value_origin: 'ocr', source_block_ids: [] },
      { field_id: 'F02', type: 'material', type_label: '材料', raw_text: '45钢', value: '45钢', review_status: 'unreviewed', value_origin: 'ocr', source_block_ids: [] },
    ],
    issues: [], completeness: { numerator: 2, denominator: 2 }, engineering_items: [],
    result: { file_name: title + '.png', title, raw_text: '', rows: [], fields: [], issues: [], materials: ['45钢'] },
  };
}
const A = 'a'.repeat(32);
const B = 'b'.repeat(32);
const item = (taskId, name, material = '45钢') => ({
  task_id: taskId, result_version: 1, drawing_number: null, name,
  material, provider: 'demo', mode: 'demo', created_at: '2026-11-04 10:00:00',
});
(async () => {
  const browser = await chromium.launch({ channel: 'msedge', headless: true });

  // 1. A→B 逆序返回
  {
    const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
    const a = deferred(); const b = deferred();
    await page.route('**/api/drawings?*', route => route.fulfill({ status: 200, contentType: 'application/json',
      body: JSON.stringify({ items: [item(A, 'A任务'), item(B, 'B任务')], total: 2, page: 1, page_size: 20 }) }));
    await page.route(/\/api\/tasks\/a{32}\?result_version=1$/, async route => {
      await a.promise; return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(payload(A, 'A任务')) });
    });
    await page.route(/\/api\/tasks\/b{32}\?result_version=1$/, async route => {
      await b.promise; return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(payload(B, 'B任务')) });
    });
    await page.goto('http://127.0.0.1:5000/');
    await page.click('#library-button');
    await page.waitForSelector('.library-open');
    await page.evaluate(() => { document.querySelectorAll('.library-open')[0].click(); document.querySelectorAll('.library-open')[1].click(); });
    b.resolve();
    await page.waitForFunction(() => document.getElementById('result-task-id').title === 'b'.repeat(32));
    a.resolve();
    await page.waitForTimeout(250);
    const current = await page.evaluate(() => document.getElementById('result-task-id').title);
    check('历史 A→B 逆序返回最终保留 B', current === B, current);
    await page.close();
  }

  // 2. 筛选逆序返回
  {
    const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
    const oldFilter = deferred(); const newFilter = deferred();
    await page.route('**/api/drawings?*', async route => {
      const material = new URL(route.request().url()).searchParams.get('material') || '';
      if (material === 'old') await oldFilter.promise;
      else if (material === 'new') await newFilter.promise;
      const rows = material === 'old' ? [item(A, '旧筛选', 'old')]
        : (material === 'new' ? [item(B, '新筛选', 'new')] : [item(A, '初始')]);
      return route.fulfill({ status: 200, contentType: 'application/json',
        body: JSON.stringify({ items: rows, total: rows.length, page: 1, page_size: 20 }) });
    });
    await page.goto('http://127.0.0.1:5000/');
    await page.click('#library-button');
    await page.waitForSelector('.library-open');
    await page.fill('#library-material', 'old');
    await page.click('#library-filters button[type="submit"]');
    await page.waitForTimeout(80);
    await page.fill('#library-material', 'new');
    await page.click('#library-filters button[type="submit"]');
    newFilter.resolve();
    await page.waitForFunction(() => document.querySelector('.library-open')?.closest('tr')?.innerText.includes('新筛选'));
    oldFilter.resolve();
    await page.waitForTimeout(250);
    const text = await page.locator('#library-body').innerText();
    check('筛选逆序返回最终保留最新筛选', text.includes('新筛选') && !text.includes('旧筛选'), text.replace(/\s+/g, ' ').slice(0, 120));
    await page.close();
  }

  // 3. 历史载入途中发起新识别
  {
    const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
    const archive = deferred();
    const C = 'c'.repeat(32);
    await page.route('**/api/drawings?*', route => route.fulfill({ status: 200, contentType: 'application/json',
      body: JSON.stringify({ items: [item(A, 'A历史')], total: 1, page: 1, page_size: 20 }) }));
    await page.route(/\/api\/tasks\/a{32}\?result_version=1$/, async route => {
      await archive.promise; return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(payload(A, 'A历史')) });
    });
    await page.route('**/api/recognize', route => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(payload(C, 'C新任务')) }));
    await page.goto('http://127.0.0.1:5000/');
    await page.click('#library-button');
    await page.waitForSelector('.library-open');
    await page.click('.library-open');
    await page.setInputFiles('#file-input', 'static/samples/mechanical_shaft.png');
    await page.evaluate(() => document.getElementById('submit-button').click());
    await page.waitForFunction(() => document.getElementById('result-task-id').title === 'c'.repeat(32), null, { timeout: 10000 });
    archive.resolve();
    await page.waitForTimeout(250);
    const current = await page.evaluate(() => document.getElementById('result-task-id').title);
    check('历史载入途中切新任务后不覆盖新任务', current === C, current);
    await page.close();
  }

  // 4. 未保存修改时禁止载入历史任务
  {
    const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
    await page.goto('http://127.0.0.1:5000/');
    await page.locator('.sample-card').first().click();
    await page.waitForSelector('#preview-wrap:not(.hidden)');
    await page.click('#submit-button');
    await page.waitForSelector('#result-content:not(.hidden)', { timeout: 20000 });
    const originalTask = await page.evaluate(() => document.getElementById('result-task-id').title);
    await page.evaluate(() => {
      const row = [...document.querySelectorAll('#field-list .field-row')]
        .find(item => item.querySelector('.field-row-name')?.childNodes[0]?.textContent.trim() === '材料');
      row.click();
    });
    await page.fill('#review-value', '未保存材料');
    await page.click('#library-button');
    await page.waitForSelector('.library-open', { timeout: 10000 });
    await page.click('.library-open');
    await page.waitForTimeout(250);
    const blocked = await page.evaluate(() => ({
      dialog: !document.getElementById('library-dialog').hidden,
      value: document.getElementById('review-value').value,
      task: document.getElementById('result-task-id').title,
      alert: document.getElementById('page-alert-text').textContent,
    }));
    check('未保存修改时历史载入被阻止',
      blocked.dialog && blocked.value === '未保存材料' && blocked.task === originalTask && blocked.alert.includes('未保存修改'),
      JSON.stringify(blocked));
    await page.close();
  }

  // 5. 保存请求在途时禁止载入历史任务
  {
    const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
    const pendingPatch = deferred();
    await page.route(/\/api\/tasks\/[^/]+\/fields$/, async route => {
      await pendingPatch.promise;
      return route.continue();
    });
    await page.goto('http://127.0.0.1:5000/');
    await page.locator('.sample-card').first().click();
    await page.waitForSelector('#preview-wrap:not(.hidden)');
    await page.click('#submit-button');
    await page.waitForSelector('#result-content:not(.hidden)', { timeout: 20000 });
    const originalTask = await page.evaluate(() => document.getElementById('result-task-id').title);
    await page.evaluate(() => {
      const row = [...document.querySelectorAll('#field-list .field-row')]
        .find(item => item.querySelector('.field-row-name')?.childNodes[0]?.textContent.trim() === '材料');
      row.click();
    });
    await page.fill('#review-value', '保存中材料');
    await page.click('#review-save');
    await page.waitForFunction(() => document.getElementById('review-save').textContent.includes('保存中'));
    await page.click('#library-button');
    await page.waitForSelector('.library-open', { timeout: 10000 });
    await page.click('.library-open');
    await page.waitForTimeout(200);
    const blocked = await page.evaluate(() => ({
      dialog: !document.getElementById('library-dialog').hidden,
      task: document.getElementById('result-task-id').title,
      alert: document.getElementById('page-alert-text').textContent,
    }));
    check('保存请求在途时历史载入被阻止',
      blocked.dialog && blocked.task === originalTask && blocked.alert.includes('正在保存'), JSON.stringify(blocked));
    pendingPatch.resolve();
    await page.waitForTimeout(400);
    await page.close();
  }

  // 6. 更新筛选后，旧行的快照即使成功返回也不能切走新列表
  {
    const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
    const started = deferred();
    const archive = deferred();
    await page.route('**/api/drawings?*', route => {
      const filtered = new URL(route.request().url()).searchParams.get('material') === 'SUS304';
      return route.fulfill({ json: {
        items: filtered ? [item(B, '新筛选', 'SUS304')] : [item(A, '旧快照')],
        total: 1, page: 1, page_size: 20,
      } });
    });
    await page.route(/\/api\/tasks\/a{32}\?result_version=1$/, async route => {
      started.resolve();
      await archive.promise;
      await route.fulfill({ json: payload(A, '旧快照') });
    });
    await page.goto('http://127.0.0.1:5000/');
    await page.click('#library-button');
    await page.locator('.library-open').click();
    await started.promise;
    await page.fill('#library-material', 'SUS304');
    await page.click('#library-filters button[type="submit"]');
    await page.waitForSelector('.library-open[data-task-id="' + B + '"]');
    const received = page.waitForResponse(/\/api\/tasks\/a{32}\?result_version=1$/);
    archive.resolve();
    await (await received).finished();
    await page.waitForTimeout(250);
    const visible = await page.locator('#library-dialog').isVisible();
    const task = await page.locator('#result-task-id').getAttribute('title');
    check('新筛选完成后旧快照不会关闭图纸库或切换任务', visible && task !== A, task);
    await page.close();
  }

  await browser.close();
  const bad = results.filter(item => !item.ok);
  console.log('\n===== ' + (results.length - bad.length) + '/' + results.length + ' 图纸库竞态回归通过 =====');
  process.exit(bad.length ? 1 : 0);
})().catch(error => { console.error(error); process.exit(2); });
