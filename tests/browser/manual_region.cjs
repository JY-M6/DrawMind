/* 手工框选区域验收：拖拽出原图像素范围 → 提交 PATCH → 409/取消。
 * 运行：node tests/browser/manual_region.cjs
 */
const { chromium } = require('playwright');
const path = require('path');
const SWITCH_IMAGE = path.resolve(__dirname, '../../static/samples/electrical_control.png');
const results = [];
function check(n, ok, extra) { results.push({ n, ok: !!ok }); console.log((ok ? 'PASS  ' : 'FAIL  ') + n + (extra !== undefined ? '  :: ' + extra : '')); }

function makePayload(taskId, fileName, width, height, version) {
  return {
    job_id: taskId, provider: 'huaweicloud-ocr',
    task: { task_id: taskId, provider: 'huaweicloud-ocr', mode: 'live',
            image_width: width, image_height: height, result_version: version },
    blocks: [{ block_id: 'b001', text_raw: '材料 45钢',
      polygon: [{x:1000,y:1028},{x:1080,y:1028},{x:1080,y:1050},{x:1000,y:1050}], confidence: 0.95 }],
    result: {
      file_name: fileName, title: '端盖', raw_text: '', rows: [], issues: [],
      completeness: { numerator: 1, denominator: 1 },
      fields: [
        { field_id: 'F01', type: 'part_number', type_label: '零件号', raw_text: 'JX-2024-001',
          value: 'JX-2024-001', unit: null, source_block_ids: ['b001'], ocr_confidence: 0.95,
          review_status: 'unreviewed', value_origin: 'ocr' },
      ],
    },
  };
}
const PAYLOAD = makePayload('r1', 'A图纸.png', 1700, 1200, 5);
const PAYLOAD_B = makePayload('r2', 'B图纸.png', 1700, 1200, 1);
const PAYLOAD_C = makePayload('r3', 'C图纸.png', 1200, 800, 1);

