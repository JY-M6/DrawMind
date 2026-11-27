# 工程图标注实验数据 · System76 Thelio Mega R1（25 张）

本目录是 B 侧「真实工程图预标注 → 人工复核」试点的**完整可复现材料**：
矢量 PDF 原件、机器草案、人工标注草案、校准版，以及生成工作台与校验草案的工具。
底图、叠加图、工作台 HTML 是生成物，按下面的重建命令本地生成。

> **这不是数据集，也不能算成绩。**
> 25 份标注全部是 `human_draft`、`label_version=0`、`reviewers=[]`、`review_status=unreviewed`。
> `tools/annotation_draft.py gate` 对每一份都会阻断。它们只能作为「预标注校准集」，
> 不能进 test split、不能计入识别准确率。

## 交付口径：只保留源数据与固定签发输入，不追踪生成产物

仓库的 `data/.gitignore` 为 `*`，只有显式强制追踪的源文件与签发真值输入进库：

- **移出 Git 追踪的生成物**：`screen/batch/overlay/*.png`、`screen/batch/img/*.png`、`pilot_s76/sample_2400.png`，以及 `工作台_*.html` / `通用工作台_25图.html` / `index.html` / `标注工作台.html` / `通用标注工作台.html` 均属可本地重建产物，已通过 `git rm --cached` 移出 PR #42 索引。
- **固定保存的首批签发资产**：`data/incoming/truth/` 下保留 **10 份签发 JSONL + 10 张原版签发底图（`truth/img/*.png`）+ `签名记录.json` + `SHA256SUMS.txt`**。由于不同主机 Poppler 版本重渲可能导致 PNG 像素字节差异（2026-11-23 复审验证 Poppler 25.07.0 重渲仅 1/25 张哈希与初版一致），为保证 `image_sha256`、`file_sha256` 与 `gate` 长期可核验，原版 10 张签发底图以二进制精确锁定在 `truth/img/` 中。
- **统一校验与确定性打包**：运行 `data/incoming/pilot_s76/package_signed_truth.py --verify --out <zip>` 可一键验证全部 21 份签发文件哈希（含 LF 行尾检查）、图像尺寸、`dev` 口径与 `annotation_draft.py gate` 10/10 通过，并写出确定性 SHA256 的打包件。
- **不进库测试产物**：e2e 跑出来的 `*_工具自测.jsonl` 与 `入库清单_格式预览.jsonl` 属临时测试产物。

若只想本地重建（例如换机器或图纸更新），三步：

```bash
# 1. PDF → img/ + drafts/ + overlay/ + index.html + manifest.json（需 poppler 的 pdftoppm）
python data/incoming/screen/make_batch.py

# 2. 25 个单图工作台 + 25 图通用工作台（需 Pillow）
#    --preload-dir 让工作台预载 batch1-final-113 的定稿候选（113 条），
#    另外 15 张没有定稿的图自动回退到机器草案
python data/incoming/pilot_s76/build_workbench.py \
  --manifest data/incoming/screen/batch/manifest.json \
  --out-dir data/incoming/screen/batch \
  --preload-dir data/incoming/batch1-final-113

# 3. 可发给队友的通用工作台（任意图纸，不绑定本数据集）
python data/incoming/pilot_s76/build_workbench.py --generic
# 4. 校验并打包首批已签发真值（无需 Poppler，直接验证 truth/ 与 truth/img/）
python data/incoming/pilot_s76/package_signed_truth.py --verify --out 核验记录/batch1-truth-signed-v1.zip
```

Windows 下若使用系统 Python 复用项目虚拟环境依赖，设置 `PYTHONPATH="$PWD\.venv\Lib\site-packages"` 与 `PYTHONUTF8="1"`（Linux/macOS 直接用 `.venv/bin/python`）。第 1 步只覆盖机器产物，
`truth/`、`calibrated/` 与 `pilot_s76/` 下的标注资产不会被改动。`build_workbench.py` 已合并工作台结构化字段保留修复（拖动/缩放框并导出时完整保留 `quantity`、`tolerance`、`thread`、`fit_code`、`depth`、`through` 等字段）。

重渲与校验所需的脚本都在库内：`screen/make_batch.py`（渲染 + 草案 + 叠加图 + 总览）、
`screen/verify_batch.py`（PDF / 底图 sha256 校验）、`screen/fetch_missing.py`（补取被限流的原件）、
`screen/candidate_pool.json` 与 `pilot_s76/build_workbench.py`。取图需要代理时设 `DM_PROXY`，
脚本不写死任何本机代理或凭证；叠加图字体有跨平台兜底。

## 目录结构

