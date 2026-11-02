# DrawMind

**基于华为云的机械工程图纸智能理解与辅助校核平台**

[![基础验证](https://github.com/JY-M6/DrawMind/actions/workflows/ci.yml/badge.svg)](https://github.com/JY-M6/DrawMind/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![开发状态](https://img.shields.io/badge/开发状态-初版迭代中-8A641D)

[快速开始](#快速开始) · [当前状态](#当前状态) · [团队分工](#团队分工) · [执行路线图](docs/roadmap.md) · [文档导航](#文档导航)

DrawMind 面向二维机械零件图的资料管理与教学实训，将基础字段、工程标注和技术要求转为结构化记录。团队沿用现有 Flask 初版，逐步补齐真实OCR、版面与工程语义解析、原图证据定位、人工复核和独立评测。

## 当前状态

**更新于2026年11月2日。当前是可在本机运行的阶段性原型，主线已具备识别接入、结构解析、证据查看、基础字段复核与同版导出；真实图纸云识别、独立评测和云部署尚未完成整体验收。**

本次状态核对基于主线 `44785cd`。下表的“已合并”指代码进入主线，不等于真实业务效果或里程碑已经通过。

| 能力 | 主线状态 | 已有证据与限制 |
| --- | --- | --- |
| 页面、模式及原图证据 | 已合并 | Demo与真实提供方分开标识；支持缩放、来源块定位、真实四点和原图尺寸，Demo标注不是OCR证据 |
| 华为云OCR接入 | 已合并，真实样本验收未完成 | 北京四曾完成1张合成机械图的真实调用、32个文字块及导出；不能据此报告识别准确率 |
| 上传与失败保护 | 已合并 | 校验图片内容与后缀；保存脱敏失败记录；SDK失败不回退Demo，失败任务禁止导出 |
| 区域与跨块公差解析 T06 | 已合并 | 原图尺寸传入解析器，Demo占位坐标不参与真实区域复核；真实图纸方向和复杂表达仍待验证 |
| 公差、螺纹、粗糙度校核 T09 | 已合并基础规则 | 有正反例与来源关联；仅检查已实现的信息及表达，不判断设计正确性，规则审计修复仍有待审PR |
| 基础字段修订与持久化 T10 | 已合并 | SQLite不可变版本、原值/原文保留、当前与历史读取、原子版本检查和409保护；工程条目人工编辑未实现 |
| 人工复核页面 T11 | 已合并 | 确认、修订、不适用及冲突重载；手工区域可保存，但尚未执行区域重解析 |
| 同版Excel T12 | 已合并，Demo范围C验收通过 | 十张工作表保留字段、问题、证据、工程条目和修订历史；下载绑定页面版本，三份实际Excel逐项检查22/22通过 |
| 主链路验收 T13 | 已合并A侧脚本，Demo页面范围通过 | HTTP覆盖正常、疑点、失败、并发200/409与历史十表导出；C完成真实双浏览器冲突9/9，均不代表真实云效果验收 |
| 数据转换、分组封存 T08 | 工具已合并 | Cadsy转换及许可/摘要/分组检查工具可用；尚无已授权真实20张数据集的完整封存与三人交叉标注记录 |
| 独立评分 T14 | 基础评分工具已合并 | 评分骨架和演示集验证已落地；未完成真实预测评分，演示分数不能当项目准确率，增强功能待审 |
| 图纸库、小批量及部署 | 未验收 | T15/T16等待主链路依赖；CodeArts实操、Skills关联云服务、云部署和恢复演练仍待补齐 |

### 验证证据

- 主线 `44785cd` 的Windows/Linux CI均通过，见[对应Actions记录](https://github.com/JY-M6/DrawMind/actions/runs/41383309406)。T08/T14合并记录为201项测试通过；此数字是开发回归数量，不是识别准确率。
- C的[T12十表验收记录](https://github.com/JY-M6/DrawMind/pull/16#issuecomment-6554438157)和[T13页面验收记录](https://github.com/JY-M6/DrawMind/pull/17#issuecomment-6555539290)记录了实际浏览器、版本和导出检查，范围均为本机Demo。
- A的[B规则整合回归 PR #22](https://github.com/JY-M6/DrawMind/pull/22)新增8项跨模块测试，全量170项及HTTP主链路通过；该分支尚未合并，测试数与主线不能相加或混写。

### 待审工作

以下为本次核对时状态，后续以各PR实时页面为准。

| PR | 内容 | 当前边界 |
| --- | --- | --- |
| [#18](https://github.com/JY-M6/DrawMind/pull/18) | A 云OCR输入像素与Base64体积检查 | 待合并；128项离线测试通过，无新增云调用 |
| [#21](https://github.com/JY-M6/DrawMind/pull/21) | B 证据定位、分层指标及报告对照 | 待审；不作为主线已具备能力 |
| [#22](https://github.com/JY-M6/DrawMind/pull/22) | A 新B规则经修订与历史导出的集成回归 | 待审；只新增测试和记录 |
| [#23](https://github.com/JY-M6/DrawMind/pull/23) | B 规则版本递增至2026.11-b0.2 | 待审；主线版本以代码实际值为准 |
| [#24](https://github.com/JY-M6/DrawMind/pull/24) | B T09漏项及区域/坐标契约审计修复 | 待审；不能将已知审计范围写成全部验收通过 |

### 当前放行缺口

1. T02/M1仍缺至少10张有合法来源的真实输入、关联输出与真实云失败证据；不把合成图或模拟响应算成真实样本。
2. T06/T08仍缺20张真实开发图、来源授权、分组封存及交叉标注；T09复杂表达与实际图纸验证待补。
3. T13/M3仍未整体验收。Demo闭环通过不能代替真实OCR、算法审计及新合并版本的全链路验收；暂不据此放行T15。
4. 没有正式独立准确率、端到端P95耗时或实测成本收益；CodeArts、Skills云服务关联和云端部署尚无完整验收证据。
5. 团队已报名赛题1；已准备阶段性材料草稿，合照及文档版式核验未完成，尚无有效作品提交回执，不宣称已取得代金券领取资格。

详细依据见[T02](docs/tasks/T02.md)、[T09](docs/tasks/T09.md)、[T10](docs/tasks/T10.md)、[T12](docs/tasks/T12.md)、[T13](docs/tasks/T13.md)、[T08](docs/tasks/T08.md)、[T14](docs/tasks/T14.md)及[本届赛事要求](docs/competition-resources.md)。历史接管记录保留原日期，不作为当前状态的替代。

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

图中图纸库与查询仍为目标能力，其余模块的实现及验收边界见[架构说明](docs/architecture.md)。辅助校核只检查信息完整性与识别可靠性，设计正确性仍由工程人员判断。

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
