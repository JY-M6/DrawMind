# 工程图本地整页识别、局部复识与开发集回放

## 本地整页识别与全链路验收

在项目环境执行下列命令。已有识别权重可在准备步骤加 `--source 本地文件`。检测、方向模型由固定版本的 RapidOCR 提供，识别与复核共用相同摘要的 PP-OCRv4 识别权重。运行时不下载模型，无需云账号。局部复识和整页模式使用不同的可选依赖清单，安装整页版时不再额外安装 `requirements-ocr.txt`。

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py -m pip install -r requirements.txt -r requirements-local.txt
& $py tools/prepare_local_ocr.py
$env:HUAWEI_MODE = 'local'
& $py serve.py --check
& $py serve.py
```

本地模式始终执行原图复核，`DRAWMIND_OCR_REFINE` 只控制云模式。原图长边按上限 3100 像素处理，返回坐标映射回上传图片。透明区按白底合成。页面上传、图纸库、复核和版本导出仍访问[原有路由](api.md)。白底或连通域条件不满足时保留整页结果。模式和提供方为 `local`、`rapidocr-ppocrv4`，不得合并到云端 `live` 成绩。

批量验收单独启动临时回环 HTTP 服务，无需先运行上面的常驻服务。传入封存文件与尚不存在的输出目录。服务使用隔离存储，禁用代理，上传名固定为 drawing 加图片后缀。输入不含 PDF 文本、真值或样本编号。先验证封存及每页图片摘要，再实测识别、任务回读、图纸库及导出。

```powershell
& $py tools/eval_local_pipeline.py --seal .local_eval/mech40/seal.json --split test --revision-check --out .local_eval/response-01
```

| 路径 | 内容 |
| --- | --- |
| `manifest.json` | 样本到请求和任务的映射、状态码、摘要、耗时、成功数及复核检查结果 |
| `outputs/page-001.ocr.json` | 本机引擎原始四点、文字、置信度及模型信息 |
| `outputs/page-001.json` | 识别 POST 的完整响应，含原图证据、字段、工程条目、问题和区域 |
| `task/`、`export/` | 任务版本 1 的 GET 响应及原始十表 Excel |
| `health.json`、`drawings-*.json` | 模式与版本 1 图纸库分页响应 |
| `revisions/page-001/` | 可选。标记待复核的请求和响应、过期版本冲突、当前及历史回读、版本 2 导出 |
| `predictions.jsonl`、`score.json`、`score.md` | 仅从版本 1 的 POST 转换出的预测与原评分器报告，缺预测页面仍在分母中 |

仅成功页面统计耗时，中位数与最近秩 P95 单位为毫秒。模型在配置检查时预加载。总耗时从 POST 开始到第一次导出收完为止，包括中间任务回读、响应检查与落盘，不含模型初始化、Excel 逐行核对、图纸库查询和可选修订。复核仅在临时库中自动标记待复核，字段值不变，不能代表人工审定。导出检查覆盖任务、版本、来源与字段、问题、证据及条目编号。原始材料和响应留在本机，不进入代码仓库。

## 云模式的局部复识范围

华为云先提供文字块和坐标。打开局部复识后，DrawMind 用上传的原图检查可疑块，CPU 执行 PP-OCRv4 短文本识别。每个任务最多复识 64 个裁剪区域，每个区域最多比较 4 种留白。原图和已有响应留在本机，不另发云请求。没有初始 OCR 框时，这个流程不能从整页发现全部文字。

- 在一般公差表中按右列的偏差位置拆开左列，重读精度标签并检查小数点墨迹。缺标签、同一行有多个候选或同一偏差被多个标签争用时，不根据行序填值。未匹配的表内偏差不分配给视图尺寸。
- 视图内只复查可疑短串。对齐竖排字形，顺时针旋转裁剪区，再按原图坐标给出证据。至少两个尺度高分一致且没有高分冲突才接受。保护高置信的多位数，不允许截短数字。复识分数是字符输出分数，未做概率校准。
- 深度符号不在这份模型的字符表内。孔标注尾部的 `V` 只有在图中同时检测到横线、竖杆和箭头时才恢复为 `↧`。折弯引线、长线交点和密集孔阵按图像几何筛查。所有复识条目均待复核。
- 适用于白底深色、轴对齐的清晰图纸。超过 1200 万像素、白底占比低、连通区域过多时，在线路径保留原处理流程。浅色扫描、倾斜、连笔、表头缺失、方向相反的竖排文字仍可能漏检。单数字与折弯编号容易混淆。
- `2026.12-b0.13` 在视图区核对疑似读成零的直径符号。只在相应字形有斜线两端出头、环内两块留白分居斜线两侧时恢复 Ø。斜线零字体仍可能混淆。前导小数点须同时有独立墨点和多次复识支持，且剩余数字不变。所有纠正均保留原始块并标为待复核。

## 安装和启用

在项目根目录用项目 Python 执行。基础依赖见 `requirements.txt`。以下第一条安装可选依赖，第二条下载并校验模型，第三条只做配置检查。不要把权重、图纸、凭证、个人配置或推理产物提交到仓库。

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py -m pip install -r requirements-ocr.txt
& $py tools/prepare_local_ocr.py
$env:DRAWMIND_OCR_REFINE = '1'
& $py serve.py --check
```

默认开关为 0，Demo 始终跳过模型。云模式要先确认权限、图纸范围和预算。确认后在相同环境重启服务即可使用现有上传接口。启用后若依赖或模型不可用，初始化在发出云请求前失败。离线回放不需要云凭证，也不需要改 `HUAWEI_MODE`。

