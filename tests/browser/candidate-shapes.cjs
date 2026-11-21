/* 固定响应页面回归：工程条目、旧 rows、补充字段都能安全消费候选。 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');
const root = path.resolve(__dirname, '../..');
const candidate = { candidate: 'Ø12', source: '固定响应 / 孔注记', field_status: 'ocr_miss' };
const base = () => ({ job_id: 'c'.repeat(32), provider: 'demo',
  task: { task_id: 'c'.repeat(32), provider: 'demo', result_version: 1 },
  blocks: [], fields: [], engineering_items: [], issues: [], result: {} });
const engineering = () => ({ item_id: 'E01', type: 'diameter', value: null, raw_text: '' });
const cases = [
  { name: 'E01 匹配顶层候选不再中断渲染', id: 'E01', expected: 1,
    make() { const p = base(); p.engineering_items = [engineering()];
      p.field_candidates = [{ ...candidate, field_id: 'E01' }]; return p; } },
  { name: '工程条目字段内及 result 候选统一去重', id: 'E01', expected: 2,
    make() { const p = base(); p.engineering_items = [{ ...engineering(), candidates: [null, {}, candidate] }];
      p.field_candidates = [{ ...candidate, field_id: 'E01' }];
      p.result.field_candidates = [{ field_id: 'E01', value: 'Ø14', source: '另一候选' }]; return p; } },
  { name: '旧 rows 支持字段内与外部候选', id: 'F01', expected: 2,
    make() { const p = base(); delete p.fields;
      p.result.rows = [{ field: '孔径', value: '', candidates: [candidate] }];
      p.field_candidates = [{ ...candidate, field_id: 'F01' }, { field: '孔径', value: 'Ø14' }]; return p; } },
  { name: '非法候选集合被忽略且外部候选仍可用', id: 'E01', expected: 1,
    make() { const p = base(); p.engineering_items = [{ ...engineering(), candidates: {} }];
      p.field_candidates = [null, {}, { ...candidate, field_id: 'E01' }]; return p; } },
  { name: '补充字段匹配候选不崩溃且保留已有值', id: 'Lremarks', expected: 0, value: '去毛刺',
    make() { const p = base(); p.result.remarks = '去毛刺';
      p.field_candidates = [{ field_id: 'Lremarks', candidate: '备选技术要求' }]; return p; } },
  { name: '无外部候选时仍处理工程条目字段内候选', id: 'E01', expected: 1,
    make() { const p = base(); p.engineering_items = [{ ...engineering(), candidates: [candidate] }]; return p; } },
];
const html = fs.readFileSync(path.join(root, 'templates/index.html'), 'utf8')
  .replace(/{% for sample in samples %}[\s\S]*?{% endfor %}/, '')
  .replace(/{{ url_for\('static', filename='([^']+)'\) }}/g, '/static/$1')
  .replace('{{ ocr_mode|tojson }}', '"demo"').replace('{{ samples|tojson }}', '[]')
  .replace(/{{[^}]*}}/g, '');
(async () => {
  const browser = await chromium.launch({ channel: 'msedge', headless: true });
  let failures = 0;
  try {
    for (const scenario of cases) {
      const page = await browser.newPage({ viewport: { width: 1500, height: 1000 } });
      const errors = []; let patches = 0;
      page.on('pageerror', e => errors.push(e.message));
      await page.route('http://localhost:5000/**', route => {
        const url = new URL(route.request().url());
        if (url.pathname === '/') return route.fulfill({ contentType: 'text/html', body: html });
        if (url.pathname.startsWith('/static/')) return route.fulfill({ path: path.join(root, url.pathname) });
        if (url.pathname === '/api/recognize') return route.fulfill({ json: scenario.make() });
        if (route.request().method() === 'PATCH') patches++;
        return route.fulfill({ json: {} });
      });
      try {
        await page.goto('http://localhost:5000/');
        await page.setInputFiles('#file-input', path.join(root, 'static/samples/mechanical_shaft.png'));
        await page.click('#submit-button');
        await page.locator('#result-content:not(.hidden)').waitFor({ timeout: 2500 });
        await page.locator('#field-list [data-field-id="' + scenario.id + '"]').click();
        assert.equal(await page.locator('.candidate-item').count(), scenario.expected);
        assert.equal(await page.locator('#review-value').inputValue(), scenario.value || '');
        assert.equal(await page.locator('#candidate-panel').isHidden(), scenario.expected === 0);
        assert.equal(await page.locator('.candidate-use[aria-pressed="true"]').count(), 0);
        assert.equal(patches, 0);
        assert.deepEqual(errors, []);
        if (scenario.id === 'E01' && process.env.SCREENSHOT_DIR) {
          fs.mkdirSync(process.env.SCREENSHOT_DIR, { recursive: true });
          await page.screenshot({ path: path.join(process.env.SCREENSHOT_DIR, 'PR44-E01.png') });
        }
        console.log('PASS  ' + scenario.name);
      } catch (e) {
        failures++; console.error('FAIL  ' + scenario.name + ': ' + e.message + ' ' + errors.join(' | '));
      } finally { await page.close(); }
    }
  } finally { await browser.close(); }
  console.log(`${cases.length - failures}/${cases.length} 候选入口回归通过（固定响应，不代表真实 OCR 验收）`);
  process.exitCode = failures ? 1 : 0;
})().catch(e => { console.error(e); process.exitCode = 2; });