```
data/incoming/
├── screen/
│   ├── pdfs/                      25 份矢量 PDF 原件（CC BY-SA 4.0）
│   ├── candidate_pool.json        候选池元数据：零件号、Commons 链接、PDF sha256
│   └── batch/
│       ├── manifest.json          25 张的零件号 / 底图 / 草案 / sha256 / 条目数
│       ├── drafts/                25 份机器草案（来自 PDF 文字层，未人工核对）
│       ├── img/                   25 张 2400px 底图（本地重建产物，不入库）
│       ├── overlay/               25 张编号叠加图（本地重建产物，不入库）
│       ├── index.html             25 张总览（本地重建产物，不入库）
│       ├── 工作台_<零件号>.html    25 个单图工作台（本地重建产物，不入库）
│       └── 通用工作台_25图.html    25 图通用工作台（本地重建产物，不入库）
├── batch1-final-113/              第一批未校准定稿（10 份、113 条，coarse，A/C 共用）
├── truth/                         第一批已签发真值（10 份、113 条 + 10 张原版底图 img/ + 签名记录.json + SHA256SUMS.txt）
├── pilot_s76/                     工具源码（含 package_signed_truth.py）+ 草案 + Playwright 测试
├── calibrated/                    25 份补过框校准留痕的草案（coarse → manual，125 条旧口径）
├── provenance.json                许可链与取图记录（含 clarity 教训）
├── 复核人指引.md                   给两名复核人的操作说明
├── ATTRIBUTION.md                 署名与许可
└── README.md                      本文件
```

## 复核口径：第一批 10 张 = 113 条（2026-11-18 定案）

11-08 曾按 125 条定案；11-13 逐图放大核对后改为 **113 条**。定稿候选在
`batch1-final-113/`（10 份，A/C 共用），工作台预载已指向它。

| 零件号 | 125 版 | 113 版 | 差异原因 |
| --- | ---: | ---: | --- |
| MGAALU-018004 | 18 | 14 | `1` `2` `3` `4` 是 Bend Table 的折弯 ID（引线指向折弯线，无尺寸界线），转观察 |
| MGAALU-019002 | 12 | 10 | `2` `1` 同上 |
| MGAALU-023001 | 21 | 16 | `2` `1` `4` `3` `5` 同上 |
| MGAALU-026001 | 23 | 22 | `2X Ø9.0 ↧1.0` 是同一条引线注释，合为一条；其余 9 条按完整原文补全 |
| 其余 6 张 | 51 | 51 | 一致 |
| **合计** | **125** | **113** | |

为什么改：`pilot_s76/` 的人工导出把 Bend Table 的 ID 标成了
`type=linear, unit=mm, value=N`。放大原图看，这些数字只有引线指向折弯线，没有尺寸界线、
双箭头和单位，旁边的 `10.2` / `11.6` / `108.3` 才是真尺寸；026001 的 `2X Ø9.0 ↧1.0`
在图上就是一行斜注释。125 版保留作追溯，不再作为复核清单。

`batch1-final-113/` 同时统一了单位：线性 / 直径 / 螺纹 / 线性公差为 `mm`，
`ANGLE` 角度公差为 `deg`（图纸标题栏 `TOLERANCES UNLESS OTHERWISE SPECIFIED: MM`）。

`screen/batch/manifest.json` 与总览页里的是**机器草案**条目数，仅作追溯，不作为复核口径。

## 第一批已签发：113 条（2026-11-22）

`batch1-final-113/` 本身是**未校准定稿**（113 条 `coarse`），直接对它签发会被闸门拒绝。实际签发用的是复核人导出的校准稿：

- **输入**：A 侧校准导出 `s76-*_A校准草案.jsonl`，113 条 `manual`，`calibration.by = JY-M6`、`recorded_by = Codex`、`coordinates_changed = false`；内容与 `batch1-final-113/` 逐条一致，只多框精度与校准留痕。
- **交叉证据**：C 侧包与 A 侧包的 113 条条目、框坐标、`manual` 精度逐条一致；两包 SHA256 分别为 `bec435ed…a801d9b0`（A）、`92fb5b27…d4e3431cb`（C）。
- **复核人**：`JY-M6` + `nirvana894466`；标注者 `teammateB` 不是复核人。
- **结果**：`data/incoming/truth/` 10 份、113 条（含 `truth/img/` 10 张原版签发底图与 `SHA256SUMS.txt`），`review_status = approved`、`label_version = 1`、`promoted_from = human_draft`，`gate` 10/10 通过。逐份哈希、来源包与核验结论见 `truth/签名记录.json`。

首批 10 张已签发真值与本批其余 15 张同属 System76 Thelio Mega R1 同源产品图纸，**当前已按「首批已签发，用于 dev 开发校准」口径入库，不可进 test split，也不计入独立测试准确率**；`batch1-final-113/` 保留为可追溯的定稿基线。

## 签发范围：只签已复核的 10 张

`calibrated/` 有 25 份，但第一批只复核了 10 张。直接 `--commit` 会把另外 15 张没看过的图
一起签发成真值，所以必须带范围名单：

```bash
python data/incoming/pilot_s76/promote_batch.py \
  --scope-file data/incoming/review_scope_batch1.json \
  --reviewer 复核人甲 --reviewer 复核人乙 --commit
```

