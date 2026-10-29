const { chromium } = require('playwright');
const results = [];
function check(name, ok, extra) {
  results.push({ name, ok: !!ok });
  console.log((ok ? 'PASS  ' : 'FAIL  ') + name + (extra !== undefined ? '  :: ' + extra : ''));
}
// 真实图上的文字坐标（来自示例图纸标注），作为 T05 四点输出
const B1 = [{x:70,y:332},{x:573.5,y:332},{x:573.5,y:365},{x:70,y:365}];       // 尺寸行
const B2 = [{x:124,y:832},{x:178,y:857},{x:124,y:882},{x:70,y:857}];          // 技术要求（旋转菱形）
const B4 = [{x:1298,y:1090},{x:1474.6,y:1090},{x:1474.6,y:1120.4},{x:1298,y:1120.4}]; // 图号

const PAYLOAD = {
  job_id: 'd'.repeat(32),
  provider: 'huaweicloud-ocr',
  task: { task_id: 'd'.repeat(32), provider: 'huaweicloud-ocr', mode: 'live',
          image_width: 1700, image_height: 1200, coordinate_space: 'original_pixels',
          schema_version: '1.0', rule_version: 'r', result_version: 1 },
  blocks: [
    { block_id: 'b001', text_raw: '尺寸行', text: '尺寸行', polygon: B1, confidence: 0.95 },
    { block_id: 'b002', text_raw: '技术要求', text: '技术要求', polygon: B2, confidence: 0.9 },
    // A 的 T05 对非法四点的实际输出：polygon=null 且矩形清零 —— 不得画框
    { block_id: 'b003', text_raw: '非法四点', text: '非法四点',
      polygon: null, left: 0, top: 0, width: 0, height: 0, confidence: 0.9 },
    // 老接口形态：无 polygon，但有合法矩形 —— 兼容保留
    { block_id: 'b004', text_raw: 'DWG-2024-001-A', text: 'DWG-2024-001-A', polygon: null,
      left: 1298, top: 1090, width: 176.6, height: 30.4, confidence: 0.97 },
    // 防御：非 null 的退化四点（重复点）也不得画成一条线
    { block_id: 'b005', text_raw: '退化四点', text: '退化四点',
      polygon: [{x:1,y:1},{x:5,y:5},{x:5,y:5},{x:8,y:2}], left: 0, top: 0, width: 0, height: 0, confidence: 0.9 },
  ],
  result: { file_name: '机械图.png', title: '坐标核对', rows: [], fields: [], issues: [], raw_text: '' },
};

