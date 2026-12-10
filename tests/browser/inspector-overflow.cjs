/* 实际 Demo 负例：字段联动后不能将证据详情挤出应用或带动根页面。 */
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
// 与视口及所有裁切祖先求交；不能用 isVisible 代替可操作区域检查。
async function assertInInspector(page) {
  const result = await page.locator('#review-value').evaluate(input => {
    const rect = input.getBoundingClientRect();
    let clip = {left:0, top:0, right:innerWidth, bottom:innerHeight};
    for (let node=input.parentElement; node; node=node.parentElement) {
      const style=getComputedStyle(node), box=node.getBoundingClientRect();
      if (/(auto|scroll|hidden|clip)/.test(style.overflowX)) {
        clip.left=Math.max(clip.left,box.left+node.clientLeft);
        clip.right=Math.min(clip.right,box.left+node.clientLeft+node.clientWidth);
      }
      if (/(auto|scroll|hidden|clip)/.test(style.overflowY)) {
        clip.top=Math.max(clip.top,box.top+node.clientTop);
        clip.bottom=Math.min(clip.bottom,box.top+node.clientTop+node.clientHeight);
      }
    }
    const width=Math.max(0,Math.min(rect.right,clip.right)-Math.max(rect.left,clip.left));
    const height=Math.max(0,Math.min(rect.bottom,clip.bottom)-Math.max(rect.top,clip.top));
    // 中心命中输入框，同时排除 sticky 标题等遮挡。
    const hit=document.elementFromPoint(rect.left+rect.width/2,rect.top+rect.height/2);
    return {width,height,expectedWidth:rect.width,expectedHeight:rect.height,hit:hit===input};
  });
  assert.ok(result.width >= result.expectedWidth-1 && result.height >= result.expectedHeight-1 && result.hit,
    '编辑框被裁切或遮挡：'+JSON.stringify(result));
}
(async () => {
  const browser = await chromium.launch({channel: 'msedge', headless: true});
  const failures = [];
  // 本次仅测试页面逻辑；运行时显式指定 Demo 服务。
  for (const viewport of [{width:1920,height:1080},{width:1536,height:816},{width:1366,height:768},{width:1366,height:600},{width:390,height:600}]) {
    const page = await browser.newPage({viewport});
    const errors=[]; page.on('pageerror', error=>errors.push(String(error)));
    try {
      await page.goto(process.env.BASE_URL || 'http://127.0.0.1:5000');
      await page.locator('.sample-card').first().click();
      await page.locator('#submit-button').click();
      await page.locator('#field-list .field-row[data-field-id="F03"]').waitFor({state:'attached'});
      if (viewport.width <= 1100) await page.locator('[data-pane-target="right"]').click();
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
        await assertInInspector(page);
        // 长文本展示夹具：在原文后追加内容，字段重绘后仍保留，不改业务状态或调用云。
        if (id === 'F03') await page.addStyleTag({content:'#review-raw::after { display:block; min-height:480px; content:"'+'长原文复核压力内容。'.repeat(240)+'"; }'});
        // 使用真实字段点击重新触发聚焦，保留长内容以覆盖滚动计算。
        await page.locator('#field-list .field-row[data-field-id="'+id+'"]').click();
        await assertInInspector(page);
      }
      await page.locator('#review-value').fill('45钢复核');
      await assertInInspector(page);
      assert.ok(await page.locator('#review-save').isEnabled());
      await page.locator('#review-cancel').click();
      await page.locator('#evidence-inspector .ev-btn').click();
      if (viewport.width <= 1100) {
        await page.locator('[data-pane-target="center"]').click();
        await page.locator('.pane-center.is-active').waitFor();
        const located=await page.locator('.ev-box--select.is-on').first().evaluate(node=>{
          const box=node.getBoundingClientRect(),view=document.getElementById('evidence-viewport').getBoundingClientRect();
          return box.width>0 && box.height>0 && box.right>view.left && box.left<view.right && box.bottom>view.top && box.top<view.bottom;
        });
        assert.ok(located,'窄屏切换图纸后能看到选中证据');
        await page.locator('[data-pane-target="right"]').click();
        await page.locator('#field-list .field-row[data-field-id="F03"]').click();
        await assertInInspector(page);
      }
      // 反向校验：将编辑区滚回顶部后，交集断言必须拒绝被裁切的输入框。
      await page.locator('#review-block').evaluate(node => {node.scrollTop=0;});
      await assert.rejects(() => assertInInspector(page), /编辑框被裁切或遮挡/);
      assert.equal(await page.evaluate(()=>window.scrollY),0);
      assert.deepEqual(errors,[],'操作过程无页面异常');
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
