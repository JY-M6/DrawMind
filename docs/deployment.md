# 运行与部署

当前已验证本地Demo及SDK导入，尚未部署ECS。项目基线使用Python 3.12和requirements-baseline.txt；快速安装见[README](../README.md)。A3按[当前路线图](roadmap.md)分为启动配置和备份恢复两次交付，本页先记录启动配置准备。

## 配置

| 变量 | 用途 |
| --- | --- |
| HUAWEI_MODE | demo使用预设文本，sdk调用云 |
| HUAWEI_AK HUAWEI_SK | 仅服务端凭证 |
| HUAWEI_PROJECT_ID HUAWEI_REGION | 实际项目与服务区域 |
| HUAWEI_OCR_ENDPOINT | 可选自定义服务节点 |
| SECRET_KEY | 应用密钥，部署替换开发值 |
| MAX_CONTENT_LENGTH_MB | 初版请求体上限，默认12 |
| DRAWMIND_STORAGE_ROOT | 可选存储根目录，包含uploads和outputs；默认项目目录，恢复时建议使用绝对路径 |

环境变量优先于.env已有值。终端若设置HUAWEI_MODE=demo，修改.env后须清除该覆盖再重启。不能把健康接口ok当云识别通过。

## 真实云首张核验

账号操作人确认服务开通、区域、权限和权益；A登记调用次数、费用上限和停止条件。在本机.env填写真实值，用一张授权机械图调用，失败不循环重试，成功后再扩展到10张。原响应、输入关联、文本坐标置信度、失败与耗时去敏保存。

禁止把AK/SK发到聊天或写进截图、仓库和CI。内容、像素、Base64编码大小及EXIF方向拒绝已实现，边界见[T02记录](tasks/T02.md)；非默认方向拒绝不等于自动旋转已实现。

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

需要局域网或反向代理接入时，先明确访问范围和网络规则，再使用--host指定IP；非回环监听被视为主动扩大访问范围，密钥未替换则拒绝启动。通过检查不代表具备公网安全发布条件，当前原型尚无用户身份认证。常规反向代理仍使用回环监听。原有 `python -m waitress --listen=127.0.0.1:5000 app:app` 可运行，但会绕过本页新增检查；不作为本次A3默认命令。

app.py直接启动仍是开发入口，会开启debug且监听0.0.0.0，不用于部署。本次未改变其业务逻辑。

## A3 启动配置验证记录

2026年11月3日，A负责，基线main `74415cd0ab957cef8f14c9bba0af0614994ef7ab`。复用现有Waitress，无新增依赖。专项验证配置错误退出、模式别名、凭证不回显、关闭debug及实际子进程启动后的本地HTTP健康响应与终止。均为离线Demo及固定配置，不调用真实云，不读取个人凭证。

本地结果：启动专项19项通过，全量369项通过；基线核验.py与主链路核验.py通过，包含版本修订、双会话冲突及历史同版Excel。采用PYTHONUTF8=1和工作区内隔离临时目录。远程Windows/Linux CI以PR当前提交记录为准。

服务代码版本由本次PR提交及基线标识追溯，部署时另登记实际候选提交、Python与依赖版本、配置项名称、模式和存储位置，禁止把凭证值纳入版本清单。启动配置已由PR #39合并；本次补齐下一节的本地备份恢复演练，本地验证不标云部署或M5通过。

## A3 停服备份与新目录恢复

2026年11月3日，A交付本地恢复工具 `tools/backup_restore.py`，基线main `c88ea0da7f043c7602ef8edfc6a77a8e0c4537a8`。本部分接续已合并的启动配置PR #39，不代表ECS或公网部署完成。

备份前停止该存储目录的全部服务和写入进程，停止识别、人工修订和导出。工具不自动停止服务，也不能检测所有外部写入者；未停写时不承诺跨文件一致性。SQLite使用只读连接和backup接口，包含已提交的WAL内容，不直接复制活动数据库或遗漏WAL；所有数据库连接显式关闭，避免Windows文件占用。

备份只收集uploads中的任务编号前缀原图，以及outputs中的tasks.sqlite3、任务JSON和OCR原响应JSON；不复制.env、独立凭证文件、代码、无关文件或可重新生成的Excel。要求已有版本数据库；只有早期JSON而没有SQLite的目录应先按现有版本迁移流程处理，不能当成完整版本库备份。失败任务JSON仍备份，数据库及任务JSON对应的原图缺失会拒绝发布备份。

清单记录UTC时间、操作者提供的代码版本、Python版本、各文件字节数和SHA256。代码版本是操作记录，不自动证明备份与当前代码兼容；恢复时须选用匹配的已审核候选版本和依赖。清单无签名，哈希用于检测损坏，不能证明备份来源可信或防止恶意篡改；仅恢复本团队可信本地备份。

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

### 本地恢复演练记录

测试使用隔离合成图和Demo，生成v1原值、v2材料修订、v3不适用及失败任务；模拟云响应明确标记为测试夹具。恢复后逐版本JSON与原响应完全一致，原图及模拟响应字节一致，v1/v2/v3重新生成的十张Excel工作表逐单元格一致。Excel压缩包时间戳可能不同，因此不要求重新生成的xlsx文件哈希相等。图纸库读取最新v3，旧v1修改仍返回409；失败任务可查且导出仍返回409。另用独立进程通过DRAWMIND_STORAGE_ROOT读取恢复结果并导出。

专项负例覆盖篡改文件、缺失文件、非法清单路径、缺失/损坏数据库、缺原图、已有目标及来源内部目标；还验证WAL中已提交的版本进入备份，以及CLI备份、verify、restore和拒绝二次覆盖。首次发现SQLite连接未关闭导致Windows目录重命名失败，已显式关闭并复测。演练不使用现有业务存储、不读取个人凭证、不调用云，不代表异地备份、断电容灾或真实云恢复已验收。

实际结果：恢复专项11项通过；连同启动专项共30项通过；全量380项通过；基线核验.py与主链路核验.py均通过。测试使用PYTHONUTF8=1、工作区隔离目录和本地临时进程。远程Windows/Linux CI以本次PR提交的实际结果为准。A3本地准备完成后，真实部署及发布环境恢复仍需在资源和访问范围确认后另验收。

## ECS拟定验收

T17在资源与预算确认后进行，具体系统、访问方式和端口按实际环境确定，不预先开通收费资源。建议应用监听回环，反向代理及HTTPS受控入口，配最小访问限制。

交付依赖与配置示例、启动停止、健康检查、版本记录、日志、备份恢复和用量记录。关闭debug，去敏错误，保护原图与响应；C按说明复现一张原图、一份修订及同版Excel恢复，B检查保真。三人及答辩展示范围不等于工业生产验收。

离线备份包括注明采集时间与模式的真实录像、去敏响应及静态结果，现场明确是否实时调用。真实输入验收、访问控制和恢复等发布缺口未补齐前，不直接按开发配置部署公网。
