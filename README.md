# DrawMind

**基于华为云的机械工程图纸智能理解与辅助校核平台**

[![基础验证](https://github.com/JY-M6/DrawMind/actions/workflows/ci.yml/badge.svg)](https://github.com/JY-M6/DrawMind/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![开发状态](https://img.shields.io/badge/开发状态-初版迭代中-8A641D)

[快速开始](#快速开始) · [当前状态](#当前状态) · [团队分工](#团队分工) · [执行路线图](docs/roadmap.md) · [文档导航](#文档导航)

DrawMind 面向二维机械零件图的资料管理与教学实训，将基础字段、工程标注和技术要求转为结构化记录。团队沿用现有 Flask 初版，逐步补齐真实OCR、版面与工程语义解析、原图证据定位、人工复核和独立评测。

## 当前状态

沿用初版Flask底座，10月17日补上传校验与失败记录，10月21日整合C的结果工作台与证据视图。下表区分历史基线和本次验证；远程CI实际结果见顶部徽章和Actions页面。

| 能力 | 状态 | 验证范围 |
| --- | --- | --- |
| 页面和健康接口 | 已核验 | 本地HTTP返回200；C 完成浏览器交互验收，见[C接管记录](docs/C接管记录.md) |
| 模式与示例标识 | 已核验 | 结果区按服务端 provider 区分真实识别与演示样例，完整度不再与准确率混用 |
| 原图证据视图 | 已核验 | 缩放平移、文字块与字段联动定位；坐标来源分级为 OCR 输出 / 示例标注 / 不可用 |
| Demo上传、规则及JSON保存 | 已核验 | 使用预设文本，不识别图片内容 |
| Excel下载 | 已核验 | 工作簿可打开，3个工作表存在，标题与结果一致 |
| 自动化测试 | 本地26项通过 | 原有8项加18项上传、失败处理回归；当前修复远程CI待验证 |
| 华为云SDK适配 | 首次真实调用通过 | 北京四、1张合成机械图、32个文本块，JSON及Excel验证；不代表业务准确率 |
| 上传与失败处理 | 已补本地回归 | 图片内容及后缀匹配、失败记录与脱敏提示、失败任务禁止导出 |
| 校核与人工修订 | 待开发 | 字段来源仍为临时匹配，精确来源和版本复核按P0任务推进 |
| 图纸库、小批量及独立评测 | 待开发 | 主链路稳定后推进 |

当前缺口包括OCR原响应及polygon保留不足、字段来源仍为临时匹配、部分工程语义丢失和人工修订未实现。C已修正展示评分与进度口径。历史9份输出均为Demo；新增真实调用为合成样例联调，尚无独立业务准确率成绩。T02验收见[任务记录](docs/tasks/T02.md)，交接边界见[A接管记录](docs/A接管记录.md)与[C接管记录](docs/C接管记录.md)。

2026年10月13日已核对[本届中国区创新赛规则与资源](docs/competition-resources.md)，用户确认团队已报名赛题1。须实际使用CodeArts代码智能体并落实云端开发部署要求；目前这些赛事要求仍未验收。T01进度见[任务记录](docs/tasks/T01.md)。

## 应用链路

```mermaid
flowchart LR
    A[二维机械零件图] --> B[华为云 OCR]
    B --> C[文本 坐标 置信度]
    C --> D[版面与工程语义解析]
    D --> E[信息完整性与可靠性校核]
    E --> F[原图证据与人工复核]
    F --> G[结构化版本]
    G --> H[Excel 导出]
    G --> I[图纸库与查询]
```

这是目标链路，当前实现及限制见[架构说明](docs/architecture.md)。辅助校核只检查信息完整性与识别可靠性，设计正确性仍由工程人员判断。

## 快速开始

建议使用Python 3.12；本地基线在Windows核验，离线CI使用Windows和Linux。私有仓库需要先取得访问权限。

### Windows PowerShell

以下命令克隆仓库，在项目内建立虚拟环境并安装已记录的基线依赖，不修改系统Python。复制命令只在首次创建空配置时执行，已有个人`.env`时跳过。

```powershell
git clone https://github.com/JY-M6/DrawMind.git
cd DrawMind
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-baseline.txt
Copy-Item .env.example .env
```

以下命令在当前终端启用Demo并只监听本机回环地址；按Ctrl+C结束。

```powershell
$env:HUAWEI_MODE = 'demo'
.\.venv\Scripts\python.exe -m waitress --listen=127.0.0.1:5000 app:app
```

访问[http://127.0.0.1:5000](http://127.0.0.1:5000)。Python指向系统占位程序时，用已安装的Python 3.12绝对路径创建虚拟环境。

### Linux

以下命令创建项目环境并启动本机Demo；已有`.env`时跳过复制。

```bash
git clone https://github.com/JY-M6/DrawMind.git
cd DrawMind
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-baseline.txt
cp .env.example .env
HUAWEI_MODE=demo .venv/bin/python -m waitress --listen=127.0.0.1:5000 app:app
```

### 真实OCR

在本机`.env`配置`HUAWEI_MODE=sdk`、`HUAWEI_AK`、`HUAWEI_SK`、`HUAWEI_PROJECT_ID`及`HUAWEI_REGION`。先确认服务开通、权限、区域、授权图纸和调用预算，再调用云服务；真实密钥只保存在服务端。

PowerShell若设置过Demo覆盖，先运行`Remove-Item Env:HUAWEI_MODE -ErrorAction SilentlyContinue`清除当前终端覆盖，再重启服务。健康接口的`ok`不代表云识别通过。详见[运行与部署](docs/deployment.md)。

## 本地验证

以下命令运行基线测试、依赖检查和短时HTTP核验；核验脚本强制Demo和空云凭证，结束后自动关闭服务。

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe .\基线核验.py
```

Linux使用`.venv/bin/python`替换路径。生成的`核验记录/`不提交。`requirements.txt`声明依赖范围，`requirements-baseline.txt`记录可复现版本；本次新增Pillow 13.0.0用于图片解码校验，依赖变更应通过PR验证。

## 团队分工

| 岗位 | 主责 | 交叉验收 |
| --- | --- | --- |
| A 后端与云 | 云调用、OCR标准化、任务版本、保存导出和部署 | B检查数据契约，C验证端到端；A协调技术集成 |
| B 算法与评测 | 区域关联、工程规则、校核、数据与独立评测 | A验证接入，C检查来源；真值三人共同确认 |
| C 前端与验证 | 上传状态、证据交互、复核、图纸库与浏览器测试 | A检查坐标与保存，B检查语义；各人供稿，C整合演示 |

你承担A，主责后端与云；团队继续使用A/B/C代号，GitHub账号在邀请协作时补齐。三人均承担技术任务、标注与材料供稿，详见[团队协作](docs/team.md)和[贡献规范](CONTRIBUTING.md)。

## 开发阶段

| 阶段 | 目标 | 放行依据 |
| --- | --- | --- |
| 第1周 M1 | 接管、真实OCR及契约 | 10张真实输入和失败记录，样例可联调 |
| 第2周 M2 | 区域解析和证据 | 20张开发图结构化结果，测试清单封存 |
| 第3周 M3 | 修订、校核与同版导出 | 正常、疑点、失败、冲突闭环通过 |
| 第4周 M4 | 评测及P1 | 冻结待评代码，独立报告和图纸库小批量验收 |
| 第5周 M5 | 部署与稳定性 | 部署回归、备份恢复和离线演示 |
| 第6周 M6 | 冻结和彩排 | 材料同版、三人签认、两次完整彩排 |

周次按启动日相对编制，截止日期与每人投入待确认。P0识别复核闭环优先；P1为图纸库和小批量；模型、PDF和存储云化为P2。T01—T23详见[路线图](docs/roadmap.md)。

## 文档导航

| 文档 | 用途 |
| --- | --- |
| [现有API](docs/api.md) | 路由、响应、失败与未实现接口 |
| [字段与解析契约](docs/contracts/fields.md) | B提供的字段、条目、来源与校核规则（待会签） |
| [标注与评分规范](docs/annotation.md) | 真值标注、交叉复核与TP/FP/FN口径 |
| [架构](docs/architecture.md) | 当前结构、目标改进与边界 |
| [运行与部署](docs/deployment.md) | 环境、模式和拟定部署验收 |
| [团队协作](docs/team.md) | 主责、交接和验收 |
| [路线图](docs/roadmap.md) | 阶段任务及依赖 |
| [评测](docs/evaluation.md) | 数据合法性、分组、冻结和指标 |
| [数据集评估](docs/datasets.md) | 外部数据源、许可与合成数据边界 |
| [答辩](docs/competition.md) | 团队贡献、演示和交付 |
| [接管记录](docs/A接管记录.md) | 基线结果及已确认缺口 |
| [页面核验记录](docs/C接管记录.md) | 页面与示例模式核验、已修项、验证证据与阻塞 |
| [示例来源](examples/README.md) | 合成图纸与历史素材说明 |
| [安全说明](SECURITY.md) | 凭证、图纸和问题报告 |

## 项目目录

```text
.github/                  离线CI与Issue PR模板
app.py config.py          Flask入口和配置
services/                 OCR 规则提取与Excel
templates/ static/        初版页面和资源
tests/                    基线测试
docs/                     执行 评测和协作说明
examples/                 合成图纸及生成脚本
基线核验.py               短时HTTP和问题复现
requirements-baseline.txt 首次环境依赖版本
```

## 范围与授权

新版聚焦二维机械零件图。初版电气示例与测试作为历史资产保留在 `examples/` 和 `static/samples/`，页面示例图纸已只保留机械零件图，不代表新版支持电路图。复杂装配、DWG、三维重建和自动判定设计正确性暂不纳入。

仓库为私有团队项目，暂未授予开源许可证。正式公开或比赛提交前确认代码、图纸及素材授权，并核验当届要求；目标值和实测成绩分别标注。
