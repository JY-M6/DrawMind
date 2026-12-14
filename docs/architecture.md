# DrawMind 系统架构设计

## 1. 架构总览

DrawMind 采用**前后端分离、规则引擎与云识别解耦、版本快照不可变持久化**的五层工程架构，专门针对二维机械零件图的高密度符号、分散排版与强审计溯源需求设计。

```mermaid
flowchart TB
    subgraph L1["1. 浏览器交互层 (HTML / CSS / 原生 JS)"]
        UI1[图纸上传与小批量逐项重试]
        UI2[原图多边形证据高亮画布]
        UI3[缺失候选带入与乐观锁复核面板]
        UI4[图纸库多维筛选与版本回溯导出]
    end

    subgraph L2["2. 应用服务层 (Python 3.12 · Flask + Waitress)"]
        API1[安全预检: 格式/解码/EXIF/Base64上限]
        API2[任务编排与 OCR 调度 · Demo / 云端 / 本地]
        API3[SQLite BEGIN IMMEDIATE 乐观锁事务]
        API4[同版十工作表 Excel 导出引擎]
    end

    subgraph L3["3. 工程理解与校核层 (Services Rule Engine b0.22)"]
        ALG1[坐标标准化与 original_pixels 映射]
        ALG2[版面分区: 标题栏 / 技术要求 / 视图区]
        ALG3[工程语义解析与默认单位 MM/deg 传播]
        ALG4[国标驱动可靠性校核与形位公差隔离]
    end

    subgraph L4["4. 华为云与开发者能力层"]
        HW1[华为云华北-北京四 通用文字识别 OCR SDK]
        HW2[华为云 CodeArts 代码智能体与自定义 Skills]
        HW3[华为官方 AI 开发者空间 ARM64 云沙箱]
    end

    subgraph L5["5. 数据资产与质量评测层"]
        ST1[原图存储 uploads/ 与 SQLite 版本库]
        ST2[双人签发真值集与 SHA-256 封存校验]
        ST3[停服热备与异地恢复工具 backup_restore.py]
    end

    L1 <--> L2
    L2 <--> L3
    L2 <--> L4
    L2 <--> L5
```

---

## 2. 核心模块职责矩阵

| 模块路径 | 核心职责 | 关键工程保障 |
| --- | --- | --- |
| `serve.py` / `config.py` | 生产级 Waitress 启动入口与配置预检 | `--check` 零副作用检验；非回环监听强制校验 `SECRET_KEY` 长度与安全性 |
| `app.py` | HTTP 路由编排、图片安全校验与统一错误响应 | 拒绝损坏图、伪装后缀、超限体积及非默认 EXIF 方向图片（`400/CLOUD_IMAGE_INVALID`、`EXIF_ORIENTATION_UNSUPPORTED`） |
| `services/ocr_provider.py` | 华为云 OCR SDK 接入、模式严格隔离与坐标标准化 | 真实 `sdk` 模式失败绝不静默回退 Demo；统一输出含 `block_id`、`text_raw`、`polygon`、`confidence`、`original_pixels` 的标准块 |
| `services/regions.py` | 机械图纸版面几何分区 | 结合右下角先验、标签密度及紧凑行带聚合，识别 `title_block`、`technical_notes`、`drawing_area`，自动剔除边框分区号 |
| `services/extractor.py` | 字段邻近匹配、默认单位传播与防误报护栏 | 处理 `Part Numer` 拼写容错、缩进单元格匹配；自动探测 `MM`/`INCH` 并拒绝双单位并列冲突；拦截 `Bend Table` 与外框刻度数字 |
| `services/engineering.py` | 10 类机械工程表达结构化拆解 | 支持 `3X 179.0` 数量前缀、`M3-0.5` 连字符螺距、`±.8` 省前导零公差、管/梯形螺纹、IT 配合代号及粗糙度 |
| `services/mechanical_checks.py` / `validator.py` | 国标驱动可靠性校核 | 依据 GB/T 1031 与 GB/T 1800.1 检查粗糙度上限、配合基本偏差、螺纹旋合/螺距合理性；形位公差显式标记 `gdt_unparsed` |
| `services/task_store.py` / `revisions.py` | 不可变版本快照与乐观并发锁 | `outputs/tasks.sqlite3` 采用 `BEGIN IMMEDIATE` 事务，旧版本提交返回 `409 VERSION_CONFLICT`；永久保留 `original_value` |
| `services/excel_exporter.py` | 同版十工作表审计 Excel 生成 | 按指定 `result_version` 导出 10 张关联表；对 `=`/`+`/`-`/`@` 开头字符串执行纯文本转义防公式注入 |
| `tools/backup_restore.py` | 停服热备份与异地恢复校验 | SQLite 只读在线备份含 WAL 提交，逐文件核对 SHA-256 与原图关联，校验不通过原子回滚 |

---

## 3. 五大关键工程设计

### 3.1 端到端输入安全保护与原图坐标保真
系统在进入云端 OCR 之前先完成文件头魔数验证、Pillow 首帧解码与 EXIF 方向检查；同时校验华为云通用文字识别 API 边长（`15–30000 px`）、总像素（`≤ 1.6 亿`）及 Base64 编码体积上限，在本地拦截不合规请求，节省无效云调用成本。所有 OCR 结果严格记录原图宽高与 `original_pixels` 四点多边形，绝不使用估算框或伪框替代真实坐标。

### 3.2 多层次机械工程语义理解与局部精校机制
通用 OCR 在机械图纸上面临大量非尺寸数字噪声（外框分度值、日期、零件件号、折弯表编号、品牌图标文本等）以及极小字公差表漏识瓶颈。DrawMind 通过**版面几何分区 → 辅助表格与公差特征格隔离 → 标题栏实测边界保护 → 上下文正则词法拆解 → 可选原图局部 `PP-OCRv4` 复识**五级链路实现高精度结构化提取：纯文本规则在 `b0.11` 阶段将真实生产图纸总错误数削减 **80.3%（457 → 90）** 并保持核心字段 100% 精准召回；在 `2026.12-b0.22` 版本叠加几何核对与原图局部复识后，同源开发集云响应离线回放的工程条目微平均 **F1 进一步跃升至 97.00%（113/113 零漏检）**，同时保持 `HUAWEI_MODE=local` 本地离线模式对敏感图纸的端到端支持。

### 3.3 面向工程审计的人机协同复核闭环
人工在工作台点击任意字段或校核告警，画布即自动平移高亮对应的原图多边形块；针对 OCR 漏识字段，检查器支持一键带入邻近文本块候选值。每次修订生成递增的 `result_version`（`v1 → v2 → ...`），保留原始 OCR 识别值与人工修改原因，保证复核过程可回溯、导出结果与页面所见完全同版一致。

### 3.4 专业作用域与清晰边界
系统专注于**二维机械零件图**（常见 CAD 导出图及清晰扫描件）的结构化提取与信息可靠性校核，并显式区分“规则未覆盖”与“已核验通过”（如形位公差显式报出 `gdt_unparsed` 待工程师复核），协助工程人员高效完成信息整理与核对。
