# DrawMind HTTP API 与联调契约

本文档记录 DrawMind 服务端（`app.py` / `serve.py`）当前对外提供的全部 HTTP 路由、输入安全预检、结构化返回格式、版本并发控制（`409`）与十工作表同版导出契约。

| 方法与路径 | 用途 | 当前响应 |
| --- | --- | --- |
| GET / | 交互工作台首页 | HTML |
| GET /api/health | 应用健康与模式 | status、ocr_mode、service |
| GET /api/drawings | 图纸库查询与分页 | items、total、page、page_size；每任务最新成功快照 |
| GET /api/tasks/{task_id} | 当前任务及结果 | 完整快照；可选result_version读取历史，缺失404 |
| PATCH /api/tasks/{task_id}/fields | 基础字段复核或独立区域保存 | result_version、field_id、review_status、reason；冲突409 |
| PATCH /api/tasks/{task_id}/engineering-items | 不覆盖 OCR 的单条工程复核 | 确认、修订、补记、排除、撤回；共享快照版本锁 |
| POST /api/recognize | 同步上传识别 | job_id、provider、result、blocks |
| GET /api/export/{job_id} | 结果Excel | 可选result_version；响应头及文件名标版本，缺省最新版 |

## 图纸库查询

`GET /api/drawings` 提供图纸库分页检索与多条件筛选能力：

| 参数 | 当前规则 |
| --- | --- |
| drawing_number、name、material | 可选；去首尾空白、不区分大小写的包含匹配，多条件取交集，特殊符号按普通文本处理 |
| page | 默认1，范围1至2147483647 |
| page_size | 默认20，范围1至100 |

返回 `items`、`total`、`page`、`page_size`。每项包括 `task_id`、`result_version`、`drawing_number`、`name`、`material`、`provider`、`mode`、`created_at`。业务值来自最新快照 `result.fields` 的当前值；缺失或全部不适用返回null，不回填旧版本或OCR原值。created_at沿用已保存格式，缺失为null，不伪造UTC。

只读取SQLite中每任务的最新快照并筛选 `status=completed`；最新快照失败时不回退到历史成功版，旧JSON文件不自动扫描入库。按创建时间降序、task_id升序稳定排序。空库、无匹配、越过末页均返回200及空items，total保留当前筛选总数；非法分页返回400与 `INVALID_PAGINATION`。

打开详情和导出时必须使用列表条目的同一 `task_id` 与 `result_version`，分别调用 `GET /api/tasks/{task_id}?result_version=2` 和 `GET /api/export/{task_id}?result_version=2`。

## 识别请求与结果

