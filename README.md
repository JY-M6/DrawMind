# DrawMind

**基于华为云的机械工程图纸智能理解与辅助校核平台**

[![基础验证](https://github.com/JY-M6/DrawMind/actions/workflows/ci.yml/badge.svg)](https://github.com/JY-M6/DrawMind/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![License](https://img.shields.io/badge/License-MIT-2EA043)
![版本状态](https://img.shields.io/badge/版本状态-初赛正式版%202026.12--b0.22-1F4E79)

[核心亮点](#核心亮点) · [应用架构](#应用架构) · [快速开始](#快速开始) · [真实图评测与验证](#真实图评测与验证) · [团队分工](#团队分工) · [文档导航](#文档导航)

**DrawMind** 面向智能制造工程数字化与高校机械教学实训场景，聚焦二维机械零件图中**基础信息、工程标注与技术要求高度分散、通用 OCR 缺乏机械语义、人工录表难以回溯原图**等痛点，打造了集**图像安全预检、华为云通用文字识别（OCR）、机械版面分区与语义解析、国标规则辅助校核、像素级原图证据联动复核、乐观锁多版本快照及十表防注入 Excel 导出**于一体的全链路工程图纸智能处理平台。

---

## 核心亮点

1. **华为云全栈协同落地**：深度集成华为云华北-北京四通用文字识别（OCR）SDK，完成真实生产机械图纸批量实测（10/10 HTTP 200 零重试，单图中位响应 2.23 秒）；依托华为云 **CodeArts 代码智能体（码道）** 开发跨版本导出一致性核验工具并封装为**自定义 Skills 技能包**；在**华为官方 AI 开发者空间（ARM64 Linux 云沙箱）**完成生产级 Waitress 部署与异地灾备恢复实测。
2. **像素级 `original_pixels` 证据溯源链**：对云端或本地引擎返回的多边形坐标进行几何校验与归一化/原图绝对像素映射，任何解析字段与校核告警均可点击高亮定位原图区域，杜绝“有结果无出处”的识别黑盒。
3. **机械制图语义解析与局部精校引擎（`rule_version: 2026.12-b0.22`）**：结合标题栏几何邻接与双单位冲突消歧，实现默认单位（`mm`/`deg`）自动传播；支持公制/梯形/管螺纹、直径半径、数量前缀、对称与三分框上下偏差、配合代号（IT 等级）、表面粗糙度（`Ra`/`Rz`/`Rmax`/`Rmr`）、非 45° 锐角倒角及多行组合孔注拆解，内置图框分区、形位公差特征格与辅助表格（`Bend Table`/`Revision History`）防误报护栏；同时支持按需开启轻量 `PP-OCRv4` 原图局部复识与 `HUAWEI_MODE=local` 本地整页离线识别（见[本地识别与局部复识说明](docs/local-ocr.md)）。
4. **国标驱动可靠性校核与交互式纠错**：依据 `GB/T 1031`、`GB/T 1800.1` 等机械制图规范，自动触发缺失项、候选冲突、低置信度预警与形位公差显式待核提示（`gdt_unparsed`），工作台支持缺失字段邻近候选一键带入、字段确认/修订/标为不适用与人工区域框选。
5. **事务级并发控制与审计级导出**：采用 SQLite `BEGIN IMMEDIATE` 排他事务与 `409 VERSION_CONFLICT` 乐观锁保护多人并发复核，永久保留 `original_value` 与历次变更审计链；支持按指定 `result_version` 导出包含 10 张工作表的同源 Excel，并对 `=`/`+`/`-`/`@` 开头文本自动执行防公式注入转义。

---

## 应用架构

```mermaid
flowchart LR
    A[二维机械零件图] --> B[格式/EXIF/像素安全预检]
    B --> C[华为云 OCR SDK / Demo / 本地引擎]
    C --> D[original_pixels 多边形块]
    D --> E[版面分区与单位传播]
    E --> F[机械语义解析 b0.22 与可选局部复识]
    F --> G[国标规则可靠性校核]
    G --> H[原图证据联动与乐观锁复核]
    H --> I[SQLite 不可变版本快照]
    I --> J[十表同源 Excel 审计导出]
    I --> K[图纸库多维检索与版本回溯]
```

系统采用轻量高内聚的五层架构，浏览器前端零重型框架依赖即可运行，服务端基于 Python 3.12 + Flask + Waitress + SQLite 构建，详见[系统架构设计](docs/architecture.md)。

---

## 快速开始

建议使用 **Python 3.12**（后端运行与自动化测试）及 **Node.js 20+**（可选，用于浏览器端到端回归脚本）。

### Windows PowerShell

```powershell
git clone https://github.com/JY-M6/DrawMind.git
cd DrawMind
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-baseline.txt
Copy-Item .env.example .env
```

启动内置高保真演示模式（仅监听本机回环地址 `127.0.0.1:5000`，按 `Ctrl+C` 停止）：

```powershell
$env:HUAWEI_MODE = 'demo'
.\.venv\Scripts\python.exe serve.py --check
.\.venv\Scripts\python.exe serve.py
```

### Linux / ARM64 云环境

```bash
git clone https://github.com/JY-M6/DrawMind.git
cd DrawMind
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-baseline.txt
cp .env.example .env
HUAWEI_MODE=demo .venv/bin/python serve.py --check
HUAWEI_MODE=demo .venv/bin/python serve.py
```

启动后在浏览器访问 [http://127.0.0.1:5000](http://127.0.0.1:5000)，即可体验样图上传、原图多边形证据高亮、字段复核修订、图纸库筛选与十表 Excel 导出全流程。

### 接入华为云真实 OCR 模式

在本机 `.env` 中配置已授权的华为云服务凭据（真实密钥仅保留在服务端，严禁提交至版本库）：

```ini
HUAWEI_MODE=sdk
HUAWEI_AK=<你的AccessKey>
HUAWEI_SK=<你的SecretKey>
HUAWEI_PROJECT_ID=<你的ProjectID>
HUAWEI_REGION=cn-north-4
```

若此前在当前终端设置过 `$env:HUAWEI_MODE = 'demo'`，请先执行 `Remove-Item Env:HUAWEI_MODE -ErrorAction SilentlyContinue` 清除终端覆盖，再运行 `serve.py --check` 与 `serve.py`。详细配置、反向代理及停服备份恢复指引见[运行与部署说明](docs/deployment.md)。

### 可选：原图局部复识与本地整页离线模式

系统默认采用轻量零模型基线（Demo 或云端直连）。如需启用 CPU 原图局部裁剪复识（`DRAWMIND_OCR_REFINE=1` 配合 `requirements-ocr.txt`）或完全离线的本地整页识别引擎（`HUAWEI_MODE=local` 配合 `requirements-local.txt`），安装依赖并执行 `python tools/prepare_local_ocr.py` 校验本地权重后即可沿用同一套页面、HTTP 接口、图纸库与 Excel 导出链路，具体操作与评测边界详见[本地整页识别与局部复识说明](docs/local-ocr.md#本地整页识别与全链路验收)。

---

## 本地自动化核验

以下命令均在离线隔离环境下运行，不触发云端计费请求，结束后自动清理临时服务进程：

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe .\基线核验.py
.\.venv\Scripts\python.exe .\主链路核验.py
```

---

## 真实图评测与验证

- **真实生产图纸基准集与华为云 OCR 实测**：基于 `CC BY-SA 4.0` 授权的 System76 Thelio Mega R1 生产机械零件图构建双人交叉复核签发基准集（10 张高分辨率图纸、113 条工程标注、50 个标题栏槽位，SHA-256 封存可复验），完成华北-北京四 `recognize_general_text` 实时批量调用（**10/10 HTTP 200 零重试**，共提取 918 个文本多边形块，端到端中位耗时 **2.2336s**、P95 **2.6057s**）。
- **规则引擎定量迭代与局部复识消融成效**：在同一封存开发集 `s76-batch1-dev` 与同源 918 块云 OCR 响应离线回放（`dev replay`）对照中：
  - 纯文本规则迭代（`2026.11-b0.8 → 2026.12-b0.11`）：标题栏核心字段（零件号、比例）**F1 从 0.6667 跃升至 1.0000（20/20）**，整体错误总数由 **457 降至 90（降幅 80.3%，10 张图纸全部改善且 0 退化）**，视图区线性尺寸召回率 **89.86%**，匹配条目原图定位（`IoU ≥ 0.5`）**100%（64/64）**；
  - 叠加图像几何处理与可选 `PP-OCRv4` 原图局部复识（`b0.12–b0.22`）：工程条目微平均 **F1 进一步跃升至 97.00%（TP=113, FP=7, FN=0，113 条真值 100% 召回）**，证据定位（`IoU ≥ 0.5`）达 **113/113（100%）**；并在 Project Egress 30 张多页图纸本地整页回归上取得工程条目 F1 **89.51%**、基础字段 F1 **94.83%–98.33%** 的表现。详见[真实工程图评测报告](docs/evaluation-report.md)与[纠错闭环价值案例](docs/value-case-study.md)。
- **工程可靠性与灾备恢复验证**：当前交付基线 `370a09d`（`b0.22`）通过 **660 项默认离线 pytest 自动化回归（装配可选识别权重后 661/661 全量通过）**、启动安全预检、`基线核验.py` 与 `主链路核验.py`、多分辨率（`1920×1080` / `1536×816` / `1366×768`）浏览器交互回归、43 文件停服热备份与异地恢复（恢复后十工作表 Excel 逐单元格 100% 一致）以及华为云官方沙箱 ARM64 部署验证，详见[成果与验收记录](docs/progress.md)。

---

## 团队分工

本项目由 **重庆邮电大学「南山第一支」团队**（指导教师：**许汀汀**）协作研发：

| 团队成员 | 职责板块 | 核心产出与负责范围 |
| --- | --- | --- |
| **高世隆（队长）** | 系统架构、后端服务与华为云集成 | Flask/Waitress 服务端、华为云 OCR SDK 与输入安全边界、SQLite 乐观锁版本存储、十表防注入导出、图纸库检索 API、停服备份恢复与 CodeArts Skills 核验工具 |
| **赵子睿** | 版面分区、工程语义引擎与评测体系 | 版面区域几何识别、默认单位传播、机械制图 10+ 类表达解析与局部复识精校、防误报护栏、国标校核引擎、双人交叉标注工作台与 SHA-256 数据封存评分工具链 |
| **孔德乐** | 前端交互工作台与端到端质量验证 | 原图坐标联动与多块高亮画布、缺失字段候选带入与乐观锁冲突处理、图纸库筛选分页与小批量重试交互、多分辨率 Playwright 浏览器回归及全流程演示制作 |

---

## 文档导航

| 文档 | 核心内容 |
| --- | --- |
| [系统架构设计](docs/architecture.md) | 五层系统架构、数据流转、核心工程机制与适用范围 |
| [API 接口与联调契约](docs/api.md) | 全量 HTTP 路由、请求校验、错误码与并发冲突协议 |
| [字段与解析契约](docs/contracts/fields.md) | 基础字段、工程条目、校核问题与版面区域结构规范 |
| [机械制图解析与校核规范](docs/algorithm-limits.md) | `2026.12-b0.22` 支持表达清单、安全护栏与评分边界 |
| [本地识别、局部复识与回放说明](docs/local-ocr.md) | `RapidOCR/PP-OCRv4` 整页识别、局部裁剪复识与多源定量消融 |
| [真实工程图评测报告](docs/evaluation-report.md) | System76 真实生产图纸云 OCR 实测与迭代/复识定量对照 |
| [纠错闭环价值案例](docs/value-case-study.md) | 基于 `MGAALU-002001.png` 的字符混淆纠错与审计全过程 |
| [数据集建设与评测规范](docs/evaluation.md) | 同源分组防泄漏、封存校验与多维度指标口径 |
| [标注与交叉复核规范](docs/annotation.md) | 双人复核、签名签发与质量门禁规则 |
| [运行、部署与灾备恢复](docs/deployment.md) | 环境变量、Waitress 生产检查、备份恢复与云部署指引 |
| [华为云与赛事材料说明](docs/competition.md) | 华为云全栈实践、五分钟答辩演示结构与交付物清单 |
| [成果与验收记录](docs/progress.md) | 各阶段已落地模块与完整自动化/云沙箱验证记录 |
| [数据来源与许可说明](docs/datasets.md) | 授权生产图纸与合成测试集许可规范 |

---

## 项目目录

```text
.github/                  GitHub Actions 双平台离线 CI 与 PR/Issue 模板
app.py config.py serve.py Flask 应用入口、安全配置校验与 Waitress 启动器
services/                 华为云 OCR 适配、版面分区、语义解析、局部复识、国标校核、版本存储与导出
templates/ static/        交互式原图证据工作台、图纸库检索与批量任务前端资源
tests/                    单元/集成回归与多视口浏览器端到端自动化脚本（661 项）
tools/                    数据封存、真值转换、局部模型准备与回放对比、备份恢复工具
docs/                     系统架构、接口契约、评测报告、本地识别说明与部署文档
examples/                 合成工程样例与快速演示脚本
基线核验.py / 主链路核验.py 隔离环境 HTTP 主链路、并发冲突与十表导出自动化核验脚本
requirements-*.txt        基线与可选局部/本地 OCR 锁定依赖版本清单
```

---

## 开源许可与素材署名

- 本项目原创源代码及配套技术文档采用 [MIT 许可证](LICENSE) 开源发布。
- 示例及基准评测所引用的 System76 Thelio Mega R1 工程图纸及其衍生标注数据遵循 `CC BY-SA 4.0` 许可协议，详细署名见[素材署名与许可](data/incoming/ATTRIBUTION.md)；其余第三方依赖包及数据集遵循各自原许可证。
