# 当前架构与迭代目标

## 初版实际链路

```mermaid
flowchart LR
    U[浏览器上传] --> A[Flask recognize]
    A --> M{处理模式}
    M -->|demo| D[预设文本和模拟坐标]
    M -->|sdk| H[华为云SDK适配]
    D --> P[坐标排序 符号归一 规则提取]
    H --> P
    P --> J[结果JSON]
    J --> V[页面结果]
    J --> X[Excel]
```

SDK接入代码存在，真实调用尚未验证。识别接口同步执行，无持久任务状态、修订版本和证据联动。

| 模块 | 当前职责 | 迭代主责 |
| --- | --- | --- |
| app.py config.py | 上传、模式、保存和导出路由 | A |
| services/ocr_provider.py | Demo和SDK、响应解析 | A |
| services/extractor.py | 坐标重排、字段扫描与解析编排（parse_document） | B |
| services/engineering.py | 工程条目解析：数量、公差、螺纹、粗糙度、倒角 | B |
| services/validator.py | 信息完整性与来源可靠性校核（validate_result） | B |
| services/textnorm.py | 可还原的符号归一 | B |
| services/excel_exporter.py | 三表Excel | A，B定义内容C核对 |
| templates static | 页面、交互、展示分数 | C |
| tests 基线核验.py | 离线基线与问题复现 | 各模块主责共同维护 |

## 当前数据与缺口

OCRBlock只有text、left、top、width、height和可空confidence；四点坐标被压成轴对齐框，原响应、原图尺寸与稳定块ID未完整保留。

B的T03已补块级字段来源、工程条目结构和9条校核规则：数量、非对称公差、螺纹精度、粗糙度、
倒角与配合代号可拆解，材料不再兼任零件号，见[字段契约](contracts/fields.md)。
仍未完成：区域划分、跨块公差配对、真实块ID、真实样本标注与阈值标定，因此不能据此宣称识别准确率。
页面评分含默认置信度和强制上下限、进度为定时动画的问题仍待C处理。详见[基线记录](A接管记录.md)。

## 目标变化

1. A保留原响应、原图尺寸、块ID、polygon和变换；失败不转Demo，模式明确。
2. B结合区域标签和空间关联解析，保留原文、单位来源、候选及校核边界，不凭Φ推断孔轴。
3. C按原图坐标展示多块证据及复核入口；A持久化修订、冲突与指定结果版本。
4. 页面、图纸库和Excel读同版结果，原OCR不覆盖；JSON先复用，查询需要时新增索引。
5. 独立评测先行；模型仅辅助技术要求，在资源和效果条件满足后接入，不更换Flask。

新增字段与接口在T04三方冻结。范围为二维机械零件图，不承诺几何拓扑、完整尺寸线恢复、形位公差全识别或设计正确性判定。
