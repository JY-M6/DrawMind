# DrawMind 价值对照案例：基于 `MGAALU-002001.png` 的完整纠错闭环

> **数据与来源声明**：本案例使用 CC BY-SA 4.0 真实工程图 [MGAALU-002001.png](file:///f:/ITC/DrawMind-main%20(1)/DrawMind-main/data/incoming/truth/img/MGAALU-002001.png)（2400×1755），并由 [tools/run_value_case_demo.py](file:///f:/ITC/DrawMind-main%20(1)/DrawMind-main/tools/run_value_case_demo.py) 注入贴合原图印刷坐标的**离线模拟 OCR 文字块夹具**（`provider="offline_replay_fixture"`，**非实时华为云 OCR 调用**）驱动真实 Flask HTTP 接口（`/api/recognize` → `/api/tasks/<id>/fields` → `/api/export/<id>`）。注：由于 `app.py` 仅将 `provider=="demo"` 记为 `"demo"`，注入自定义离线夹具时快照中 `运行模式` 列按应用默认分支显示为 `live`，本案例已明确注明其为离线坐标块模拟输入。

## 为什么不只看菜单：一张图上真实发生的三类问题

在真实生产图纸 `MGAALU-002001.png` 右下角标题栏里，CAD 原图本身印着 `Part Numer`（缺 `b`）与 `MGAALU-002001`，上方仅有 `Project: Thelio Mega`（项目名，非零件名称），整张图没有图号栏也没有材料栏；视图右下角还标有薄板厚尺寸 `1.6±.8`。若只靠通用 OCR + 自动填表，极易出现：

1. **字符混淆直接入表**：数字 `0` 被识别成大写字母 `O`（`MGAALU-OO2OO1`）；
2. **字段错位/误填**：把项目名 `Thelio Mega` 当成图纸标题，或把 `Part Number` 当图号；
3. **无证据可查、改后丢原值**：人工修改若覆盖原值且无审计记录，后续无法回溯是 OCR 错还是人工填错。

## 1. 阶段一：原始 OCR 输入（`v1`，`POST /api/recognize`）

本地模拟输入共 10 个真实测量坐标文字块，关键块如下：

| 块 ID | 模拟 OCR 识别原文 | 原图四点像素范围 `[left, top, right, bottom]` | 模拟置信度 | 说明 |
| --- | --- | --- | ---: | --- |
| `b001` | `263` | `[660, 300, 712, 333]` | `0.99` | 主视图顶部线性尺寸 |
| `b002` | `438` | `[1070, 835, 1102, 889]` | `0.98` | 主视图右侧线性尺寸 |
| `b003` | `1.6 ±.8` | `[1658, 1244, 1731, 1278]` | `0.81` | 右视图底端厚度与对称公差 |
| `b004` | `Part Number MGAALU-OO2OO1` | `[1372, 1602, 1705, 1668]` | **`0.74`** | **标题栏零件号格（含 O/0 混淆）** |
| `b005` | `Scale 1:3` | `[1872, 1650, 1988, 1682]` | `0.97` | 标题栏比例（标题栏几何护栏拦截其不被误当作尺寸） |
| `b006` | `Project: Thelio Mega` | `[1375, 1524, 1637, 1580]` | `0.96` | 项目名（规则不将其误归为 `title`） |

## 2. 阶段二：DrawMind 证据定位与校核告警（`v1` 自动拦截）

`POST /api/recognize` 返回 `v1` 快照，系统并未将低置信度结果静默放行，而是产出：

1. **字段绑定证据框**：`F01`（`part_number = "MGAALU-OO2OO1"`）强制绑定 `source_block_ids = ["b004"]`，`OCR证据` 中记录原图绝对像素矩形 `(1372, 1602) → (1705, 1668)`（宽高 `333 × 66`）。
2. **触发 5 条 `needs_review` 校核问题**（写入 `校核问题` 表）：
   - `I04` `low_confidence`：字段 `part_number` (`F01`) 来源置信度 `0.74 < 0.9`，建议「对照原图复核该字段，不要直接采用识别值」，直指 `["b004"]`；
   - `I05` `low_confidence`：工程条目 `linear` (`E03`, 解析值 `1.6` ← 原文 `1.6 ±.8`) 置信度 `0.81 < 0.9`，直指 `["b003"]`；
   - `I01`–`I03` `required_field_missing`：明确提示 `drawing_number`、`title`、`material` 未识别到，要求人工确认图上是否存在。
3. **标题栏几何护栏生效**：尽管缺少过多标题栏标签使区域汇总退回单块兜底 `R1 drawing_area`，但 [extractor.py](file:///f:/ITC/DrawMind-main%20(1)/DrawMind-main/services/extractor.py#L541-L568) 对右下角坐标执行保护，未把 `Scale 1:3` 中的数字放行成尺寸条目。

## 3. 阶段三：人工点击证据定位发现并修正错误（`v1 → v5`）

1. **人工定位核对**：复核员按 `I04` 提示点击 `b004` 证据框，系统高亮原图标题栏 `(1372, 1602)–(1705, 1668)` 区域（本地运行脚本会生成裁剪对比图 `MGAALU-002001_title_evidence_crop.png` 供查看）。肉眼对照原图立即发现：文字块末尾并非字母 `O`，而是数字 `0`——实际零件号为 **`MGAALU-002001`**。
2. **乐观锁分段修订（`PATCH /api/tasks/<task_id>/fields`）**：
   - `v1 → v2`：修订 `F01 (part_number)` 为 `value="MGAALU-002001"`、`value_origin="manual"`、`review_status="confirmed"`，并在 `reason` 写明「O 误识为 0」；系统自动保留 `original_value="MGAALU-OO2OO1"` 与 `original_source_block_ids=["b004"]`；
   - `v2 → v3 / v4 / v5`：回看原图确认标题栏只有 `Part Number` 和项目名 `Thelio Mega`，无独立图号栏、无零件名称、无材料牌号，依次将 `F03 (drawing_number)`、`F04 (title)`、`F05 (material)` 标记 `review_status="not_applicable"` 并附原因。

## 4. 阶段四：修订前后 10 工作表 Excel 实测对照（`v1` vs `v5`）

通过 `GET /api/export/<job_id>?result_version=1` 与 `result_version=5` 导出的两份工作簿均包含全部 10 个工作表（`结构化结果`、`字段明细`、`OCR原文`、`字段复核`、`校核问题`、`OCR证据`、`工程条目`、`复核记录`、`人工区域`、`任务信息`）：

| 工作表 / 对照项 | 修订前：`MGAALU-002001_v1_ocr.xlsx`（`v1`） | 修订后：`MGAALU-002001_v5_revised.xlsx`（`v5`） |
| --- | --- | --- |
| **`结构化结果` · `零件号`** | **`MGAALU-OO2OO1`** | **`MGAALU-002001`** |
| **`字段复核` · `F01 (part_number)`** | 当前值 `MGAALU-OO2OO1`、状态 `unreviewed`、来源 `ocr`、当前来源块 `["b004"]` | 当前值 **`MGAALU-002001`**、状态 **`confirmed`**、来源 **`manual`**，同时**保留** `OCR原值 = MGAALU-OO2OO1` 与 `原始来源块 = ["b004"]` |
| **`字段复核` · `F03/F04/F05`** | 缺失占位 `needs_review` | 明确标为 `not_applicable` 并各自携带人工不适用依据 |
| **`校核问题` 条数** | **5 条**（3 条 `required_field_missing` + 2 条 `low_confidence`） | **2 条**（3 条缺项已清零；保留 `F01` 与 `E03 (1.6 ±.8)` 两条 `low_confidence` 溯源提醒，不隐藏原始低置信度） |
| **`OCR证据` · `b004`** | 原文 `Part Number MGAALU-OO2OO1`，四点坐标 `[1372,1602]–[1705,1668]`，`0.74` | 原样保留，供导出方抽检像素证据 |
| **`复核记录` 工作表** | 0 条（尚未修订） | **4 条完整审计链**（`result_version` `2→5` 逐条记录 UTC 时间、`before`、`after` 与原因） |

> **同步暴露的待改进点**：`工程条目` 表中的 `E03`（原图 `1.6 ±.8`）受限于规则边界目前仅抽为 `value=1.6` 且后端尚未开放工程条目级 `PATCH` 接口，因此在 `v5` 导出中诚实保留在 `校核问题` 与 `工程条目 (review_status=unreviewed)` 中提示下游人工核对。

## 5. 一键复现本案例

```bash
python tools/run_value_case_demo.py
```

执行后在 `核验记录/case_study/`（已被 `.gitignore` 忽略，不会污染 Git）下生成：
- `MGAALU-002001_v1_ocr.xlsx`（修正前 v1 导出）与 `MGAALU-002001_v5_revised.xlsx`（修正后 v5 导出）
- `MGAALU-002001_title_evidence_crop.png`（标题栏红框 `b004` 与蓝框 `b005` 定位截图）
- `case_summary.json`（完整 HTTP 响应与 Excel 单元格抓包快照）
