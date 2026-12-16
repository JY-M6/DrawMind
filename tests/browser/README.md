# 浏览器验收与证据链路回归

本目录是 C 岗位（前端证据交互与端到端验证）的**可复跑**验收脚本，对应 PR #2 评审要求：
"请随修复提交上述负例及可复跑的浏览器测试脚本/命令"。

## 前置

1. 启动应用（本机回环，演示模式即可）：

   ```powershell
   $env:HUAWEI_MODE = 'demo'
   .\.testdeps\Scripts\python.exe -m waitress --listen=127.0.0.1:5000 app:app
   # 或按 README 使用 .venv
   ```

2. 安装浏览器测试依赖（本目录不参与运行，仅开发用）：

   ```powershell
   npm install --no-save playwright
   npx playwright install chromium        # 或用系统已装的 Edge，见下
   ```

## 三套脚本

| 命令 | 依赖 | 覆盖内容 |
| --- | --- | --- |
| `node tests/browser/quad.test.cjs` | 无（纯 Node） | `normalizeQuad` 回归：菱形、旋转矩形、顺/逆时针、打乱顺序、非法点 |
| `node tests/browser/ui.cjs` | Playwright | 页面结构、8 项指标、字段/证据联动、坐标映射精度、四档宽度溢出 |
| `node tests/browser/regressions.cjs` | Playwright | 评审提出的 3 个问题 + 旋转四点，共 4 个反向场景 |
| `python tests/browser/engineering_fixture.py` | Playwright、项目 Python 测试依赖 | 本机真实 HTTP/SQLite，固定 OCR 响应；同值、框选、补记、版本冲突和 Excel 下载 |
| `node tests/browser/contract.cjs` | Playwright | 契约消费：`fields[]` 驱动字段清单、`review_status` 标签、按 `source_block_ids` 精确高亮 |
| `node tests/browser/details.cjs` | Playwright | 产品细节：校核问题、任务/版本身份、字段分组、复核依据、筛选、键盘与窄屏切换 |
| `node tests/browser/library.cjs` | Playwright | 图纸库查询、材料筛选、分页、同版本载入、原图未载入边界与键盘焦点 |
| `node tests/browser/library_race.cjs` | Playwright | 历史载入/筛选逆序、重新筛选后忽略旧快照、切任务意图、未保存和保存中切换保护 |
| `node tests/browser/batch.cjs` | Playwright | 多文件队列、顺序处理、逐项失败、重试、清空、打开成功项与 CSV 汇总导出 |

也可用 `npm run test:quad` / `test:ui` / `test:regressions`。

## 环境变量

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `BASE_URL` | `http://127.0.0.1:5000` | 应用地址 |
| `BROWSER_CHANNEL` | 空 | 空则用 Playwright 自带 chromium；未安装时脚本会自动回退系统 Edge |
| `SHOT_DIR` | 空 | 设置后 `ui.cjs` 会额外输出整页截图 |

## regressions.cjs 覆盖的负例

| 编号 | 场景 | 期望 |
| --- | --- | --- |
| R1 | 识别请求返回前切换图片 | 结果与证据仍绑定**提交时**的原图，A 的框不会画到 B 上 |
| R2 | 慢返回的标注晚于新结果 | 过期异步回写被丢弃，最终显示第二次请求的结果 |
| R3a | 从 1×1 图切到 1700×1200 图 | 重新量取尺寸，不复用上一张的旧值 |
| R3b | 新图解码失败 | 显示「解码失败」与「坐标来源：不可用」，不画任何证据框 |
| R4 | 菱形四点（非轴对齐） | 保留 4 个独立顶点，证据框不退化 |
| R5 | 已有结果后再识别，标注慢返回 | **请求挂起期间**旧框、旧图、旧列表、旧来源必须全部清空并显示准备中 |
| R6 | 标注请求失败 | 仍显示原图与真实像素，但不画框并标记不可用，退出加载态 |

> 隐藏态断言一律检查 `getComputedStyle(...).display` 与 `offsetParent`，并做一次**真实坐标点击**，
> 不只读 `hidden` 属性：作者样式里的 `display` 会覆盖 `hidden` 的浏览器默认隐藏规则。

## 关于 CI

仓库 CI 目前只跑 Python 测试（`pytest`），本目录的浏览器脚本**不在 CI 中执行**：
它们需要本地起服务并下载浏览器。提交本目录是为了让评审能独立复现，
并不代表这些断言已纳入自动化流水线。
