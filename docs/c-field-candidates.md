# 缺失字段候选展示约定

状态：C 侧展示约定，向后兼容；`field_candidates` 不是字段值，也不进入评测 `fields`。

## 数据形态

候选可由响应顶层 `field_candidates`、`result.field_candidates` 或单个字段的 `candidates` 提供：

```json
{
  "field_candidates": [
    {
      "field": "drawing_number",
      "candidate": "MGAALU-001001",
      "source": "title_block / Part Number 行",
      "why_not": "零件号 ≠ 图号",
      "field_status": "absent"
    }
  ]
}
```

- `field` / `field_id` 用于关联空字段；
- `candidate` 是待人工判断的候选文本，不得自动写入 `value`；
- `source` 与 `why_not` 原样展示，供复核判断；
- `field_status` 支持 `absent` 与 `ocr_miss`，分别显示“原图无此项”“OCR 漏识别”。

## 交互规则

1. 候选只在对应字段为空时展示，默认不选中；
2. 点击“采用候选”只带入复核输入框，不立即写库；
3. 用户点击“保存修订”后才调用现有 PATCH；
4. 修订原因记录“采用候选值”、候选来源和语义提示；
5. 用户手动改动已带入的值时，取消候选选中状态；
6. 字段已有值时不再展示候选，避免把推测值伪装成原图字段。

## 约束

- 候选来源不可伪装成 OCR 块，仍使用 `value_origin=manual`；
- 无候选时页面行为不变；
- 后端未返回 `field_candidates` 时，页面不得自行从文件名、项目名或相近字段生成候选。

## 工程条目与旧格式兼容

标题栏字段、`engineering_items[].candidates`、旧格式 `result.rows[].candidates` 与补充字段统一初始化候选数组。字段内、顶层及 `result.field_candidates` 合并时按候选文本和来源去重；非法集合、空候选会被忽略，不阻断整页渲染。字段已有值时仍不展示候选。

运行 `node tests/browser/candidate-shapes.cjs` 可独立验证 E01 顶层匹配、工程条目字段内候选、旧 rows、补充字段、非法集合和去重六个场景，无需启动后端。测试使用固定响应，仅验证页面消费行为，不代表真实 OCR 效果。原有采用及保存流程由 `candidates.cjs` 覆盖。
