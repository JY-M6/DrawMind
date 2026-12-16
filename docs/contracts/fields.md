# 字段与解析契约

`schema_version` 为 `2026.10-b0.1`；`rule_version` 为 `2026.12-b0.22`。本规范定义 DrawMind 前后端与算法引擎之间统一的字段契约、工程条目结构、版面分区口径及机械制图校核规则，确保各版本解析输出与十工作表导出严格向后兼容（演进概览见[演进路线图](../roadmap.md)）。

### 规则演进与结构兼容说明（`2026.12-b0.9` ~ `b0.22`）

- **`b0.9` – `b0.13`**：落地标题栏邻近匹配与 `MM`/`deg` 默认单位传播、双单位冲突（含括号/方括号与介词 `IN`）消歧、`3X 179.0` 数量前缀、`M3-0.5` 连字符螺距、`±.8` 省前导零公差及直径符号拓扑恢复。
- **`b0.14` – `b0.16`**：支持基于真实字高的标题栏格定位、多语种（中/英/西文 `Cant.`）会签标题栏（`method=signature_row+plan`）、有表头一般公差表精准隔离，以及单边偏差结构（例如 `8 H9 +0,036` 对应 `{"kind":"upper_only","upper":0.036,"lower":null,"raw_text":"+0,036"}`，单下偏差记为 `lower_only`）和双层偏差证据（`local-stack-序号`）。
- **`b0.17` – `b0.22`**：支持无空格/行首单位声明（如 `Dimensions are in mm.`）、`THRU ALL` 孔注及多行沉孔/锥孔/孔深几何关联、三分框上下偏差与浅灰弱对比线图适配、可选粘连数字模型交叉复核、非 `45°` 锐角倒角与形位公差特征格前置过滤；局部补识/转向/拆分证据统一映射到原图绝对像素并标为 `needs_review`，具体机制与编号约定见[证据编号与限制](../local-ocr.md#本机整页的复核与限制)。

## 解析入口

```python
from services.extractor import parse_document
from services.validator import validate_result

result = parse_document(blocks, filename="drawing.png", image_meta=None, config=None)
issues = validate_result(result, {"low_confidence_threshold": 0.9})
```

- `blocks`：标准 OCR 块，至少包含 `text`、`left`、`top`；建议带 `width`、`height`、`confidence`、`block_id`（优先采用服务端生成的真实 `block_id`）。
- `image_meta`：原图元数据（宽高、变换参数等），原样透传写入结果。
- 算法引擎保持无状态纯函数设计，不耦合 HTTP、持久化与密钥配置；旧键（`title`、`part_numbers`、`dimensions`、`materials`、`remarks`、`rows` 等）向后兼容保留。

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
| `linear`（显式深度、参考） | 深度/括号参考尺寸 | `↧ .30 ±.02`、`(.425)` | 原有线性值，分别加 `dimension_role="depth"` 或 `reference_dimension=true`；不凭字母补认箭头 |
| `diameter`（打印界限） | 直径限值 | `Ø.045 MAX` | `limit="maximum"`，保留原文，不写成对称公差 |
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

工程条目按位置编号，不按同值去重。`source_block_ids` 保留全部可追溯来源，`location.block_ids` 单独记录直接定位块，`location.status` 区分已定位、歧义、缺失、人工和不可用。位置不清或低/无置信的候选只供复核；人工当前值及其位置在同版 `confirmed_engineering_items`，保留 OCR 原值不覆盖。该列表不表示整图签发。详见[工程条目 API](../api.md#工程条目复核)。

### 公差

| 写法 | kind | upper | lower |
| --- | --- | --- | --- |
| `120±0.05` | `symmetric` | 0.05 | -0.05 |
| `Φ50 +0.02/-0.01` | `deviation` | 0.02 | -0.01 |
| `Φ50 -0.01/+0.02` | `deviation` | -0.01 | 0.02，同时报 `value_suspected` |

- 公差符号后缺值时保留残缺原文并报 `incomplete_expression`，不补猜数值。
- 一般公差表精度行依据方向与左右列几何关系自动对齐，遇到多候选歧义时在 `tolerance_pairs.unpaired` 标记 `ambiguous_table_row`；原图局部复识块以 `local-原块ID-序号` 标识并完整保留原始云识别块，详见[复识说明](../local-ocr.md)。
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

## 工程支持范围与安全边界

1. **跨块公差配对**：支持同区域且满足唯一近距离条件的跨块偏差自动合并；若候选存在歧义或跨越不同版面分区，则保持独立待核状态交由人工确认。
2. **形位公差与几何基准**：自动拦截并显式输出 `gdt_unparsed` 待核提示及完整原文，确保工程师对照原图独立审定，不误判为已自动校核。
3. **非尺寸裸数字隔离**：严格约束裸数字仅在视图区按上下文规则提取，避免将图框编号、日期、比例与零件号误识为尺寸。
4. **版面分区自适应**：支持右下角标题栏、会签行及技术要求连续行带定位；遇到非典型异构版式时自动标记退化状态并支持工作台人工框选补录。
5. **多候选并列原则**：遇到同类型多候选冲突或自由文本说明条款时，完整保留原文与多源候选并列展示，拒绝静默择一猜测。

## 模块消费说明

- **服务端持久化**：遵循本契约中的字段、条目、`parse_document` / `validate_result` 签名、规则 ID 与严重度，保障任务快照和十工作表 Excel 同版一致。
- **前端工作台**：字段与条目均通过 `source_block_ids` 索引 `blocks[].block_id` 绘制原图高亮；完整度直接读取 `completeness`。
- **定量评测**：条目 `raw_text` 作为标注与比对基准，`value`/`tolerance`/`thread`/`unit` 作为规范化结构字段比对依据。
