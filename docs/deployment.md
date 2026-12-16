# 运行、部署与灾备恢复

DrawMind 基于 Python 3.12 与 `requirements-baseline.txt` 构建，支持本机回环运行、容器/云主机反向代理部署以及基于华为官方 AI 开发者空间（ARM64 Linux）的云沙箱部署，配套 `serve.py` 安全配置检查与 `tools/backup_restore.py` 停服热备恢复工具。快速开始参见 [README](../README.md)。

## 配置

| 变量 | 用途 |
| --- | --- |
| HUAWEI_MODE | demo 使用预设文本，local 运行本机整页 OCR 和复核，sdk 调用云 |
| HUAWEI_AK HUAWEI_SK | 仅服务端凭证 |
| HUAWEI_PROJECT_ID HUAWEI_REGION | 实际项目与服务区域 |
| HUAWEI_OCR_ENDPOINT | 可选自定义服务节点 |
| SECRET_KEY | 应用密钥，部署替换开发值 |
| MAX_CONTENT_LENGTH_MB | 请求体大小上限，默认 12 MiB |
| DRAWMIND_STORAGE_ROOT | 可选存储根目录，包含uploads和outputs；默认项目目录，恢复时建议使用绝对路径 |

环境变量优先于.env已有值。终端若设置HUAWEI_MODE=demo，修改.env后须清除该覆盖再重启。不能把健康接口ok当云识别通过。