(async () => {
  const b = await chromium.launch({ channel: 'msedge', headless: true });
  const p = await b.newPage({ viewport: { width: 1500, height: 1000 } });
  const errs = []; p.on('pageerror', e => errs.push(String(e)));
  const captured = []; let conflict = false; let notFoundCode = ''; let recognitionCount = 0;

  await p.goto('http://127.0.0.1:5000/');
  await p.click('.sample-card');
  await p.waitForSelector('#preview-wrap:not(.hidden)');
  await p.waitForFunction(() => /mechanical_shaft/.test(document.getElementById('file-name').textContent));
  await p.route('**/api/recognize', r => {
    const payload = [PAYLOAD, PAYLOAD_B, PAYLOAD_C][Math.min(recognitionCount, 2)];
    recognitionCount += 1;
    return r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(payload) });
  });
  await p.route('**/api/tasks/*/fields', async (r) => {
    captured.push(JSON.parse(r.request().postData() || '{}'));
    if (notFoundCode) {
      const code = notFoundCode;
      notFoundCode = '';
      return r.fulfill({ status: 404, contentType: 'application/json',
        body: JSON.stringify({ error_code: code, message: '目标不存在' }) });
    }
    if (conflict) return r.fulfill({ status: 409, contentType: 'application/json',
      body: JSON.stringify({ error_code: 'VERSION_CONFLICT', current_result_version: 7 }) });
    return r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({
      job_id: 'r1', provider: 'huaweicloud-ocr', blocks: PAYLOAD.blocks,
      task: { task_id: 'r1', provider: 'huaweicloud-ocr', mode: 'live',
              image_width: 1700, image_height: 1200, result_version: 6 },
      result_version: 6, fields: PAYLOAD.result.fields, issues: [], engineering_items: [],
      completeness: { numerator: 1, denominator: 1 },
      result: {
        file_name: '区域联调图纸.png', title: '端盖', raw_text: '', rows: [],
        issues: [], completeness: { numerator: 1, denominator: 1 },
        fields: PAYLOAD.result.fields, part_numbers: ['JX-2024-001'],
      },
    }) });
  });
  await p.click('#submit-button');
  await p.waitForSelector('#result-content:not(.hidden)', { timeout: 20000 });
  await p.waitForTimeout(500);

  // 开启框选并拖拽
  await p.click('[data-ev="region"]');
  const pressed = await p.evaluate(() => document.querySelector('[data-ev="region"]').getAttribute('aria-pressed'));
  check('框选按钮进入按下态', pressed === 'true', pressed);

  const vp = await p.locator('#evidence-viewport').boundingBox();
  await p.mouse.move(vp.x + 120, vp.y + 100);
  await p.mouse.down();
  await p.mouse.move(vp.x + 340, vp.y + 240, { steps: 6 });
  await p.mouse.up();
  await p.waitForTimeout(300);

  const box = await p.evaluate(() => ({
    region: document.querySelectorAll('.ev-layer--region polygon').length,
    barHidden: document.getElementById('region-bar').hidden,
    info: document.getElementById('region-info').textContent,
  }));
  check('拖拽后画出区域框', box.region === 1, box.region);
  check('区域条显示原图像素坐标', !box.barHidden && /已框选 \d+,\d+ → \d+,\d+/.test(box.info), box.info);

  // 提交
  await p.click('#region-submit');
  await p.waitForTimeout(300);
  const body = captured[0] || {};
  const mr = body.manual_region || {};
  check('提交载荷含 result_version 与四点', body.result_version === 5 && Array.isArray(mr.polygon) && mr.polygon.length === 4,
    JSON.stringify(body).slice(0, 140));
  check('提交载荷带原图宽高', mr.image_width === 1700 && mr.image_height === 1200, mr.image_width + 'x' + mr.image_height);
  const regionSnapshot = await p.evaluate(() => ({
    msg: document.getElementById('region-message').textContent,
    title: document.getElementById('result-title').textContent,
    jsonVersion: JSON.parse(document.getElementById('json-text').textContent).result_version,
  }));
  check('提交成功提示包含递增版本且不夸大处理',
    regionSnapshot.msg.indexOf('区域已保存（v6）') >= 0 && regionSnapshot.msg.indexOf('尚未重新解析') >= 0,
    regionSnapshot.msg);
  check('区域保存采用完整快照并保留标题', regionSnapshot.title === '端盖' && regionSnapshot.jsonVersion === 6,
    JSON.stringify(regionSnapshot));

  // 冲突
  conflict = true;
  await p.click('#region-submit');
  await p.waitForTimeout(300);
  const conflictMsg = await p.evaluate(() => document.getElementById('region-message').textContent);
  check('区域保存后下一次提交使用新版本', captured[1] && captured[1].result_version === 6,
    captured[1] && captured[1].result_version);
  check('409 提示已被其他会话修订', conflictMsg.indexOf('已被其他会话修订') >= 0, conflictMsg);

  // 任务不存在
  conflict = false;
  notFoundCode = 'TASK_NOT_FOUND';
  await p.click('#region-submit');
  await p.waitForTimeout(300);
  const missingMsg = await p.evaluate(() => document.getElementById('region-message').textContent);
  check('区域提交区分任务不存在', missingMsg.indexOf('该任务已不存在') >= 0 && missingMsg.indexOf('T10') < 0,
    missingMsg);

  // 取消
  await p.click('#region-clear');
  await p.waitForTimeout(200);
  const cleared = await p.evaluate(() => ({
    barHidden: document.getElementById('region-bar').hidden,
    region: document.querySelectorAll('.ev-layer--region polygon').length,
    pressed: document.querySelector('[data-ev="region"]').getAttribute('aria-pressed'),
  }));
  check('取消后清空区域并退出框选', cleared.barHidden && cleared.region === 0 && cleared.pressed === 'false',
    JSON.stringify(cleared));

  // 同尺寸 A→B：旧区域必须随任务切换清除，不能提交到 B。
  const patchesBeforeSwitch = captured.length;
  await p.click('[data-ev="region"]');
  let viewport = await p.locator('#evidence-viewport').boundingBox();
  await p.mouse.move(viewport.x + 120, viewport.y + 100);
  await p.mouse.down();
  await p.mouse.move(viewport.x + 340, viewport.y + 240, { steps: 6 });
  await p.mouse.up();
  await p.waitForFunction(() => !document.getElementById('region-bar').hidden);
  await p.setInputFiles('#file-input', SWITCH_IMAGE);
  await p.waitForFunction(() => /electrical_control/.test(document.getElementById('file-name').textContent));
  await p.click('#submit-button');
  await p.waitForFunction(() => document.getElementById('result-file-name').textContent === 'B图纸.png');
  await p.waitForFunction(() => document.getElementById('evidence-image').naturalWidth > 0);
  const sameSizeSwitch = await p.evaluate(() => ({
    barHidden: document.getElementById('region-bar').hidden,
    region: document.querySelectorAll('.ev-layer--region polygon').length,
    pressed: document.querySelector('[data-ev="region"]').getAttribute('aria-pressed'),
  }));
  check('同尺寸 A→B 后清除旧区域与框选模式',
    sameSizeSwitch.barHidden && sameSizeSwitch.region === 0 && sameSizeSwitch.pressed === 'false',
    JSON.stringify(sameSizeSwitch));
  await p.evaluate(() => document.getElementById('region-submit').click());
  await p.waitForTimeout(180);
  check('同尺寸 A→B 后不能把旧区域提交到 B', captured.length === patchesBeforeSwitch,
    captured.length + ' / ' + patchesBeforeSwitch);

  // 不同尺寸 A→B：同样不得残留旧区域。
  await p.click('[data-ev="region"]');
  viewport = await p.locator('#evidence-viewport').boundingBox();
  await p.mouse.move(viewport.x + 140, viewport.y + 120);
  await p.mouse.down();
  await p.mouse.move(viewport.x + 360, viewport.y + 260, { steps: 6 });
  await p.mouse.up();
  await p.waitForFunction(() => !document.getElementById('region-bar').hidden);
  await p.setInputFiles('#file-input', SWITCH_IMAGE);
  await p.waitForFunction(() => /electrical_control/.test(document.getElementById('file-name').textContent));
  await p.click('#submit-button');
  await p.waitForFunction(() => document.getElementById('result-file-name').textContent === 'C图纸.png');
  await p.waitForFunction(() => document.getElementById('evidence-image').naturalWidth > 0);
  const differentSizeSwitch = await p.evaluate(() => ({
    barHidden: document.getElementById('region-bar').hidden,
    region: document.querySelectorAll('.ev-layer--region polygon').length,
    pressed: document.querySelector('[data-ev="region"]').getAttribute('aria-pressed'),
  }));
  check('不同尺寸 A→B 后清除旧区域与框选模式',
    differentSizeSwitch.barHidden && differentSizeSwitch.region === 0 && differentSizeSwitch.pressed === 'false',
    JSON.stringify(differentSizeSwitch));
  await p.evaluate(() => document.getElementById('region-submit').click());
  await p.waitForTimeout(180);
  check('不同尺寸 A→B 后不能把旧区域提交到 B', captured.length === patchesBeforeSwitch,
    captured.length + ' / ' + patchesBeforeSwitch);

  check('无 JS 运行时错误', errs.length === 0, errs.join(' | ').slice(0, 120));
  await b.close();
  const bad = results.filter(r => !r.ok);
  console.log('\n===== ' + (results.length - bad.length) + '/' + results.length + ' 通过 =====');
  process.exit(bad.length ? 1 : 0);
})().catch(e => { console.error(e); process.exit(2); });