显式启用 `HUAWEI_MODE=local` 后，同一上传接口将图像调度至本机 `RapidOCR + PP-OCRv4` 整页识别引擎（自动忽略 `demo_text`、不触发云端请求）。成功响应会显式声明本地运行来源（示例：`{"provider":"rapidocr-ppocrv4","task":{"provider":"rapidocr-ppocrv4","mode":"local","coordinate_space":"original_pixels"},"result":{"provider":"rapidocr-ppocrv4"}}`），健康检查的 `ocr_mode`、图纸库的 `mode` 与十张工作表中的运行模式均同步标注为 `local`（前端显示为“本地识别”）。服务端同时独立归档原始引擎输出（含模型摘要、原始四点坐标及按需生成的 `clockwise_90` 旋转记录），响应 `blocks` 一律映射回上传原图坐标系；转向候选（`local-turn-`）、空白区补识（`local-page-`）与同值复读证据（`local-check-`）均保留来源关联，统计条目数以去重后的 `engineering_items` 为准，完整流程参见[本地整页识别与全链路验收](local-ocr.md#本地整页识别与全链路验收)。

本机输入要求总像素不超过 1200 万、短边至少 32 像素、长短边比不超过 12，越限在入库前返回 400 与 `LOCAL_IMAGE_INVALID`。方向标记非 1 时也按 `EXIF_ORIENTATION_UNSUPPORTED` 拒绝。空白页未检测到文字时返回 502 与 `RECOGNITION_FAILED`，不回退 Demo。

请求采用 `multipart/form-data`，`file` 必填（`demo_text` 仅在演示模式下生效）。支持 `png`/`jpg`/`jpeg`/`bmp`/`tif`/`tiff`/`webp`，入库前强制校验文件魔数、后缀一致性及 Pillow 首帧完整解码；空文件、损坏图片及触发像素安全保护的请求均返回 `400`。请求体默认上限 `12 MiB`，SDK/云端模式同步校验尺寸、编码体积与 EXIF 方向（非默认方向返回 `400/EXIF_ORIENTATION_UNSUPPORTED`）。

```json
{
  "job_id": "32位十六进制标识",
  "provider": "demo",
  "result": {
    "file_name": "drawing.png",
    "title": "传动轴组件",
    "part_numbers": ["JX-2024-001"],
    "dimensions": ["Ø32×120"],
    "materials": ["45钢"],
    "remarks": ["去毛刺"],
    "confidence": 1.0
  },
  "blocks": [{"text": "材料：45钢", "left": 12, "top": 48, "width": 100, "height": 20, "confidence": 1.0}]
}
```

以上是部分字段的Demo示例，非真实云响应。result实际还包含quantity、surface_treatment、voltage、wire_spec、function、raw_text、lines、rows、job_id、provider和created_at。置信度为当前块均值，缺失时可为空；Demo固定1.0不能作准确率。

启用[原图局部复识](local-ocr.md)并执行时，顶层、`task` 与 `result` 中的 `provider` 统一标为 `huaweicloud-ocr+ppocrv4`，实时调用来源仍记为 `live`。系统完整保留原始云端识别块（整体 `confidence` 仍只统计云块，几何拓扑恢复的符号不填充模型置信度），新增复识块按原图像素矩形定位（示例：`{"block_id":"local-b043-2","text":".X","text_raw":".X","left":120,"top":80,"width":48,"height":28,"polygon":null,"confidence":0.81}`），`source_block_ids` 支持同时追溯复识块与原始云块，Excel 保留十表和原始证据列；总览中的尺寸已改为仅包含人工确认的标注。

B侧解析新增以下键，均为附加字段，不改变已有键的语义，字段口径见[字段与解析契约](contracts/fields.md)：

| 键 | 内容 |
| --- | --- |
| `schema_version` / `rule_version` | 结构版本 `2026.10-b0.1`；规则版本 `2026.12-b0.28` |
| `fields` | 基础字段列表：`type`、`value`、`raw_text`、`source_block_ids`、`ocr_confidence`、`value_origin`、`review_status` |
| `engineering_items` | 工程条目：`type`、`raw_text`、`quantity`、`value`、`unit`、`tolerance`、`thread`、`fit_code`、`source_block_ids` |
| `default_length_unit` | 识别到的图面默认长度单位（`mm`、`cm`、`inch`）；未找到明确声明或存在冲突时为 `null`，旧快照可省略。它不是人工确认，不覆盖条目的显式单位，也不换算原数值。 |
| `default_length_unit_evidence` | `status` 为 `declared`、`conflicting` 或 `unknown`；`unit` 同默认值；`source_block_ids` 列每个采取或冲突的声明证据。孤立单位词和局部说明不作为依据。旧快照可以省略。 |
| `issues` | 校核问题：`issue_id`、`rule_id`、`severity`、`field_id`/`item_id`、`message`、`suggested_action` |
| `completeness` | `applicable_fields`、`recognized_fields`、`numerator`、`denominator`、`ratio` |
| `regions` | 区域划分：`region_id`、`type`（title_block/technical_notes/drawing_area）、`name`（页面显示名）、`bbox`、`block_ids`、`method`、`confidence` |
| `region_meta` | 区域判定依据：`basis`（image_canvas/keyword_only/not_applicable）、`degraded`、`degraded_reason`、`image_width`、`image_height`、`coordinate_space` |
| `tolerance_pairs` | 跨块公差记录：`pairs`、`unpaired`、`conflicts`、`dangling_item_ids` |

`source_block_ids` 优先引用 `blocks[].block_id`（由服务端持久化阶段统一生成全局唯一块编号），缺失时自动按 `b{序号:03d}` 兜底。
`fields` 与 `engineering_items` 均携带 `region_id`（跨块公差的条目包含两个以上来源块），与 `blocks[].region_id` 保持同源以便工作台高亮联动；当 `region_meta.degraded` 为真或处于演示模式（`basis=not_applicable`）时，区域仅作界面提示展示，不纳入区域级校核与评测分层。
`severity` 取值为 `failed`、`needs_review`、`info`；低置信度预警与跨块配对距离支持通过规则配置项统一维护。


本机识别可在表单中填写 `ocr_profile=scan`，默认 `standard`，非本机拒绝补读。响应在 `task.ocr_profile` 和 `result.ocr_profile` 标记所用配置；`result.scan_review` 记录补读状态与待按原图复录的数目。补读 `evidence_origin=scan_tile` 的候选不能直接确认。已有快照可以缺省这些字段。

本机表单可选 `ocr_rotate_clockwise` 为 `0`、`90`、`180` 或 `270`，按用户明确选择旋转识别副本，默认 `0`。接口的 `task.source_image_sha256` 是上传原文件摘要，原尺寸和输出证据仍用原图坐标。非本机拒绝旋正；原图含 EXIF 旋转或是多帧时先单页正常导出。详见[原图回映复测](manual-scan-orientation.md)。

## 工程条目复核

识别结果中的 `result.dimensions`、`result.rows` 尺寸行和 `engineering_items` 原文、数值仍是兼容性候选（新结果的 `result.dimensions_role` 为 `ocr_candidates`），**不能作为已确认数据使用**。只消费同版 `confirmed_engineering_items` 才能取得人工确认记录；该列表不代表整图签发。新结果附 `engineering_review`，含 `version`、`available`、`pending_count`、`confirmed_count`、`excluded_count` 和 `coverage: "not_signed_off"`。两键均在顶层和 `result` 镜像；旧快照缺省视为未确认。

`PATCH /api/tasks/{task_id}/engineering-items` 提交一个动作：

```json
{"result_version":1,"item_id":"E03","action":"confirm","reason":"已对照此处图面孔径和公差"}
```

- `confirm`：确认已有候选，须具备独立的真实原图位置；缺框、重叠或与其它候选共用原图框时须提供 `region`，原文残缺、数量冲突不允许原样确认。多个同值条目在不同位置各有自己的 ID。
- `correct`：保留 OCR 原值，用 `expression` 提交完整文字，同时提供 `region`。选区须与原候选主框有交集（如果主框存在）；另一处应另行补记，不把位置硬移到邻近尺寸。
- `add`：补记遗漏，不传 `item_id`，提交 `expression`、`region`，由服务端分配 ID。若文本只被部分解析或结构校核失败，拒绝确认，不截取近似值。
- `reject` / `reopen`：排除或退回待复核，无 `expression` 或 `region`。每次成功使用同一个快照并发锁写出新版本，保留原 OCR 值和复核记录。

`region` 为 `{polygon, image_width, image_height}`：四点须在该任务的原图像素范围内，不能退化或用全图覆盖；`evidence.kind` 分 `ocr_location`、`manual_region`。过期版本返回 `409 VERSION_CONFLICT` 及最新版本号，失败动作不生成版本。Demo 或没有新复核结构的历史任务返回 `422 ITEM_REVIEW_UNAVAILABLE`；原图位置、冲突或不完整表达返回可区分的 400 错误。导出 Excel 请显式传 `result_version`，并按新标题读取「工程标注（仅人工确认）」和工程条目表的人工确认列，不读取候选值作最终结果。见[复核与生产验收边界](engineering-review.md)。

## 状态码

| 状态码 | 当前行为 |
| --- | --- |
| 400 | 文件缺失、后缀不支持、图片内容无效、后缀与格式不符、像素保护触发或导出编号不合法 |
| 413 | 请求体超过应用限制 |
| 502 | 配置、OCR或解析异常；返回固定错误说明、job_id、status和error_code，并保存失败记录 |
| 409 | 尝试导出已失败任务，error_code为JOB_FAILED |
| 404 | 找不到导出任务 |
| 500 | 未处理异常，如保存失败 |

识别失败响应示例（不包含原始异常或凭证）：

```json
{
  "job_id": "32位十六进制标识",
  "status": "failed",
  "error_code": "RECOGNITION_FAILED",
  "error": "识别失败，请凭任务编号检查服务配置或稍后重试。"
}
```

有效图片进入识别后才分配 `job_id`；若配置、云通信或解析阶段发生异常，系统会保存失败状态记录至 `outputs/{job_id}.json`（含阶段标识、`ocr_mode` 与时间戳，不含内部堆栈全文与敏感凭据），并在服务端日志中按任务编号与异常类型脱敏归档；SDK 模式下异常绝不静默回退至演示数据，确保真实结果可信赖。

导出接口（`GET /api/export/{job_id}`）生成包含「结构化结果 / 字段明细 / OCR原文 / 任务信息 / 字段复核 / 校核问题 / OCR证据 / 工程条目 / 复核记录 / 人工区域」共十张工作表的同源 Excel（支持指定历史 `result_version`，工作台默认显式传入当前所见版本），复杂结构化对象自动序列化为安全文本，相关验证详情参见[成果与验收记录](progress.md)。

导出的 Excel 只供复核，不是已签发的图纸。HTTP 响应带有 `X-DrawMind-Artifact: review_artifact_only`；每张工作表在原有列之后追加 `artifact_kind=review_artifact_only` 和 `drawing_coverage=not_signed_off`。待复核条目为零不表示原图无漏识。原数据列和按版本指定的下载地址不变。
