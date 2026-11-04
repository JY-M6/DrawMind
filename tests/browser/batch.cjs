/* 批量识别回归：多选、顺序处理、逐项失败与重试。 */
const { chromium } = require('playwright');
const path = require('path');
const fs = require('fs');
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
  let requestCount = 0;
  let failedOnce = false;
  await page.route('**/api/recognize', async route => {
    requestCount += 1;
    if (requestCount === 2 && !failedOnce) {
      failedOnce = true;
      return route.fulfill({ status: 500, contentType: 'application/json', body: JSON.stringify({ error: '模拟单张失败' }) });
    }
    return route.continue();
  });

  await page.goto('http://127.0.0.1:5000/');
  const files = [
    path.resolve(__dirname, '../../static/samples/mechanical_shaft.png'),
    path.resolve(__dirname, '../../static/samples/electrical_control.png'),
  ];
  await page.setInputFiles('#file-input', files);
  await page.waitForSelector('#batch-panel:not([hidden])');
  const initial = await page.evaluate(() => ({
    rows: document.querySelectorAll('.batch-item').length,
    label: document.querySelector('#submit-button .button-label').textContent,
    summary: document.getElementById('batch-summary').textContent,
  }));
  check('多选文件进入批量队列', initial.rows === 2 && initial.label.includes('批量') && initial.summary.includes('共 2 项'),
    JSON.stringify(initial));

  await page.click('#submit-button');
  await page.waitForFunction(() => document.getElementById('batch-summary').textContent.includes('失败 1') &&
    document.getElementById('batch-summary').textContent.includes('待处理 0'), null, { timeout: 30000 });
  const firstRun = await page.evaluate(() => ({
    statuses: [...document.querySelectorAll('.batch-item')].map(item => item.dataset.status),
    summary: document.getElementById('batch-summary').textContent,
    message: document.getElementById('form-message').textContent,
    result: document.getElementById('result-file-name').textContent,
    retry: document.querySelectorAll('.batch-item-action').length,
  }));
  check('批量按顺序处理并保留逐项结果', firstRun.statuses.join(',') === 'success,failed',
    JSON.stringify(firstRun));
  check('首次批量完成后打开成功项', firstRun.result.length > 0, firstRun.result);
  check('失败项提供重试入口', firstRun.retry >= 1, firstRun.retry);
  const alert = await page.evaluate(() => ({
    hidden: document.getElementById('page-alert').hidden,
    text: document.getElementById('page-alert-text').textContent,
  }));
  check('批量失败显示页面级提示', !alert.hidden && alert.text.includes('1 成功，1 失败'), JSON.stringify(alert));
  await page.click('#page-alert-close');
  check('页面级提示可关闭', await page.evaluate(() => document.getElementById('page-alert').hidden));

  const downloadWait = page.waitForEvent('download');
  await page.click('#batch-export');
  const download = await downloadWait;
  const csvPath = await download.path();
  const csv = fs.readFileSync(csvPath, 'utf8');
  check('批量汇总可导出为 Excel 可读 CSV',
    csv.includes('任务编号') && csv.includes('mechanical_shaft.png') && csv.includes('模拟单张失败'),
    csv.split('\n').slice(0, 3).join(' | '));

  await page.locator('.batch-item[data-status="failed"] .batch-item-action').click();
  await page.waitForFunction(() => document.getElementById('batch-summary').textContent.includes('成功 2') &&
    document.getElementById('batch-summary').textContent.includes('失败 0'), null, { timeout: 30000 });
  const secondRun = await page.evaluate(() => ({
    statuses: [...document.querySelectorAll('.batch-item')].map(item => item.dataset.status),
    summary: document.getElementById('batch-summary').textContent,
    message: document.getElementById('form-message').textContent,
    result: document.getElementById('result-file-name').textContent,
  }));
  check('失败项重试后批量全部完成', secondRun.statuses.join(',') === 'success,success',
    JSON.stringify(secondRun));
  check('批量完成提示包含成功失败数量', secondRun.message.includes('2 成功') && secondRun.message.includes('0 失败'),
    secondRun.message);
  check('重试成功后打开重试项', secondRun.result.length > 0, secondRun.result);
  check('实际请求数符合首次失败加重试', requestCount === 3, requestCount);
  await page.click('#batch-clear');
  await page.waitForSelector('#batch-panel', { state: 'hidden' });
  const cleared = await page.evaluate(() => ({
    rows: document.querySelectorAll('.batch-item').length,
    label: document.querySelector('#submit-button .button-label').textContent,
  }));
  check('批量队列可显式清空', cleared.rows === 0 && cleared.label === '开始智能识别', JSON.stringify(cleared));
  check('无 JS 运行时错误', errors.length === 0, errors.join(' | ').slice(0, 160));

  await browser.close();
  const bad = results.filter(item => !item.ok);
  console.log('\n===== ' + (results.length - bad.length) + '/' + results.length + ' 批量回归通过 =====');
  process.exit(bad.length ? 1 : 0);
})().catch(error => { console.error(error); process.exit(2); });