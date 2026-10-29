# 现有API与联调边界

2026年10月28日T05后端增量见[T05记录](tasks/T05.md)：成功响应增加task.task_id及原图image_width/image_height、coordinate_space；blocks增加block_id/text_raw/polygon。task不是完整版本接口，原始OCR响应仅服务端关联保存。原有job_id/provider/result/blocks继续保留。

本页描述当前实际路由（2026年10月17日更新）。方案中的异步任务、修订和查询接口尚未实现，不能按拟定接口直接联调。

| 方法与路径 | 用途 | 当前响应 |
| --- | --- | --- |
| GET / | 初版页面 | HTML |
| GET /api/health | 应用健康与模式 | status、ocr_mode、service |
| POST /api/recognize | 同步上传识别 | job_id、provider、result、blocks |
| GET /api/export/{job_id} | 当前结果Excel | xlsx或错误JSON |

## 识别请求与结果

请求为multipart/form-data，file必填；demo_text可选，仅Demo使用。允许png、jpg、jpeg、bmp、tif、tiff、webp；图片须通过Pillow结构验证及首帧解码，真实格式须与后缀匹配。空文件、损坏图片及触发Pillow像素上限保护的图片在保存和构建OCR客户端前返回400。默认整体请求上限12MiB；这不是云API的图片大小保证，云端尺寸和编码体积限制仍待T02补齐。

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

B侧解析新增以下键，均为附加字段，不改变已有键的语义，字段口径见[字段与解析契约](contracts/fields.md)：

| 键 | 内容 |
| --- | --- |
| `schema_version` / `rule_version` | 结构与规则版本，当前 `2026.10-b0.1`，未冻结 |
| `fields` | 基础字段列表：`type`、`value`、`raw_text`、`source_block_ids`、`ocr_confidence`、`value_origin`、`review_status` |
| `engineering_items` | 工程条目：`type`、`raw_text`、`quantity`、`value`、`unit`、`tolerance`、`thread`、`fit_code`、`source_block_ids` |
| `issues` | 校核问题：`issue_id`、`rule_id`、`severity`、`field_id`/`item_id`、`message`、`suggested_action` |
| `completeness` | `applicable_fields`、`recognized_fields`、`numerator`、`denominator`、`ratio` |
| `regions` | 区域划分：`type`（title_block/technical_notes/drawing_area）、`bbox`、`block_ids`、`method` |
| `tolerance_pairs` | 跨块公差记录：`pairs`、`unpaired`、`conflicts`、`dangling_item_ids` |

`source_block_ids` 优先取 `blocks[].block_id`，缺失时按 `b{序号:03d}` 兜底（A 的 T05 已产出真实块 ID）。
`fields` 与 `engineering_items` 都带 `region_id`；跨块公差的条目会包含两个以上来源块。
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

Excel包含结构化结果、字段明细、OCR原文，尚无指定历史版本。

## T04拟定契约

2026年10月21日已准备[A契约草案](tasks/T04.md)及[四类JSON样例](contracts/t04-examples.json)。草案不是当前运行接口，需B/C确认后再按任务实施。

复用已有路由，先共同确认任务状态、schema_version、result_version、rule_version、原图元数据、OCR块ID与polygon、字段来源和review_status。正常、待复核、失败、冲突四类样例需三方会签；确认、补录、不适用、手工证据及指定版本导出随后实现。接口落地后更新本页。

B已按上述方向提供`fields`、`engineering_items`、`issues`与`completeness`的建议结构（见[字段契约](contracts/fields.md)），待T04会签后冻结。当前识别失败仍不保存任务JSON，`issues`只覆盖已实现的9条规则。
