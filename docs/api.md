# DrawMind HTTP API 与联调契约

本文档记录 DrawMind 服务端（`app.py` / `serve.py`）当前对外提供的全部 HTTP 路由、输入安全预检、结构化返回格式、版本并发控制（`409`）与十工作表同版导出契约。

| 方法与路径 | 用途 | 当前响应 |
| --- | --- | --- |
| GET / | 交互工作台首页 | HTML |
| GET /api/health | 应用健康与模式 | status、ocr_mode、service |
| GET /api/drawings | 图纸库查询与分页 | items、total、page、page_size；每任务最新成功快照 |
| GET /api/tasks/{task_id} | 当前任务及结果 | 完整快照；可选result_version读取历史，缺失404 |
| PATCH /api/tasks/{task_id}/fields | 基础字段复核或独立区域保存 | result_version、field_id、review_status、reason；冲突409 |
| POST /api/recognize | 同步上传识别 | job_id、provider、result、blocks |
| GET /api/export/{job_id} | 结果Excel | 可选result_version；响应头及文件名标版本，缺省最新版 |

## 图纸库查询

`GET /api/drawings` 提供图纸库分页检索与多条件筛选能力，完整契约细节见[A1实际契约](tasks/A1.md)：

| 参数 | 当前规则 |
| --- | --- |
| drawing_number、name、material | 可选；去首尾空白、不区分大小写的包含匹配，多条件取交集，特殊符号按普通文本处理 |
| page | 默认1，范围1至2147483647 |
| page_size | 默认20，范围1至100 |

返回 `items`、`total`、`page`、`page_size`。每项包括 `task_id`、`result_version`、`drawing_number`、`name`、`material`、`provider`、`mode`、`created_at`。业务值来自最新快照 `result.fields` 的当前值；缺失或全部不适用返回null，不回填旧版本或OCR原值。created_at沿用已保存格式，缺失为null，不伪造UTC。

只读取SQLite中每任务的最新快照并筛选 `status=completed`；最新快照失败时不回退到历史成功版，旧JSON文件不自动扫描入库。按创建时间降序、task_id升序稳定排序。空库、无匹配、越过末页均返回200及空items，total保留当前筛选总数；非法分页返回400与 `INVALID_PAGINATION`。

打开详情和导出时必须使用列表条目的同一 `task_id` 与 `result_version`，分别调用 `GET /api/tasks/{task_id}?result_version=2` 和 `GET /api/export/{task_id}?result_version=2`。

## 识别请求与结果

