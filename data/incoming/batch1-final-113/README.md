# 第一批 113 条定稿候选（B 侧确认）

2026-11-18 由 B 侧定稿。这是 A/C 两边**共用的同一版**，复核、校准、导出都以本目录为准。

## 与 125 / PR #46 的关系

| 版本 | 条目 | 说明 |
| --- | ---: | --- |
| 旧工作台预载（`pilot_s76` 人工导出） | 125 | 保留作追溯，不再作为复核清单 |
| PR #46 候选（`632c37c`） | 113 | 本目录的来源 |
| **本目录** | **113** | 在 PR #46 候选基础上统一单位、修正底图元数据与 notes |

三处差异（相对 125）：

1. **018004 / 019002 / 023001 共 11 个折弯位置编号**转 `extra_observations`。它们对应各图 Bend Table 的 ID（1–4 / 1–2 / 1–5），图上只有引线指向折弯线、没有尺寸界线与双箭头，不是线性尺寸；125 版把它们记成 `type=linear, unit=mm` 是错的。
2. **026001 的 `2X Ø9.0 ↧1.0`** 是同一条引线注释的孔径与深度，合为一条；`2X Ø3.6 THRU`、`9X M3-0.5 TAPPED HOLE ↧7.0` 按完整原文各记一条。
3. **002001 的 `1.6 ±.8`** 补齐上下偏差 `+0.8 / −0.8`。

## 单位规则

图纸标题栏为 `TOLERANCES UNLESS OTHERWISE SPECIFIED: MM`，右下角单位框也是 `MM`。因此：

- 线性尺寸、直径、螺纹、线性公差 → `unit = "mm"`（103 条）
- `ANGLE ±2.0` 角度公差 → `unit = "deg"`（10 条，每图 1 条）

`.X ±.50` / `.XX ±.15` 是小数位精度规则，不是英寸，单位仍是 `mm`。

## MGAALU-026001 的框选口径

- 框覆盖**整条引线注释的完整文字范围**，包括 `2X` / `Ø` / `THRU` / `↧深度`；不是只框数值。
- 斜向注释用最小外接矩形，允许少量相邻笔画进入，但复核人必须在工作台里拖到**只覆盖本条注释**，不得盖住相邻标注的主体笔画。
- 修订后仍标 `box_precision = "coarse"`，需人工校准；`gate` 会按 coarse 拦下。

## 框精度与留痕（2026-11-19 明确）

`box_precision = "manual"` 表示**本人目视确认过这个框**，不要求一定拖动过；坐标未变也可以标 `manual`。
但 `calibration` 必须如实写明 `by`（本人）、`action`、`recorded_by`（由助手/脚本整理时必须写）、
`coordinates_changed`；目视发现框带入相邻笔画时必须真的拖动并在 `box_adjustments` 留痕。
没看过的条目不准标 `manual`，也不准代签。

## 状态：草案（本目录）／真值已签发（`../truth/`）

本目录 10 份仍是 `annotation_source = human_draft`、`annotator = teammateB`、`review_status = unreviewed`、`reviewers = []`、`label_version = 0`，且 **113 条 `box_precision = "coarse"`**——它是 A/C 共用的**未校准定稿**，本身不是真值。

2026-11-22 已按复核人导出的校准稿签发到 `data/incoming/truth/`：

- 签发输入：A 侧校准导出 `s76-*_A校准草案.jsonl`（113 条 `manual`，`calibration.by = JY-M6`，`recorded_by = Codex`）；内容与本目录逐条一致，只多框精度与校准留痕。
- 交叉证据：C 侧包 `92fb5b27…` 与 A 包 `bec435ed…` 的 113 条条目、框坐标、`manual` 精度逐条一致。
- 复核人：`JY-M6` + `nirvana894466`；标注者 `teammateB` 未参与复核。
- 结果：10 份 `approved`、`label_version = 1`、`promoted_from = human_draft`，`gate` 10/10 通过；明细见 `../truth/签名记录.json`，原版签发底图固定保存在 `../truth/img/` 并配有 `../truth/SHA256SUMS.txt` 与 `package_signed_truth.py` 打包脚本。因全批来自同一产品模板（同源 `group`），**首批已签发真值仅用于 `dev` 开发校准，不进 `test` split**。

**直接对本目录执行 `--src` 签发会被闸门拒绝（coarse）**，这是设计：必须先用复核人导出的校准稿。

结构检查与真值闸门（对本目录）：

```bash
python tools/annotation_draft.py check --draft data/incoming/batch1-final-113/MGAALU-001001_标注草案.jsonl
python tools/annotation_draft.py gate  --draft data/incoming/batch1-final-113/MGAALU-001001_标注草案.jsonl   # 预期退出 2（coarse）
```

## 复核与签发

1. 复核人本人按 `data/incoming/screen/batch/img/*.png` 原图逐条核对（**不用 AI / OCR / 文字层代查**），并在 Issue #43 登记「本人逐图复核 N/10」。
2. 复核人从工作台导出校准稿（`box_precision = manual` + `calibration` 留痕），再对该目录签发：

```bash
python data/incoming/pilot_s76/promote_batch.py \
  --src <复核人校准导出目录> \
  --scope-file data/incoming/review_scope_batch1.json \
  --reviewer 复核人甲 --reviewer 复核人乙
# 先看预览是否恰好 10 份，再追加 --commit
```
