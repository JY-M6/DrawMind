/* T10 前端复核交互验收：确认 / 修订 / 不适用 / 版本冲突 / 异步回写隔离。
 * 后端以完整快照桩模拟，前端必须按发起时的任务、文档代次、字段与请求序号回写。
 * 运行：node tests/browser/review.cjs
 */
const { chromium } = require('playwright');
const path = require('path');
const SWITCH_IMAGE = path.resolve(__dirname, '../../static/samples/electrical_control.png');
const results = [];
function check(n, ok, extra) {
  results.push({ n, ok: !!ok });
  console.log((ok ? 'PASS  ' : 'FAIL  ') + n + (extra !== undefined ? '  :: ' + extra : ''));
}
function clone(value) { return JSON.parse(JSON.stringify(value)); }
function deferred() {
  let resolve;
  const promise = new Promise((done) => { resolve = done; });
  return { promise, resolve };
}

function makePayload(taskId, fileName, title, partNumber, version) {
  return {
    job_id: taskId,
    provider: 'huaweicloud-ocr',
    task: {
      task_id: taskId, provider: 'huaweicloud-ocr', mode: 'live',
      image_width: 1700, image_height: 1200, result_version: version,
      schema_version: '1.0', rule_version: 'r',
    },
    blocks: [
      { block_id: 'b001', text_raw: '零件号 ' + partNumber,
        polygon: [{x:1000,y:958},{x:1140,y:958},{x:1140,y:980},{x:1000,y:980}], confidence: 0.97 },
      { block_id: 'b002', text_raw: '材料 45钢',
        polygon: [{x:1000,y:1028},{x:1080,y:1028},{x:1080,y:1050},{x:1000,y:1050}], confidence: 0.95 },
    ],
    result: {
      file_name: fileName, title, raw_text: '', rows: [], issues: [],
      completeness: { numerator: 3, denominator: 3 },
      fields: [
        { field_id: 'F01', type: 'part_number', type_label: '零件号', raw_text: partNumber, value: partNumber,
          unit: null, source_block_ids: ['b001'], ocr_confidence: 0.97,
          review_status: 'unreviewed', value_origin: 'ocr' },
        { field_id: 'F02', type: 'material', type_label: '材料', raw_text: '45钢', value: '45钢',
          unit: null, source_block_ids: ['b002'], ocr_confidence: 0.95,
          review_status: 'needs_review', value_origin: 'ocr' },
        { field_id: 'F03', type: 'title', type_label: '名称', raw_text: title, value: title,
          unit: null, source_block_ids: ['b001'], ocr_confidence: 0.97,
          review_status: 'unreviewed', value_origin: 'ocr' },
      ],
    },
  };
}

const payloadA = makePayload('t1', 'A图纸.png', 'A 端盖', 'JX-2024-001', 3);
const payloadB = makePayload('t2', 'B图纸.png', 'B 安装支架', 'DM-B-001', 5);
const server = {};
function resetServer() {
  server.t1 = { version: 3, fields: clone(payloadA.result.fields) };
  server.t2 = { version: 5, fields: clone(payloadB.result.fields) };
}
function payloadFor(taskId) {
  return taskId === 't1' ? payloadA : payloadB;
}
function syncLegacyResult(taskId, fields, issues, completeness) {
  const result = clone(payloadFor(taskId).result);
  const firstValue = (type) => {
    const field = fields.find((item) => item.type === type && item.value !== null && item.value !== '');
    return field ? field.value : null;
  };
  result.fields = clone(fields);
  result.issues = clone(issues);
  result.completeness = clone(completeness);
  const title = firstValue('title');
  const partNumber = firstValue('part_number');
  const material = firstValue('material');
  const remarks = firstValue('remarks');
  if (title !== null) result.title = title;
  if (partNumber !== null) result.part_numbers = [partNumber];
  if (material !== null) result.materials = [material];
  if (remarks !== null) result.remarks = [remarks];
  return result;
}
function snapshotFromFields(taskId, version, fields) {
  const copied = clone(fields);
  const issues = [];
  const recognized = copied.filter((field) => field.value !== null && field.value !== '').length;
  const completeness = { numerator: recognized, denominator: copied.length };
  const base = payloadFor(taskId);
  return {
    job_id: taskId,
    provider: base.provider,
    task: Object.assign({}, clone(base.task), { result_version: version }),
    blocks: clone(base.blocks),
    result_version: version,
    fields: copied,
    issues,
    completeness,
    engineering_items: [],
    result: syncLegacyResult(taskId, copied, issues, completeness),
  };
}
function currentSnapshot(taskId) {
  const state = server[taskId];
  return snapshotFromFields(taskId, state.version, state.fields);
}
function applyPatch(taskId, body) {
  const state = server[taskId];
  const field = state.fields.find((item) => item.field_id === body.field_id);
  if (field) {
    if (Object.prototype.hasOwnProperty.call(body, 'value')) field.value = body.value;
    if (Object.prototype.hasOwnProperty.call(body, 'value_origin')) field.value_origin = body.value_origin;
    if (Object.prototype.hasOwnProperty.call(body, 'review_status')) field.review_status = body.review_status;
  }
  state.version += 1;
  return currentSnapshot(taskId);
}
function changedSnapshot(taskId, version, fieldId, value) {
  const fields = clone(server[taskId].fields);
  const field = fields.find((item) => item.field_id === fieldId);
  if (field) {
    field.value = value;
    field.value_origin = 'manual';
    field.review_status = 'confirmed';
  }
  return snapshotFromFields(taskId, version, fields);
}
async function openField(page, index) {
  await page.evaluate((i) => document.querySelectorAll('#field-list .field-row')[i].click(), index);
  await page.waitForTimeout(120);
}
async function waitForMessage(page, text) {
  await page.waitForFunction((expected) => document.getElementById('review-message').textContent.indexOf(expected) >= 0, text);
}

