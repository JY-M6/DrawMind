# DrawMind

**基于华为云的机械工程图纸智能理解与辅助校核平台**

[![基础验证](https://github.com/JY-M6/DrawMind/actions/workflows/ci.yml/badge.svg)](https://github.com/JY-M6/DrawMind/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![开发状态](https://img.shields.io/badge/开发状态-初版迭代中-8A641D)

[快速开始](#快速开始) · [当前状态](#当前状态) · [团队分工](#团队分工) · [执行路线图](docs/roadmap.md) · [文档导航](#文档导航)

DrawMind 面向二维机械零件图的资料管理与教学实训，将基础字段、工程标注和技术要求转为结构化记录。团队沿用现有 Flask 初版，逐步补齐真实OCR、版面与工程语义解析、原图证据定位、人工复核和独立评测。

## 从这里开始

**后续任务只看[当前路线图](docs/roadmap.md)，已做工作看[完成记录](docs/progress.md)。**

当前保留Flask与二维机械零件图范围。A1查询、#21评分增强、A2方向保护及A3本地启动/恢复工具均已合并。11月4日主线07c546a离线380项与两项HTTP核验通过，详见[完成记录](docs/progress.md)。真实图纸效果和云部署未整体验收。A/B/C独立开发，小功能提交PR由负责人审核，不互等前置任务。

## 可选的原图局部复识

[安装、回放和评测边界](docs/local-ocr.md)说明如何用轻量 PP-OCRv4 复核竖排数字、公差标签等疑点。默认关闭，历史响应可完全离线重跑。

需要直接识别本机图片时，安装 `requirements-local.txt` 并校验权重，设置 `HUAWEI_MODE=local`。沿用同一套 Flask 页面、接口、图纸库和 Excel。见[本地整页识别与全链路验收](docs/local-ocr.md#本地整页识别与全链路验收)。默认仍为 Demo。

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

图中查询后端已实现，图纸库页面按C板块任务接线；其余模块的实现及验收边界见[架构说明](docs/architecture.md)。辅助校核只检查信息完整性与识别可靠性，设计正确性仍由工程人员判断。

## 快速开始

建议使用Python 3.12和Node.js 20以上版本；Node用于页面消费与HTTP回归测试，无需额外npm依赖。本地基线在Windows核验，离线CI使用Windows和Linux。私有仓库需要先取得访问权限。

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
.\.venv\Scripts\python.exe serve.py --check
.\.venv\Scripts\python.exe serve.py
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
HUAWEI_MODE=demo .venv/bin/python serve.py --check
HUAWEI_MODE=demo .venv/bin/python serve.py
```

### 真实OCR

在本机`.env`配置`HUAWEI_MODE=sdk`、`HUAWEI_AK`、`HUAWEI_SK`、`HUAWEI_PROJECT_ID`及`HUAWEI_REGION`。先确认服务开通、权限、区域、授权图纸和调用预算，再调用云服务；真实密钥只保存在服务端。

PowerShell若设置过Demo覆盖，先运行`Remove-Item Env:HUAWEI_MODE -ErrorAction SilentlyContinue`清除当前终端覆盖，再重启服务。健康接口的`ok`不代表云识别通过。详见[运行与部署](docs/deployment.md)。

`serve.py --check`只检查配置，不调用云、不验证余额或权限；默认服务仅监听本机并关闭debug。停服备份、哈希校验和新目录恢复命令见[恢复操作说明](docs/deployment.md#a3-停服备份与新目录恢复)，恢复数据通过可选DRAWMIND_STORAGE_ROOT指定。

## 本地验证

以下命令运行基线测试、依赖检查和短时HTTP核验；核验脚本强制Demo和空云凭证，结束后自动关闭服务。

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe .\基线核验.py
.\.venv\Scripts\python.exe .\主链路核验.py
```

Linux使用`.venv/bin/python`替换路径。生成的`核验记录/`不提交。`requirements.txt`声明依赖范围，`requirements-baseline.txt`记录可复现版本；本次新增Pillow 13.0.0用于图片解码校验，依赖变更应通过PR验证。

## 团队分工

| 岗位 | 主责 | 交叉验收 |
| --- | --- | --- |
| A 后端与云 | 云调用、OCR标准化、任务版本、保存导出和部署 | B检查数据契约，C验证端到端；A协调技术集成 |
| B 算法与评测 | 区域关联、工程规则、校核、数据与独立评测 | A验证接入，C检查来源；真值三人共同确认 |
| C 前端与验证 | 上传状态、证据交互、复核、图纸库与浏览器测试 | A检查坐标与保存，B检查语义；各人供稿，C整合演示 |

你承担A，主责后端与云；团队继续使用A/B/C代号，GitHub账号在邀请协作时补齐。三人均承担技术任务、标注与材料供稿，详见[团队协作](docs/team.md)和[贡献规范](CONTRIBUTING.md)。

## 文档导航

| 文档 | 用途 |
| --- | --- |
| [现有API](docs/api.md) | 路由、响应、失败与未实现接口 |
| [字段与解析契约](docs/contracts/fields.md) | B提供的字段、条目、来源与校核规则（待会签） |
| [标注与评分规范](docs/annotation.md) | 真值标注、交叉复核与TP/FP/FN口径 |
| [架构](docs/architecture.md) | 当前结构、目标改进与边界 |
| [运行与部署](docs/deployment.md) | 环境、模式和拟定部署验收 |
| [团队协作](docs/team.md) | 主责、交接和验收 |
| [路线图](docs/roadmap.md) | 独立任务入口、进度与发布验收 |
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
services/                 OCR 工程解析 校核 版本存储与Excel
templates/ static/        初版页面和资源
tests/                    基线测试
docs/                     执行 评测和协作说明
examples/                 合成图纸及生成脚本
基线核验.py               短时HTTP和问题复现
主链路核验.py             隔离HTTP主链路与双会话冲突
tools/                    数据转换 封存和评分工具
requirements-baseline.txt 首次环境依赖版本
```

## 范围与授权

新版聚焦二维机械零件图。初版电气示例与测试作为历史资产保留在 `examples/` 和 `static/samples/`，页面示例图纸已只保留机械零件图，不代表新版支持电路图。复杂装配、DWG、三维重建和自动判定设计正确性暂不纳入。

仓库为私有团队项目，暂未授予开源许可证。正式公开或比赛提交前确认代码、图纸及素材授权，并核验当届要求；目标值和实测成绩分别标注。
