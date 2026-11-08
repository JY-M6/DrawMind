/* 回归：批量工作台预载、导出重命名、25 张之间进度隔离。
   用系统 Edge + playwright；产出为工具自测样例，不是真值。 */
const { chromium } = require('playwright');
const path = require('path');
const fs = require('fs');
const { pathToFileURL } = require('url');

const HERE = __dirname;
const BATCH = path.resolve(HERE, '../screen/batch');
const OUT = path.join(HERE, '批量重命名_工具自测.jsonl');
const EDGE = 'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe';
const fileUrl = n => pathToFileURL(path.join(BATCH, n)).href;

(async () => {
  const browser = await chromium.launch({
    executablePath: fs.existsSync(EDGE) ? EDGE : undefined, headless: true,
  });
  const ctx = await browser.newContext({ acceptDownloads: true, viewport: { width: 1600, height: 1100 } });
  const errors = [];
  const page = await ctx.newPage();
  page.on('pageerror', e => errors.push(String(e)));

  await page.goto(fileUrl('工作台_MGAALU-002001.html'), { waitUntil: 'load' });
  await page.waitForTimeout(350);
  const preloadCount = Number(await page.locator('#item-count').textContent());
  const defaultName = await page.inputValue('#export-name');
  const annotator = await page.inputValue('#annotator');
  // 2026-11-08 起工作台预载改为人工导出（human_draft），也可能是机器草案；
  // 断言只要求「导出留痕与工作台实际预载来源一致」，不写死某一种来源。
  const preloadSource = await page.evaluate(() =>
    (typeof PRELOAD !== 'undefined' && PRELOAD) ? PRELOAD.annotation_source : null);
  console.log('[1] 预载条目:', preloadCount, '默认文件名:', defaultName,
    '标注者:', JSON.stringify(annotator), '预载来源:', preloadSource);

  // 未署名导出应被拦下（机器不能替人签字）
  await page.click('#export-draft');
  await page.waitForTimeout(200);
  const blockedBySign = /没填标注者/.test(await page.locator('#report-body').innerText());
  console.log('[2] 未署名导出被拦下:', blockedBySign);

  // 自定义文件名（含非法字符）→ 应被清洗，且下载名生效
  await page.fill('#annotator', 'batch-reviewer-A');
  await page.fill('#export-name', '../../我的:标注*？.jsonl');
  let dl = page.waitForEvent('download');
  await page.click('#export-draft');
  const d1 = await dl;
  await d1.saveAs(OUT);
  const renamed = d1.suggestedFilename();
  console.log('[3] 重命名下载:', renamed);
  const text = fs.readFileSync(OUT, 'utf8');
  const row = JSON.parse(text.trim().split('\n')[0]);
  console.log('    导出内容:', { lines: text.trim().split('\n').length, sample_id: row.sample_id,
    image: row.image, items: row.engineering_items.length,
    coarse: row.engineering_items.filter(i => i.box_precision === 'coarse').length,
    prelabelNote: row.notes.some(n => n.includes('不是从零抄录')),
    prelabelSource: row.prelabel_source && row.prelabel_source.annotation_source });

  // 「默认名」按钮
  await page.click('#reset-name');
  const resetName = await page.inputValue('#export-name');
  console.log('[4] 恢复默认名:', resetName);

  // 换一张图：必须是自己的预载，且标注者/进度不串台
  const page2 = await ctx.newPage();
  page2.on('pageerror', e => errors.push(String(e)));
  await page2.goto(fileUrl('工作台_MGAALU-003001.html'), { waitUntil: 'load' });
  await page2.waitForTimeout(350);
  const count2 = Number(await page2.locator('#item-count').textContent());
  const name2 = await page2.inputValue('#export-name');
  const annotator2 = await page2.inputValue('#annotator');
  console.log('[5] 另一张图:', { items: count2, defaultName: name2, annotator: JSON.stringify(annotator2) });
  await page2.close();

  // 回到第一张：进度还在（按图隔离的 localStorage key）
  await page.reload({ waitUntil: 'load' });
  await page.waitForTimeout(300);
  const backAnnotator = await page.inputValue('#annotator');
  const backCount = Number(await page.locator('#item-count').textContent());
  console.log('[6] 回第一张刷新后:', { annotator: backAnnotator, items: backCount });

  await browser.close();
  // 实际规则：不得含路径分隔符 / 冒号 / 星号，且必须以 .jsonl 结尾
  const nameOK = /\.jsonl$/i.test(renamed) && !/[\\/:*?"<>|]/.test(renamed) && renamed.length > 8;
  const finalOK = preloadCount === 7 && defaultName === 'MGAALU-002001_标注草案.jsonl'
    && annotator === '' && blockedBySign && nameOK
    && text.trim().split('\n').length === 1 && row.sample_id === 's76-MGAALU-002001'
    && row.image === 'MGAALU-002001.png' && row.engineering_items.length === 7
    && row.engineering_items.every(i => i.box_precision === 'coarse')
    && row.notes.some(n => n.includes('不是从零抄录') && n.includes('annotation_source='))
    && ['agent_textlayer_draft', 'agent_vision_draft', 'human_draft'].includes(preloadSource)
    && row.prelabel_source && row.prelabel_source.annotation_source === preloadSource
    && resetName === 'MGAALU-002001_标注草案.jsonl'
    && count2 === 6 && name2 === 'MGAALU-003001_标注草案.jsonl' && annotator2 === ''
    && backAnnotator === 'batch-reviewer-A' && backCount === 7
    && errors.length === 0;
  console.log('\n文件名清洗判定:', nameOK, '｜JS 错误数:', errors.length);
  errors.slice(0, 5).forEach(e => console.log('  ', e));
  console.log('批量预载 / 重命名 / 进度隔离:', finalOK ? 'PASS' : 'FAIL');
  process.exit(finalOK ? 0 : 1);
})().catch(e => { console.error('测试异常:', e); process.exit(1); });