(async () => {
  resetServer();
  const browser = await chromium.launch({ channel: 'msedge', headless: true });
  const page = await browser.newPage({ viewport: { width: 1500, height: 1000 } });
  const errors = [];
  page.on('pageerror', (error) => errors.push(String(error)));

  let recognitionCount = 0;
  let forcedConflict = false;
  let forcedConflictVersion = 7;
  let forcedNotFound = '';
  let pendingSave = null;
  const captured = [];
  let exportUrl = '';

  await page.route('**/api/recognize', (route) => {
    recognitionCount += 1;
    const payload = recognitionCount === 1 ? payloadA : payloadB;
    return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(payload) });
  });

  await page.route(/\/api\/tasks\/[^/]+\/fields$/, async (route) => {
    const request = route.request();
    const taskId = new URL(request.url()).pathname.split('/')[3];
    const body = JSON.parse(request.postData() || '{}');
    captured.push({ taskId, body });

    if (forcedNotFound) {
      const code = forcedNotFound;
      forcedNotFound = '';
      return route.fulfill({
        status: 404,
        contentType: 'application/json',
        body: JSON.stringify({ error_code: code, message: '目标不存在' }),
      });
    }

    if (forcedConflict) {
      forcedConflict = false;
      return route.fulfill({
        status: 409,
        contentType: 'application/json',
        body: JSON.stringify({
          error_code: 'VERSION_CONFLICT', current_result_version: forcedConflictVersion,
          message: '结果已更新，请重新加载后再提交。',
        }),
      });
    }

    if (pendingSave) {
      const held = pendingSave;
      pendingSave = null;
      await held.promise;
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(held.snapshot) });
    }
    return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(applyPatch(taskId, body)) });
  });

  await page.route(/\/api\/tasks\/[^/]+$/, (route) => {
    const taskId = new URL(route.request().url()).pathname.split('/')[3];
    return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(currentSnapshot(taskId)) });
  });

  await page.route(/\/api\/export\/[^/]+(?:\?.*)?$/, (route) => {
    exportUrl = route.request().url();
    return route.fulfill({ status: 200, contentType: 'text/plain', body: 'exported' });
  });

  await page.addInitScript(() => {
    window.__copiedText = '';
    const clipboard = {
      writeText: async (text) => { window.__copiedText = String(text); },
    };
    Object.defineProperty(navigator, 'clipboard', { get: () => clipboard, configurable: true });
  });
  await page.goto('http://127.0.0.1:5000/');
  await page.locator('.sample-card').first().click();
  await page.waitForSelector('#preview-wrap:not(.hidden)');
  await page.waitForFunction(() => document.querySelectorAll('.sample-card')[0].classList.contains('active'));
  await page.click('#submit-button');
  await page.waitForSelector('#result-content:not(.hidden)', { timeout: 20000 });
  await page.waitForFunction(() => document.getElementById('result-file-name').textContent === 'A图纸.png');

  // 打开并确认
  await openField(page, 0);
  const opened = await page.evaluate(() => ({
    visible: !document.getElementById('review-block').hidden,
    value: document.getElementById('review-value').value,
    state: document.getElementById('review-state').textContent,
  }));
  check('点字段后打开复核区并带出当前值', opened.visible && opened.value === 'JX-2024-001', opened.value);
  check('复核区显示当前状态', opened.state === '未复核', opened.state);

  await page.click('#review-confirm');
  await waitForMessage(page, '修订已保存（版本 4）');
  const confirmed = await page.evaluate(() => ({
    status: document.querySelectorAll('#field-list .field-row-status')[0].textContent,
    msg: document.getElementById('review-message').textContent,
  }));
  check('确认请求携带 result_version 与 field_id',
    captured[0].body.result_version === 3 && captured[0].body.field_id === 'F01' &&
    captured[0].body.review_status === 'confirmed', JSON.stringify(captured[0].body));
  check('确认后列表状态变为已确认', confirmed.status === '已确认', confirmed.status);
  check('确认后按完整快照更新到 v4', confirmed.msg.indexOf('修订已保存（版本 4）') >= 0, confirmed.msg);

  // 修订
  await page.fill('#review-value', 'JX-2024-002');
  await page.click('#review-save');
  await waitForMessage(page, '修订已保存（版本 5）');
  const revised = await page.evaluate(() => ({
    value: document.querySelectorAll('#field-list .field-row-value')[0].textContent,
    status: document.querySelectorAll('#field-list .field-row-status')[0].textContent,
  }));
  check('修订请求包含新值与人工来源',
    captured[1].body.value === 'JX-2024-002' && captured[1].body.value_origin === 'manual' &&
    captured[1].body.review_status === 'confirmed', JSON.stringify(captured[1].body));
  check('修订后列表值同步更新', revised.value === 'JX-2024-002' && revised.status === '已确认',
    revised.value + ' / ' + revised.status);

  // 不适用
  await page.click('#review-na');
  await waitForMessage(page, '修订已保存（版本 6）');
  const notApplicable = await page.evaluate(() => document.querySelectorAll('#field-list .field-row-status')[0].textContent);
  check('不适用请求正确', captured[2].body.review_status === 'not_applicable', JSON.stringify(captured[2].body));
  check('列表状态变为不适用', notApplicable === '不适用', notApplicable);

  // 409 与重新加载
  forcedConflict = true;
  await page.click('#review-confirm');
  await waitForMessage(page, '当前版本 v7');
  const conflict = await page.evaluate(() => ({
    msg: document.getElementById('review-message').textContent,
    status: document.querySelectorAll('#field-list .field-row-status')[0].textContent,
    reloadHidden: document.getElementById('review-reload').hidden,
    alertHidden: document.getElementById('page-alert').hidden,
    alertText: document.getElementById('page-alert-text').textContent,
  }));
  check('409 时提示已被其他会话修订', conflict.msg.indexOf('已被其他会话修订') >= 0, conflict.msg);
  check('冲突时不覆盖本地状态', conflict.status === '不适用', conflict.status);
  check('冲突时提供重新加载入口', conflict.reloadHidden === false, String(conflict.reloadHidden));
  check('冲突时显示页面级提示', conflict.alertHidden === false && conflict.alertText.includes('已被其他会话修订'),
    conflict.alertText);

  server.t1.version = 7;
  server.t1.fields[0].value = '加载后值';
  server.t1.fields[0].review_status = 'needs_review';
  await page.click('#review-reload');
  await waitForMessage(page, '已加载最新版本 v7');
  const reloaded = await page.evaluate(() => ({
    value: document.getElementById('review-value').value,
    hidden: document.getElementById('review-reload').hidden,
  }));
  check('重新加载采用服务端最新快照', reloaded.value === '加载后值', reloaded.value);
  check('重新加载完成后收起入口', reloaded.hidden === true, String(reloaded.hidden));

  // 404 按错误码区分字段与任务，不向用户暴露内部任务名
  forcedNotFound = 'FIELD_NOT_FOUND';
  await page.click('#review-confirm');
  await waitForMessage(page, '该字段已不存在');
  const fieldMissing = await page.evaluate(() => document.getElementById('review-message').textContent);
  check('字段不存在时给出可操作提示', fieldMissing.indexOf('重新加载后再复核') >= 0 && fieldMissing.indexOf('T10') < 0,
    fieldMissing);

  forcedNotFound = 'TASK_NOT_FOUND';
  await page.click('#review-confirm');
  await waitForMessage(page, '该任务已不存在');
  const taskMissing = await page.evaluate(() => document.getElementById('review-message').textContent);
  check('任务不存在时提示重新识别', taskMissing.indexOf('重新识别图纸') >= 0, taskMissing);

  // 保存请求在途时必须锁定动作，重复点击不能产生第二个 PATCH。
  const firstSave = deferred();
  pendingSave = { promise: firstSave.promise, snapshot: changedSnapshot('t1', 8, 'F01', '旧响应') };
  const patchesBeforeSave = captured.length;
  await page.click('#review-confirm');
  await waitForMessage(page, '正在保存');
  const busy = await page.evaluate(() => ({
    input: document.getElementById('review-value').disabled,
    confirm: document.getElementById('review-confirm').disabled,
    save: document.getElementById('review-save').disabled,
    na: document.getElementById('review-na').disabled,
    saveText: document.getElementById('review-save').textContent,
  }));
  check('保存中锁定输入与动作', busy.input && busy.confirm && busy.save && busy.na && busy.saveText.includes('保存中'),
    JSON.stringify(busy));
  await page.evaluate(() => {
    document.getElementById('review-confirm').click();
    document.getElementById('review-save').click();
  });
  await page.waitForTimeout(180);
  check('保存中重复点击不产生第二个 PATCH', captured.length === patchesBeforeSave + 1,
    captured.length + ' / ' + (patchesBeforeSave + 1));
  firstSave.resolve();
  await waitForMessage(page, '修订已保存（版本 8）');
  const afterBusy = await page.evaluate(() => ({
    value: document.getElementById('review-value').value,
    listValue: document.querySelectorAll('#field-list .field-row-value')[0].textContent,
    disabled: document.getElementById('review-save').disabled,
  }));
  check('在途保存完成后释放锁并应用快照',
    afterBusy.value === '旧响应' && afterBusy.listValue === '旧响应' && afterBusy.disabled === false,
    JSON.stringify(afterBusy));

  // 有未保存修改时切字段必须被拦住，不能静默丢输入。
  const switchSave = deferred();
  pendingSave = { promise: switchSave.promise, snapshot: changedSnapshot('t1', 9, 'F01', '切字段旧响应') };
  await page.fill('#review-value', '切字段旧响应');
  await page.click('#review-save');
  await page.waitForTimeout(120);
  await openField(page, 1);
  const dirtySwitch = await page.evaluate(() => ({
    value: document.getElementById('review-value').value,
    msg: document.getElementById('review-message').textContent,
    dirty: !document.getElementById('review-dirty').hidden,
  }));
  check('保存中切字段被拦住并保留当前输入',
    dirtySwitch.value === '切字段旧响应' && dirtySwitch.msg.includes('尚未保存') && dirtySwitch.dirty,
    JSON.stringify(dirtySwitch));
  switchSave.resolve();
  await waitForMessage(page, '修订已保存（版本 9）');
  const switched = await page.evaluate(() => ({
    value: document.getElementById('review-value').value,
    firstValue: document.querySelectorAll('#field-list .field-row-value')[0].textContent,
    msg: document.getElementById('review-message').textContent,
  }));
  check('保存完成后修改仍落在原字段', switched.value === '切字段旧响应' && switched.firstValue === '切字段旧响应',
    switched.value + ' / ' + switched.firstValue);
  check('字段切换尝试不产生额外成功提示', switched.msg.indexOf('修订已保存（版本 9）') >= 0, switched.msg);

  // 保存中禁止切任务；保存完成后再允许切 B。
  await openField(page, 0);
  const crossSave = deferred();
  pendingSave = { promise: crossSave.promise, snapshot: changedSnapshot('t1', 10, 'F01', '修改A') };
  await page.fill('#review-value', '修改A');
  await page.click('#review-save');
  await page.waitForTimeout(120);
  await page.setInputFiles('#file-input', SWITCH_IMAGE);
  await page.waitForTimeout(150);
  const blockedSwitch = await page.evaluate(() => ({
    file: document.getElementById('file-name').textContent,
    alert: document.getElementById('page-alert-text').textContent,
  }));
  check('保存中切任务被阻止', /mechanical_shaft/.test(blockedSwitch.file) && blockedSwitch.alert.includes('正在保存'),
    JSON.stringify(blockedSwitch));
  crossSave.resolve();
  await waitForMessage(page, '修订已保存（版本 10）');

  await page.evaluate(() => { document.getElementById('file-input').value = ""; });
  await page.setInputFiles('#file-input', SWITCH_IMAGE);
  await page.waitForFunction(() => /electrical_control/.test(document.getElementById('file-name').textContent));
  await page.click('#submit-button');
  await page.waitForFunction(() => document.getElementById('result-file-name').textContent === 'B图纸.png');
  await openField(page, 0);
  const switchedTask = await page.evaluate(() => ({
    file: document.getElementById('result-file-name').textContent,
    value: document.getElementById('review-value').value,
    listValue: document.querySelectorAll('#field-list .field-row-value')[0].textContent,
  }));
  check('保存完成后可正常切换到 B', switchedTask.file === 'B图纸.png' && switchedTask.value === 'DM-B-001',
    JSON.stringify(switchedTask));
  check('切换后 B 列表仍来自 B 快照', switchedTask.listValue === 'DM-B-001', switchedTask.listValue);

  await page.click('#review-confirm');
  await waitForMessage(page, '修订已保存（版本 6）');
  const bSaveBody = captured[captured.length - 1].body;
  check('跨任务后 B 保存仍使用 B 的版本', bSaveBody.result_version === 5, String(bSaveBody.result_version));

  // 全量快照必须同步到标题、JSON、复制与导出，不能只更新列表。
  await openField(page, 2);
  const revisedTitle = 'B 安装支架（修订）';
  await page.fill('#review-value', revisedTitle);
  await page.click('#review-save');
  await waitForMessage(page, '修订已保存（版本 7）');
  const savedState = await page.evaluate(() => {
    const json = JSON.parse(document.getElementById('json-text').textContent);
    return {
      title: document.getElementById('result-title').textContent,
      listTitle: document.querySelectorAll('#field-list .field-row-value')[2].textContent,
      jsonVersion: json.result_version,
      jsonTitle: json.result.title,
      jsonFieldTitle: json.fields.find((field) => field.field_id === 'F03').value,
    };
  });
  check('保存后标题来自完整快照', savedState.title === revisedTitle, savedState.title);
  check('保存后列表标题同步', savedState.listTitle === revisedTitle, savedState.listTitle);
  check('保存后 JSON 面板同步版本与标题', savedState.jsonVersion === 7 && savedState.jsonTitle === revisedTitle &&
    savedState.jsonFieldTitle === revisedTitle, JSON.stringify(savedState));

  await page.click('#copy-button');
  await page.waitForTimeout(120);
  const savedCopy = await page.evaluate(() => window.__copiedText);
  check('保存后复制源同步标题与版本', savedCopy.indexOf('标题：' + 'B 安装支架（修订）') >= 0 &&
    savedCopy.indexOf('版本：v7') >= 0 && savedCopy.indexOf('B 安装支架') >= 0, savedCopy);

  // 409 后重新加载也必须刷新所有消费者。
  forcedConflictVersion = 8;
  forcedConflict = true;
  const externalTitle = 'B 安装支架（外部修订）';
  const titleField = server.t2.fields.find((field) => field.field_id === 'F03');
  titleField.value = externalTitle;
  titleField.review_status = 'confirmed';
  server.t2.version = 8;
  await page.click('#review-confirm');
  await waitForMessage(page, '当前版本 v8');
  await page.click('#review-reload');
  await waitForMessage(page, '已加载最新版本 v8');
  const reloadedState = await page.evaluate(() => {
    const json = JSON.parse(document.getElementById('json-text').textContent);
    return {
      title: document.getElementById('result-title').textContent,
      listTitle: document.querySelectorAll('#field-list .field-row-value')[2].textContent,
      jsonVersion: json.result_version,
      jsonTitle: json.result.title,
    };
  });
  check('重新加载后标题采用最新快照', reloadedState.title === externalTitle, reloadedState.title);
  check('重新加载后列表采用最新快照', reloadedState.listTitle === externalTitle, reloadedState.listTitle);
  check('重新加载后 JSON 采用最新快照', reloadedState.jsonVersion === 8 && reloadedState.jsonTitle === externalTitle,
    JSON.stringify(reloadedState));

  await page.click('#copy-button');
  await page.waitForTimeout(120);
  const reloadedCopy = await page.evaluate(() => window.__copiedText);
  check('重新加载后复制源采用最新快照', reloadedCopy.indexOf('标题：' + 'B 安装支架（外部修订）') >= 0 &&
    reloadedCopy.indexOf('版本：v8') >= 0, reloadedCopy);

  await page.click('#export-button');
  await page.waitForTimeout(250);
  check('导出地址携带重新加载后的结果版本', /[?&]result_version=8(?:&|$)/.test(exportUrl), exportUrl);

  check('无 JS 运行时错误', errors.length === 0, errors.join(' | ').slice(0, 160));
  await browser.close();
  const bad = results.filter((result) => !result.ok);
  console.log('\n===== ' + (results.length - bad.length) + '/' + results.length + ' 通过 =====');
  process.exit(bad.length ? 1 : 0);
})().catch((error) => { console.error(error); process.exit(2); });