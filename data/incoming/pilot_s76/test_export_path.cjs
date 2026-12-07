/* 回归：导出路径（选文件夹 / 另存为 / 未选时降级下载 / 复制兜底）。
   系统文件对话框在 headless 下无法自动化，用 mock FileSystemHandle 覆盖写入分支逻辑。
   用系统 Edge + playwright；产出为工具自测样例，不是真值。 */
const { chromium } = require('playwright');
const path = require('path');
const fs = require('fs');
const { pathToFileURL } = require('url');

const HERE = __dirname;
const HTML = path.join(HERE, '标注工作台.html');
const DRAFT = path.join(HERE, 'AI预标注草案.jsonl');
const OUT = path.join(HERE, '导出路径_工具自测.jsonl');
const EDGE = 'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe';

(async () => {
  const browser = await chromium.launch({
    executablePath: fs.existsSync(EDGE) ? EDGE : undefined, headless: true,
  });
  const ctx = await browser.newContext({ acceptDownloads: true, viewport: { width: 1600, height: 1100 } });
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(String(e)));
  await page.goto(pathToFileURL(HTML).href, { waitUntil: 'load' });
  await page.waitForTimeout(300);

  const suggest = await page.locator('#suggest-dir').textContent();
  const htmlPath = await page.locator('#html-path').textContent();
  const dirLabel0 = await page.locator('#dir-label').textContent();
  console.log('[1] 建议目录:', suggest);
  console.log('    工作台文件:', htmlPath);
  console.log('    初始状态:', dirLabel0);

  await page.setInputFiles('#file', DRAFT);
  await page.waitForTimeout(300);
  await page.fill('#annotator', 'export-path-user');

  // A. 未选目录 → 走浏览器下载，页面给出完整查找路径
  let dl = page.waitForEvent('download');
  await page.click('#export-draft');
  const d1 = await dl;
  await d1.saveAs(OUT);
  await page.waitForTimeout(200);
  const pathBox1 = await page.locator('#export-path').innerText();
  const report1 = await page.locator('#report-body').innerText();
  const jsonText = await page.inputValue('#last-json');
  console.log('[2] 降级下载:', d1.suggestedFilename());
  console.log('    路径框:', pathBox1.split('\n')[0]);
  console.log('    报告含保存位置:', /保存位置：/.test(report1), '｜JSONL 兜底框字符数:', jsonText.length);

  // B. 选了文件夹 → 直接写入，不再触发下载
  await page.evaluate(() => {
    window.__writes = [];
    const h = {
      name: '项目导出目录',
      getFileHandle: async (name) => ({
        createWritable: async () => ({
          write: async (t) => { window.__writes.push({ name, text: t }); },
          close: async () => {},
        }),
      }),
    };
    window.__workbench.setDirHandle(h);
  });
  await page.fill('#export-name', 'MGAALU-001001_复核导出.jsonl');
  let downloadedInDirMode = false;
  const onDl = () => { downloadedInDirMode = true; };
  page.on('download', onDl);
  await page.click('#export-draft');
  await page.waitForTimeout(350);
  page.off('download', onDl);
  const writes = await page.evaluate(() => window.__writes);
  const targetMode = await page.evaluate(() => window.__workbench.targetMode);
  const dirLabel1 = await page.locator('#dir-label').textContent();
  const pathBox2 = await page.locator('#export-path').innerText();
  const report2 = await page.locator('#report-body').innerText();
  console.log('[3] 目录模式:', { targetMode, dirLabel: dirLabel1, 写入次数: writes.length,
    下载事件: downloadedInDirMode, 写入文件名: writes[0] && writes[0].name });
  console.log('    路径框:', pathBox2.split('\n')[0]);
  let row = null;
  try { row = JSON.parse(writes[0].text.trim().split('\n')[0]); } catch (e) {}
  console.log('    写入内容:', row && { lines: writes[0].text.trim().split('\n').length,
    items: row.engineering_items.length, annotator: row.annotator });

  // C. 另存为（单文件句柄）
  await page.evaluate(() => {
    window.__workbench.setFileHandle({
      name: '手动指定.jsonl',
      createWritable: async () => ({ write: async (t) => { window.__writes.push({ name: '手动指定.jsonl', text: t }); }, close: async () => {} }),
    });
  });
  await page.click('#export-draft');
  await page.waitForTimeout(250);
  const writes2 = await page.evaluate(() => window.__writes);
  console.log('[4] 另存为模式:', await page.evaluate(() => window.__workbench.targetMode),
    '｜累计写入', writes2.length);

  // D. 清除 → 回到下载模式
  await page.click('#clear-dir');
  const clearedMode = await page.evaluate(() => window.__workbench.targetMode);
  console.log('[5] 清除后模式:', clearedMode);

  await browser.close();
  const ok = /data\\incoming\\exports$/.test(suggest) && /标注工作台\.html$/.test(htmlPath)
    && /未选择/.test(dirLabel0)
    && /浏览器默认下载/.test(pathBox1) && /保存位置：/.test(report1)
    && /data\\incoming\\exports/.test(report1) && jsonText.trim().split('\n').length === 1
    && targetMode === 'dir' && /已选文件夹/.test(dirLabel1)
    && writes.length === 1 && writes[0].name === 'MGAALU-001001_复核导出.jsonl'
    && !downloadedInDirMode && /已直接写入/.test(pathBox2)
    && /项目导出目录/.test(report2)
    && row && row.engineering_items.length === 7 && row.annotator === 'export-path-user'
    && writes2.length === 2 && clearedMode === 'download'
    && errors.length === 0;
  console.log('\nJS 错误数:', errors.length);
  errors.slice(0, 5).forEach(e => console.log('  ', e));
  console.log('导出路径（写入 / 降级 / 兜底）:', ok ? 'PASS' : 'FAIL');
  process.exit(ok ? 0 : 1);
})().catch(e => { console.error('测试异常:', e); process.exit(1); });
