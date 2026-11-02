# 数据集评估与使用边界

记录日期：2026年10月29日。维护人 B。本页只记录**已核实**的外部数据源、许可与实际使用方式，
不把外部数据或合成数据的成绩当成本项目的真实识别成绩。

## 结论先行

- 没有找到“拿来即可评测机械零件图字段”的公开标注集：要么是合成生成，要么是真实图但无结构化标注。
- 本项目当前的**真实**评测数据仍以自绘/教学授权图纸为主，外部数据只作补充。
- 合成数据（Cadsy）只用于开发联调与评分流程演练，报告时必须标 `synthetic`。

## 已评估的数据源

| 数据源 | 规模与内容 | 许可 | 结论 |
| --- | --- | --- | --- |
| [MechAtlas](https://huggingface.co/datasets/XUXU666/MechAtlas) | 49,662 组真实机械工程图（PDF + PNG + STEP + CadQuery），54.3 GB | CC BY 4.0，**门控需申请审批** | 可作真实图纸来源，但**无独立标注文件**，必须自建标注 |
| [Cadsy CAD Technical Drawings](https://huggingface.co/datasets/cadsy/cad-technical-drawings) | 65 个零件 → 130 张图（ASME/ISO 各一），8 类标注 + 归一化框 | Apache-2.0（上游 Zero-to-CAD-100k 需同时遵守） | 作**合成开发/回归**，不参与真实成绩 |
| Ultralytics 工程图 OBB（用户 `komodo-pelican`） | 5 个数据集，train 755 / val 163，类别含尺寸、公差、螺纹、GD&T | **未提供许可**，来源为多数据集合并 | 不采用，授权链不可追溯 |
| TROCR engineering drawing dataset（Zenodo 10.5281/zenodo.17954161） | 合成 OCR 训练图 | 未核实 | 对本项目规则解析帮助有限 |
| [Enginuity](https://arxiv.org/abs/2601.13299) | 2056 个“图表-零件表”配对，源自维修手册 | CC BY 4.0 | 不是机械零件图，不适用 |
| 专利技术图目标检测（GitHub `gabrielemarino-gm`） | 120 张专利图 | 仓库未明示 | 风格差异大，仅参考 |
| NIST CAD + PMI | 3D STEP + PMI | 公开 | 非 2D 图纸，不适用 |

## Cadsy 的使用方式

### 下载与转换

```powershell
.\.venv\Scripts\python.exe examples\cadsy_to_truth.py --download
.\.venv\Scripts\python.exe examples\cadsy_to_truth.py --convert
```

- 数据落在 `data/cadsy/`，该目录已被 `data/.gitignore` 忽略，**不进入仓库**。
- 真值输出 `data/cadsy/annotations.jsonl`，每行一个样本，字段口径：

| 键 | 说明 |
| --- | --- |
| `sample_id` | `part_XXXX_asme` / `part_XXXX_iso` |
| `synthetic` / `license` | 固定 `true` / `Apache-2.0`，用于报告标注 |
| `box_space` | `normalized`（0–1），不是像素 |
| `fields` | 仅能可靠配对的标题栏字段：`title`、`scale` |
| `engineering_items` | 尺寸与引注原文 + 粗分类提示 + 框 |
| `unsupported` | 形位公差框、基准、投影符号，当前不解析 |

### 接入封存（T14）

```text
python tools/cadsy_to_seal.py --truth data/cadsy/annotations.jsonl \
    --root data/cadsy --out data/cadsy/dataset.jsonl
```

- 只改口径（`fields` 字典→列表、`development`→`dev`、补 `group`），字段值、`raw_text`、`box` 原样保留。
- 缺图片、缺条目、缺 `license/source/synthetic` 都会计数并默认退出码 `2`、不写文件；
  不替输入编造许可或来源。
- `--allow-partial` 才写 `status=incomplete` 的 `dataset.manifest.json`，并列出全部跳过样本与条目。
- 封存时还会核对声明的图片宽高与真实文件，不一致直接拒绝。
- 封存会计算 24×24 指纹（标准化灰度余弦）：缩放、JPEG 重压、调亮度、10%/15% 裁切、
  整页 90° 旋转后的变体若落在不同 `group`，直接拒绝（相似度 ≥ 0.95）。Cadsy 的 asme/iso 已按
  零件同组，130 张可正常封存；实测不同零件之间最高 0.903，低于阈值。人工确认「不是同一张图」
  时用 `distinct_from` 豁免，决定写进封存件。
- 带证据框的手机图若 EXIF Orientation 不为 1，封存拒绝：框按显示方向还是原始像素画无法判定。

### 数据完整性与失败口径（2026-11-01 修订）

下载中断或目录不完整时，过去会**静默**跳过缺文件的样本，`samples=0` 也正常返回，
而且输出文件在检查之前就被 `"w"` 模式截断。现在改为：

| 情况 | 行为 |
| --- | --- |
| metadata 不存在 / 为空 / 有坏 JSON | 退出码 `2`，不写任何文件，提示先 `--download` |
| 任一目标样本缺 labels 或 image、文件为 0 字节、标注 JSON 不可读 | 退出码 `2`，stderr 列出样本与原因，**既有真值保持原样** |
| 加 `--allow-partial` | 照常生成，manifest 标 `status=incomplete` 并列出完整跳过清单 |

- 写出采用临时文件 + `os.replace`：全部样本写完才替换目标文件，中途失败不留半份真值。
- 每次成功转换同时写 `annotations.manifest.json`：`status`、`samples`、`fields`、`items`、
  `unsupported`、`skipped_count`、`skipped[]`（含 `sample_id`、`reason`、`labels`、`image`）。
  评测取分母前先读 manifest，`status != ok` 的结果只能演练流程。
- 只检查文件存在与可解析，不校验图形内容；图片是否真是图纸不在本脚本职责内。

### 实际覆盖（130 个样本）

- 字段：`title`、`scale` 各 130 个，全部来自标题栏单元格配对；**没有材料、图号、零件号真值**，
  因为 Cadsy 的标题栏这些单元格是空的或占位内容（`Synthetic data`、`cadsy.se`）。
- 条目：1,675 条尺寸/引注，可验证符号定位与条目切分，不能验证公差语义。
- 不支持：4,140 条形位公差/基准/投影标注，已单独记录，不混入分母。

### 已知限制

1. 标题栏是模板化占位内容，`title` 的“真值”是 `Synthetic data`，只适合验证**位置与关联**，
   不适合验证业务字段的真实取值。
2. 归一化坐标与真实 OCR 输出（原图像素）不同，评测前需按图像尺寸换算。
3. 合成图的字体、线型、符号密度与真实扫描图差距大，规则阈值不能只在它上面调。
4. 许可要求署名，比赛材料引用时必须写明来源与 `synthetic` 性质。

## 数据纪律

- 外部数据、合成数据、自建真实数据三类分开登记，报告不得混算。
- 任何外部标注都不得冒充“团队自建真值”；自建真值仍需三人交叉复核。
- 下载的数据与生成的 `annotations.jsonl` 不提交仓库；只提交转换脚本与说明。
- 使用 CC BY 4.0 / Apache-2.0 数据时保留署名与许可声明。

## 下一步

1. 申请 MechAtlas 门控，拿到后先取 20 张做真实开发集，并按[标注规范](annotation.md)三人首标。
2. 用 Cadsy 的 130 张合成图验证标题栏区域定位与条目切分，结果标 `synthetic`。
3. 自绘/教学授权仍是主线，外部数据只补足版式与符号覆盖。