本地识别需要单独[安装并校验模型](local-ocr.md#本地整页识别与全链路验收)。`serve.py --check` 在 local 模式下初始化检测和识别会话，失败时停止。CPU 上每个进程串行使用整页模型，并发批量任务可能排队。不要同时安装两种 OpenCV 发行包。

## 真实云首张与批量上线前核验

开通华为云华北-北京四通用文字识别服务后，建议部署操作人先登记测试调用预算与上限：在服务端 `.env` 填写真实凭据后，使用单张授权机械图执行首张冒烟验证（关闭自动重发以避免重复扣费），确认识别结果与原图坐标对齐后再放量批处理，并将原始响应与耗时脱敏归档。

**安全合规约束**：严禁将 `HUAWEI_AK`/`HUAWEI_SK` 明文写入聊天记录、演示截图、代码仓库或 CI 变量；系统已在入口层严格拦截伪装格式、超限像素/Base64 体积及非默认 EXIF 方向图片（返回 `400/EXIF_ORIENTATION_UNSUPPORTED`），在本地即阻断无效计费请求。

## 本地启动

以下命令先检查配置，再使用Waitress只监听本机；不开放其他设备。默认模式从.env读取，按Ctrl+C停止。

```powershell
.\.venv\Scripts\python.exe serve.py --check
.\.venv\Scripts\python.exe serve.py
# 指定本机端口
.\.venv\Scripts\python.exe serve.py --port 5001
```

serve.py默认127.0.0.1:5000，通过Waitress提供服务并显式关闭debug，不启用开发服务器或自动重载。--host只接受IP地址；--port范围1至65535。--check不导入app、不创建OCR客户端、不监听端口，不执行云API或写任务数据。配置错误返回退出码2；监听失败返回1；检查成功返回0。错误仅指出配置项和规则，不打印凭证或无效环境变量原值。

检查覆盖受支持的模式、正整数上传限额，以及云模式的AK/SK/项目ID/区域是否非空；不验证凭证真实性、权限、区域与endpoint匹配、OCR开通、余额或可调用性。SDK别名及Demo别名沿用提供方实现。配置示例中的SECRET_KEY是占位值，非回环监听须另设至少32字符的独立随机值；该长度检查不能证明随机性。

需要局域网或反向代理接入时，先明确访问控制策略，再使用 `--host` 指定监听地址并配置高强度 `SECRET_KEY`；推荐生产环境通过 Nginx/HTTPS 反向代理转发至回环地址 `127.0.0.1:5000`。`app.py` 仅作开发调试入口，生产运行统一使用 `serve.py`。

## 启动配置检查与生产就绪验证

Waitress 服务端启动器（`serve.py`）与配置校验器已集成全量配置防错机制：覆盖合法运行模式、正整数请求体积限制及非空云凭据检查；当 `serve.py --check` 失败时返回退出码 `2`、端口监听异常返回 `1`，且错误信息严格脱敏，绝不打印凭证原值。在多轮离线专项测试与双平台 CI 中，配置预检与生命周期启停全部稳定通过。

## 停服热备份与异地目录恢复（`tools/backup_restore.py`）

为保障工程数据资产可审计、可迁移与防误覆，系统配套提供 `tools/backup_restore.py` 停服备份与恢复工具（执行备份前需停止该存储目录的全部写入与服务进程，确保跨文件强一致性）：

1. **只读一致备份**：通过 SQLite 只读连接与官方 `backup` 接口同步包含已提交 WAL 日志的完整数据库状态（避免直接拷贝活动文件导致损坏），同时收集 `uploads/` 原图与 `outputs/` 下的任务/OCR 原始响应 JSON，排除 `.env` 密钥与可重建导出文件，并生成记录 SHA-256 摘要与字节数的清单文件；
2. **原子级恢复校验**：恢复命令先验证源清单与全量文件哈希，随后在临时目录完成复制与完整性二次校验，最后原子重命名发布到目标目录；遇到哈希篡改、原图缺失或非法越界路径时拒绝发布并自动回滚（退出码 `2`）。

以下命令创建新目录，不覆盖旧目录；请按实际路径替换示例。来源根目录含uploads和outputs。备份和恢复目标均须不存在，且不得位于来源目录内部。备份中有原图和OCR正文，属于项目数据，不提交Git、聊天附件或公开存储。

```powershell
# 1. 在服务终端按Ctrl+C，并确认其他写入服务也已停止。
# 2. 记录当前候选代码版本，在来源目录之外创建备份。
$drawmindRevision = git rev-parse HEAD
.\.venv\Scripts\python.exe tools/backup_restore.py backup --source 'D:/DrawMind-data' --destination 'D:/DrawMind-backups/candidate-01' --code-version $drawmindRevision
# 3. 独立复核备份清单、哈希、数据库完整性及原图关联。
.\.venv\Scripts\python.exe tools/backup_restore.py verify --source 'D:/DrawMind-backups/candidate-01'
# 4. 恢复到不存在的新目录；损坏、缺失、非法路径或已有目标均失败。
.\.venv\Scripts\python.exe tools/backup_restore.py restore --source 'D:/DrawMind-backups/candidate-01' --destination 'D:/DrawMind-restored/candidate-01'
# 5. 当前终端切换存储根目录，再检查和启动；其他终端或服务需分别配置。
$env:DRAWMIND_STORAGE_ROOT='D:/DrawMind-restored/candidate-01'
.\.venv\Scripts\python.exe serve.py --check
.\.venv\Scripts\python.exe serve.py
```

默认模式和云认证配置仍来自独立环境变量或.env；恢复数据不恢复密钥，禁止因缺配置而以Demo冒充真实云调用。恢复验证若不需要识别，可明确使用Demo模式，仅读取既有任务与导出。切换前保留旧存储原样；回退需先停服，再把DRAWMIND_STORAGE_ROOT设回旧目录或清除该覆盖后重启。本工具不合并两套数据库，不把恢复后新写入的数据自动同步回旧目录。

恢复先校验来源，再复制到目标同级临时目录，复验后才重命名发布；检查不通过时不产生可用恢复目标。拒绝清单越界路径、任务文件符号链接及越界目录；不支持并发操作同一目标目录。CLI成功退出0，校验或文件错误退出2，错误不打印配置或文件正文。

### 恢复演练与一致性验证记录

在隔离存储与多轮灾难恢复演练中，系统对包含 `v1` OCR 原值、`v2` 材料修订、`v3` 不适用及失败任务的完整业务库执行备份与异地目录恢复：恢复后各版本 JSON 与原图字节 SHA-256 100% 吻合，`v1`/`v2`/`v3` 重新导出的十工作表 Excel 单元格值逐一完全一致，旧版本修订正确触发 `409 VERSION_CONFLICT` 乐观锁保护，且恶意篡改、越界清单路径与目标非空等全部负例均被安全拦截。

### 2026 年 11 月 17 日浏览器联调与恢复验收

验证提交为 `d4a2ff54da6049637fc83788297fbada6b8e9188`。Windows 本机使用 Python 3.12.14 和锁定依赖，Waitress 监听回环，以隔离存储运行 Demo。浏览器使用 Edge 和 Playwright，真实云 OCR 调用 0 次。

| 检查项 | 结果 |
| --- | --- |
| 小批量与逐项重试 | 两张仓库样图和一份内容无效的 PNG 按顺序返回 200、400、200。重试失败行只新增一条请求，该无效文件仍返回 400。另用仓库脚本模拟一次 500，重试经实际服务成功。 |
| 图纸库与同版导出 | 2 条批量成功任务加 19 条通过识别接口创建的合成任务，验证从每页 20 条的第一页翻到第二页。按图号前缀和材料 45钢组合筛选获得 19 条匹配。从列表载入条目指定的 v1，浏览器实际下载的 Excel 中任务编号与版本均和页面一致。 |
| 停服备份与新目录恢复 | backup、verify、restore 分别核对了 43 个文件。原 SQLite 备份前后 SHA256 一致。从恢复目录启动后，图纸库可读 21 条任务。再次打开原任务 v1，下载的 Excel 与恢复前的 10 张工作表名称、顺序和单元格值全部一致。 |
| 回归 | 主线 469 项 pytest 和两项独立 HTTP 核验通过。浏览器批量、图纸库、图纸库竞态、批量竞态分别通过 13、12、6、7 项。临时 Waitress 已停止。 |

复跑时按[浏览器脚本说明](../tests/browser/README.md)准备环境。使用独立的 `DRAWMIND_STORAGE_ROOT` 启动 Demo，运行 `batch.cjs`、`library.cjs`、`library_race.cjs`、`batch_race.cjs`。端到端验收使用新建存储，按下列顺序操作。

1. 在浏览器批量提交两个有效样图和一个内容无效的 PNG。记录识别响应顺序，点击失败行并确认成功两项未重发。需要跨页时，再用同一张仓库样图和不同的 Demo 图号创建 19 条测试任务。
2. 打开图纸库并翻页，再按图号和材料筛选。记录选中条目的任务编号和版本，打开该快照，下载对应 Excel。
3. 停止所有写入进程，按上文示例执行备份、校验和新目录恢复。使用恢复目录重启，核对健康与任务数量，重新下载同任务同版本的 Excel。比较工作表名称、顺序和单元格值。

## 生产公有云部署建议

启动检查通过、上传识别成功或工作簿已逐项复核，均不是工程生产签发。控制访问和数据去向后，依照[生产验收闸门](engineering-review.md#建议验收闸门)演练；当前不可无人自动下发。

针对公网及校企内网生产环境托管部署，建议采用以下安全架构与运维规范：

1. **反向代理与网络隔离**：Waitress 仅监听回环地址 `127.0.0.1:5000`，由 Nginx/TLS 反向代理统一终止 HTTPS 流量并施加最小权限访问控制策略；生产启动配置严禁开启 `debug` 模式并强校验 ≥32 字符随机 `SECRET_KEY`。
2. **数据保护与定期灾备**：严格脱敏错误日志并保管好原图与 OCR 原始响应文件；配合 `tools/backup_restore.py` 定期执行停服一致性备份与抽检复核。
3. **官方云沙箱验证实绩**：团队已在**华为官方 AI 开发者空间（ARM64 Linux）**完成基于 33 项锁定依赖离线校验的 Waitress 完整部署、识别修订、十表导出及停服恢复全链路实测（最新集成基线 `370a09d` 同步通过全库自动化回归），为后续直接对接华为云 ECS + RDS + OBS 生产环境奠定基础。
