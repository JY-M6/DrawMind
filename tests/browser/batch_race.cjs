/* 批量识别竞态回归：慢响应期间不得把历史任务或旧批次结果覆盖到当前任务。 */
const { chromium } = require('playwright');
const path = require('path');
const results = [];
function check(name, ok, extra) {
  results.push({ name, ok: !!ok });
  console.log((ok ? 'PASS  ' : 'FAIL  ') + name + (extra !== undefined ? '  :: ' + extra : ''));
}
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

(async () => {
  const browser = await chromium.launch({ channel: 'msedge', headless: true });
  const page = await browser.newPage({ viewport: { width: 1500, height: 1000 } });
  const errors = [];
  let historyRequests = 0;
  let recognizeRequests = 0;
  page.on('pageerror', (error) => errors.push(String(error)));

  await page.route('**/api/recognize', async (route) => {
    recognizeRequests += 1;
    await sleep(700);
    await route.continue();
  });
  await page.route('**/api/drawings?**', (route) => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      items: [{
        task_id: 'h'.repeat(32), result_version: 3, drawing_number: 'H-001',
        name: '历史任务', material: '45钢', mode: 'demo', created_at: '2026-11-05 08:00:00',
      }],
      total: 1, page: 1, page_size: 20,
    }),
  }));
  await page.route('**/api/tasks/hhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhh?**', (route) => {
    historyRequests += 1;
    return route.fulfill({ status: 200, contentType: 'application/json', body: '{}' });
  });

  await page.goto('http://127.0.0.1:5000/');
  const files = [
    path.resolve(__dirname, '../../static/samples/mechanical_shaft.png'),
    path.resolve(__dirname, '../../static/samples/electrical_control.png'),
  ];
  await page.setInputFiles('#file-input', files);
  await page.waitForSelector('#batch-panel:not([hidden])');
  await page.click('#submit-button');
  await page.waitForFunction(() => document.querySelector('.batch-item[data-status="processing"]'), null, { timeout: 5000 });

  await page.click('#library-button');
  await page.waitForSelector('#library-body tr');
  const duringBatch = await page.evaluate(() => ({
    openDisabled: document.querySelector('.library-open').disabled,
    status: document.getElementById('library-status').textContent,
  }));
  check('批量处理中明确禁用历史任务载入入口', duringBatch.openDisabled &&
    duringBatch.status.includes('批量识别进行中'), JSON.stringify(duringBatch));

  // 绕过 disabled 属性直接触发，验证业务层仍有第二道代次保护。
  await page.evaluate(() => {
    const button = document.querySelector('.library-open');
    button.disabled = false;
    button.click();
  });
  await page.waitForTimeout(150);
  const blocked = await page.evaluate(() => ({
    alert: document.getElementById('page-alert-text').textContent,
    libraryStatus: document.getElementById('library-status').textContent,
  }));
  check('绕过禁用后仍拒绝批量中载入历史任务',
    historyRequests === 0 && blocked.alert.includes('批量识别正在进行') &&
    blocked.libraryStatus.includes('批量识别正在进行'), JSON.stringify(blocked));

  await page.waitForFunction(() => document.getElementById('batch-summary').textContent.includes('成功 2') &&
    document.getElementById('batch-summary').textContent.includes('待处理 0'), null, { timeout: 30000 });
  await page.click('#library-close');
  const finished = await page.evaluate(() => ({
    file: document.getElementById('result-file-name').textContent,
    task: document.getElementById('result-task-id').title,
    historyRequests: 0,
    message: document.getElementById('form-message').textContent,
  }));
  check('批量完成后停留在本批最后成功项', finished.file === 'electrical_control.png' &&
    finished.task !== 'h'.repeat(32) && finished.message.includes('批量完成'), JSON.stringify(finished));
  check('整段竞态期间没有发出历史任务请求', historyRequests === 0, historyRequests);
  check('两轮批量请求均实际完成', recognizeRequests === 2, recognizeRequests);

  await page.click('#library-button');
  await page.waitForSelector('#library-body tr');
  const afterBatch = await page.evaluate(() => ({
    openDisabled: document.querySelector('.library-open').disabled,
    status: document.getElementById('library-status').textContent,
  }));
  check('批量完成后恢复历史任务载入', !afterBatch.openDisabled &&
    !afterBatch.status.includes('批量识别进行中'), JSON.stringify(afterBatch));
  check('无 JS 运行时错误', errors.length === 0, errors.join(' | ').slice(0, 160));

  await browser.close();
  const bad = results.filter((item) => !item.ok);
  console.log('\n===== ' + (results.length - bad.length) + '/' + results.length + ' 批量竞态回归通过 =====');
  process.exit(bad.length ? 1 : 0);
})().catch((error) => { console.error(error); process.exit(2); });