(async () => {
  const b = await chromium.launch({ channel: 'msedge', headless: true });
  const p = await b.newPage({ viewport: { width: 1600, height: 1000 } });
  const errs = [];
  p.on('pageerror', (e) => errs.push(String(e)));
  await p.goto('http://127.0.0.1:5000/');
  await p.click('.sample-card');
  await p.waitForSelector('#preview-wrap:not(.hidden)');
  await p.waitForFunction(() => /mechanical_shaft/.test(document.getElementById('file-name').textContent));
  await p.route('**/api/recognize', (r) => r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(PAYLOAD) }));
  await p.click('#submit-button');
  await p.waitForSelector('#result-content:not(.hidden)', { timeout: 20000 });
  await p.waitForTimeout(700);

  const out = await p.evaluate((data) => {
    const stage = document.getElementById('evidence-stage');
    const vp = document.getElementById('evidence-viewport');
    const m = new DOMMatrixReadOnly(getComputedStyle(stage).transform);
    const r = vp.getBoundingClientRect();
    const origin = { x: r.left + vp.clientLeft, y: r.top + vp.clientTop, s: m.a, tx: m.e, ty: m.f };

    const polys = Array.from(document.querySelectorAll('.ev-layer--base polygon'));
    const list = polys.map((n) => ({
      index: n.dataset.index,
      points: n.getAttribute('points'),
      count: n.getAttribute('points').trim().split(/\s+/).length,
      uniq: new Set(n.getAttribute('points').trim().split(/\s+/)).size,
      rect: n.getBoundingClientRect(),
    }));

    // 方向一致性：把输入四点按图像坐标映到屏幕，与元素实际位置比较
    const expect = data[0].map((pt) => ({ x: origin.x + origin.tx + pt.x * origin.s,
                                          y: origin.y + origin.ty + pt.y * origin.s }));
    const expected0 = { left: Math.min(...expect.map(p => p.x)), top: Math.min(...expect.map(p => p.y)),
                        right: Math.max(...expect.map(p => p.x)), bottom: Math.max(...expect.map(p => p.y)) };
    const got0 = polys[0].getBoundingClientRect();
    const err0 = Math.max(Math.abs(got0.left - expected0.left), Math.abs(got0.top - expected0.top),
                          Math.abs(got0.right - expected0.right), Math.abs(got0.bottom - expected0.bottom));

    // 墨迹检查：把原图画到 canvas，统计框内暗像素，确认框压在文字上
    const img = document.getElementById('evidence-image');
    const cv = document.createElement('canvas');
    cv.width = img.naturalWidth; cv.height = img.naturalHeight;
    cv.getContext('2d').drawImage(img, 0, 0);
    const xs = data[0].map(p => p.x), ys = data[0].map(p => p.y);
    const x0 = Math.round(Math.min(...xs)), y0 = Math.round(Math.min(...ys));
    const w = Math.round(Math.max(...xs) - x0), h = Math.round(Math.max(...ys) - y0);
    const px = cv.getContext('2d').getImageData(x0, y0, w, h).data;
    let dark = 0;
    for (let i = 0; i < px.length; i += 4) { if (px[i] < 128) dark++; }
    const inkRatio = dark / (w * h);

    // 两种非法块是否被画出来（下标 2 与 4）
    const hasInvalid = !!document.querySelector('.ev-layer--base polygon[data-index="2"]') ||
                       !!document.querySelector('.ev-layer--base polygon[data-index="4"]');
    // 四点是否保持旋转（顶边两个 y 不同）
    const rotPts = polys[1] ? polys[1].getAttribute('points').trim().split(/\s+/).map(s => s.split(',').map(Number)) : [];
    const rotated = rotPts.length === 4 && rotPts[1][1] !== rotPts[0][1];

    // 方向：b004(y≈1090) 应排在 b001(y≈332) 下面
    const b001 = polys.find(n => n.dataset.index === '0').getBoundingClientRect();
    const b004 = polys.find(n => n.dataset.index === '3').getBoundingClientRect();

    return { total: polys.length, err0: +err0.toFixed(3), inkRatio: +inkRatio.toFixed(3),
             hasInvalid, uniq1: list[0] ? list[0].uniq : 0, count2: list[1] ? list[1].count : 0,
             uniq2: list[1] ? list[1].uniq : 0, rotated,
             yOrder: b004.top > b001.top, xOrder: b004.left > b001.left,
             list: list.map(x => x.index) };
  }, [B1]);

  check('T05 四点：合法块 + 兼容矩形共 3 个框，非法四点不画', out.total === 3 && out.hasInvalid === false,
    '总数=' + out.total + ' 非法框=' + out.hasInvalid);
  check('原图坐标→屏幕坐标误差 < 1.5px', out.err0 < 1.5, out.err0 + 'px');
  check('框内确实压在文字上（暗像素占比 > 1%）', out.inkRatio > 0.01, out.inkRatio);
  check('标量顺序：4 个独立顶点', out.uniq1 === 4, out.uniq1);
  check('旋转四点保持旋转（顶边两端 y 不同）', out.count2 === 4 && out.uniq2 === 4 && out.rotated === true,
    'uniq=' + out.uniq2 + ' rotated=' + out.rotated);
  check('纵轴方向一致：y 大的块显示在下方', out.yOrder === true);
  check('横轴方向一致：x 大的块显示在右侧', out.xOrder === true);
  check('无 JS 运行时错误', errs.length === 0, errs.join(' | ').slice(0, 120));

  await b.close();
  const failed = results.filter(r => !r.ok);
  console.log('\n===== ' + (results.length - failed.length) + '/' + results.length + ' 通过 =====');
  process.exit(failed.length ? 1 : 0);
})().catch(e => { console.error(e); process.exit(2); });
