/* 前端产品细节回归：校核、版本身份、字段分组、复核依据、窄屏与保存锁。 */
const { chromium } = require('playwright');
const results = [];
function check(name, ok, extra) {
  results.push({ name, ok: !!ok });
  console.log((ok ? 'PASS  ' : 'FAIL  ') + name + (extra !== undefined ? '  :: ' + extra : ''));
}
async function openFieldByName(page, label) {
  const found = await page.evaluate((text) => {
    const row = [...document.querySelectorAll('#field-list .field-row')]
      .find(item => item.querySelector('.field-row-name')?.childNodes[0]?.textContent.trim() === text);
    if (!row) return false;
    row.click();
    return true;
  }, label);
  if (!found) throw new Error('field not found: ' + label);
  await page.waitForFunction(() => !document.getElementById('review-block').hidden);
}
(async () => {
  const browser = await chromium.launch({ channel: 'msedge', headless: true });
  const page = await browser.newPage({ viewport: { width: 1600, height: 1000 } });
  const errors = [];
  page.on('pageerror', e => errors.push(String(e)));
  await page.goto('http://127.0.0.1:5000/');
  await page.locator('.sample-card').first().click();
  await page.waitForSelector('#preview-wrap:not(.hidden)');
  await page.click('#submit-button');
  await page.waitForSelector('#result-content:not(.hidden)', { timeout: 20000 });
  await page.waitForTimeout(600);

  const meta = await page.evaluate(() => {
    const payload = JSON.parse(document.getElementById('json-text').textContent);
    return {
      task: document.getElementById('result-task-id').textContent,
      taskTitle: document.getElementById('result-task-id').title,
      version: document.getElementById('result-version').textContent,
      issueCount: document.getElementById('doc-issue-count').textContent,
      tabCount: document.getElementById('issue-tab-count').textContent,
      expectedTask: payload.job_id.slice(0, 8) + '…',
      issueMessage: payload.issues[0]?.message || '',
    };
  });
  check('显示任务短号与完整提示', meta.task === meta.expectedTask && meta.taskTitle.length === 32, meta.task);
  check('显示当前结果版本', meta.version === 'v1', meta.version);
  check('校核数量在主界面可见', meta.issueCount === '1' && meta.tabCount === '1', meta.issueCount + '/' + meta.tabCount);

  await page.click('#doc-issue-summary');
  const issuePanel = await page.evaluate(() => ({
    selected: document.getElementById('tab-issues').getAttribute('aria-selected'),
    panel: document.getElementById('panel-issues').classList.contains('active'),
    text: document.getElementById('issue-list').innerText,
  }));
  check('校核页签可打开并显示问题详情', issuePanel.selected === 'true' && issuePanel.panel &&
    (!meta.issueMessage || issuePanel.text.includes(meta.issueMessage)), issuePanel.text.slice(0, 120));
  const issueFieldId = await page.locator('.issue-row').first().getAttribute('data-field-id');
  await page.click('.issue-row');
  await page.waitForFunction(() => !document.getElementById('review-block').hidden);
  const issueLink = await page.evaluate(() => ({
    tab: document.querySelector('.tab.active').textContent.trim(),
    activeField: document.querySelector('.field-row.is-active')?.dataset.fieldId || '',
  }));
  check('校核问题可定位关联字段', issueLink.tab.includes('结构化数据') &&
    issueLink.activeField === issueFieldId, JSON.stringify(issueLink));
  const emptyActions = await page.evaluate(() => ({
    confirm: document.getElementById('review-confirm').disabled,
    save: document.getElementById('review-save').disabled,
    na: document.getElementById('review-na').disabled,
  }));
  check('空字段不能直接确认或保存但可不适用',
    emptyActions.confirm && emptyActions.save && !emptyActions.na, JSON.stringify(emptyActions));

  const groups = await page.evaluate(() => ({
    headings: [...document.querySelectorAll('.field-group-head span')].map(x => x.textContent.trim()),
    warnings: document.querySelectorAll('.field-row-warning').length,
    rows: document.querySelectorAll('#field-list .field-row').length,
    tableRows: document.querySelectorAll('#result-table-body tr').length,
  }));
  const total = groups.tableRows;
  check('字段按基础/尺寸/工程/说明分组', groups.headings.includes('基础信息') &&
    groups.headings.includes('尺寸与几何') && groups.headings.includes('说明与数量'), groups.headings.join(' / '));
  check('疑似尺寸异常被标成疑点而非隐藏', groups.warnings >= 1 && groups.rows === total,
    groups.warnings + ' warnings / ' + groups.rows + ' rows');
  const quality = await page.evaluate(() => ({
    missing: document.getElementById('field-missing-count').textContent,
    warnings: document.getElementById('field-warning-count').textContent,
    next: document.getElementById('field-next').textContent.trim(),
    nextDisabled: document.getElementById('field-next').disabled,
  }));
  check('字段质量摘要与下一项入口可见', quality.missing === '2' && quality.warnings === String(groups.warnings) &&
    !quality.nextDisabled && quality.next === `下一项待办 ${total}`, JSON.stringify(quality));

  const progress = await page.evaluate(() => document.getElementById('review-progress').textContent);
  check('复核进度可见', progress === `已复核 0/${total} · 待处理 ${total}`, progress);
  await page.click('[data-field-filter="needs_review"]');
  const filtered = await page.evaluate(() => ({
    rows: document.querySelectorAll('#field-list .field-row').length,
    count: document.getElementById('field-count').textContent,
    pressed: document.querySelector('[data-field-filter="needs_review"]').getAttribute('aria-pressed'),
  }));
  check('待复核筛选生效', filtered.rows === 2 &&
    filtered.count === `2/${total}` && filtered.pressed === 'true',
    JSON.stringify(filtered));
  await page.click('[data-field-filter="all"]');
  await page.fill('#field-search', '材料');
  await page.waitForTimeout(100);
  const searched = await page.evaluate(() => ({
    rows: document.querySelectorAll('#field-list .field-row').length,
    count: document.getElementById('field-count').textContent,
  }));
  check('字段搜索生效', searched.rows === 1 && searched.count === `1/${total}`, JSON.stringify(searched));
  await page.fill('#field-search', '');

  await page.locator('#result-table-body tr').first().focus();
  await page.keyboard.press('Enter');
  const keyboardRow = await page.evaluate(() => ({
    target: document.getElementById('review-field-target').textContent,
    focused: document.activeElement.id,
  }));
  check('结构化表可键盘打开复核', keyboardRow.target === '零件号' && keyboardRow.focused === 'review-value',
    JSON.stringify(keyboardRow));

  await openFieldByName(page, '材料');
  const context = await page.evaluate(() => ({
    original: document.getElementById('review-original').textContent,
    raw: document.getElementById('review-raw').textContent,
    origin: document.getElementById('review-origin').textContent,
    source: document.getElementById('review-source').textContent,
  }));
  check('复核区显示 OCR 原值、原文与来源', context.original === '45钢' && context.raw.includes('45钢') &&
    context.origin.includes('OCR') && context.source.length > 0, JSON.stringify(context));
  const reviewTarget = await page.evaluate(() => ({
    label: document.getElementById('review-field-target').textContent,
    id: document.getElementById('review-field-id').textContent,
    activeId: document.querySelector('.field-row[aria-current="true"]')?.dataset.fieldId,
  }));
  check('复核面板标明当前字段与字段编号', reviewTarget.label === '材料' &&
    reviewTarget.id === reviewTarget.activeId, JSON.stringify(reviewTarget));

  await page.click('#field-next');
  const nextField = await page.evaluate(() => ({
    label: document.getElementById('review-field-target').textContent,
    id: document.getElementById('review-field-id').textContent,
    status: document.getElementById('review-state').textContent,
  }));
  check('下一项待办跳到未复核字段', nextField.label !== '材料' &&
    (nextField.status === '未复核' || nextField.status === '待复核') && nextField.id.length > 0,
    JSON.stringify(nextField));
  await openFieldByName(page, '材料');

  await page.fill('#review-value', '未保存修改');
  await page.evaluate(() => {
    const row = [...document.querySelectorAll('#field-list .field-row')]
      .find(item => item.querySelector('.field-row-name')?.childNodes[0]?.textContent.trim() === '名称');
    row.click();
  });
  const dirty = await page.evaluate(() => ({
    value: document.getElementById('review-value').value,
    dirty: !document.getElementById('review-dirty').hidden,
    message: document.getElementById('review-message').textContent,
  }));
  check('未保存修改不会被切字段静默丢弃', dirty.value === '未保存修改' && dirty.dirty &&
    dirty.message.includes('尚未保存'), JSON.stringify(dirty));
  await page.click('#review-cancel');

  await page.focus('#tab-structured');
  await page.keyboard.press('ArrowRight');
  const keyboard = await page.evaluate(() => ({
    active: document.querySelector('.tab.active').textContent.trim(),
    selected: document.getElementById('tab-issues').getAttribute('aria-selected'),
  }));
  check('页签方向键与 aria-selected 正常', keyboard.active.includes('校核问题') && keyboard.selected === 'true',
    JSON.stringify(keyboard));

  await page.setViewportSize({ width: 900, height: 900 });
  await page.waitForTimeout(200);
  const mobileCenter = await page.evaluate(() => ({
    height: document.documentElement.scrollHeight,
    visiblePanes: [...document.querySelectorAll('.layout > .pane')].filter(p => getComputedStyle(p).display !== 'none').length,
    active: document.querySelector('.mobile-pane-button.active').textContent.trim(),
  }));
  check('窄屏只显示一个工作区', mobileCenter.height <= 900 && mobileCenter.visiblePanes === 1,
    JSON.stringify(mobileCenter));
  await page.click('[data-pane-target="right"]');
  const mobileRight = await page.evaluate(() => ({
    active: document.querySelector('.mobile-pane-button.active').textContent.trim(),
    visiblePanes: [...document.querySelectorAll('.layout > .pane')].filter(p => getComputedStyle(p).display !== 'none').length,
  }));
  check('窄屏可切换到检查器', mobileRight.active === '检查器' && mobileRight.visiblePanes === 1,
    JSON.stringify(mobileRight));

  await page.setViewportSize({ width: 1600, height: 1000 });
  await openFieldByName(page, '材料');
  await page.fill('#review-value', '单次保存探针');
  let patchCount = 0;
  await page.route(/\/api\/tasks\/[^/]+\/fields$/, async route => {
    patchCount += 1;
    await new Promise(resolve => setTimeout(resolve, 500));
    await route.continue();
  });
  await page.click('#review-save');
  await page.waitForTimeout(80);
  await page.evaluate(() => {
    document.getElementById('review-save').click();
    document.getElementById('review-confirm').click();
  });
  await page.waitForFunction(() => document.getElementById('review-message').textContent.includes('修订已保存（版本 2）'));
  check('保存中重复点击只产生一个 PATCH', patchCount === 1, patchCount);
  check('无 JS 运行时错误', errors.length === 0, errors.join(' | ').slice(0, 160));

  await browser.close();
  const bad = results.filter(item => !item.ok);
  console.log('\n===== ' + (results.length - bad.length) + '/' + results.length + ' 细节回归通过 =====');
  process.exit(bad.length ? 1 : 0);
})().catch(error => { console.error(error); process.exit(2); });
