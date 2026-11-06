/* 候选字段回归：候选默认不写入，必须显式采用后保存。 */
const { chromium } = require('playwright');
const path = require('path');
const results = [];
const BASE = process.env.BASE_URL || 'http://127.0.0.1:5000';
const check = (name, ok, extra) => { results.push(!!ok); console.log((ok ? 'PASS  ' : 'FAIL  ') + name + (extra === undefined ? '' : '  :: ' + extra)); };
const payload = {
  job_id: 'c'.repeat(32), provider: 'demo', task: { task_id: 'c'.repeat(32), provider: 'demo', mode: 'demo', result_version: 1 },
  blocks: [{ block_id: 'b001', text_raw: 'Part Number MGAALU-001001', left: 10, top: 10, width: 260, height: 24, confidence: 0.98 }],
  fields: [
    { field_id: 'F01', type: 'drawing_number', type_label: '图号', value: null, raw_text: '', source_block_ids: [], review_status: 'needs_review', value_origin: 'ocr', field_status: 'absent' },
    { field_id: 'F02', type: 'part_number', type_label: '零件号', value: 'MGAALU-001001', raw_text: 'Part Number MGAALU-001001', source_block_ids: ['b001'], review_status: 'unreviewed', value_origin: 'ocr', field_status: 'present' },
    { field_id: 'F03', type: 'title', type_label: '名称', value: null, raw_text: '', source_block_ids: [], review_status: 'needs_review', value_origin: 'ocr', field_status: 'absent' },
    { field_id: 'F04', type: 'material', type_label: '材料', value: null, raw_text: '', source_block_ids: [], review_status: 'needs_review', value_origin: 'ocr', field_status: 'ocr_miss' },
  ],
  engineering_items: [], issues: [], completeness: { numerator: 1, denominator: 3, ratio: 1 / 3 },
  field_candidates: [
    { field: 'drawing_number', candidate: 'MGAALU-001001', source: 'title_block / Part Number 行', why_not: '零件号 ≠ 图号', field_status: 'absent' },
    { field: 'drawing_number', candidate: 'DWG-ALT-002', source: '标题栏 / 备选编号', why_not: '未确认是独立图号', field_status: 'absent' },
    { field: 'title', candidate: 'Thelio Mega', source: 'title_block / Project 行', why_not: '项目名 ≠ 零件名称', field_status: 'absent' },
  ],
};
payload.result = { file_name: 'candidate-demo.png', title: '', fields: payload.fields, engineering_items: [], issues: [], completeness: payload.completeness, schema_version: '2026.10-b0.1', rule_version: 'test' };
async function openField(page, label) {
  const ok = await page.evaluate((text) => { const row = [...document.querySelectorAll('#field-list .field-row')].find((x) => x.querySelector('.field-row-name')?.childNodes[0]?.textContent.trim() === text); row?.click(); return !!row; }, label);
  if (!ok) throw new Error('field not found: ' + label);
  await page.waitForFunction(() => !document.getElementById('review-block').hidden);
}
(async () => {
  const browser = await chromium.launch({ channel: 'msedge', headless: true });
  const page = await browser.newPage({ viewport: { width: 1500, height: 1000 } });
  const errors = []; let patchBody = null; page.on('pageerror', (e) => errors.push(String(e)));
  await page.route('**/api/recognize', (r) => r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(payload) }));
  await page.route('**/api/tasks/*/fields', (r) => {
    patchBody = JSON.parse(r.request().postData() || '{}'); const updated = JSON.parse(JSON.stringify(payload));
    Object.assign(updated.fields[0], { value: patchBody.value, value_origin: 'manual', review_status: 'confirmed', source_block_ids: [], evidence_type: 'manual' });
    updated.result.fields = updated.fields; updated.task.result_version = 2; updated.result.result_version = 2; updated.result_version = 2;
    return r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(updated) });
  });
  await page.goto(BASE);
  await page.setInputFiles('#file-input', path.resolve(__dirname, '../../static/samples/mechanical_shaft.png'));
  await page.click('#submit-button'); await page.waitForSelector('#result-content:not(.hidden)', { timeout: 20000 });
  const initial = await page.evaluate(() => {
    const rows = [...document.querySelectorAll('#field-list .field-row')]; const row = (n) => rows.find((x) => x.querySelector('.field-row-name')?.childNodes[0]?.textContent.trim() === n);
    return { value: [...document.querySelectorAll('#result-table-body tr')].find((x) => x.children[0]?.textContent.trim() === '图号')?.children[1]?.textContent.trim(), drawing: row('图号')?.querySelector('.field-row-status')?.textContent.trim(), material: row('材料')?.querySelector('.field-row-status')?.textContent.trim() };
  });
  check('候选不自动写入字段', initial.value === '未识别' && initial.drawing.includes('候选2'), JSON.stringify(initial));
  check('区分原图无此项与 OCR 漏识别', initial.drawing.includes('原图无此项') && initial.material === 'OCR 漏识别', JSON.stringify(initial));
  await openField(page, '图号');
  const before = await page.evaluate(() => ({ input: document.getElementById('review-value').value, hidden: document.getElementById('candidate-panel').hidden, text: document.getElementById('candidate-list').textContent, uses: [...document.querySelectorAll('.candidate-use')].map((b) => b.getAttribute('aria-pressed')), presence: document.getElementById('review-presence').textContent }));
  check('候选展示来源且默认不采用', !before.hidden && before.input === '' && before.uses.join(',') === 'false,false' && before.text.includes('Part Number 行') && before.text.includes('DWG-ALT-002'), JSON.stringify(before));
  await page.locator('.candidate-item').first().locator('.candidate-use').click();
  await page.locator('.candidate-item').nth(1).locator('.candidate-use').click();
  const switched = await page.evaluate(() => ({ input: document.getElementById('review-value').value, selected: document.querySelectorAll('.candidate-item.is-selected').length, pressed: [...document.querySelectorAll('.candidate-use')].map((b) => b.getAttribute('aria-pressed')) }));
  check('切换候选时旧选中状态复位', switched.input === 'DWG-ALT-002' && switched.selected === 1 && switched.pressed.join(',') === 'false,true', JSON.stringify(switched));
  await page.locator('.candidate-item').first().locator('.candidate-use').click();
  const adopted = await page.evaluate(() => ({ input: document.getElementById('review-value').value, dirty: !document.getElementById('review-dirty').hidden, confirm: document.getElementById('review-confirm').disabled, save: document.getElementById('review-save').disabled, table: [...document.querySelectorAll('#result-table-body tr')].find((x) => x.children[0]?.textContent.trim() === '图号')?.children[1]?.textContent.trim() }));
  check('采用候选后才带入且只能保存修订', adopted.input === 'MGAALU-001001' && adopted.dirty && adopted.confirm && !adopted.save && adopted.table === '未识别', JSON.stringify(adopted));
  await page.click('#review-save'); await page.waitForFunction(() => document.getElementById('review-message').textContent.includes('修订已保存'));
  check('修订记录候选来源与选择动作', patchBody?.value === 'MGAALU-001001' && patchBody?.value_origin === 'manual' && patchBody?.reason.includes('采用候选值') && patchBody?.reason.includes('Part Number 行'), JSON.stringify(patchBody));
  check('保存后候选区收起', await page.evaluate(() => document.getElementById('candidate-panel').hidden));
  await openField(page, '名称');
  const titleCandidate = await page.evaluate(() => ({ input: document.getElementById('review-value').value, text: document.getElementById('candidate-list').textContent, hidden: document.getElementById('candidate-panel').hidden }));
  check('另一空字段独立展示自己的候选', !titleCandidate.hidden && titleCandidate.input === '' && titleCandidate.text.includes('Thelio Mega') && titleCandidate.text.includes('项目名 ≠ 零件名称'), JSON.stringify(titleCandidate));
  await openField(page, '材料');
  check('无候选的 OCR 漏识别字段不显示候选区', await page.evaluate(() => document.getElementById('candidate-panel').hidden && document.getElementById('review-presence').textContent === 'OCR 漏识别'));
  check('无 JS 运行时错误', errors.length === 0, errors.join(' | ').slice(0, 160));
  await browser.close(); const bad = results.filter((x) => !x).length;
  console.log('\\n===== ' + (results.length - bad) + '/' + results.length + ' 候选字段回归通过 ====='); process.exit(bad ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(2); });