显式启用 `HUAWEI_MODE=local` 后，同一上传接口仅把图片交给本机 RapidOCR 和原图复核。忽略 `demo_text`，不读取云端识别结果。成功响应中的来源字段示例为 `{"provider":"rapidocr-ppocrv4","task":{"provider":"rapidocr-ppocrv4","mode":"local","coordinate_space":"original_pixels"},"result":{"provider":"rapidocr-ppocrv4"}}`，这里只展示来源。健康检查的 `ocr_mode`、图纸库的 `mode` 和十张工作表的运行模式均为 `local`。前端显示“本地识别”。原始引擎输出按任务号单独保存在服务端，含模型摘要和原始四点。可选的 `clockwise_90` 仅在服务端原始文件内使用旋转后坐标。响应的 `blocks` 一律映回上传图像，新增 `local-turn-` 转向块、`local-page-` 补识块及 `local-check-` 同值复读证据。一个条目可以绑定多个来源块，统计数量以 `engineering_items` 为准。见[真实接口响应留档方法](local-ocr.md#本地整页识别与全链路验收)。

本机输入要求总像素不超过 1200 万、短边至少 32 像素、长短边比不超过 12，越限在入库前返回 400 与 `LOCAL_IMAGE_INVALID`。方向标记非 1 时也按 `EXIF_ORIENTATION_UNSUPPORTED` 拒绝。空白页未检测到文字时返回 502 与 `RECOGNITION_FAILED`，不回退 Demo。

请求为multipart/form-data，file必填；demo_text可选，仅Demo使用。允许png、jpg、jpeg、bmp、tif、tiff、webp；图片须通过Pillow结构验证及首帧解码，真实格式须与后缀匹配。空文件、损坏图片及触发Pillow像素上限保护的图片在保存和构建OCR客户端前返回400。默认整体请求上限12MiB；云端尺寸和编码体积检查已实现，规则见本页云输入说明。PR #25已合并EXIF方向保护：SDK类模式拒绝非默认方向标记，返回400/EXIF_ORIENTATION_UNSUPPORTED；这不代表已实现自动旋转或坐标逆变换。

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

启用[原图局部复识](local-ocr.md)并执行时，顶层、task、result 的 `provider` 均为 `huaweicloud-ocr+ppocrv4`。真实调用仍为 `live`。原云块和原文保留，`confidence` 总分只统计云块。新增的复识块示例为 `{"block_id":"local-b043-2","text":".X","text_raw":".X","left":120,"top":80,"width":48,"height":28,"polygon":null,"confidence":0.81}`，此为构造示例。复识框使用原图像素矩形，`source_block_ids` 可同时指向复识块和原云块。几何恢复的符号不填模型分数。Excel 沿用任务提供方、OCR证据和工程条目列。

B侧解析新增以下键，均为附加字段，不改变已有键的语义，字段口径见[字段与解析契约](contracts/fields.md)：

| 键 | 内容 |
| --- | --- |
| `schema_version` / `rule_version` | 结构版本 `2026.10-b0.1`；规则版本 `2026.12-b0.22` |
| `fields` | 基础字段列表：`type`、`value`、`raw_text`、`source_block_ids`、`ocr_confidence`、`value_origin`、`review_status` |
| `engineering_items` | 工程条目：`type`、`raw_text`、`quantity`、`value`、`unit`、`tolerance`、`thread`、`fit_code`、`source_block_ids` |
| `issues` | 校核问题：`issue_id`、`rule_id`、`severity`、`field_id`/`item_id`、`message`、`suggested_action` |
| `completeness` | `applicable_fields`、`recognized_fields`、`numerator`、`denominator`、`ratio` |
| `regions` | 区域划分：`region_id`、`type`（title_block/technical_notes/drawing_area）、`name`（页面显示名）、`bbox`、`block_ids`、`method`、`confidence` |
| `region_meta` | 区域判定依据：`basis`（image_canvas/keyword_only/not_applicable）、`degraded`、`degraded_reason`、`image_width`、`image_height`、`coordinate_space` |
| `tolerance_pairs` | 跨块公差记录：`pairs`、`unpaired`、`conflicts`、`dangling_item_ids` |

`source_block_ids` 优先取 `blocks[].block_id`，缺失时按 `b{序号:03d}` 兜底（A 的 T05 已产出真实块 ID）。
`fields` 与 `engineering_items` 都带 `region_id`；跨块公差的条目会包含两个以上来源块。
`blocks[].region_id` 与它们同源，供页面检查器按块显示所属区域；`region_meta.degraded` 为真时
区域仅作展示，不进入区域级校核与评测分层。演示模式（`basis=not_applicable`）不划分区域。
`severity` 取值为 `failed`、`needs_review`、`info`。低置信度阈值 0.9 与跨块公差距离阈值均未标定，报告时须注明。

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

有效图片进入识别后才分配任务；失败记录保存为outputs/{job_id}.json，另含stage（初始化、OCR、结构化解析）、ocr_mode及created_at，不含result或异常全文。日志仅记录任务编号、阶段和异常类型。成功响应保持原结构。失败任务仍无查询接口，由A按任务编号检查本地记录；存储写入本身失败仍可能返回500。SDK模式失败不回退Demo。400/413请求不创建任务记录。

Excel包含结构化结果、字段明细、OCR原文、任务信息、字段复核、校核问题、OCR证据、工程条目、复核记录、人工区域，可指定历史版本。未提供result_version时仍导出最新版；页面显式传所见版本。复杂对象写为JSON文本，原始云响应不在Excel内公开；详见T12的验证与交接。