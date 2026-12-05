/* 实际 Demo 负例：字段联动后不能将证据详情挤出应用或带动根页面。 */
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
(async () => {
  const browser = await chromium.launch({channel: 'msedge', headless: true});
  const failures = [];
  for (const viewport of [{width:1920,height:1080},{width:1536,height:816},{width:1366,height:768}]) {
    const page = await browser.newPage({viewport});
    try {
      await page.goto(process.env.BASE_URL || 'http://127.0.0.1:5000');
      await page.locator('.sample-card').first().click();
      await page.locator('#submit-button').click();
      await page.locator('#field-list .field-row[data-field-id="F03"]').waitFor();
      for (const id of ['F03','F02','F04','F03']) {
        await page.locator('#field-list .field-row[data-field-id="'+id+'"]').click();
        const result = await page.evaluate(() => {
          const app = document.querySelector('.appbar').getBoundingClientRect();
          const footer = document.querySelector('.statusbar').getBoundingClientRect();
          return {scrollY:window.scrollY, top:app.top, bottom:footer.bottom,
            documentHeight:document.documentElement.scrollHeight, height:innerHeight,
            active:document.activeElement.id};
        });
        assert.ok(result.documentHeight <= result.height + 1, JSON.stringify(result));
        assert.ok(result.scrollY === 0 && result.top >= 0 && result.bottom <= result.height+1, JSON.stringify(result));
        assert.equal(result.active,'review-value');
        assert.ok(await page.locator('#review-value').isVisible());
      }
      await page.locator('#review-value').fill('45钢复核');
      assert.ok(await page.locator('#review-save').isEnabled());
      await page.locator('#review-cancel').click();
      await page.locator('#evidence-inspector .ev-btn').click();
      assert.equal(await page.evaluate(()=>window.scrollY),0);
      if (process.env.SHOT_DIR && viewport.width === 1920) {
        await page.screenshot({path:require('path').join(process.env.SHOT_DIR,'inspector-fixed.png')});
      }
      console.log('PASS '+viewport.width+'×'+viewport.height+' 字段切换、编辑与证据操作不撑出页面');
    } catch (e) { failures.push(String(e)); console.error('FAIL '+viewport.width+'×'+viewport.height+' '+e.message); }
    await page.close();
  }
  await browser.close();
  if(failures.length) process.exitCode=1;
})().catch(e=>{console.error(e);process.exitCode=1;});