名单里写不存在的零件号会直接拒绝，不会猜、不会跳过。名单外的文件不产生任何输出。
**一个名单项只能匹配一份草案**：像 `PART` 同时匹配 `PART_A.jsonl` / `PART_B.jsonl` 时
会拒绝并列出候选，改写成完整文件名即可。

不加 `--force` 时发布走**原子的不覆盖写入**：即使另一批签发在 gate 通过之后、
发布之前抢先写了同名真值，本批也只会失败并回滚，不会把别人的成果覆盖掉；
只有显式 `--force` 才允许覆盖，且覆盖前会备份旧真值。

同一正式目录的所有签发（普通 / `--force`）共用一把 **OS 级进程间锁**
`.<正式目录名>.promote.lock`（Linux `flock` / Windows `msvcrt` 字节锁），覆盖
staging → gate → 发布 → 回滚全程：两个批次串行执行，A 的回滚不会按路径删掉 B 刚签发
的成果。互斥只由系统锁保证，**不看锁文件内容、不按时间戳接管**——持锁进程只要活着
就永不被撤销；进程退出（含被 kill）由系统自动释放，无需等 15 分钟。锁文件里的
`pid`/`at` 仅供排查，用完保留不删，**文件存在不代表仍被锁定，不要手动删除它**。
等待上限默认 300 秒，可用 `--lock-timeout` 调整，任何等待分支超时都明确拒绝而非
空转（空锁文件、读不懂的内容都不影响互斥）。

发布阶段若中途失败且自动回滚没做完（例如 Windows 恢复旧真值被拒绝），旧真值备份会
保留到 `data/incoming/.promote_recovery_<时间>/`，同目录的 `恢复说明.json` 写明每份备份
该恢复到哪个路径；该目录按 `data/.gitignore` 忽略，不会误提交，也**不会随暂存目录一起删掉**。

## 快速开始

```bash
# 1. 看总览，选一张
start data/incoming/screen/batch/index.html

# 2. 单张标注（已预载草案，核对/改框/导出）
start "data/incoming/screen/batch/工作台_MGAALU-001001.html"

# 3. 只有一个文件、要标任意图纸（发给队友用这个）
start "data/incoming/generic/通用标注工作台.html"

# 4. 校验某份草案（结构）
python tools/annotation_draft.py check --draft data/incoming/calibrated/MGAALU-001001_标注草案.jsonl

# 5. 真值闸门（会阻断，这是设计）
python tools/annotation_draft.py gate --draft data/incoming/calibrated/MGAALU-001001_标注草案.jsonl
```

## 这批数据是怎么来的

1. **来源**：System76 公开发布的 Thelio Mega R1 生产图纸（2020），Commons 上 CC BY-SA 4.0；
   `screen/candidate_pool.json` 记录了每份 PDF 的原始链接与 sha256。
2. **取框**：不用视觉识别、不用云 OCR，直接读 PDF 内嵌文字层的逐词 bbox（`pdftotext -bbox`），
   再按版面规则聚类。这样做是为了**避免真值与预测同源**——被测解析器不参与生成框。
3. **人工**：标注者 `teammateB` 逐条核对原文/类型/字段，并在会话中确认框已复核；
   `calibrated/*.jsonl` 的 `calibration.via` 如实写明是批次工具代写（非逐条点击）。
4. **签字**：尚未进行。需要两名与标注者不同的人 `promote`，见 `复核人指引.md`。

## 已知限制

- **25 张同产品、同模板、同绘制人**，必须整批一个 `group`，不能拆 train/test；
- 文字层比栅格 OCR 干净，用它当人工标注基准会**高估**识别成绩；
- `MGAALU-018004` 有两份导出（`标注草案` 14 条 / `标注end` 18 条），**采用 `标注end`**；
  曾有一份误命名为 018004、内容实为 019002 的中版，已删除，019002 以
  `MGAALU-019002_标注草案.jsonl` 为准；
- 首批 10 张原版签发底图固定保存在 `truth/img/`；本地重渲全量 25 张底图时，`pilot_s76/sample_2400.png` 对应 001001，其余在 `screen/batch/img/`。

## 测试

`pilot_s76/test_*.cjs` 共 10 组 Playwright 端到端测试（工作台交互、导出、存储降级、
换图绑定、框拖动与结构化字段保留 `[A]-[D]`、通用模式等），依赖本机 Edge/Chromium 与本地生成的工作台 HTML。若在新克隆仓库尚未生成工作台 HTML，可先运行上文 `build_workbench.py`：

```bash
cd data/incoming/pilot_s76
node test_drag_box.cjs      # 单组
for t in test_*.cjs; do node "$t"; done   # 全部
```

跑测试会在同级目录写出 `*_工具自测.jsonl`（测试产物，不入库）。

## 许可

图纸原件与基于图纸的衍生图（`img/`、`overlay/`、工作台内嵌底图）为 **CC BY-SA 4.0**，
署名与条款见 `ATTRIBUTION.md`。工具源码沿用仓库自身许可。
