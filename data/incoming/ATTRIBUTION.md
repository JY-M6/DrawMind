# 署名与许可 · System76 Thelio Mega R1 工程图

## 适用文件

- `screen/pdfs/*.pdf` —— 原始矢量工程图
- `screen/batch/img/*.png` —— 由上述 PDF 渲染的 2400px 位图（衍生作品）
- `screen/batch/overlay/*.png` —— 在底图上叠加编号框的核对图（衍生作品）
- `screen/batch/*.html`、`generic/*.html`、`pilot_s76/*.html` —— 内嵌上述底图或截图的工作台页面（衍生作品）
- `pilot_s76/sample_2400.png`、`AI预标注_叠加.png` 等 —— 同上

## 标题（Title）

System76 Thelio Mega R1 production drawings（2020）

## 作者（Author）

System76（图纸绘制者：Lindsey Cross 等，见各图标题栏 `Drawn` 栏）

## 来源（Source）

Wikimedia Commons，逐份页面链接见 `screen/candidate_pool.json` 的 `commons_page` 字段，
例如 `https://commons.wikimedia.org/wiki/File:Thelio_Mega_R1_drawing_MGAALU-001001_R1.pdf`。
每份 PDF 的 SHA256 也记录在同一文件，可用于校验未被篡改。

## 许可（License）

**Creative Commons Attribution-ShareAlike 4.0 International (CC BY-SA 4.0)**

- 许可全文：https://creativecommons.org/licenses/by-sa/4.0/legalcode
- 人类可读摘要：https://creativecommons.org/licenses/by-sa/4.0/

## 修改说明（Changes）

- PDF 原件未修改，逐字节保留；
- `img/*.png` 由 PDF 用 `pdftoppm` 渲染为 2400px 位图；
- `overlay/*.png` 在渲染图上叠加了编号矩形框与序号；
- 工作台 HTML 内嵌了上述位图的 base64，并叠加了 SVG/HTML 标注框；
- 标注数据（JSONL）是在这些图纸上新增的注记，不是原图内容。

以上衍生作品同样按 **CC BY-SA 4.0** 分发（ShareAlike）。

## 不适用范围

本目录下的工具源码（`pilot_s76/*.py`、`*.cjs`）与文档（本文件、`README.md`、
`复核人指引.md`）不属于上述图纸作品，沿用仓库自身许可。

## 再分发要求

再分发上述图纸或其衍生图时，必须：

1. 保留本文件的署名、来源链接与许可说明；
2. 标明是否经过修改（如渲染、叠加框、裁剪）；
3. 以 CC BY-SA 4.0 或兼容许可分发衍生作品。

## 免责

图纸为第三方公开发布的生产资料，仅用于工程图解析能力的评测与标注流程验证，
不对其技术准确性、适用于任何具体工程用途作任何担保。
