# 字段与解析契约

状态：草案，未冻结。`schema_version` 为 `2026.10-b0.1`（结果结构未变）；`rule_version` 为 `2026.12-b0.22`（T09 增加螺纹/粗糙度/配合/对称公差与 gdt_unparsed，再补 Rmax/Rmr 范围与旋合长度 S/N/L、⌀ 归一、原文尾缀保留与视图区裸数字尺寸、梯形螺纹 Tr、分布标记数值、形位公差帧排除与角度单位符号，再补 ISO 小数逗号与 X 数量前缀，再补 X 乘号与锥角数值保留、数量前缀紧贴主体 `3xR5` 与 `X` 两侧带空格乘号、`2026.12-b0.9` 标题栏/默认单位传播与日期/边框/辅助表格假阳性过滤；`2026.12-b0.10` 补裸线性数量前缀 `3X 179.0`、`M3-0.5` 连字符螺距、省前导零公差 `±.8`、已定位标题栏上方的视图放行及 `0`/`000`/`system76` 标识符数字拦截；`2026.12-b0.11` 再补标题栏单位值并列写法 `UNITS: MM / INCH`、`UNITS: INCH / MM` 的冲突识别，两种顺序都保持默认单位未知，并修正 `UNITS IN MM/INCH` 里介词 `IN` 被读成英寸的问题）。
本文件由 B 维护字段口径、来源约定和校核规则，A 在 T04 会签接口样例，C 会签展示与证据消费。
开发与审核按[当前路线图](../roadmap.md)执行，评测口径仍需冻结。

`2026.12-b0.20` 增加分框偏差和竖排尺寸复核、浅灰线图对比度恢复。`2026.12-b0.21` 支持可选的粘连数字模型复核。`2026.12-b0.22` 补充多行孔注、倒角、角度和公差框判别。接口字段不变。

`2026.12-b0.19` 核对孔标注及材料栏，整页本地低置信工程条目同步标为待复核。

`2026.12-b0.18` 在本地整页模式复核尺寸线旁小字、竖排残字和有界线的粘连数字，字段结构保持不变。

`2026.12-b0.17` 支持行首 `Dimensions are in mm.` 声明和 `THRU ALL` 尾缀。未标标签的名称仅作为待核候选。

`2026.12-b0.16` 保留字段结构。西语会签行与图号定位的标题栏使用 `method=signature_row+plan`。双层偏差的 `local-stack-序号` 证据关联上下两块，仍使用 `deviation` 和 `needs_review`。材料冲突继续按 `field_conflict` 并列呈现。

