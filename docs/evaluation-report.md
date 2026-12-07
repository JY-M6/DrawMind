# DrawMind 阶段效果核验报告（`dev` 校准 + 算法边界）

> **口径声明**：本报告严格区分「`dev` 开发校准集」「合成演练集」「离线文字层回放」与「独立真实测试」。A 侧已于 2026-12-01 在 [Issue #48](https://github.com/JY-M6/DrawMind/issues/48) 完成 10 张 `dev` 签发图的首轮实时华为云 OCR 试跑并给出 `38ac87a` 工具复跑基线；当前仍**没有来源隔离的独立 `test split` 真实测试集**，因此**独立测试集准确率按要求留空（未验证）**，所有 `dev` / 合成数字均不可充当独立测试成绩。

## 1. 样本来源、数量与版本

| 数据集 | 性质 / 用途 | 来源与许可 | 样本 / 条目 / 字段规模 | 分组与封存摘要 |
| --- | --- | --- | --- | --- |
| **System76 首批签发** | `real` · **`dev` 开发校准集**（同产品同模板，**不进 test split**） | System76 Thelio Mega R1 生产图纸（2020），`CC BY-SA 4.0`，双人复核签发（[签名记录](../data/incoming/truth/签名记录.json)） | **10** 张（2400×1755 PNG，固定于 [truth/img/](../data/incoming/truth/img/)）、**113** 条工程条目（`linear` 69 / `tolerance` 40 / `diameter` 3 / `thread` 1；`drawing_area` 73 / `technical_notes` 40）、**50** 个标题栏槽位（`present` 20 / `absent` 30） | 单一 `group`（`system76-thelio-mega-r1`）；`seal.json` SHA256 `e4f9f6aaf0f33cdb5317578c9aa390d6105f2bcfc6ed46f33a56fbe2bde2fba0` |
| **Cadsy 演练集** | `synthetic` · 工具链验证（见 [evaluation.md](evaluation.md)） | 合成 CAD 图纸（65 零件 × asme/iso） | **130** 样本、260 字段、1675 条目（仅跑通 oracle 链路，不算识别成绩） | `dev` 工具链演练 |
| **独立真实测试集** | `real` · **`test` 保留集** | 尚待收集来源隔离真实图纸（由 [Issue #48](https://github.com/JY-M6/DrawMind/issues/48) 跟踪） | **0** 张 | **未封存** |

- **测试代码与规则版本**：基于提交 `5b68ec4` + PR #42 收尾工具改动（`38ac87a` 及文档相对链接修正）；`rule_version = 2026.11-b0.8`、`schema_version = 2026.10-b0.1`（A 侧实时云试跑基于主线 `1b02809` + `38ac87a` 评分工具）。

## 2. 指标分母与结果总览（独立测试准确率留空）

| 评估维度 | 样本 / 来源口径 | 指标分母定义（见 [scoring.py](../services/scoring.py)） | 实测结果（代码真实运行） |
| --- | --- | --- | --- |
| **独立测试集准确率（`test split`）** | `test split`（来源隔离真实图 + 实时华为云 OCR） | `字段 5 项非 absent 槽位` / `工程条目总数` / `已定义校核条数` | **未验证（留空 / —）**：尚无与 System76 来源隔离的已签发真实 `test` 集 |
| **实时华为云 OCR 首轮试跑（`dev`，A 侧同步于 [Issue #48](https://github.com/JY-M6/DrawMind/issues/48)）** | `dev` 10 张原版签发底图 · `1b02809` 本机实时云调用 + `38ac87a` 评分 | 字段分母 = **20 在场**（排除 30 `absent`）；条目分母 = **113**（含 `unit` 严格检查）；`n=10` 耗时 | **10/10 HTTP 200**（无重试，共 918 个 OCR 多边形），端到端耗时中位 **2.2336s**、P95 **2.6057s**；字段 **TP=10 / FP=0 / FN=10（F1=0.6667）**；334 条工程预测均有框但 `unit` 为空，严格评分 **TP=0 / FP=334 / FN=113（F1=0）**（待接收 A 侧去敏复现包后在后续 PR 补单位提取修复并保留对照） |
| **规则覆盖体检**（[parser_gap_report.py](../tools/parser_gap_report.py)） | `dev` 10 图真值 `raw_text`（绕过 OCR 与区域） | 分母 = **113 条真值原文**（`--allow-bare-number`） | 原文命中 **65/113 (57.52%)**；拆分覆盖 **7/113 (6.19%)**；原文不一致 **21/113 (18.58%)**；未解析 **20/113 (17.70%)**；类型族不一致 **20/113 (17.70%)**。按类型：`diameter` 3/3、`linear` 62/69、`thread` 0/1、`tolerance` 0/40 |
| **分区域规则表现**（按真值 `region`） | `dev` 113 条真值输入 `parse_engineering_items` | 视图区 **73** 条（`allow_bare_number=True`）；技术要求区 **40** 条 | `drawing_area`：65 exact / 7 拆分 / 1 diff / 0 unparsed；`technical_notes`：0 exact / 20 diff / 20 unparsed |
| **文字层草案回放 · 严格结构化评分**（`mode="replay"`，**非云 OCR**） | `screen/batch/drafts/*.jsonl`（109 草案块 → 89 解析条目）对照 `seal.json` | 工程条目分母 = **113**（要求 `unit` 非空且匹配 `mm/deg`）；字段分母 = **20 在场**（30 `absent` 排除，若有误报计入 FP） | **工程条目 TP=0 / FP=89 / FN=113（F1=0.0000）**；定位记不适用。原因：`parse_engineering_items` 产出 `unit=null`，且 [extractor.py](../services/extractor.py) 未从标题栏继承默认单位 `MM/deg`，与上行真实云试跑暴露一致 |
| **文字层草案回放 · 去空 `unit` 键诊断消融**（`mode="replay"`，仅定位排查） | 同上预测移除 `unit=null` 键（`box` 来自 PDF 文字层） | 工程条目分母 = **113**；定位分母 = **63 个已匹配 TP 且双方带 `box`** | 条目微平均 **TP=63 / FP=26 / FN=50（P=0.7079, R=0.5575, F1=0.6238）**，宏平均 **0.3225**（视图区 F1=0.8873，技术要求区 F1=0）；**定位 IoU≥0.5 = 63/63 (1.0)**（标题栏草案字段 `20/20` 来自 PDF 文字层预设，不代表 OCR 字段准确率） |

## 3. 原图可对照的真实失败案例（均有签发原图、归一化框与真实输出）

| 案例类别 | 原图与真实坐标（`normalized` `[l,t,r,b]`） | 真值标注 | 当前代码 / 草案实际输出与根因 |
| --- | --- | --- | --- |
| **1. 默认单位未继承** | [MGAALU-001001.png](../data/incoming/truth/img/MGAALU-001001.png) `[0.290, 0.150, 0.312, 0.169]` | `linear` `174`，`value=174, unit="mm"` | `parse_engineering_items(['174'])` 输出 `unit=None`；标题栏 `TOLERANCES ...: MM` 未传播到视图条目，导致全部条目在严格评分下判不兼容（已获 Issue #48 真实云 334 条预测复现印证） |
| **2. 通用公差表 4 行**（共 40 条） | [MGAALU-001001.png](../data/incoming/truth/img/MGAALU-001001.png) `[0.487, 0.899, 0.567, 0.968]`（`technical_notes`） | `X ±1.0` / `.X ±.50` / `.XX ±.15` (`mm`)、`ANGLE ±2.0` (`deg`)，均为 `tolerance` | `X ±1.0` 和 `ANGLE ±2.0` 被错解析为 `linear` `1.0`/`2.0`（20 条错族+改原文）；前导小数点写法 `.X ±.50` 与 `.XX ±.15` 直接漏解析（20 条 `unparsed`） |
| **3. 紧凑对称公差截断** | [MGAALU-002001.png](../data/incoming/truth/img/MGAALU-002001.png) `[0.69093, 0.70904, 0.72111, 0.72804]` | `linear` `1.6 ±.8`，`tolerance={upper: 0.8, lower: -0.8}` | `parse_engineering_items` 只抽出 `[('linear', '1.6', 1.6, None)]`，忽略无前导零后缀 `±.8` |
| **4. 复合螺纹引线与前缀数量拆分 / 文字层漏合** | [MGAALU-026001.png](../data/incoming/truth/img/MGAALU-026001.png) `[0.63417, 0.27123, 0.80375, 0.28889]` 等 | `thread` `9X M3-0.5 TAPPED HOLE ↧7.0`；`diameter` `2X Ø9.0 ↧1.0` / `2X Ø3.6 THRU`；`linear` `3X 179.0` 等 6 条 | 真值原文喂解析器拆成 `['9X M3','0.5','7.0']` 及 `['3','179.0']`；PDF 文字层草案更把复合引线拆成孤立 `7.0`/`1.0`/`9.0` 并遗漏 `2X Ø3.6 THRU` 等旋转文字 |
| **5. 折弯表 ID 干扰**（边界说明） | [MGAALU-018004.png](../data/incoming/truth/img/MGAALU-018004.png) | 11 个 Bend Table ID 已迁出到 `extra_observations` | 无引线上下文时，裸数字 `1`–`5` 在 `allow_bare_number=True` 下极易与尺寸混淆 |

## 4. 一键可复现核验命令

```bash
# 1. 校验 10 张原版签发底图、10 份 JSONL 字节哈希、dev 口径与 gate 10/10
python data/incoming/pilot_s76/package_signed_truth.py --verify
# 2. 转换签发真值、生成并校验 dev seal.json（输出位于 gitignored 的 核验记录/）
python tools/signed_truth_to_seal.py --truth-dir data/incoming/truth --out 核验记录/eval_dev/dataset.jsonl
python tools/seal_dataset.py build --root data/incoming/truth --dataset 核验记录/eval_dev/dataset.jsonl --name s76-batch1-dev --out 核验记录/eval_dev/seal.json
python tools/seal_dataset.py verify --root data/incoming/truth --seal 核验记录/eval_dev/seal.json
# 3. 复现 113 条规则覆盖诊断报告
python tools/parser_gap_report.py --dataset 核验记录/eval_dev/dataset.jsonl --allow-bare-number --out 核验记录/eval_dev/parser-gaps.json --markdown
```