权重来自 [RapidAI 发布的 rapidocr-onnxruntime 1.4.4](https://pypi.org/project/rapidocr-onnxruntime/1.4.4/) 内的 [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR) 识别模型。发布包标注 Apache-2.0。只提取 `ch_PP-OCRv4_rec_infer.onnx`，10,857,958 字节，SHA-256 为 `48fc40f24f6d2a207a2b1091d3437eb3cc3eb6b676dc3ef9c37384005483683b`。已有相同权重时用 `--source 路径` 离线安装。模型放在 `.local_eval/models/`，推理阶段不联网。未微调权重。

## 如何复核

`tools/replay_local_ocr.py` 只处理全部 dev 样本。映射文件为逗号分隔的 `job_id=sample_id`，同一个编号不能重复。原响应目录中保留对应的 `{job_id}.ocr.json`。原图根目录须与封存件中的相对路径匹配，也可用 `--data-root` 指定已迁移的副本。原图摘要和原响应指纹分别校验或记录，人工映射本身仍需核对。

以下为本轮目录示例。每个输出目录须尚不存在。命令只读原图和原响应，生成预测、评分 JSON 及 Markdown。未使用真值框定位，匹配、计分与 IoU 均沿用原有评分器。

```powershell
$batch = '核验记录/cloud_dev_run'
foreach ($mode in 'rules','geometry','refine') {
    & $py tools/replay_local_ocr.py --seal 核验记录/eval_dev/seal.json --data-root .local_eval/refine --outputs "$batch/outputs" --map-file "$batch/sample_map.txt" --mode $mode --out ".local_eval/review/$mode"
}
```

### 2026 年 12 月 13 日的开发集对照

System76 Thelio Mega R1 生产图纸（2020，CC BY-SA 4.0），`s76-batch1-dev`，real，10 张同模板、同组开发图，113 条工程标注。封存摘要 `e4f9f6aaf0f33cdb5317578c9aa390d6105f2bcfc6ed46f33a56fbe2bde2fba0`。每组使用相同的历史华为云响应。基线取提交 `84a9910` 的规则。其余三组取 `2026.12-b0.12`。全部为离线回放，开发样本已用于调规则，不能作为实时云成绩或独立测试成绩。

| 处理路径 | TP | FP | FN | 精确率 | 召回率 | 微平均 F1 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 旧版文字规则 | 64 | 41 | 49 | 60.95% | 56.64% | 58.72% |
| rules 新版文字规则 | 74 | 41 | 39 | 64.35% | 65.49% | 64.91% |
| geometry 再加图像几何处理 | 76 | 11 | 37 | 87.36% | 67.26% | 76.00% |
| refine 再加 PP-OCRv4 | 113 | 7 | 0 | 94.17% | 100% | 97.00% |

单靠文字规则补回了 10 行角度公差。图像几何处理恢复了两条深度标注，并减少了误报。模型多找回的 37 条中，30 条来自相同的三行精度标签，另 7 条是线性尺寸。剔除通用公差后，原有 73 条的 TP/FP/FN 从 64/41/9 变为 73/7/0。完整方案中匹配条目的 IoU≥0.5 为 113/113，仍有 4 张图含误报。零件号、比例共 20 项保持全对，名称、材料没有正例。

主要缺口是独立的多模板图纸和新一轮经授权的端到端验证。新增训练数据应按模板和零件家族隔离，保留未参与调参的测试集。复识只辅助人工复核，不能据此直接用于加工。

## Project Egress 本地整页回归

[公开包](https://github.com/JY-M6/DrawMind/releases/tag/ocr-assets-v1) 内含同一项目 30 张图，384 条初标，尚待三人交叉复核。按这组错误改过规则后，即使封存分组仍为 test，也只能作为已见样本回归。图片来自矢量原图，未覆盖低清扫描等场景。本轮未微调模型、未调用云端，未修改评分器。沿用 replay 标记。

| 路径 | 命中 | 误报 | 漏报 | 工程条目 F1 | 基础字段 F1 |
| --- | ---: | ---: | ---: | ---: | ---: |
| b0.12，原始 2000 像素上限 | 218 | 141 | 166 | 58.68% | 87.50% |
| b0.13，同一批 OCR 框和文字 | 313 | 34 | 71 | 85.64% | 98.33% |
| b0.13，3100 像素上限，重跑整页 | 337 | 32 | 47 | 89.51% | 94.83% |

提高检测分辨率后，直径命中 60/72，线性尺寸命中 210/238，图名命中从 29/30 降至 25/30。螺纹仅命中 2/6，跨行孔深和沉孔组合仍易漏读。System76 原 10 张开发图使用原有云响应回放，复识后仍为 113/7/0。各来源须分开报告。

### 复现整页对照

按上文准备项目环境和权重。将 apollo-public-v1.zip 解压到 .local_eval/apollo 下。整页工具单独使用 RapidOCR 自带的检测、方向模型和已校验的本地识别权重，不改变 Flask 的默认配置。目录须为新路径，报告包含原始文字、坐标和预测，请留在本地。

```powershell
& $py -m pip install rapidocr-onnxruntime==1.4.4
foreach ($side in 2000,3100) {
    & $py tools/eval_local_page.py --seal .local_eval/apollo/test-v1/seal.json --split test --max-side $side --out ".local_eval/apollo/run-$side"
}
```