`2026.12-b0.15` 保留上述结构。单边偏差示例 `8 H9 +0,036` 对应 `{"kind":"upper_only","upper":0.036,"lower":null,"raw_text":"+0,036"}`。只有下偏差时用 `lower_only`，上偏差留空。由相邻单元格提供的字段候选和本地补识条目保留来源块并标为 `needs_review`。转向、局部拆分和同值复读均使用原图像素。多块来源仍绑定同一条目，见[证据编号与限制](../local-ocr.md#本机整页的复核与限制)。

`2026.12-b0.14` 支持按真实文字高度查找标题栏下方值，并区分局部放大图的比例。只在有单位声明时传播长度单位，带度号的角度记录为 `deg`。分行孔标注须有几何证据且双向唯一，合并后的条目同时引用复识框和原始块。无原始检测框的小数补识仅用于 `local` 模式，证据编号为 `local-page-序号`。这些条目均标记 `needs_review`，原始文本和模型输出单独保留。

## 解析入口

```python
from services.extractor import parse_document
from services.validator import validate_result

result = parse_document(blocks, filename="drawing.png", image_meta=None, config=None)
issues = validate_result(result, {"low_confidence_threshold": 0.9})
```

- `blocks`：标准 OCR 块，至少包含 `text`、`left`、`top`；建议带 `width`、`height`、`confidence`、`block_id`。
  缺少 `block_id` 时按 `b{序号:03d}` 生成（`b001` 起），与前端 `adaptDocument` 的兜底规则和 T04 样例一致；
  A 在 T05 产出真实 `block_id` 后自动优先使用，B 不再生成临时 ID。
- `image_meta`：原图元数据（宽高、变换参数等），原样写入结果，B 不解释。
- B 不处理 HTTP、文件保存、密钥、任务状态；A 负责调用与持久化。
- 旧键全部保留（`title`、`part_numbers`、`dimensions`、`materials`、`remarks`、`rows` 等），现有页面与 Excel 不需要同步改动即可运行。

## 结果结构

| 键 | 说明 |
| --- | --- |
| `schema_version` / `rule_version` | 结构版本与规则版本；规则或阈值调整必须升级 `rule_version`，结构变化才动 `schema_version` |
| `fields` | 基础字段列表，含类型、值、原文、来源块、置信度、来源方式、复核状态 |
| `engineering_items` | 工程条目列表，含类型、原文、数量、数值、公差、`tolerance_grade`（IT 等级）、螺纹、配合代号、单位、来源 |
| `issues` | 校核问题列表，规则 ID 见下文 |
| `completeness` | 适用必要字段、已识别字段、分子分母与比值 |
| `regions` | 版面区域：`title_block` / `technical_notes` / `drawing_area`，含 bbox、block_ids、定位方法 |
| `tolerance_pairs` | 跨块公差配对记录：`pairs`、`unpaired`、`conflicts`、`dangling_item_ids` |
| `dimensions` / `materials` / `part_numbers` | 兼容旧消费方的扁平视图，不再作为评测口径 |

## 基础字段

| 类型 | 中文 | 取值规则 | 空值 |
| --- | --- | --- | --- |
| `drawing_number` | 图号 | 图号/图纸编号标签后的编号，保留原字符 | 缺失即为空，不填文件名 |
| `part_number` | 零件号 | 零件号/件号标签后的编号，与图号分开保存 | 可为空 |
| `title` | 名称 | 图纸名称/标题标签后的文本 | 缺失时扁平键 `title` 退化为文件名，但 `fields` 不记录，校核报缺失 |
| `material` | 材料 | 材料/材质标签后的牌号，可带状态说明 | 缺失即为空 |
| `scale` | 比例 | `数字:数字` 形式 | 缺失即为空 |

字段对象：

```json
{
  "field_id": "F03",
  "type": "material",
  "type_label": "材料",
  "value": "45钢",
  "raw_text": "材料 45钢",
  "source_block_ids": ["b023", "b024"],
  "ocr_confidence": 0.98,
  "value_origin": "ocr_adjacent_block",
  "review_status": "needs_review",
  "region_id": "R2"
}
```

- `region_id` 指向 `regions[]`；字段与条目都带，用于区域级校核和评测分层。
- 标题栏内同排唯一值的分块关联视为可确定关联（`review_status=unreviewed`）；
  其它区域的分块关联仍为 `needs_review`。

- `type_label` 是中文展示名（图号、零件号、名称、材料、比例），页面直接消费，不在前端二次映射。
- `value_origin`：`ocr`（同块命中）、`ocr_adjacent_block`（标签与值分块，同行右侧或下一行同列）、
  `ocr_adjacent_line`（预留，当前实现不再使用）。
- 分块关联一律 `needs_review`：几何邻近不等于确定归属，必须由人工或后续区域分析确认。
- 无法绑定来源时 `source_block_ids` 为空数组，`review_status` 必须为 `needs_review`，禁止伪造 ID。
- 同类型同值多次出现时合并来源块，取最低置信度；同类型不同值保留为多个候选，由校核报冲突，禁止静默选取。

## 工程条目

```json
{
  "item_id": "E01",
  "type": "diameter",
  "raw_text": "4-Ø10",
  "raw_line": "尺寸：4-Φ10",
  "line_index": 3,
  "quantity": 4,
  "value": 10.0,
  "value_text": "10",
  "extra_values": [],
  "unit": null,
  "tolerance": null,
  "incomplete_tail": false,
  "thread": null,
  "fit_code": null,
  "source_block_ids": ["b006"],
  "ocr_confidence": 0.97,
  "value_origin": "ocr",
  "review_status": "unreviewed",
  "region_id": "R1"
}
```

| 类型 | 中文 | 示例原文 | 结构化结果 |
| --- | --- | --- | --- |
| `tolerance` | 未注公差表行 | `.XX ±.15` | value=0.15，保留原精度标签与偏差，独立待复核，不计入 dimensions |
| `linear` | 线性尺寸 | `120±0.05 mm` | value=120，tolerance 对称 ±0.05，unit=mm |
| `diameter` | 直径 | `4-Φ10`、`Ø32×120` | quantity=4，value=10；`Ø32×120` 记 value=32、extra_values=[120] |
| `radius` | 半径 | `R5` | value=5 |
| `angle` | 角度 | `30°` | value=30 |
| `thread` | 螺纹 | `M8×1.25-6H` | thread={nominal_diameter:8, pitch:1.25, tolerance_class:"6H", hand:null, engagement:null} |
| `thread`（带旋合长度） | 螺纹 | `M10-6H-S` | thread={nominal_diameter:10, pitch:null, tolerance_class:"6H", hand:null, engagement:"S"} |
| `thread`（管螺纹） | 管螺纹 | `G1/2` | thread={series:"G", size:"1/2", tolerance_class:null, kind:"pipe"} |
| `thread`（统一英制） | 带 UNC 或 UNF 的螺纹 | `10-32 UNF Thread` | thread={series:"UNF", size:"10-32"}，value 为空，不推算公称直径或螺距 |
| `thread`（梯形螺纹） | 梯形螺纹 | `Tr16×4` | thread={nominal_diameter:16, pitch:4, series:"TR", kind:"trapezoidal"} |
| `roughness` | 粗糙度 | `Ra3.2` | value=3.2，roughness={kind:"ra"} |
| `chamfer` | 倒角 | `C2` | value=2 |

> `region_id` 是运行时区域编号（由 `regions[]` 生成），不是真值标注。
> 封存真值的条目可选带 **`region`** 语义标签（`title_block` / `technical_notes` /
> `drawing_area`），供区域级评测分桶；不写就进「未标注」，不从 `region_id` 或坐标反推。

### 公差

| 写法 | kind | upper | lower |
| --- | --- | --- | --- |
| `120±0.05` | `symmetric` | 0.05 | -0.05 |
| `Φ50 +0.02/-0.01` | `deviation` | 0.02 | -0.01 |
| `Φ50 -0.01/+0.02` | `deviation` | -0.01 | 0.02，同时报 `value_suspected` |

- 公差符号后缺值时保留残缺原文并报 `incomplete_expression`，不补猜数值。
- `2026.12-b0.12` 新增有表头的一般公差行。角度行单位为 deg，长度行只沿用明确声明的单位。表格未唯一匹配时在 `tolerance_pairs.unpaired` 标记 `ambiguous_table_row`。复识证据使用 `local-原块ID-序号`，原云块仍然存在，见[复识说明](../local-ocr.md)。
- 公差在 `raw_text` 中完整保留，`raw_text` 是评测与证据展示的基准。

### 跨块公差

尺寸与偏差分处两块时（例如 `Ø50` 与 `+0.02`、`-0.01` 各自成块），只有同时满足以下条件才配对：

1. 公差块只含公差，不含尺寸主体；
2. 同一区域，且满足「同行横向间隙 ≤200px」或「下一行 ≤50px、同列 ≤120px」；
3. 候选唯一，且与次优候选的分差 ≥40px（否则记 `ambiguous`）。

配对后 `tolerance.relation=cross_block`，`source_block_ids` 包含两块以上，`review_status=needs_review`，
`raw_text` 追加公差原文；公差块自身误生成的 `linear` 条目会被移除，不重复计入 `dimensions`。
已有公差时不再覆盖，报 `tolerance_conflict`；无法配对报 `tolerance_unpaired`。
所有距离阈值均为暂定值，未用验证集标定。

### 版面区域

| 区域 | 定位方式 | 说明 |
| --- | --- | --- |
| `title_block` | 右下角先验（x≥0.45W、y≥0.60H）+ 至少 2 组标题栏标签；标签与值可同块，同排按纵向中心线判定 | 只收同排标签与值，不跨行扩展 |
| `technical_notes` | `技术要求/技术条件/说明` 关键词锚点 + 行距 ≤60px、左列 ≤120px 的连续块 | 遇标题栏标签行停止，避免吞并 |
| `drawing_area` | 其余有坐标的块 | 属于兜底分区 |

每个区域带 `region_id`、`type`、`name`（`标题栏` / `技术要求区` / `视图区`，供页面直接渲染）、
`bbox`、`block_ids`、`method`、`confidence`。`region_meta.coordinate_space` 与
`task.coordinate_space` 必须同值：真实上传为 `original_pixels`，演示占位坐标为
`demo_placeholder`（此时不划分区域、不做跨块公差配对）。

**判定依据（`result.region_meta`）**

| 字段 | 取值 | 说明 |
| --- | --- | --- |
| `basis` | `image_canvas` / `keyword_only` / `not_applicable` | 只有 `image_canvas` 表示拿到了上传图真实宽高 |
| `degraded` | 布尔 | 为真时区域结果不能作为复核依据 |
| `degraded_reason` | 字符串或 `null` | 退化原因 |
| `image_width` / `image_height` | 数值或 `null` | 判定所用的画布尺寸 |

- 右下角先验依赖原图比例，**没有真实宽高时不做**（`basis=keyword_only`）。禁止用 OCR
  文本包围盒冒充原图边界：文字只覆盖有内容的部分，会让区域随识别范围漂移。
- 演示模式的坐标是占位值、不对应上传图（`basis=not_applicable`），此时不划分区域，
  `regions` 为空、`blocks[].region_id` 为 `null`，页面显示“—”。
- 冻结口径：`result.region_meta.basis != "image_canvas"` 时，字段与条目的 `region_id`
  只用于展示，不得计入区域级校核或评测分层。

坐标全为 0（例如被清零的越界块）不参与区域判定；完全没有坐标时 `regions` 为空，
字段扫描退化为块内与邻近块关联。区域只做“信息分区”，不承诺恢复几何拓扑。
`blocks[].region_id` 与 `fields[]` / `engineering_items[]` 的 `region_id` 同源，供检查器按块显示所属区域。

### 配合代号与单位

- 配合代号只接受常见公差带字母，且排除 `M`（螺纹）、`R`（粗糙度）、`C`（倒角）开头；
  未接入标准公差表时不推算偏差，`fit_code` 仅保留代号原文。
- `unit` 仅在原文出现 `mm` 时填写，否则为 `null`；禁止给全部数值默认加 `mm`，也禁止用比例换算真实尺寸。
- `Ø`、`Φ`、`φ`、`∅`、`ø`、`⌀` 统一为 `Ø`（`⌀` 是 U+2300 DIAMETER SIGN，CAD 图纸常用）；数字间 `x`、`X`、`*` 统一为 `×`；全角转半角。原文另存于 `raw_text` / `raw_line`。

## 校核规则

| rule_id | 触发条件 | 严重度 | 建议动作 |
| --- | --- | --- | --- |
| `required_field_missing` | 图号、名称、材料任一缺失 | needs_review | 对照原图补录或确认不适用 |
| `part_number_absent` | 未识别到零件号 | info | 如有则补录，图号与零件号分开保存 |
| `low_confidence` | 来源块置信度低于阈值（暂定 0.9，未标定） | needs_review | 复核该字段，不直接采用 |
| `confidence_missing` | 响应未提供置信度 | needs_review | 显示“未提供”，不填默认高分 |
| `field_conflict` | 同类型多个不同候选值 | needs_review | 并列来源，人工确认 |
| `material_misclassified` | 材料值同时出现在零件号候选 | needs_review | 按区域与标签确认归属 |
| `incomplete_expression` | 公差或分隔符后缺少数值 | needs_review | 对照原文，禁止补猜 |
| `value_suspected` | 上偏差小于下偏差；名称含工程符号 | needs_review | 标记疑点，不判定设计错误 |
| `evidence_missing` | 有值但无法绑定 OCR 块 | needs_review | 保持待复核，不呈现为确定结论 |
| `thread_pitch_suspected` | 螺距非正数；或大于同直径粗牙螺距（仅 GB/T 193 表内 M1—M64） | needs_review | 核对直径/螺距是否误读，不判断螺纹选型 |
| `thread_class_suspected` | 螺纹公差带等级不在 3—9，位置代号不在 H/G/F/E、h/g/f/e/d，或旋合长度代号不是 S/N/L、有 S/N/L 却缺公差带（等级/位置代号词表**仅 M 系列**；Tr、管螺纹不套用，只保留写法完整性检查） | needs_review | 核对等级数字与字母，不按常用值改写 |
| `roughness_out_of_range` | Ra 不在 (0,100] µm，Rz 不在 (0,1600] µm，Rmax 不在 (0,1600] µm，Rmr 不在 (0,100] % | needs_review | 核对数值与小数点 |
| `roughness_not_preferred` | Ra 不在 GB/T 1031 优先数系 | info | 提示可能为设计指定的非优先值，不判错 |
| `fit_code_invalid` | 配合代号位置代号不在 GB/T 1800.1 基本偏差集合，或等级超出 IT01—IT18 | needs_review | 核对代号，I/L/O/Q/W 在标准中不使用 |
| `tolerance_zero` | 对称公差为 `±0` | needs_review | 确认漏识别或分隔符误识 |
| `gdt_unparsed` | 原文含形位公差/基准符号（⌖ ⏥ ⌓ ⌔ ⟂ ∥ ⌭ ◎ ∠） | info | 本项未解析，需人工核对，不计入已校核范围 |
| `tolerance_unpaired` | 公差块无唯一尺寸候选 | needs_review | 人工确认归属，禁止自动配对 |
| `tolerance_conflict` | 尺寸已有公差又出现新公差块 | needs_review | 并列候选，人工确认 |

- 严重度取值：`failed`（处理失败）、`needs_review`（需人工复核）、`info`（一般提示）。
- 只有已实现规则参与判定；“无 issues” 只表示这些规则未发现问题，不代表图纸满足全部标准或设计正确。
- 普通不带局部公差、也未声明一般公差的尺寸不得批量报错；当前不发此类提示。
- 螺纹/粗糙度/配合规则的判定表是**常用子集**（`services/standards.py`），只校验标注写法能否成立：
  不推算标准公差数值、不判断配合性质与粗糙度要求是否合理；表中缺项（如 M64 以上螺纹）一律不触发。

## 完整度

`已识别的适用必要字段数 ÷ 适用必要字段总数`，必要字段为图号、名称、材料。
`completeness.denominator` 固定为 3 时必须同时展示分母，不设最低分或强制上限。
OCR 置信度是服务分数，不是系统准确率，不能与完整度混用。

## 支持边界（当前未实现）

1. 跨块公差：仅支持同区域、唯一近距离候选；候选不唯一、跨区域或距离过远时不配对，交人工确认。
2. 形位公差、基准符号、尺寸线几何关系、孔轴属性推断：只保留可读原文，不做完整性承诺。
3. 独立裸数字（无尺寸标签、无 ±/×/° 上下文）：不提取，避免把图号、比例、日期当尺寸。
4. 区域划分：已支持右下标题栏与关键词技术要求的启发式定位；标题栏不在右下、或没有关键词的
   非标准版式会退化，需要 C 的 T11 手工指定区域。
5. 技术要求句子级拆解、自然语言辅助：未实现，`remarks` 仍为原文条目。
6. 多候选排序与自动择一：不实现；多候选一律并列待复核。

## 与 A/C 的交接

- 给 A：本文件的字段与条目结构、`parse_document` / `validate_result` 签名、规则 ID 与严重度、
  `b{序号:03d}` 暂时充当块 ID 的事实（T05 产出真实 `block_id` 后自动切换）。T04 会签时冻结 `schema_version`。
- 给 C：字段与条目都带 `source_block_ids` 且与 `blocks[].block_id` 同规则（`b001` 起），可直接建索引；
  分块关联需显示“待复核”；不要在前端重新推断公差或计算准确率，完整度直接用 `completeness`。
- 给评测：条目 `raw_text` 是标注与比对基准，`value`/`tolerance`/`thread` 是规范化比较字段。
