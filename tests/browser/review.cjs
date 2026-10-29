/* T10 前端复核交互验收：确认 / 修订 / 不适用 / 版本冲突。
 *
 * 后端 PATCH 接口尚未落地，这里用路由桩验证前端行为与请求载荷。
 * 运行：node tests/browser/review.cjs
 */
const { chromium } = require('playwright');
const results = [];
function check(n, ok, extra) { results.push({ n, ok: !!ok }); console.log((ok ? 'PASS  ' : 'FAIL  ') + n + (extra !== undefined ? '  :: ' + extra : '')); }

const PAYLOAD = {
  job_id: 't1', provider: 'huaweicloud-ocr',
  task: { task_id: 't1', provider: 'huaweicloud-ocr', mode: 'live',
          image_width: 1700, image_height: 1200, result_version: 3, schema_version: '1.0', rule_version: 'r' },
  blocks: [
    { block_id: 'b001', text_raw: '零件号 JX-2024-001', polygon: [{x:1000,y:958},{x:1140,y:958},{x:1140,y:980},{x:1000,y:980}], confidence: 0.97 },
    { block_id: 'b002', text_raw: '材料 45钢', polygon: [{x:1000,y:1028},{x:1080,y:1028},{x:1080,y:1050},{x:1000,y:1050}], confidence: 0.95 },
  ],
  result: {
    raw_text: '', rows: [], issues: [],
    fields: [
      { field_id: 'F01', type: 'part_number', type_label: '零件号', raw_text: 'JX-2024-001', value: 'JX-2024-001',
        source_block_ids: ['b001'], ocr_confidence: 0.97, review_status: 'unreviewed', value_origin: 'ocr' },
      { field_id: 'F02', type: 'material', type_label: '材料', raw_text: '45钢', value: '45钢',
        source_block_ids: ['b002'], ocr_confidence: 0.95, review_status: 'needs_review', value_origin: 'ocr' },
    ],
  },
};

(async () => {
  const b = await chromium.launch({ channel: 'msedge', headless: true });
  const p = await b.newPage({ viewport: { width: 1500, height: 1000 } });
  const errs = []; p.on('pageerror', e => errs.push(String(e)));
  const captured = []; let conflict = false;

  await p.goto('http://127.0.0.1:5000/');
  await p.click('.sample-card');
  await p.waitForSelector('#preview-wrap:not(.hidden)');
  await p.waitForFunction(() => /mechanical_shaft/.test(document.getElementById('file-name').textContent));
  await p.route('**/api/recognize', r => r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(PAYLOAD) }));
  await p.route('**/api/tasks/*/fields', async (r) => {
    captured.push(JSON.parse(r.request().postData() || '{}'));
    if (conflict) {
      return r.fulfill({ status: 409, contentType: 'application/json',
        body: JSON.stringify({ error_code: 'VERSION_CONFLICT', current_result_version: 4, message: '版本冲突' }) });
    }
    return r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ result_version: 4 }) });
  });

  await p.click('#submit-button');
  await p.waitForSelector('#result-content:not(.hidden)', { timeout: 20000 });
  await p.waitForTimeout(500);

  // 打开复核
  await p.evaluate(() => document.querySelectorAll('#field-list .field-row')[0].click());
  await p.waitForTimeout(200);
  const opened = await p.evaluate(() => ({
    visible: !document.getElementById('review-block').hidden,
    value: document.getElementById('review-value').value,
    state: document.getElementById('review-state').textContent,
  }));
  check('点字段后打开复核区并带出当前值', opened.visible && opened.value === 'JX-2024-001', opened.value);
  check('复核区显示当前状态', opened.state === '未复核', opened.state);

  // 确认
  await p.click('#review-confirm');
  await p.waitForTimeout(300);
  const c1 = await p.evaluate(() => ({
    status: document.querySelectorAll('#field-list .field-row-status')[0].textContent,
    msg: document.getElementById('review-message').textContent,
  }));
  check('确认请求携带 result_version 与 field_id',
    captured[0].result_version === 3 && captured[0].field_id === 'F01' && captured[0].review_status === 'confirmed',
    JSON.stringify(captured[0]));
  check('确认后列表状态变为已确认', c1.status === '已确认', c1.status);
  check('确认后提示保存成功', c1.msg.indexOf('已保存') >= 0, c1.msg);

  // 修订
  await p.fill('#review-value', 'JX-2024-002');
  await p.click('#review-save');
  await p.waitForTimeout(300);
  const c2 = await p.evaluate(() => ({
    value: document.querySelectorAll('#field-list .field-row-value')[0].textContent,
    status: document.querySelectorAll('#field-list .field-row-status')[0].textContent,
  }));
  check('修订请求包含新值与人工来源',
    captured[1].value === 'JX-2024-002' && captured[1].value_origin === 'manual' && captured[1].review_status === 'confirmed',
    JSON.stringify(captured[1]));
  check('修订后列表值同步更新', c2.value === 'JX-2024-002' && c2.status === '已确认', c2.value + ' / ' + c2.status);

  // 不适用
  await p.click('#review-na');
  await p.waitForTimeout(300);
  const c3 = await p.evaluate(() => document.querySelectorAll('#field-list .field-row-status')[0].textContent);
  check('不适用请求正确', captured[2].review_status === 'not_applicable', JSON.stringify(captured[2]));
  check('列表状态变为不适用', c3 === '不适用', c3);

  // 版本冲突
  conflict = true;
  await p.click('#review-confirm');
  await p.waitForTimeout(300);
  const c4 = await p.evaluate(() => ({
    msg: document.getElementById('review-message').textContent,
    status: document.querySelectorAll('#field-list .field-row-status')[0].textContent,
  }));
  check('409 时提示已被其他会话修订', c4.msg.indexOf('已被其他会话修订') >= 0, c4.msg);
  check('冲突时不覆盖本地状态', c4.status === '不适用', c4.status);

  check('无 JS 运行时错误', errs.length === 0, errs.join(' | ').slice(0, 120));
  await b.close();
  const bad = results.filter(r => !r.ok);
  console.log('\n===== ' + (results.length - bad.length) + '/' + results.length + ' 通过 =====');
  process.exit(bad.length ? 1 : 0);
})().catch(e => { console.error(e); process.exit(2); });