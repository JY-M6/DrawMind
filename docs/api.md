# 现有API与联调边界

本页描述首次上传代码的实际路由。方案中的任务、修订和查询接口尚未实现，不能按拟定接口直接联调。

| 方法与路径 | 用途 | 当前响应 |
| --- | --- | --- |
| GET / | 初版页面 | HTML |
| GET /api/health | 应用健康与模式 | status、ocr_mode、service |
| POST /api/recognize | 同步上传识别 | job_id、provider、result、blocks |
| GET /api/export/{job_id} | 当前结果Excel | xlsx或错误JSON |

## 识别请求与结果

请求为multipart/form-data，file必填；demo_text可选，仅Demo使用。初版允许png、jpg、jpeg、bmp、tif、tiff、webp，当前只验后缀；默认整体请求上限12MiB，后续按本项目范围和云约束收紧。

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

`source_block_ids` 当前取响应 `blocks` 数组下标生成的 `block-序号`；A 在 T05 补真实块 ID 后由 B 升级版本。
`severity` 取值为 `failed`、`needs_review`、`info`。低置信度阈值 0.9 尚未标定，报告时须注明。

## 状态码

| 状态码 | 当前行为 |
| --- | --- |
| 400 | 文件缺失、后缀不支持或导出编号不合法 |
| 413 | 请求体超过应用限制 |
| 502 | 云配置、OCR或解析异常，返回error及job_id |
| 404 | 找不到导出任务 |
| 500 | 未处理异常，如保存失败 |

识别失败当前不保存任务JSON，error直接来自异常字符串，后续需去敏及持久失败记录。SDK模式缺少配置已验证返回502且不回退Demo。

Excel包含结构化结果、字段明细、OCR原文，尚无指定历史版本。

## T04拟定契约

复用已有路由，先共同确认任务状态、schema_version、result_version、rule_version、原图元数据、OCR块ID与polygon、字段来源和review_status。正常、待复核、失败、冲突四类样例需三方会签；确认、补录、不适用、手工证据及指定版本导出随后实现。接口落地后更新本页。

B已按上述方向提供`fields`、`engineering_items`、`issues`与`completeness`的建议结构（见[字段契约](contracts/fields.md)），待T04会签后冻结。当前识别失败仍不保存任务JSON，`issues`只覆盖已实现的9条规则。
