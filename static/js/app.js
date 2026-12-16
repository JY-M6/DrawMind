(() => {
  "use strict";

  const config = window.APP_CONFIG || {};
  const samples = Array.isArray(config.samples) ? config.samples : [];
  const state = {
    file: null,
    previewUrl: "",
    jobId: "",
    payload: null,
    sampleId: "",
    document: null,
    review: { field: null, baseline: "", candidate: null },
    fieldFilter: "all",
    fieldQuery: "",
    snapshot: null,
    region: { value: null },
    batch: { items: [], busy: false, runId: 0 },
    library: { page: 1, pageSize: 20, total: 0, items: [] },
    evidence: { viewer: null, items: [], indexById: {}, sourceKind: "unknown", sourceLabel: "" },
  };

  let processToken = 0;
  let toastTimer = null;
  let requestSeq = 0;            // 每次提交递增，用于丢弃过期回写
  let documentSeq = 0;           // 每次渲染新结果 +1，用于丢弃过期保存回写
  let reviewRequestSeq = 0;      // 每次复核保存 +1，用于丢弃同任务并发旧响应
  let regionRequestSeq = 0;      // 每次区域提交 +1
  let evidenceObjectUrl = "";    // 当前证据图持有的 object URL
  let reviewBusy = false;        // 复核 PATCH 在途时锁定动作
  let libraryQuerySeq = 0;       // 图纸库筛选/分页请求代次
  let archiveLoadSeq = 0;        // 历史任务载入请求代次
  let taskIntentSeq = 0;         // 用户发起新识别/切换任务的意图代次
  let batchRunSeq = 0;           // 每轮批量识别递增，拒绝旧批次回写
  let libraryReturnFocus = null; // 图纸库关闭后恢复焦点

  const form = document.getElementById("recognize-form");
  const fileInput = document.getElementById("file-input");
  const dropZone = document.getElementById("drop-zone");
  const previewWrap = document.getElementById("preview-wrap");
  const preview = document.getElementById("preview");
  const fileName = document.getElementById("file-name");
  const fileSize = document.getElementById("file-size");
  const demoText = document.getElementById("demo-text");
  const submitButton = document.getElementById("submit-button");
  const buttonLabel = submitButton.querySelector(".button-label");
  const buttonSpinner = submitButton.querySelector(".button-spinner");
  const formMessage = document.getElementById("form-message");
  const clearButton = document.getElementById("clear-button");
  const batchPanel = document.getElementById("batch-panel");
  const batchSummary = document.getElementById("batch-summary");
  const batchList = document.getElementById("batch-list");
  const batchExport = document.getElementById("batch-export");
  const batchClear = document.getElementById("batch-clear");
  const sampleButtons = Array.from(document.querySelectorAll("[data-sample-id]"));
  const progressItems = Array.from(document.querySelectorAll(".progress-item"));
  const processStrip = document.getElementById("process-strip");
  const processNote = document.getElementById("process-note");
  const processItems = Array.from(document.querySelectorAll(".process-item"));
  const emptyState = document.getElementById("empty-state");
  const resultContent = document.getElementById("result-content");
  const resultPanel = document.getElementById("result-panel");
  const resultFileName = document.getElementById("result-file-name");
  const resultTitle = document.getElementById("result-title");
  const resultTaskId = document.getElementById("result-task-id");
  const resultVersion = document.getElementById("result-version");
  const docIssueCount = document.getElementById("doc-issue-count");
  const docIssueSummary = document.getElementById("doc-issue-summary");
  const issueTabCount = document.getElementById("issue-tab-count");
  const issueSummary = document.getElementById("issue-summary");
  const issueList = document.getElementById("issue-list");
  const qualityScore = document.getElementById("quality-score");
  const qualityBar = document.getElementById("quality-bar");
  const metricProvider = document.getElementById("metric-provider");
  const metricMode = document.getElementById("metric-mode");
  const metricBlocks = document.getElementById("metric-blocks");
  const metricConfidence = document.getElementById("metric-confidence");
  const metricFields = document.getElementById("metric-fields");
  const metricImage = document.getElementById("metric-image");
  const metricEvidence = document.getElementById("metric-evidence");
  const fieldList = document.getElementById("field-list");
  const fieldCount = document.getElementById("field-count");
  const fieldFilters = Array.from(document.querySelectorAll("[data-field-filter]"));
  const fieldSearch = document.getElementById("field-search");
  const reviewProgress = document.getElementById("review-progress");
  const fieldMissingCount = document.getElementById("field-missing-count");
  const fieldWarningCount = document.getElementById("field-warning-count");
  const fieldNext = document.getElementById("field-next");
  const evidenceCount = document.getElementById("evidence-count");
  const resultStatus = document.getElementById("result-status");
  const reviewBlock = document.getElementById("review-block");
  const reviewFieldTarget = document.getElementById("review-field-target");
  const reviewFieldId = document.getElementById("review-field-id");
  const reviewPresenceWrap = document.getElementById("review-presence-wrap");
  const reviewPresence = document.getElementById("review-presence");
  const reviewState = document.getElementById("review-state");
  const reviewDirty = document.getElementById("review-dirty");
  const reviewValue = document.getElementById("review-value");
  const reviewValueLabel = document.getElementById("review-value-label");
  const engineeringTools = document.getElementById("engineering-review-tools");
  const engineeringSummary = document.getElementById("engineering-review-summary");
  const engineeringOptions = document.getElementById("engineering-review-options");
  const engineeringNote = document.getElementById("engineering-review-note");
  const engineeringReason = document.getElementById("engineering-reason");
  const engineeringAdd = document.getElementById("engineering-add");
  const engineeringAnchor = document.getElementById("engineering-anchor");
  const engineeringReopen = document.getElementById("engineering-reopen");
  const reviewOriginal = document.getElementById("review-original");
  const reviewRaw = document.getElementById("review-raw");
  const reviewOrigin = document.getElementById("review-origin");
  const reviewSource = document.getElementById("review-source");
  const reviewUnit = document.getElementById("review-unit");
  const reviewMessage = document.getElementById("review-message");
  const reviewReload = document.getElementById("review-reload");
  const reviewConfirm = document.getElementById("review-confirm");
  const reviewSave = document.getElementById("review-save");
  const reviewNa = document.getElementById("review-na");
  const reviewCancel = document.getElementById("review-cancel");
  const candidatePanel = document.getElementById("candidate-panel");
  const candidateList = document.getElementById("candidate-list");
  const regionBar = document.getElementById("region-bar");
  const regionInfo = document.getElementById("region-info");
  const regionSubmit = document.getElementById("region-submit");
  const regionClear = document.getElementById("region-clear");
  const regionMessage = document.getElementById("region-message");
  const resultTableBody = document.getElementById("result-table-body");
  const evidenceViewport = document.getElementById("evidence-viewport");
  const evidenceStage = document.getElementById("evidence-stage");
  const evidenceImage = document.getElementById("evidence-image");
  const evidenceSvg = document.getElementById("evidence-svg");
  const evidenceTip = document.getElementById("evidence-tip");
  const evidenceList = document.getElementById("evidence-list");
  const evidenceInspector = document.getElementById("evidence-inspector");
  const evidenceSource = document.getElementById("evidence-source");
  const evidenceNote = document.getElementById("evidence-note");
  const evidenceZoom = document.getElementById("evidence-zoom");
  const evidenceStatus = document.getElementById("evidence-status");
  const rawText = document.getElementById("raw-text");
  const jsonText = document.getElementById("json-text");
  const copyButton = document.getElementById("copy-button");
  const exportButton = document.getElementById("export-button");
  const toast = document.getElementById("toast");
  const pageAlert = document.getElementById("page-alert");
  const pageAlertText = document.getElementById("page-alert-text");
  const pageAlertClose = document.getElementById("page-alert-close");
  const resultTabs = Array.from(document.querySelectorAll(".result-tabs [role=tab]"));
  const mobilePaneButtons = Array.from(document.querySelectorAll("[data-pane-target]"));
  const panes = Array.from(document.querySelectorAll(".layout > .pane"));
  const libraryButton = document.getElementById("library-button");
  const libraryDialog = document.getElementById("library-dialog");
  const libraryClose = document.getElementById("library-close");
  const libraryFilters = document.getElementById("library-filters");
  const libraryReset = document.getElementById("library-reset");
  const libraryDrawingNumber = document.getElementById("library-drawing-number");
  const libraryName = document.getElementById("library-name");
  const libraryMaterial = document.getElementById("library-material");
  const libraryPageSize = document.getElementById("library-page-size");
  const libraryStatus = document.getElementById("library-status");
  const libraryBody = document.getElementById("library-body");
  const libraryTotal = document.getElementById("library-total");
  const libraryPage = document.getElementById("library-page");
  const libraryPrev = document.getElementById("library-prev");
  const libraryNext = document.getElementById("library-next");

  const MODE_TEXT = { local: "本地识别", live: "真实识别", replay: "缓存回放", demo: "演示样例" };
  const PROVIDER_TEXT = { "rapidocr-ppocrv4": "本地 PP-OCRv4", demo: "内置样例", "huaweicloud-ocr": "华为云 OCR", "huaweicloud-ocr+ppocrv4": "华为云 + 本地复识" };
  // 字段类型的中文名兜底：避免在页面上直接显示英文枚举
  const FIELD_LABELS = {
    drawing_number: "图号", part_number: "零件号", title: "名称", material: "材料", scale: "比例",
    linear_dimension: "线性尺寸", linear: "线性尺寸", diameter: "直径", radius: "半径", angle: "角度",
    thread: "螺纹", roughness: "表面粗糙度", tolerance: "公差", fit_code: "配合代号",
    chamfer: "倒角", technical_requirement: "技术要求",
  };
  const labelOf = (field) => field.type_label || FIELD_LABELS[field.type] || field.type;
  const SOURCE_TEXT = { ocr: "OCR 输出", annotation: "示例标注", none: "不可用", loading: "准备中" };

  const CARD_META = {
    "标题": ["题", "#246bfd", "#edf3ff"],
    "零件号": ["号", "#17a9b7", "#e7f8fa"],
    "尺寸": ["尺", "#e88b2d", "#fff4e7"],
    "材料": ["材", "#20a46b", "#e9f8f1"],
    "备注/技术要求": ["注", "#8a5cf6", "#f2edff"],
    "数量": ["量", "#0f8b8d", "#e7f7f7"],
    "表面处理": ["面", "#d75868", "#ffedf0"],
    "设备编号": ["设", "#246bfd", "#edf3ff"],
    "额定电压": ["压", "#e88b2d", "#fff4e7"],
    "导线规格": ["线", "#20a46b", "#e9f8f1"],
    "功能": ["功", "#8a5cf6", "#f2edff"],
  };

  function showToast(message) {
    if (!toast) return;
    toast.textContent = message;
    toast.classList.add("show");
    window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(() => toast.classList.remove("show"), 2200);
  }

  function showPageAlert(message, kind = "error") {
    if (!pageAlert || !pageAlertText || !message) return;
    pageAlertText.textContent = message;
    pageAlert.className = "page-alert is-" + kind;
    pageAlert.hidden = false;
  }

  function hidePageAlert() {
    if (!pageAlert) return;
    pageAlert.hidden = true;
  }

  function setMessage(message, isError = true) {
    formMessage.textContent = message || "";
    formMessage.style.color = isError ? "#d75868" : "#20a46b";
    if (!message) hidePageAlert();
    else if (isError) showPageAlert(message, "error");
    else hidePageAlert();
  }

  function humanSize(bytes) {
    if (!Number.isFinite(bytes)) return "";
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / 1024 / 1024).toFixed(2)} MB`;
  }

  function resetPreviewUrl() {
    if (state.previewUrl) {
      URL.revokeObjectURL(state.previewUrl);
      state.previewUrl = "";
    }
  }

  function setSampleActive(sampleId) {
    sampleButtons.forEach((button) => {
      button.classList.toggle("active", button.dataset.sampleId === sampleId);
    });
  }

  function markTaskIntent() {
    taskIntentSeq += 1;
  }

  function guardTaskSwitch() {
    if (state.batch.busy) {
      const message = "批量识别正在进行，请等待完成后再切换任务。";
      showPageAlert(message, "error");
      if (libraryDialog && !libraryDialog.hidden) setLibraryStatusText(message, "error");
      return false;
    }
    if (reviewBusy) {
      const message = "当前字段正在保存，请等待完成后再切换任务。";
      showPageAlert(message, "error");
      if (libraryDialog && !libraryDialog.hidden) setLibraryStatusText(message, "error");
      return false;
    }
    if (isReviewDirty()) {
      const message = "当前字段有未保存修改，请先保存或取消后再切换任务。";
      showPageAlert(message, "error");
      if (libraryDialog && !libraryDialog.hidden) setLibraryStatusText(message, "error");
      return false;
    }
    return true;
  }

  function showFile(file, sampleId = "") {
    if (!file) return;
    const allowed = /\.(png|jpe?g|bmp|tiff?|webp)$/i.test(file.name);
    if (!allowed) {
      state.file = null;
      setMessage("仅支持 PNG、JPG、BMP、TIFF、WEBP 图片。");
      return;
    }
    if (!guardTaskSwitch()) return;
    markTaskIntent();
    if (state.batch.items.length) clearBatch();
    state.file = file;
    state.sampleId = sampleId;
    setSampleActive(sampleId);
    fileName.textContent = file.name;
    fileSize.textContent = humanSize(file.size);
    previewWrap.classList.remove("hidden");
    resetPreviewUrl();
    // 尺寸不再缓存在全局：每次识别都用本次请求的快照重新量取，避免切图后沿用上一张的尺寸。
    state.previewUrl = URL.createObjectURL(file);
    preview.src = state.previewUrl;
    setMessage("");
  }

  function clearBatch() {
    batchRunSeq += 1;
    state.batch.items = [];
    state.batch.busy = false;
    state.batch.runId = 0;
    if (batchList) batchList.replaceChildren();
    if (batchPanel) batchPanel.hidden = true;
    if (batchSummary) batchSummary.textContent = "0 项";
    if (batchExport) batchExport.disabled = true;
    setLoading(false);
  }

  function renderBatch() {
    const items = state.batch.items;
    if (!batchPanel || !batchList) return;
    batchPanel.hidden = items.length < 2;
    batchList.replaceChildren();
    const counts = items.reduce((acc, item) => {
      acc.total += 1;
      acc[item.status] = (acc[item.status] || 0) + 1;
      return acc;
    }, { total: 0, queued: 0, processing: 0, success: 0, failed: 0 });
    if (batchSummary) {
      batchSummary.textContent = "共 " + counts.total + " 项 · 成功 " + counts.success +
        " · 失败 " + counts.failed + " · 待处理 " + (counts.queued + counts.processing);
    }
    if (batchExport) batchExport.disabled = counts.success === 0;
    if (batchClear) batchClear.disabled = state.batch.busy;
    syncLibraryBatchState();
    const statusText = { queued: "待处理", processing: "识别中", success: "已完成", failed: "失败" };
    items.forEach((item) => {
      const li = document.createElement("li");
      li.className = "batch-item";
      li.dataset.status = item.status;
      li.dataset.batchId = item.id;
      const main = document.createElement("span");
      main.className = "batch-item-main";
      const name = document.createElement("strong");
      name.textContent = item.file.name;
      const meta = document.createElement("small");
      meta.textContent = humanSize(item.file.size) + (item.error ? " · " + item.error : "");
      main.append(name, meta);
      const status = document.createElement("span");
      status.className = "batch-item-status";
      status.textContent = statusText[item.status] || item.status;
      const action = document.createElement("button");
      action.type = "button";
      action.className = "btn batch-item-action";
      if (item.status === "success") {
        action.textContent = "打开";
        action.addEventListener("click", () => openBatchItem(item));
      } else if (item.status === "failed") {
        action.textContent = "重试";
        action.addEventListener("click", () => runBatch());
      } else {
        action.hidden = true;
      }
      li.append(main, status, action);
      batchList.appendChild(li);
    });
  }

  function batchFieldValue(payload, type) {
    if (!payload) return "";
    const fields = Array.isArray(payload.fields)
      ? payload.fields
      : (payload.result && Array.isArray(payload.result.fields) ? payload.result.fields : []);
    const field = fields.find((item) => item.type === type && item.value !== null && item.value !== undefined);
    return field ? String(field.value) : "";
  }

  function csvCell(value) {
    const text = value === null || value === undefined ? "" : String(value);
    return '"' + text.replace(/"/g, '""') + '"';
  }

  function exportBatchSummary() {
    const items = state.batch.items.filter((item) => item.status === "success");
    if (!items.length) return;
    const rows = [[
      "序号", "文件名", "处理状态", "任务编号", "结果版本", "图号", "名称", "材料", "完整度", "问题数", "错误原因",
    ]];
    state.batch.items.forEach((item, index) => {
      const payload = item.payload || {};
      const task = payload.task || {};
      const completeness = payload.completeness || (payload.result && payload.result.completeness) || {};
      const issues = Array.isArray(payload.issues)
        ? payload.issues
        : (payload.result && Array.isArray(payload.result.issues) ? payload.result.issues : []);
      rows.push([
        String(index + 1),
        item.file.name,
        item.status === "success" ? "已完成" : (item.status === "failed" ? "失败" : "待处理"),
        payload.job_id || task.task_id || "",
        payload.result_version || task.result_version || "",
        batchFieldValue(payload, "drawing_number"),
        batchFieldValue(payload, "title"),
        batchFieldValue(payload, "material"),
        (completeness.numerator === undefined ? "" : completeness.numerator) + "/" +
          (completeness.denominator === undefined ? "" : completeness.denominator),
        String(issues.length),
        item.error || "",
      ]);
    });
    const csv = "\ufeff" + rows.map((row) => row.map(csvCell).join(",")).join("\r\n");
    const blob = new Blob([csv], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    const stamp = new Date().toISOString().replace(/[-:T]/g, "").slice(0, 14);
    link.href = url;
    link.download = "DrawMind_批量汇总_" + stamp + ".csv";
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  function showFiles(files) {
    const list = Array.from(files || []);
    if (!list.length) return;
    if (!guardTaskSwitch()) return;
    markTaskIntent();
    const valid = list.filter((file) => /\.(png|jpe?g|bmp|tiff?|webp)$/i.test(file.name));
    const invalid = list.length - valid.length;
    if (!valid.length) {
      setMessage("仅支持 PNG、JPG、BMP、TIFF、WEBP 图片。");
      return;
    }
    if (valid.length === 1) {
      showFile(valid[0]);
      if (invalid) setMessage("已忽略 " + invalid + " 个不支持的文件。");
      return;
    }
    clearBatch();
    state.file = null;
    state.sampleId = "";
    setSampleActive("");
    resetPreviewUrl();
    if (previewWrap) previewWrap.classList.add("hidden");
    state.batch.items = valid.map((file, index) => ({
      id: "batch-" + Date.now() + "-" + index,
      file,
      status: "queued",
      payload: null,
      error: "",
    }));
    renderBatch();
    setMessage("已选择 " + valid.length + " 张图纸，将按顺序识别。" +
      (invalid ? " 已忽略 " + invalid + " 个不支持的文件。" : ""), false);
    setLoading(false);
  }

  function openBatchItem(item) {
    if (!item || item.status !== "success" || !item.payload) return false;
    if (!guardTaskSwitch()) return false;
    markTaskIntent();
    const snapshot = {
      id: ++requestSeq,
      objectUrl: URL.createObjectURL(item.file),
      sampleId: "",
      fileName: item.file.name,
      demoText: demoText ? demoText.value : "",
    };
    state.file = item.file;
    state.sampleId = "";
    closeReview();
    clearRegion();
    renderResult(item.payload, snapshot);
    setMobilePane("center");
    setMessage("已打开：" + item.file.name, false);
    return true;
  }

  async function recognizeBatchItem(item) {
    const formData = new FormData();
    formData.append("file", item.file);
    const demo = demoText ? demoText.value : "";
    if (demo) formData.append("demo_text", demo);
    const response = await fetch("/api/recognize", { method: "POST", body: formData });
    const payload = await response.json().catch(function () { return {}; });
    if (!response.ok) throw new Error(payload.error || "识别失败");
    return payload;
  }

  async function runBatch() {
    if (state.batch.busy || state.batch.items.length < 2) return;
    const queueItems = state.batch.items;
    const targets = queueItems.filter((item) => item.status !== "success");
    if (!targets.length) {
      setMessage("批量任务已全部完成。", false);
      return;
    }
    const runId = ++batchRunSeq;
    const intentSeq = taskIntentSeq;
    const isCurrentRun = () => state.batch.runId === runId &&
      state.batch.items === queueItems && taskIntentSeq === intentSeq;
    state.batch.runId = runId;
    state.batch.busy = true;
    setLoading(true);
    setMessage("正在按顺序识别 " + targets.length + " 张图纸…", false);
    startProcessAnimation();
    renderBatch();
    let lastSuccess = null;
    for (const item of targets) {
      if (!isCurrentRun()) return;
      item.status = "processing";
      item.error = "";
      renderBatch();
      try {
        const payload = await recognizeBatchItem(item);
        // 队列被清空、任务意图变化或另一轮批量启动后，旧响应只能丢弃。
        if (!isCurrentRun()) return;
        item.payload = payload;
        item.status = "success";
        lastSuccess = item;
      } catch (error) {
        if (!isCurrentRun()) return;
        item.status = "failed";
        item.error = error.message || "识别失败";
      }
      renderBatch();
    }
    if (!isCurrentRun()) return;
    state.batch.busy = false;
    state.batch.runId = 0;
    renderBatch();
    setLoading(false);
    const failed = queueItems.filter((item) => item.status === "failed").length;
    if (lastSuccess) {
      completeProcessAnimation();
      const opened = openBatchItem(lastSuccess);
      const summary = "批量完成：" + (queueItems.length - failed) + " 成功，" + failed + " 失败。";
      if (opened) setMessage(summary, failed > 0);
      else setMessage("批量识别已完成，但当前复核未保存或仍在处理中，结果未切换。", true);
    } else {
      processToken += 1;
      processStrip.classList.add("hidden");
      setMessage("批量识别未成功，请查看逐项错误后重试。");
    }
  }

  async function loadSample(sampleId) {
    const sample = samples.find((item) => item.id === sampleId);
    if (!sample) return;
    try {
      setMessage("正在加载示例图纸...", false);
      const response = await fetch(sample.url, { cache: "no-store" });
      if (!response.ok) throw new Error("示例图片加载失败。");
      const blob = await response.blob();
      const file = new File([blob], sample.filename, { type: blob.type || "image/png" });
      if (demoText) demoText.value = sample.text || demoText.value;
      showFile(file, sample.id);
      setMessage(`已加载：${sample.name}`, false);
      showToast("示例已加载");
    } catch (error) {
      setMessage(error.message || "示例加载失败。");
    }
  }

  // 同步接口只有「已提交 / 已返回」两个可观测事实，除本地校验外不推进阶段。
  function startProcessAnimation() {
    processToken += 1;
    processStrip.classList.remove("hidden");
    processItems.forEach((item) => { item.className = "process-item"; });
    processStrip.querySelector('[data-process="upload"]').classList.add("done");
    ["ocr", "parse", "done"].forEach((stage) => {
      processStrip.querySelector(`[data-process="${stage}"]`).classList.add("waiting");
    });
    if (processNote) {
      processNote.textContent = "正在识别，请稍候…";
    }
    progressItems.forEach((item) => item.classList.remove("active"));
    progressItems[0].classList.add("active");
    progressItems[1].classList.add("active");
  }

  function completeProcessAnimation() {
    processToken += 1;
    processItems.forEach((item) => {
      item.classList.remove("running", "waiting");
      item.classList.add("done");
    });
    progressItems.forEach((item) => item.classList.add("active"));
    if (processNote) processNote.textContent = "识别完成。";
  }

  function defaultSubmitLabel() {
    if (state.batch.items.length > 1) {
      const pending = state.batch.items.filter((item) => item.status !== "success").length;
      return pending ? "开始批量识别（" + pending + "）" : "重新处理失败项";
    }
    return "开始智能识别";
  }

  function setLoading(loading) {
    submitButton.disabled = loading;
    buttonLabel.textContent = loading
      ? (state.batch.items.length > 1 ? "批量识别中…" : "正在解析图纸...")
      : defaultSubmitLabel();
    buttonSpinner.classList.toggle("hidden", !loading);
  }

  function emptyValue(value) {
    return !value || value === "未识别" || (Array.isArray(value) && value.length === 0);
  }

  function isMainField(field) {
    return ["标题", "零件号", "尺寸", "材料", "备注/技术要求"].includes(field);
  }

  // 完整度＝已识别的必要字段数 ÷ 适用必要字段总数；不掺置信度、不设下限。
  const REQUIRED_FIELDS = ["title", "part_numbers", "dimensions", "materials", "remarks"];

  function completenessOf(result) {
    const total = REQUIRED_FIELDS.length;
    const recognized = REQUIRED_FIELDS.filter((key) => !emptyValue(result[key])).length;
    return { recognized, total, ratio: total ? recognized / total : null };
  }

  // 真实识别与演示样例以服务端 provider 为准。
  function describeProvider(provider) {
    const name = String(provider || "").trim();
    if (!name || name === "demo") {
      return {
        demo: true,
        label: "演示样例（预置文本）",
        detail: "使用内置样例文本。",
      };
    }
    if (name === "rapidocr-ppocrv4") {
      return {
        demo: false,
        local: true,
        label: "本地识别",
        detail: "本机 PP-OCRv4 整页识别，请核对待复核的工程条目。",
      };
    }
    return {
      demo: false,
      label: "真实识别",
      detail: name === "huaweicloud-ocr+ppocrv4" ? "华为云 OCR 与本地 PP-OCRv4 联合解析，请核对复识条目。" : "结果来自华为云 OCR。",
    };
  }

  function providerOf(payload) {
    return String(payload.provider || (payload.task && payload.task.provider) || "");
  }

  function renderResultMode(payload, snapshot) {
    const banner = document.getElementById("result-mode-banner");
    if (!banner) return;
    const info = describeProvider(providerOf(payload));
    const sample = samples.find((item) => item.id === (snapshot ? snapshot.sampleId : ""));
    banner.dataset.mode = info.demo ? "demo" : (info.local ? "local" : "live");
    document.getElementById("result-mode-text").textContent = info.label;
    document.getElementById("result-mode-detail").textContent =
      (sample ? `来源：示例图纸「${sample.name}」。` : "") + info.detail;
  }

  // 字段清单：点一行即回看该字段在原图中的证据。
  // 当前按原文匹配，待 B 交付 source_block_ids 后改为按来源 ID 精确关联。
  const REVIEW_TEXT = { unreviewed: "未复核", needs_review: "待复核", confirmed: "已确认", not_applicable: "不适用" };
  const PRESENCE_TEXT = { absent: "原图无此项", ocr_miss: "OCR 漏识别", uncertain: "无法判定", not_applicable: "不适用" };
  const ORIGIN_TEXT = { ocr: "OCR 识别", manual: "人工录入", annotation: "示例标注", unknown: "未知来源" };

  function fieldPresence(field) {
    return field && (field.field_status || field.status) ? String(field.field_status || field.status) : "";
  }

  function presenceLabel(field) {
    const status = fieldPresence(field);
    return PRESENCE_TEXT[status] || status;
  }

  function fieldStatusText(field) {
    if (field.engineeringItem && field.review_status === "not_applicable") return "已排除";
    if (emptyValue(field.value) && fieldPresence(field)) return presenceLabel(field);
    return REVIEW_TEXT[field.review_status] || "未复核";
  }

  function candidatesForField(field) {
    return field && emptyValue(field.value) && Array.isArray(field.candidates)
      ? field.candidates.filter((candidate) => candidate && !emptyValue(candidate.value))
      : [];
  }
  const ISSUE_SEVERITY = {
    error: ["严重", "high"], critical: ["严重", "high"], high: ["严重", "high"],
    warning: ["需关注", "medium"], warn: ["需关注", "medium"], medium: ["需关注", "medium"],
    needs_review: ["需关注", "medium"],
    info: ["提示", "low"], low: ["提示", "low"],
  };
  const FIELD_GROUPS = [
    { id: "base", label: "基础信息", types: ["drawing_number", "part_number", "title", "material", "scale"] },
    { id: "geometry", label: "尺寸与几何", types: ["linear_dimension", "linear", "diameter", "radius", "angle", "chamfer"] },
    { id: "engineering", label: "工程要求", types: ["thread", "roughness", "tolerance", "fit_code", "technical_requirement"] },
    { id: "annotation", label: "说明与数量", types: ["remarks", "quantity", "surface_treatment"] },
  ];

  function fieldGroup(field) {
    return FIELD_GROUPS.find((group) => group.types.includes(field.type)) || { id: "other", label: "其他字段" };
  }

  function suspiciousFieldReason(field) {
    const label = labelOf(field);
    const value = String(field.value === null || field.value === undefined ? "" : field.value).trim();
    if (/尺寸|直径|半径|角度/.test(label) && /^\d{3,4}$/.test(value)) {
      return "纯数字值缺少尺寸符号或单位，可能把图号、标准号误当尺寸。";
    }
    return "";
  }

  function updateReviewProgress(fields) {
    const counts = fields.reduce((acc, field) => {
      const status = field.review_status || "unreviewed";
      acc[status] = (acc[status] || 0) + 1;
      return acc;
    }, {});
    const reviewed = (counts.confirmed || 0) + (counts.not_applicable || 0);
    const pending = (counts.needs_review || 0) + (counts.unreviewed || 0);
    if (reviewProgress) {
      reviewProgress.textContent = "已复核 " + reviewed + "/" + fields.length + " · 待处理 " + pending;
    }
    if (fieldMissingCount) {
      fieldMissingCount.textContent = String(fields.filter((field) => emptyValue(field.value)).length);
    }
    if (fieldWarningCount) {
      fieldWarningCount.textContent = String(fields.filter((field) => suspiciousFieldReason(field)).length);
    }
    if (fieldNext) {
      fieldNext.disabled = pending === 0;
      fieldNext.textContent = pending ? "下一项待办 " + pending : "复核完成";
      fieldNext.title = pending ? "定位下一项尚未复核的字段" : "当前字段已全部复核";
    }
    const setCount = (id, value) => {
      const node = document.getElementById(id);
      if (node) node.textContent = String(value);
    };
    setCount("filter-all-count", fields.length);
    setCount("filter-needs-count", counts.needs_review || 0);
    setCount("filter-unreviewed-count", counts.unreviewed || 0);
    setCount("filter-confirmed-count", counts.confirmed || 0);
    setCount("filter-na-count", counts.not_applicable || 0);
  }

  function renderFieldList(fields) {
    fieldList.replaceChildren();
    updateReviewProgress(fields);
    fieldFilters.forEach((button) => {
      const active = button.dataset.fieldFilter === state.fieldFilter;
      button.classList.toggle("active", active);
      button.setAttribute("aria-pressed", String(active));
    });

    const query = String(state.fieldQuery || "").trim().toLowerCase();
    const visible = fields.filter((field) => {
      if (state.fieldFilter !== "all" && (field.review_status || "unreviewed") !== state.fieldFilter) return false;
      if (!query) return true;
      return [labelOf(field), field.value, field.raw_text, field.field_id, field.type]
        .filter((value) => value !== null && value !== undefined)
        .some((value) => String(value).toLowerCase().includes(query));
    });
    if (fieldCount) {
      fieldCount.textContent = visible.length === fields.length
        ? String(fields.length)
        : visible.length + "/" + fields.length;
    }
    if (!visible.length) {
      const empty = document.createElement("p");
      empty.className = "field-empty";
      empty.textContent = "当前筛选或搜索下没有字段。";
      fieldList.appendChild(empty);
      return;
    }

    const grouped = new Map();
    const ordered = [];
    visible.forEach((field) => {
      const group = fieldGroup(field);
      if (!grouped.has(group.id)) {
        grouped.set(group.id, { label: group.label, fields: [] });
        ordered.push(group);
      }
      grouped.get(group.id).fields.push(field);
    });
    ordered.forEach((group) => {
      const data = grouped.get(group.id);
      fieldList.appendChild(createFieldGroup(data.label, data.fields));
    });
  }
  function createFieldGroup(label, fields) {
    const section = document.createElement("section");
    section.className = "field-group";
    const head = document.createElement("div");
    head.className = "field-group-head";
    const name = document.createElement("span");
    name.textContent = label;
    const count = document.createElement("b");
    count.textContent = String(fields.length);
    head.append(name, count);
    const body = document.createElement("div");
    body.className = "field-group-rows";
    fields.forEach((field) => body.appendChild(createFieldRow(field)));
    section.append(head, body);
    return section;
  }

  function createFieldRow(field) {
    const meta = CARD_META[field.type_label] || CARD_META[field.type] || ["数", "#246bfd", "#edf3ff"];
    const empty = emptyValue(field.value);
    const item = document.createElement("button");
    item.type = "button";
    item.className = "field-row" + (empty ? " is-empty" : "");
    item.dataset.fieldId = field.field_id;
    item.title = "字段编号 " + field.field_id;

    const dot = document.createElement("span");
    dot.className = "field-row-dot";
    dot.style.setProperty("--dot", meta[1]);

    const name = document.createElement("span");
    name.className = "field-row-name";
    name.textContent = labelOf(field) || field.field_id;
    const warning = suspiciousFieldReason(field);
    if (warning) {
      const mark = document.createElement("i");
      mark.className = "field-row-warning";
      mark.textContent = "疑点";
      mark.title = warning;
      name.appendChild(mark);
    }

    const value = document.createElement("span");
    value.className = "field-row-value";
    value.textContent = empty ? "未识别" : String(field.value);
    if (!empty) value.title = field.raw_text || String(field.value);

    const status = document.createElement("span");
    const candidates = candidatesForField(field);
    status.className = "field-row-status";
    status.dataset.status = field.review_status || "unreviewed";
    if (fieldPresence(field)) status.dataset.presence = fieldPresence(field);
    status.textContent = fieldStatusText(field) + (candidates.length ? " · 候选" + candidates.length : "");
    status.title = candidates.length
      ? "存在 " + candidates.length + " 个候选值，默认不采用"
      : (field.engineeringItem && field.locationStatus !== "located"
        ? "无唯一定位，请核对原图"
        : ((field.source_block_ids || []).length ? "已关联原文位置" : "未关联原文位置"));

    item.append(dot, name, value, status);
    item.setAttribute("aria-label", (labelOf(field) || field.field_id) + "，" +
      (empty ? "未识别" : String(field.value)) + "，" + status.textContent + "，字段编号 " + field.field_id);
    item.addEventListener("click", () => selectReviewField(field));
    return item;
  }

  function renderTable(fields) {
    resultTableBody.replaceChildren();
    fields.forEach((field) => {
      const tr = document.createElement("tr");
      const name = document.createElement("td");
      const value = document.createElement("td");
      const status = document.createElement("td");
      const empty = emptyValue(field.value);
      name.textContent = labelOf(field) || field.field_id;
      name.title = "字段编号 " + field.field_id;
      value.className = "value-cell" + (empty ? " is-empty" : "");
      value.textContent = empty ? "未识别" : String(field.value);
      status.className = "status-cell";
      status.dataset.status = field.review_status || "unreviewed";
      if (fieldPresence(field)) status.dataset.presence = fieldPresence(field);
      const candidates = candidatesForField(field);
      status.textContent = fieldStatusText(field) + (candidates.length ? " · 候选" + candidates.length : "");
      tr.append(name, value, status);
      tr.classList.add("is-clickable");
      tr.tabIndex = 0;
      tr.setAttribute("aria-label", "复核字段 " + (labelOf(field) || field.field_id) +
        "，当前值 " + (empty ? "未识别" : String(field.value)) + "，" + status.textContent);
      const openField = () => {
        selectReviewField(field);
        activateResultTab("structured");
      };
      tr.addEventListener("click", openField);
      tr.addEventListener("keydown", (event) => {
        if (event.key !== "Enter" && event.key !== " ") return;
        event.preventDefault();
        openField();
      });
      resultTableBody.appendChild(tr);
    });
  }

  function severityOf(issue) {
    return ISSUE_SEVERITY[String(issue.severity || "").toLowerCase()] || ["提示", "low"];
  }

  function renderIssues(doc) {
    const issues = Array.isArray(doc.issues) ? doc.issues : [];
    const counts = { high: 0, medium: 0, low: 0 };
    issues.forEach((issue) => { counts[severityOf(issue)[1]] += 1; });
    const level = counts.high ? "high" : (counts.medium ? "medium" : (issues.length ? "low" : "none"));
    if (docIssueCount) docIssueCount.textContent = String(issues.length);
    if (issueTabCount) issueTabCount.textContent = String(issues.length);
    if (docIssueSummary) {
      docIssueSummary.dataset.level = level;
      docIssueSummary.title = issues.length
        ? "严重 " + counts.high + " · 需关注 " + counts.medium + " · 提示 " + counts.low
        : "未发现校核问题";
    }
    if (issueSummary) {
      issueSummary.textContent = issues.length
        ? "共 " + issues.length + " 项：严重 " + counts.high + " · 需关注 " + counts.medium + " · 提示 " + counts.low
        : "未发现校核问题。";
    }
    if (!issueList) return;
    issueList.replaceChildren();
    if (!issues.length) {
      const empty = document.createElement("p");
      empty.className = "issue-empty";
      empty.textContent = "本次结果未触发校核问题。";
      issueList.appendChild(empty);
      return;
    }
    issues.forEach((issue) => {
      const severity = severityOf(issue);
      let fieldId = issue.field_id || issue.item_id || "";
      let field = fieldId ? doc.fields.find((item) => item.field_id === fieldId) : null;
      if (!field) {
        const typeMatch = /必要字段\s+([a-z_]+)/i.exec(issue.message || "");
        if (typeMatch) field = doc.fields.find((item) => item.type === typeMatch[1]);
      }
      if (field) fieldId = field.field_id;
      const row = document.createElement("button");
      row.type = "button";
      row.className = "issue-row";
      row.dataset.severity = severity[1];
      row.dataset.fieldId = fieldId;
      const badge = document.createElement("span");
      badge.className = "issue-severity";
      badge.textContent = severity[0];
      const copy = document.createElement("span");
      copy.className = "issue-copy";
      const message = document.createElement("strong");
      message.textContent = issue.message || "未提供问题说明";
      const meta = document.createElement("small");
      meta.textContent = [issue.rule_id, field ? labelOf(field) : (issue.item_id || "")].filter(Boolean).join(" · ");
      copy.append(message, meta);
      const action = document.createElement("span");
      action.className = "issue-action";
      action.textContent = field ? "定位字段 →" : (issue.suggested_action || "查看详情");
      row.append(badge, copy, action);
      if (field) {
        row.addEventListener("click", () => {
          selectReviewField(field);
          activateResultTab("structured");
          setMobilePane("right");
        });
      }
      issueList.appendChild(row);
    });
  }

  /* ------------------------------------------------------------ 原图证据 */

  // 字段值到证据块的临时关联：只做原文包含匹配，不推断归属。
  // 待 B 交付 source_block_ids 后改为按来源 ID 精确关联。
  function normalizeForMatch(text) {
    return String(text || "")
      .normalize("NFKC")
      .replace(/[\u03a6\u03c6\u2205\u00f8]/g, "\u00d8")
      .replace(/(\d)\s*[xX*]\s*(?=\d)/g, "$1\u00d7")
      .replace(/\s+/g, "")
      .toLowerCase();
  }

  function matchEvidence(value) {
    const needle = normalizeForMatch(value);
    if (needle.length < 2) return [];
    const hits = [];
    state.evidence.items.forEach((item, index) => {
      const hay = normalizeForMatch(item.text);
      if (hay.length >= 2 && (hay.includes(needle) || needle.includes(hay))) hits.push(index);
    });
    return hits;
  }

  function setEvidenceSource(kind, label) {
    state.evidence.sourceKind = kind;
    state.evidence.sourceLabel = label;
    evidenceSource.textContent = label;
    evidenceSource.setAttribute("data-kind", kind);
    if (metricEvidence) metricEvidence.textContent = SOURCE_TEXT[kind] || "未知";
    renderEngineeringReview();
    updateReviewActions();
  }

  function setEvidenceNote(text) {
    evidenceNote.textContent = text || "";
    evidenceNote.hidden = !text;
  }

  function toEvidenceItem(block) {
    return {
      block_id: block.block_id || "",
      region_id: block.region_id || "",
      text: block.text || block.text_raw || "",
      polygon: block.polygon,
      left: block.left,
      top: block.top,
      width: block.width,
      height: block.height,
      confidence: block.confidence,
    };
  }

  function toEvidenceItems(blocks, scaleX, scaleY) {
    if (Math.abs(scaleX - 1) < 1e-6 && Math.abs(scaleY - 1) < 1e-6) {
      return blocks.map(toEvidenceItem);
    }
    // 标注声明的尺寸与原图像素不一致时按比例换算，避免证据框错位。
    return blocks.map((block) => {
      const item = toEvidenceItem(block);
      if (item.polygon && item.polygon.length) {
        item.polygon = item.polygon.map((point) => ({ x: point.x * scaleX, y: point.y * scaleY }));
      }
      if (item.left) {
        item.left *= scaleX; item.top *= scaleY;
        item.width *= scaleX; item.height *= scaleY;
      }
      return item;
    });
  }

  function renderEvidenceList() {
    const items = state.evidence.items;
    evidenceList.replaceChildren();
    if (evidenceCount) evidenceCount.textContent = String(items.length);
    if (!items.length) {
      const empty = document.createElement("li");
      empty.className = "evidence-empty";
      empty.textContent = "本图没有可用的证据块。";
      evidenceList.appendChild(empty);
      return;
    }
    items.forEach((item, index) => {
      const li = document.createElement("li");
      li.className = "evidence-item";
      li.tabIndex = 0;
      li.dataset.index = String(index);

      const no = document.createElement("span");
      no.className = "evidence-no";
      no.textContent = String(index + 1).padStart(2, "0");

      const text = document.createElement("span");
      text.className = "evidence-text";
      text.textContent = item.text;
      text.title = item.text;

      const conf = document.createElement("span");
      conf.className = "evidence-conf";
      conf.textContent = window.DrawMindEvidence.formatConfidence(item.confidence);
      if (conf.textContent === "未提供") conf.classList.add("is-missing");

      li.append(no, text, conf);
      li.addEventListener("click", () => selectEvidence(index));
      li.addEventListener("keydown", (event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          selectEvidence(index);
        }
      });
      evidenceList.appendChild(li);
    });
  }

  function regionName(id) {
    if (!id) return "";
    var regions = (state.document && state.document.regions) || [];
    for (var i = 0; i < regions.length; i++) {
      if (regions[i].region_id === id) return regions[i].name || regions[i].region_id;
    }
    return id;
  }

  function renderInspector(index) {
    const item = state.evidence.items[index];
    evidenceInspector.replaceChildren();
    if (!item) {
      const hint = document.createElement("p");
      hint.className = "evidence-inspector-empty";
      hint.textContent = "未选中文字块。点击画布上的方框或下方列表可查看原文与坐标。";
      evidenceInspector.appendChild(hint);
      return;
    }
    const quad = window.DrawMindEvidence.toQuad(item);
    const xs = quad.map((point) => point.x);
    const ys = quad.map((point) => point.y);
    const rows = [
      ["原文", item.text],
      ["置信度", window.DrawMindEvidence.formatConfidence(item.confidence)],
      ["区域", regionName(item.region_id) || "—"],
      ["原图像素", "x " + Math.round(Math.min(...xs)) + "–" + Math.round(Math.max(...xs)) +
                   "　y " + Math.round(Math.min(...ys)) + "–" + Math.round(Math.max(...ys))],
      ["原图坐标", state.evidence.sourceLabel],
    ];
    const list = document.createElement("dl");
    list.className = "evidence-facts";
    rows.forEach(([name, value]) => {
      const dt = document.createElement("dt");
      dt.textContent = name;
      const dd = document.createElement("dd");
      dd.textContent = value;
      list.append(dt, dd);
    });
    const button = document.createElement("button");
    button.type = "button";
    button.className = "ev-btn ev-btn--text";
    button.textContent = "放大到此块";
    button.addEventListener("click", () => state.evidence.viewer.zoomTo(index));
    evidenceInspector.append(list, button);
  }

  // 只调整指定容器，不让 scrollIntoView 连带滚动 body/html。
  function scrollWithin(container, target) {
    if (!container || !target) return;
    const bounds = container.getBoundingClientRect();
    const rect = target.getBoundingClientRect();
    if (rect.top < bounds.top) container.scrollTop += rect.top - bounds.top;
    else if (rect.bottom > bounds.bottom) container.scrollTop += rect.bottom - bounds.bottom;
  }

  function focusReviewValue() {
    if (!reviewValue) return;
    reviewValue.focus({ preventScroll: true });
    scrollWithin(reviewBlock, reviewValue);
    scrollWithin(document.querySelector('.pane-right'), reviewValue);
  }

  function selectEvidence(index) {
    state.evidence.viewer.select(index, index >= 0);
    renderInspector(index);
    Array.from(evidenceList.children).forEach((li) => {
      li.classList.toggle("is-active", li.dataset.index === String(index));
    });
    if (index >= 0) {
      const active = evidenceList.querySelector('[data-index="' + index + '"]');
      scrollWithin(evidenceList, active);
    }
  }

  function linkFieldEvidence(field) {
    const viewer = state.evidence.viewer;
    if (!viewer || !field) return;
    viewer.showReviewedPolygon();
    selectEvidence(-1);
    viewer.setHighlights([]);
    if (field.engineeringItem) {
      if (state.evidence.sourceKind !== "ocr") {
        setEvidenceNote("当前没有真实原图坐标，不能确认工程标注。");
        return;
      }
      const approved = field.confirmedItem && field.confirmedItem.evidence;
      if (approved && approved.kind === "manual_region") {
        viewer.showReviewedPolygon(approved.polygons[0]);
        setEvidenceNote("这是该条标注经人工确认的原图框选。");
        return;
      }
      const indexes = (field.locationIds || []).map((id) => state.evidence.indexById[id])
        .filter((index) => typeof index === "number" && viewer.shapes[index]);
      if (field.locationStatus !== "located" || !indexes.length) {
        viewer.setHighlights(indexes, "hint");
        setEvidenceNote("没有唯一原图位置。高亮仅为来源候选，请框选实际标注。");
        return;
      }
      selectEvidence(indexes[0]);
      viewer.setHighlights(indexes, "hint");
      setEvidenceNote("已定位此条标注的原图证据，不按同值文字跨位置匹配。");
      return;
    }
    if (!state.evidence.items.length) return;
    const ids = Array.isArray(field.source_block_ids) ? field.source_block_ids.filter(Boolean) : [];
    // 只有真实 OCR 坐标才与 source_block_ids 同源；
    // 示例标注（annotation）是另一套块，不能按 ID 硬查。
    const idsUsable = ids.length > 0 && state.evidence.sourceKind === "ocr";

    if (idsUsable) {
      const indexes = ids
        .map((id) => state.evidence.indexById[id])
        .filter((index) => typeof index === "number");
      if (!indexes.length) {
        setEvidenceNote("该字段暂未关联到原文位置，请人工核对。");
        return;
      }
      selectEvidence(indexes[0]);
      viewer.setHighlights(indexes, "hint");
      setEvidenceNote("已定位到 " + indexes.length + " 处原文。");
      return;
    }

    // 旧接口没有来源 ID：降级为原文匹配，并明确标注为临时关联
    const value = field.raw_text || field.value || "";
    const hits = matchEvidence(value);
    if (!hits.length) {
      setEvidenceNote("未找到与该字段对应的原文，请人工核对。");
      return;
    }
    selectEvidence(hits[0]);
    viewer.setHighlights(hits, "hint");
    setEvidenceNote("已按原文匹配到 " + hits.length + " 处候选位置。");
  }

  /* ------------------------------------------------------------ 人工复核 */
  function refreshMetrics(doc) {
    if (!doc) return;
    const completeness = doc.isContract ? completenessOfDocument(doc) : completenessOf(doc.result || {});
    const percent = completeness.ratio === null ? null : Math.round(completeness.ratio * 100);
    if (qualityBar) qualityBar.style.width = (percent === null ? 0 : percent) + "%";
    if (qualityScore) qualityScore.textContent = percent === null ? "不适用" : percent + "%";
    if (metricFields) metricFields.textContent = completeness.recognized + "/" + completeness.total;
    if (resultStatus) {
      resultStatus.textContent = "已返回结果 · 完整度 " + completeness.recognized + "/" + completeness.total;
    }
  }

  /* 完整快照是所有当前结果的唯一来源；原图 snapshot 与证据 URL 保持不动。 */
  function syncDocumentView(payload) {
    const result = payload.result || {};
    const doc = adaptDocument(payload);
    state.payload = payload;
    state.document = doc;
    state.jobId = payload.job_id || state.jobId || "";
    documentSeq += 1;
    renderResultMode(payload, state.snapshot);
    refreshMetrics(doc);

    const provider = String(doc.task.provider || "");
    const demo = !provider || provider === "demo";
    const mode = doc.task.mode || (demo ? "demo" : "live");
    const confidences = doc.blocks
      .map((block) => block.confidence)
      .filter((value) => typeof value === "number");
    const averageConfidence = confidences.length
      ? confidences.reduce((sum, value) => sum + value, 0) / confidences.length
      : null;

    resultFileName.textContent = result.file_name || doc.task.task_id || "工程图纸";
    resultTitle.textContent = result.title || "未命名图纸";
    const taskId = String(doc.task.task_id || state.jobId || "");
    if (typeof resultTaskId !== "undefined" && resultTaskId) {
      resultTaskId.textContent = taskId ? taskId.slice(0, 8) + "…" : "—";
      resultTaskId.title = taskId || "未提供任务编号";
    }
    if (typeof resultVersion !== "undefined" && resultVersion) {
      resultVersion.textContent = "v" + (doc.task.result_version || "?");
    }
    if (typeof renderIssues === "function") renderIssues(doc);
    metricProvider.textContent = PROVIDER_TEXT[provider] || provider || "未返回";
    metricMode.textContent = MODE_TEXT[mode] || mode;
    metricBlocks.textContent = doc.blocks.length;
    metricConfidence.textContent = averageConfidence === null
      ? "未提供"
      : `${(averageConfidence * 100).toFixed(1)}%`;
    renderFieldList(doc.fields);
    renderTable(doc.fields);
    renderEngineeringReview();
    rawText.textContent = result.raw_text || "未返回 OCR 文本";
    jsonText.textContent = JSON.stringify(payload, null, 2);
    emptyState.classList.add("hidden");
    resultContent.classList.remove("hidden");
    copyButton.disabled = false;
    exportButton.disabled = false;
    return doc;
  }

  function applySnapshot(data) {
    if (!data || typeof data !== "object") return null;
    return syncDocumentView(data);
  }

  async function reloadTask() {
    const doc = state.document;
    if (!doc) return;
    const taskId = (doc.task && doc.task.task_id) || state.jobId;
    if (!taskId) return;
    const docSeq = documentSeq;
    const stale = function () { return state.document !== doc || documentSeq !== docSeq; };
    try {
      const response = await fetch("/api/tasks/" + encodeURIComponent(taskId));
      const data = await response.json().catch(function () { return {}; });
      if (stale()) return;
      if (!response.ok) { setReviewMessage("重新加载失败。", "error"); return; }
      const updatedDoc = applySnapshot(data);
      if (!updatedDoc) { setReviewMessage("重新加载失败。", "error"); return; }
      const current = state.review.field
        ? updatedDoc.fields.filter(function (f) { return f.field_id === state.review.field.field_id; })[0]
        : null;
      if (state.review.field && state.review.field.engineeringItem) {
        clearRegion();
        if (current) linkFieldEvidence(current);
        else closeReview();
      }
      if (current) openReview(current);
      if (reviewReload) reviewReload.hidden = true;
      setReviewMessage("已加载最新版本 v" + (updatedDoc.task.result_version || "?"), "ok");
    } catch (error) {
      if (stale()) return;
      setReviewMessage("重新加载失败，请稍后重试。", "error");
    }
  }

  function setReviewMessage(text, kind) {
    if (!reviewMessage) return;
    reviewMessage.textContent = text || "";
    reviewMessage.className = "review-message" + (kind ? " is-" + kind : "");
    if (kind === "error") showPageAlert(text, "error");
    else if (kind === "ok") hidePageAlert();
  }

  function missingTargetMessage(data, action) {
    const code = data && data.error_code;
    if (code === "FIELD_NOT_FOUND") return "该字段已不存在，请重新加载后再复核。";
    if (code === "ITEM_NOT_FOUND") return "该工程条目已不存在，请重新加载后再复核。";
    if (code === "TASK_NOT_FOUND") return "该任务已不存在，请重新识别图纸。";
    return action + "未保存，请确认服务状态后重试。";
  }

  function displayValue(value) {
    return value === null || value === undefined || value === "" ? "—" : String(value);
  }

  function originalValueOf(field) {
    if (field.original_value !== null && field.original_value !== undefined) return field.original_value;
    return field.value_origin === "ocr" ? field.value : field.raw_text;
  }

  function updateReviewContext(field) {
    if (!field) return;
    if (reviewFieldId) {
      reviewFieldId.textContent = field.field_id || "—";
      reviewFieldId.title = field.field_id || "";
    }
    const presence = fieldPresence(field);
    if (reviewPresenceWrap) reviewPresenceWrap.hidden = !presence;
    if (reviewPresence) {
      reviewPresence.textContent = presence ? presenceLabel(field) : "—";
      reviewPresence.title = presence;
    }
    if (reviewOriginal) reviewOriginal.textContent = displayValue(originalValueOf(field));
    if (reviewValueLabel) reviewValueLabel.textContent = field.engineeringItem ? "核对后的完整标注" : "当前字段值";
    if (reviewRaw) reviewRaw.textContent = displayValue(field.raw_text);
    if (reviewOrigin) reviewOrigin.textContent = ORIGIN_TEXT[field.value_origin] || field.value_origin || "未知来源";
    if (reviewSource) {
      const ids = Array.isArray(field.source_block_ids) ? field.source_block_ids.filter(Boolean) : [];
      reviewSource.textContent = ids.length ? ids.join("、") : "未关联";
      reviewSource.title = ids.join("、");
    }
    if (reviewUnit) reviewUnit.textContent = displayValue(field.unit);
  }

  function clearCandidateSelection() {
    state.review.candidate = null;
    if (!candidateList) return;
    candidateList.querySelectorAll(".candidate-item").forEach((item) => {
      item.classList.remove("is-selected");
      const button = item.querySelector(".candidate-use");
      if (button) {
        button.textContent = "采用候选";
        button.setAttribute("aria-pressed", "false");
      }
    });
  }

  function adoptFieldCandidate(field, candidate, item) {
    if (reviewBusy || state.review.field !== field || !candidate) return;
    reviewValue.value = candidate.value;
    state.review.candidate = candidate;
    candidateList.querySelectorAll(".candidate-item").forEach((node) => {
      node.classList.remove("is-selected");
      const control = node.querySelector(".candidate-use");
      if (control) {
        control.textContent = "采用候选";
        control.setAttribute("aria-pressed", "false");
      }
    });
    item.classList.add("is-selected");
    const button = item.querySelector(".candidate-use");
    if (button) {
      button.textContent = "已带入";
      button.setAttribute("aria-pressed", "true");
    }
    updateReviewActions();
    updateReviewDirtyState();
    setReviewMessage("候选已带入，核对后点击“保存修订”。");
    focusReviewValue();
  }

  function renderFieldCandidates(field) {
    if (!candidatePanel || !candidateList) return;
    const candidates = candidatesForField(field);
    candidatePanel.hidden = candidates.length === 0;
    candidateList.replaceChildren();
    candidates.forEach((candidate, index) => {
      const item = document.createElement("article");
      item.className = "candidate-item";
      item.setAttribute("role", "listitem");
      item.dataset.candidateIndex = String(index);
      const copy = document.createElement("div");
      copy.className = "candidate-copy";
      const value = document.createElement("strong");
      value.textContent = candidate.value;
      const source = document.createElement("span");
      source.textContent = candidate.source || "来源未提供";
      const why = document.createElement("small");
      why.textContent = candidate.why_not || "未给出语义提示";
      copy.append(value, source, why);
      const use = document.createElement("button");
      use.type = "button";
      use.className = "btn candidate-use";
      use.textContent = "采用候选";
      use.setAttribute("aria-pressed", "false");
      use.addEventListener("click", () => adoptFieldCandidate(field, candidate, item));
      item.append(copy, use);
      candidateList.appendChild(item);
    });
  }

  function candidateReviewReason(candidate) {
    if (!candidate) return "人工复核";
    const source = candidate.source ? "来源：" + candidate.source : "来源未提供";
    const note = candidate.why_not ? "；语义提示：" + candidate.why_not : "";
    return ("采用候选值：" + candidate.value + "；" + source + note).slice(0, 1000);
  }

  function updateReviewDirtyState() {
    if (!reviewDirty) return;
    reviewDirty.hidden = !isReviewDirty();
  }

  function isReviewDirty() {
    const field = state.review.field;
    return !!field && (reviewValue.value !== state.review.baseline ||
      (field.engineeringItem && !!engineeringReason.value.trim()));
  }

  function canReviewEngineering() {
    const doc = state.document;
    const view = state.evidence.viewer && state.evidence.viewer.getView();
    return !!(doc && doc.engineeringReview && doc.engineeringReview.available && state.snapshot &&
      state.evidence.sourceKind === "ocr" && view &&
      view.imageWidth === doc.task.image_width && view.imageHeight === doc.task.image_height);
  }

  function renderEngineeringReview() {
    if (!engineeringTools) return;
    const review = state.document && state.document.engineeringReview;
    engineeringTools.hidden = !review;
    if (!review) return;
    engineeringSummary.textContent = "工程标注 · 已确认 " + review.confirmed_count +
      " · 待复核 " + review.pending_count + " · 已排除 " + review.excluded_count +
      "。逐项确认不代表全图无漏识或已签发。";
    engineeringAdd.disabled = !canReviewEngineering() || reviewBusy;
    engineeringAdd.title = engineeringAdd.disabled ? "需要载入本任务的真实原图" : "";
  }

  function activeItemRegion(field) {
    const region = state.region.value;
    const task = state.document && state.document.task;
    return region && task && region.task_id === task.task_id &&
      region.document_seq === documentSeq && region.item_id === field.field_id ? region : null;
  }

  function updateReviewActions() {
    const empty = !reviewValue || !reviewValue.value.trim();
    const field = state.review.field;
    if (field && field.engineeringItem) {
      const ready = !reviewBusy && canReviewEngineering();
      const reason = !!engineeringReason.value.trim();
      const boxed = !!activeItemRegion(field);
      const corrected = field.confirmedItem && field.confirmedItem.value_origin === "manual";
      const invalid = field.reviewFlags.some((flag) =>
        ["incomplete_expression", "quantity_conflict", "value_suspected", "tolerance_invalid"].includes(flag));
      reviewValue.disabled = !ready;
      engineeringReason.disabled = !ready;
      engineeringAnchor.disabled = !ready;
      engineeringReopen.disabled = !ready || !reason || field.newItem ||
        !["confirmed", "not_applicable"].includes(field.review_status);
      reviewConfirm.disabled = !ready || !reason || empty || reviewValue.value !== state.review.baseline ||
        invalid || field.newItem || corrected || field.review_status === "confirmed" ||
        (field.locationStatus !== "located" && !boxed);
      reviewSave.disabled = !ready || !reason || empty || !boxed;
      reviewNa.disabled = !ready || !reason || field.newItem || field.review_status === "not_applicable";
      return;
    }
    if (reviewConfirm) reviewConfirm.disabled = reviewBusy || empty || isReviewDirty();
    if (reviewSave) reviewSave.disabled = reviewBusy || empty;
    if (reviewNa) reviewNa.disabled = reviewBusy;
    if (reviewValue) reviewValue.disabled = reviewBusy;
    document.querySelectorAll(".candidate-use").forEach((button) => { button.disabled = reviewBusy; });
  }

  function setReviewBusy(busy) {
    reviewBusy = !!busy;
    if (reviewSave) reviewSave.textContent = reviewBusy ? "保存中…" :
      (state.review.field && state.review.field.newItem ? "保存补记" : "保存修订");
    renderEngineeringReview();
    updateReviewActions();
  }

  function selectReviewField(field) {
    if (!field || reviewBusy) return;
    const current = state.review.field;
    if (current && current.field_id === field.field_id) {
      updateReviewDirtyState();
      focusReviewValue();
      return;
    }
    if (current && isReviewDirty()) {
      setReviewMessage("当前修改尚未保存，请先保存或取消。", "error");
      focusReviewValue();
      return;
    }
    if (current && current.engineeringItem) clearRegion();
    linkFieldEvidence(field);
    openReview(field);
    focusReviewValue();
  }

  function goToNextPendingField() {
    const fields = (state.document && state.document.fields) || [];
    if (!fields.length) return;
    if (state.review.field && isReviewDirty()) {
      setReviewMessage("当前修改尚未保存，请先保存或取消。", "error");
      focusReviewValue();
      return;
    }
    const pending = fields.filter((field) =>
      field.review_status !== "confirmed" && field.review_status !== "not_applicable");
    if (!pending.length) {
      setReviewMessage("当前字段已全部复核。", "ok");
      return;
    }
    const currentId = state.review.field ? state.review.field.field_id : "";
    const currentIndex = pending.findIndex((field) => field.field_id === currentId);
    const target = pending[(currentIndex + 1) % pending.length];
    state.fieldFilter = "all";
    state.fieldQuery = "";
    if (fieldSearch) fieldSearch.value = "";
    renderFieldList(fields);
    selectReviewField(target);
    const row = Array.from(document.querySelectorAll("#field-list .field-row"))
      .find((item) => item.dataset.fieldId === target.field_id);
    scrollWithin(fieldList, row);
  }

  function markActiveField(fieldId) {
    document.querySelectorAll("#field-list .field-row").forEach((row) => {
      const active = row.dataset.fieldId === fieldId;
      row.classList.toggle("is-active", active);
      if (active) {
        row.setAttribute("aria-current", "true");
        scrollWithin(fieldList, row);
      } else {
        row.removeAttribute("aria-current");
      }
    });
  }

  function openReview(field) {
    if (!reviewBlock || !field) return;
    state.review.field = field;
    state.review.baseline = emptyValue(field.value) ? "" : String(field.value);
    reviewBlock.hidden = false;
    markActiveField(field.field_id);
    if (reviewReload) reviewReload.hidden = true;
    if (reviewFieldTarget) {
      reviewFieldTarget.textContent = labelOf(field) || field.field_id || "未命名字段";
      reviewFieldTarget.title = reviewFieldTarget.textContent;
    }
    reviewValue.value = state.review.baseline;
    state.review.candidate = null;
    engineeringOptions.hidden = !field.engineeringItem;
    engineeringReason.value = "";
    reviewNa.textContent = field.engineeringItem ? "排除候选" : "不适用";
    if (field.engineeringItem) {
      engineeringNote.textContent = !canReviewEngineering()
        ? "此快照未载入真实原图，不能确认标注。"
        : (field.locationStatus === "located" ? "核对标注文字和所指位置；修订须重新框选。"
          : "位置缺失、共用或为手工补记。须在原图逐一框选，不能按相同数字推断归属。");
      if (field.reviewFlags.includes("low_confidence") || field.reviewFlags.includes("confidence_missing")) {
        engineeringNote.textContent += " OCR 置信度不足或未提供。";
      }
    }
    setReviewBusy(false);
    reviewState.textContent = fieldStatusText(field);
    reviewState.setAttribute("data-status", field.review_status || "unreviewed");
    reviewState.setAttribute("data-presence", fieldPresence(field));
    updateReviewContext(field);
    renderFieldCandidates(field);
    updateReviewDirtyState();
    setReviewMessage("");
  }

  function closeReview() {
    if (state.review.field && state.review.field.engineeringItem) {
      clearRegion();
      state.evidence.viewer && state.evidence.viewer.showReviewedPolygon();
    }
    engineeringReason.value = "";
    state.review.field = null;
    state.review.baseline = "";
    state.review.candidate = null;
    setReviewBusy(false);
    if (reviewDirty) reviewDirty.hidden = true;
    markActiveField("");
    if (reviewFieldTarget) {
      reviewFieldTarget.textContent = "未选择字段";
      reviewFieldTarget.title = "";
    }
    if (reviewFieldId) {
      reviewFieldId.textContent = "—";
      reviewFieldId.title = "";
    }
    if (candidatePanel) candidatePanel.hidden = true;
    if (candidateList) candidateList.replaceChildren();
    if (reviewBlock) reviewBlock.hidden = true;
    setReviewMessage("");
  }
  async function patchField(patch) {
    const field = state.review.field;
    if (!field || reviewBusy) return;
    const doc = state.document;
    const task = (doc && doc.task) || {};
    const taskId = task.task_id || state.jobId || "";
    if (!taskId) { setReviewMessage("缺少任务编号，无法保存。", "error"); return; }

    const docSeq = documentSeq;
    const reqSeq = ++reviewRequestSeq;
    const version = typeof task.result_version === "number" ? task.result_version : 1;
    const useCandidate = Object.prototype.hasOwnProperty.call(patch, "value") &&
      state.review.candidate && reviewValue.value === state.review.candidate.value;
    const reason = useCandidate ? candidateReviewReason(state.review.candidate) : "人工复核";
    let endpoint = "/fields";
    let body = Object.assign({ result_version: version, field_id: field.field_id, reason }, patch);
    if (field.engineeringItem) {
      if (!canReviewEngineering()) return;
      const action = patch.action || (patch.review_status === "not_applicable" ? "reject" :
        (Object.prototype.hasOwnProperty.call(patch, "value") ? (field.newItem ? "add" : "correct") : "confirm"));
      body = { result_version: version, action, reason: engineeringReason.value.trim() };
      if (!field.newItem) body.item_id = field.field_id;
      if (action === "add" || action === "correct") body.expression = patch.value;
      const region = activeItemRegion(field);
      if (region && ["confirm", "correct", "add"].includes(action)) body.region = {
        polygon: region.polygon, image_width: region.image_width, image_height: region.image_height,
      };
      endpoint = "/engineering-items";
    }
    // 过期判定：任务已切换、文档已重渲染，或已有更新的保存请求
    const stale = function () {
      return state.document !== doc || documentSeq !== docSeq ||
             reqSeq !== reviewRequestSeq || state.review.field !== field;
    };

    setReviewBusy(true);
    setReviewMessage("正在保存…");
    try {
      const response = await fetch("/api/tasks/" + encodeURIComponent(taskId) + endpoint, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const data = await response.json().catch(function () { return {}; });
      if (stale()) return;
      if (response.status === 409 && data.error_code === "VERSION_CONFLICT") {
        setReviewMessage("该结果已被其他会话修订（当前版本 v" + (data.current_result_version || "?") +
                         "），请重新加载后再提交。", "error");
        if (reviewReload) reviewReload.hidden = false;
        return;
      }
      if (response.status === 404) {
        setReviewMessage(missingTargetMessage(data, "复核"), "error");
        return;
      }
      if (!response.ok) throw new Error(data.message || data.error || "保存失败");
      const updatedDoc = applySnapshot(data);
      if (!updatedDoc) throw new Error("保存结果为空，请重新加载后再提交。");
      const latest = Array.isArray(data.review_history) && data.review_history.at(-1);
      const updatedId = field.newItem && latest && latest.after ? latest.after.item_id : field.field_id;
      const updated = updatedDoc.fields.find((f) => f.field_id === updatedId);
      if (field.engineeringItem) {
        clearRegion();
        if (updated) linkFieldEvidence(updated);
      }
      openReview(updated || field);
      setReviewMessage("修订已保存（版本 " + (updatedDoc.task.result_version || version) + "）。", "ok");
    } catch (error) {
      if (stale()) return;
      setReviewMessage(error.message || "保存失败，请稍后重试。", "error");
    } finally {
      if (reqSeq === reviewRequestSeq) setReviewBusy(false);
      updateReviewDirtyState();
    }
  }


  if (reviewConfirm) reviewConfirm.addEventListener("click", function () { patchField({ review_status: "confirmed" }); });
  if (reviewSave) reviewSave.addEventListener("click", function () {
    patchField({ value: reviewValue.value, value_origin: "manual", review_status: "confirmed" });
  });
  if (reviewNa) reviewNa.addEventListener("click", function () {
    patchField({ review_status: "not_applicable", value_origin: "manual" });
  });
  if (reviewCancel) reviewCancel.addEventListener("click", closeReview);
  if (reviewReload) reviewReload.addEventListener("click", reloadTask);
  engineeringReason.addEventListener("input", () => { updateReviewDirtyState(); updateReviewActions(); });
  engineeringReopen.addEventListener("click", () => patchField({ action: "reopen" }));
  engineeringAnchor.addEventListener("click", () => {
    if (!canReviewEngineering()) return;
    clearRegion();
    const button = document.querySelector('[data-ev="region"]');
    button.setAttribute("aria-pressed", "true");
    state.evidence.viewer.setRegionMode(true);
    setMobilePane("center");
    evidenceViewport.focus({ preventScroll: true });
    setEvidenceNote("请框选这一处标注和必要的公差/数量尾注。");
  });
  engineeringAdd.addEventListener("click", () => {
    if (!canReviewEngineering() || reviewBusy) return;
    const field = {
      engineeringItem: true, newItem: true, field_id: "new-engineering-item", type: "linear",
      type_label: "补记工程标注", value: "", review_status: "needs_review",
      value_origin: "manual", reviewFlags: [], source_block_ids: [],
    };
    selectReviewField(field);
  });

  /* -------------------------------------------------------- 手工框选区域 */
  function setRegionMessage(text, kind) {
    if (!regionMessage) return;
    regionMessage.textContent = text || "";
    regionMessage.className = "region-message" + (kind ? " is-" + kind : "");
    if (kind === "error") showPageAlert(text, "error");
    else if (kind === "ok") hidePageAlert();
  }

  function clearRegion() {
    state.region.value = null;
    if (state.evidence.viewer) {
      state.evidence.viewer.setRegionMode(false);
      state.evidence.viewer.clearRegion();
    }
    const button = document.querySelector('[data-ev="region"]');
    if (button) button.setAttribute("aria-pressed", "false");
    if (regionBar) regionBar.hidden = true;
    if (regionSubmit) regionSubmit.hidden = false;
    setRegionMessage("");
    updateReviewActions();
  }

  async function submitRegion() {
    const region = state.region.value;
    if (!region || region.item_id) return;
    const doc = state.document;
    const task = (doc && doc.task) || {};
    const taskId = task.task_id || state.jobId || "";
    if (!taskId) { setRegionMessage("缺少任务编号，无法提交。", "error"); return; }
    const docSeq = documentSeq;
    if (!region.task_id || region.task_id !== taskId || region.document_seq !== docSeq) {
      clearRegion();
      setRegionMessage("该框选属于上一张图纸，请重新框选。", "error");
      return;
    }
    const reqSeq = ++regionRequestSeq;
    const version = typeof task.result_version === "number" ? task.result_version : 1;
    const stale = function () {
      return state.document !== doc || documentSeq !== docSeq || reqSeq !== regionRequestSeq;
    };
    const body = {
      result_version: version,
      manual_region: {
        polygon: region.polygon,
        image_width: region.image_width,
        image_height: region.image_height,
        note: "原图像素坐标，左上为原点",
      },
      reason: "人工指定区域，待算法再解析",
    };
    try {
      const response = await fetch("/api/tasks/" + encodeURIComponent(taskId) + "/fields", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const data = await response.json().catch(function () { return {}; });
      if (stale()) return;
      if (response.status === 409) {
        setRegionMessage("该结果已被其他会话修订（当前版本 v" + (data.current_result_version || "?") +
                         "），请重新加载后再提交。", "error");
        return;
      }
      if (response.status === 404) {
        setRegionMessage(missingTargetMessage(data, "框选"), "error");
        return;
      }
      if (!response.ok) throw new Error(data.message || data.error || "提交失败");
      const updatedDoc = applySnapshot(data);
      if (!updatedDoc) throw new Error("保存结果为空，请重新加载后再提交。");
      state.region.value = Object.assign({}, region, {
        task_id: updatedDoc.task.task_id,
        document_seq: documentSeq,
      });
      setRegionMessage("区域已保存（v" + (updatedDoc.task.result_version || version) + "），本次仅记录，尚未重新解析。", "ok");
    } catch (error) {
      if (stale()) return;
      setRegionMessage(error.message || "提交失败，请稍后重试。", "error");
    }
  }

  if (regionSubmit) regionSubmit.addEventListener("click", submitRegion);
  if (regionClear) regionClear.addEventListener("click", clearRegion);

  function rectPolygon(block) {
    const left = Number(block.left) || 0;
    const top = Number(block.top) || 0;
    const width = Number(block.width) || 0;
    const height = Number(block.height) || 0;
    if (!width || !height) return [];
    return [{ x: left, y: top }, { x: left + width, y: top },
            { x: left + width, y: top + height }, { x: left, y: top + height }];
  }

  // 页面只消费契约结构 task/blocks/fields/issues。
  // 旧接口（result.rows、无 block_id、无来源）在这里适配，避免两套渲染路径。
  function adaptDocument(payload) {
    const result = payload.result || {};
    const provider = providerOf(payload);
    const demo = !provider || provider === "demo";
    // 兼容两种契约形态：顶层 fields（契约样例）与 result.fields（当前 /api/recognize 实际返回）。
    const contractDoc = Array.isArray(payload.fields)
      ? payload
      : (Array.isArray(result.fields) ? result : null);
    const isContract = !!contractDoc;
    const normalizeFieldCandidate = (candidate, fallbackId, fallbackType) => {
      if (!candidate || typeof candidate !== "object") return null;
      const value = candidate.candidate !== undefined ? candidate.candidate
        : (candidate.value !== undefined ? candidate.value : candidate.text);
      if (value === null || value === undefined || !String(value).trim()) return null;
      return {
        field_id: String(candidate.field_id || fallbackId || ""),
        field: String(candidate.field || candidate.field_type || candidate.type || fallbackType || ""),
        value: String(value).trim(),
        source: String(candidate.source || "").trim(),
        why_not: String(candidate.why_not || candidate.reason || "").trim(),
        field_status: String(candidate.field_status || candidate.status || ""),
      };
    };
    const rawCandidates = [
      ...(Array.isArray(payload.field_candidates) ? payload.field_candidates : []),
      ...(Array.isArray(result.field_candidates) ? result.field_candidates : []),
      ...(contractDoc && Array.isArray(contractDoc.field_candidates) ? contractDoc.field_candidates : []),
    ];

    const blocks = (Array.isArray(payload.blocks) ? payload.blocks : []).map((block, index) => ({
      block_id: block.block_id || ("b" + String(index + 1).padStart(3, "0")),
      text_raw: block.text_raw || block.text || "",
      text_normalized: block.text_normalized || block.text_raw || block.text || "",
      polygon: block.polygon || rectPolygon(block),
      left: block.left, top: block.top, width: block.width, height: block.height,
      confidence: block.confidence === undefined ? null : block.confidence,
      region_id: block.region_id,
    }));

    // 只有找不到同名真实 block_id 时，才把 block-N 当数组索引兜底；
    // 否则会把恰好叫 block-0 的真实 ID 换成别的块，导致证据错指。
    const knownBlockIds = new Set(blocks.map((block) => block.block_id));
    const toBlockId = (id) => {
      const raw = String(id || "");
      if (!raw) return raw;
      if (knownBlockIds.has(raw)) return raw;
      const legacy = /^block-(\d+)$/.exec(raw);
      const legacyIndex = legacy ? Number(legacy[1]) : -1;
      return legacyIndex >= 0 && blocks[legacyIndex] ? blocks[legacyIndex].block_id : raw;
    };

    let fields;
    if (isContract) {
      fields = contractDoc.fields.map((field, index) => ({
        field_id: field.field_id || ("F" + String(index + 1).padStart(2, "0")),
        type: field.type || "unknown",
        type_label: field.type_label || "",   // 空则由 labelOf 映射成中文，避免显示英文枚举
        raw_text: field.raw_text || "",
        value: field.value === undefined ? null : field.value,
        unit: field.unit === undefined ? null : field.unit,
        source_block_ids: (Array.isArray(field.source_block_ids) ? field.source_block_ids : []).map(toBlockId),
        ocr_confidence: field.ocr_confidence === undefined ? null : field.ocr_confidence,
        review_status: field.review_status || "unreviewed",
        value_origin: field.value_origin || "ocr",
        unit_source: field.unit_source || "unknown",
        evidence_type: field.evidence_type || "ocr_block",
        field_status: field.field_status || field.status || "",
        candidates: field.candidates,
      }));

      // 工程条目：fields 只含标题栏基础字段，尺寸/公差/螺纹等在这里，
      // 前端必须一起消费，否则启用 fields 后旧 rows 的工程信息会丢失。
      const engineeringItems = Array.isArray(contractDoc.engineering_items)
        ? contractDoc.engineering_items
        : [];
      const confirmed = Array.isArray(contractDoc.confirmed_engineering_items) ? contractDoc.confirmed_engineering_items : [];
      const confirmedById = new Map(confirmed.map((item) => [item.item_id, item]));
      engineeringItems.forEach((item, index) => {
        const approval = confirmedById.get(item.item_id);
        const location = item.location || {};
        fields.push({
          engineeringItem: true,
          original_value: item.raw_text || null,
          locationStatus: location.status || "not_available",
          locationIds: Array.isArray(location.block_ids) ? location.block_ids.map(toBlockId) : [],
          reviewFlags: Array.isArray(item.review_flags) ? item.review_flags : [],
          confirmedItem: approval || null,
          field_id: item.item_id || ("E" + String(index + 1).padStart(2, "0")),
          type: (approval && approval.type) || item.type || "unknown",
          type_label: item.type_label || "",
          raw_text: item.raw_text || "",
          value: approval ? approval.raw_text : (emptyValue(item.raw_text) ? item.value : item.raw_text),
          unit: approval ? approval.unit : (item.unit === undefined ? null : item.unit),
          source_block_ids: (Array.isArray(item.source_block_ids) ? item.source_block_ids : []).map(toBlockId),
          ocr_confidence: item.ocr_confidence === undefined ? null : item.ocr_confidence,
          review_status: item.review_status || "unreviewed",
          value_origin: (approval && approval.value_origin) || item.value_origin || "ocr",
          unit_source: "unknown",
          evidence_type: "ocr_block",
          field_status: item.field_status || item.status || "",
          candidates: item.candidates,
        });
      });

      // 旧键里的备注、数量、表面处理不在 B 的 fields 内，作为补充字段保留，
      // 避免切换契约后结构化表少项。
      [
        ["remarks", "备注/技术要求", result.remarks],
        ["quantity", "数量", result.quantity],
        ["surface_treatment", "表面处理", result.surface_treatment],
      ].forEach(([key, label, raw]) => {
        const text = Array.isArray(raw)
          ? raw.filter((value) => !emptyValue(value)).join("；")
          : raw;
        if (emptyValue(text)) return;
        if (fields.some((field) => field.type === key)) return;
        fields.push({
          field_id: "L" + key,
          type: key,
          type_label: label,
          raw_text: String(text),
          value: String(text),
          unit: null,
          source_block_ids: [],
          ocr_confidence: null,
          review_status: "unreviewed",
          value_origin: "ocr",
          unit_source: "unknown",
          evidence_type: "unresolved",
          candidates: [],
        });
      });
    } else {
      const rows = Array.isArray(result.rows) ? result.rows : [];
      fields = rows.map((row, index) => ({
        field_id: "F" + String(index + 1).padStart(2, "0"),
        type: row.field,
        type_label: row.field,
        raw_text: row.value || "",
        value: emptyValue(row.value) ? null : row.value,
        unit: null,
        source_block_ids: [],
        ocr_confidence: null,
        review_status: emptyValue(row.value) ? "needs_review" : "unreviewed",
        value_origin: "ocr",
        unit_source: "unknown",
        evidence_type: "unresolved",
        field_status: row.field_status || row.status || "",
        candidates: row.candidates,
      }));
    }

    const externalCandidates = rawCandidates
      .map((candidate) => normalizeFieldCandidate(candidate, "", ""))
      .filter(Boolean);
    // 所有入口在匹配前统一成数组，包括工程条目、旧 rows 和补充字段。
    // 字段内候选与外部候选共用校验及去重，空集合也必须初始化。
    fields.forEach((field) => {
        const localCandidates = (Array.isArray(field.candidates) ? field.candidates : [])
          .map((candidate) => normalizeFieldCandidate(candidate, field.field_id, field.type))
          .filter(Boolean);
        const matched = externalCandidates.filter((candidate) =>
          (candidate.field_id && candidate.field_id === field.field_id) ||
          (!candidate.field_id && candidate.field && candidate.field === field.type));
        const seen = new Set();
        field.candidates = [];
        localCandidates.concat(matched).forEach((candidate) => {
          const key = candidate.value + "\u0000" + candidate.source;
          if (!seen.has(key)) { field.candidates.push(candidate); seen.add(key); }
        });
        if (!field.field_status) {
          field.field_status = field.candidates.find((candidate) => candidate.field_status)?.field_status || "";
        }
    });

    return {
      isContract,
      task: payload.task || {
        task_id: payload.job_id || result.job_id || "",
        provider,
        mode: payload.mode || (demo ? "demo" : "live"),
        schema_version: result.schema_version || "legacy",
        rule_version: result.rule_version || "legacy",
        result_version: result.result_version || 1,
      },
      blocks,
      fields,
      regions: Array.isArray(payload.regions)
        ? payload.regions
        : (Array.isArray(result.regions) ? result.regions : []),
      issues: Array.isArray(payload.issues)
        ? payload.issues
        : (Array.isArray(result.issues) ? result.issues : []),
      completeness: payload.completeness || result.completeness || null,
      engineeringReview: payload.engineering_review || result.engineering_review || null,
      confirmedEngineering: payload.confirmed_engineering_items || result.confirmed_engineering_items || [],
      result,
    };
  }

  function completenessOfDocument(doc) {
    if (doc.completeness && typeof doc.completeness.denominator === "number") {
      const total = doc.completeness.denominator;
      const recognized = typeof doc.completeness.numerator === "number"
        ? doc.completeness.numerator
        : doc.fields.filter((field) => !emptyValue(field.value)).length;
      return { recognized, total, ratio: total ? recognized / total : null };
    }
    const total = doc.fields.length;
    const recognized = doc.fields.filter((field) => !emptyValue(field.value)).length;
    return { recognized, total, ratio: total ? recognized / total : null };
  }

  // 首次识别保持固定消费夹具所需的最小函数边界；保存与重载统一走 syncDocumentView。
  function renderResult(payload, snapshot) {
    const result = payload.result || {};
    const doc = adaptDocument(payload);
    state.document = doc;
    state.snapshot = snapshot;
    state.fieldFilter = "all";
    state.fieldQuery = "";
    if (typeof fieldSearch !== "undefined" && fieldSearch) fieldSearch.value = "";
    if (typeof activateResultTab === "function") activateResultTab("structured");
    if (typeof documentSeq === "number") documentSeq += 1;
    const completeness = doc.isContract ? completenessOfDocument(doc) : completenessOf(result);
    const provider = String(doc.task.provider || "");
    const demo = !provider || provider === "demo";
    const mode = doc.task.mode || (demo ? "demo" : "live");
    const confidences = doc.blocks
      .map((block) => block.confidence)
      .filter((value) => typeof value === "number");
    const averageConfidence = confidences.length
      ? confidences.reduce((sum, value) => sum + value, 0) / confidences.length
      : null;

    renderResultMode(payload, snapshot);
    const percent = completeness.ratio === null ? null : Math.round(completeness.ratio * 100);
    if (qualityBar) qualityBar.style.width = (percent === null ? 0 : percent) + "%";
    qualityScore.textContent = percent === null ? "不适用" : percent + "%";
    resultFileName.textContent = result.file_name || doc.task.task_id || "工程图纸";
    resultTitle.textContent = result.title || "未命名图纸";
    const taskId = String(doc.task.task_id || state.jobId || "");
    if (typeof resultTaskId !== "undefined" && resultTaskId) {
      resultTaskId.textContent = taskId ? taskId.slice(0, 8) + "…" : "—";
      resultTaskId.title = taskId || "未提供任务编号";
    }
    if (typeof resultVersion !== "undefined" && resultVersion) {
      resultVersion.textContent = "v" + (doc.task.result_version || "?");
    }
    if (typeof renderIssues === "function") renderIssues(doc);
    metricProvider.textContent = PROVIDER_TEXT[provider] || provider || "未返回";
    metricMode.textContent = MODE_TEXT[mode] || mode;
    metricBlocks.textContent = doc.blocks.length;
    metricConfidence.textContent = averageConfidence === null
      ? "未提供"
      : `${(averageConfidence * 100).toFixed(1)}%`;
    metricFields.textContent = `${completeness.recognized}/${completeness.total}`;
    if (resultStatus) {
      resultStatus.textContent = "已返回结果 · 完整度 " + completeness.recognized + "/" + completeness.total;
    }

    renderFieldList(doc.fields);
    renderTable(doc.fields);
    renderEngineeringReview();
    mountEvidence(payload, snapshot, doc);
    rawText.textContent = result.raw_text || "未返回 OCR 文本";
    jsonText.textContent = JSON.stringify(payload, null, 2);
    emptyState.classList.add("hidden");
    resultContent.classList.remove("hidden");
    copyButton.disabled = false;
    exportButton.disabled = false;
    state.jobId = payload.job_id || "";
    state.payload = payload;

    if (window.innerWidth < 1220) {
      resultPanel.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }

  function clearSelection() {
    markTaskIntent();
    clearBatch();
    state.file = null;
    state.sampleId = "";
    fileInput.value = "";
    previewWrap.classList.add("hidden");
    resetPreviewUrl();
    setSampleActive("");
    setMessage("");
  }

  /* 坐标来源分三级：真实 OCR / 示例自带标注 / 不可用。
     演示提供方返回的是占位坐标，直接画框等于伪造证据，因此单独处理。 */
  // 用一个独立的图片探针量取本次快照的真实像素尺寸。
  // 解码失败返回 null，界面按「不可用」处理，绝不回退到上一张图的尺寸。
  function measureImage(url) {
    return new Promise((resolve) => {
      const probe = new Image();
      probe.onload = () => resolve({ width: probe.naturalWidth || 0, height: probe.naturalHeight || 0 });
      probe.onerror = () => resolve(null);
      probe.src = url;
    });
  }

  // 证据图当前持有的 object URL；换图时回收上一份，避免泄漏。
  function adoptEvidenceUrl(url) {
    if (evidenceObjectUrl && evidenceObjectUrl !== url) URL.revokeObjectURL(evidenceObjectUrl);
    evidenceObjectUrl = url;
  }

  function showEvidenceStatus(text) {
    if (!evidenceStatus) return;
    evidenceStatus.textContent = text;
    evidenceStatus.hidden = false;
  }

  function hideEvidenceStatus() {
    if (evidenceStatus) evidenceStatus.hidden = true;
  }

  /* 新结果发布时先整体清空上一轮证据：画布、框、列表、检查器、来源、像素指标。
     否则在解码/标注等待期间会出现"新图配旧框、旧列表、旧来源"的中间态。 */
  function beginEvidenceLoading() {
    const viewer = state.evidence.viewer;
    state.evidence.items = [];
    if (viewer) {
      viewer.setItems([]);
      viewer.loadImage("", 0, 0);
    }
    evidenceList.replaceChildren();
    const loading = document.createElement("li");
    loading.className = "evidence-empty";
    loading.textContent = "正在准备证据…";
    evidenceList.appendChild(loading);
    if (evidenceCount) evidenceCount.textContent = "—";
    evidenceInspector.replaceChildren();
    const hint = document.createElement("p");
    hint.className = "evidence-inspector-empty";
    hint.textContent = "正在准备证据…";
    evidenceInspector.appendChild(hint);
    setEvidenceSource("loading", "原图坐标 · 准备中");
    if (metricEvidence) metricEvidence.textContent = "准备中";
    if (metricImage) metricImage.textContent = "—";
    setEvidenceNote("");
    showEvidenceStatus("正在加载原图…");
  }

  /* 图、框、列表、来源、指标在同一段同步代码里一次性发布，中间不插入 await。 */
  function publishEvidence(snapshot, measured, items, kind, label, note) {
    const viewer = state.evidence.viewer;
    adoptEvidenceUrl(snapshot.objectUrl);
    viewer.loadImage(snapshot.objectUrl, measured.width, measured.height);
    state.evidence.items = items;
    state.evidence.indexById = {};
    items.forEach(function (item, index) {
      if (item.block_id) state.evidence.indexById[item.block_id] = index;
    });
    viewer.setItems(items);
    if (metricImage) metricImage.textContent = measured.width + "×" + measured.height;
    setEvidenceSource(kind, label);
    setEvidenceNote(note);
    renderEvidenceList();
    renderInspector(-1);
    selectEvidence(-1);
    hideEvidenceStatus();
  }

  function evidenceDecodeFailed() {
    const viewer = state.evidence.viewer;
    state.evidence.items = [];
    if (viewer) { viewer.setItems([]); viewer.loadImage("", 0, 0); }
    evidenceList.replaceChildren();
    const empty = document.createElement("li");
    empty.className = "evidence-empty";
    empty.textContent = "原图无法解码，未生成证据。";
    evidenceList.appendChild(empty);
    if (evidenceCount) evidenceCount.textContent = "0";
    renderInspector(-1);
    setEvidenceSource("none", "原图坐标 · 不可用");
    if (metricEvidence) metricEvidence.textContent = "不可用";
    if (metricImage) metricImage.textContent = "解码失败";
    setEvidenceNote("原图无法解码，请更换图片。");
    showEvidenceStatus("原图加载失败");
  }

  async function mountEvidence(payload, snapshot, doc) {
    const viewer = state.evidence.viewer;
    if (!viewer || !snapshot) return;

    beginEvidenceLoading();

    const measured = await measureImage(snapshot.objectUrl);
    // 期间已有更新的请求：丢弃本次回写并回收快照 URL，不触碰当前画面。
    if (snapshot.id !== requestSeq) { URL.revokeObjectURL(snapshot.objectUrl); return; }
    if (!measured || !measured.width || !measured.height) {
      evidenceDecodeFailed();
      return;
    }

    const provider = providerOf(payload);
    const isDemo = !provider || provider === "demo";
    const sample = samples.find((item) => item.id === snapshot.sampleId);

    if (!isDemo) {
      const blocks = doc && Array.isArray(doc.blocks) ? doc.blocks : [];
      publishEvidence(snapshot, measured, blocks.map(toEvidenceItem),
                      "ocr", "原图坐标 · OCR", "");
      return;
    }

    if (sample) {
      try {
        const response = await fetch(sample.url.replace(/\.png$/i, ".boxes.json"), { cache: "no-store" });
        if (!response.ok) throw new Error("annotation-missing");
        const doc = await response.json();
        if (snapshot.id !== requestSeq) return;
        const blocks = Array.isArray(doc.blocks) ? doc.blocks : [];
        const scaleX = doc.image_width ? measured.width / doc.image_width : 1;
        const scaleY = doc.image_height ? measured.height / doc.image_height : 1;
        publishEvidence(snapshot, measured, toEvidenceItems(blocks, scaleX, scaleY),
                        "annotation", "原图坐标 · 示例标注", "");
        return;
      } catch (error) {
        if (snapshot.id !== requestSeq) return;
      }
    }

    // 有图但没有可用坐标：仍然发布图片，只是不画框并写明原因。
    publishEvidence(snapshot, measured, [], "none", "原图坐标 · 不可用",
                    "暂未取得文字位置信息。");
  }


  state.evidence.viewer = new window.DrawMindEvidence.Viewer({
    viewport: evidenceViewport,
    stage: evidenceStage,
    image: evidenceImage,
    svg: evidenceSvg,
    tip: evidenceTip,
    onSelect: (index) => {
      renderInspector(index);
      Array.from(evidenceList.children).forEach((li) => {
        li.classList.toggle("is-active", li.dataset.index === String(index));
      });
    },
    onRegion: (region) => {
      const taskId = (state.document && state.document.task && state.document.task.task_id) || state.jobId || "";
      const field = state.review.field;
      const itemId = field && field.engineeringItem && canReviewEngineering() ? field.field_id : null;
      state.region.value = Object.assign({}, region, {
        task_id: taskId,
        document_seq: documentSeq,
        item_id: itemId,
      });
      if (regionSubmit) regionSubmit.hidden = !!itemId;
      if (regionBar) {
        regionBar.hidden = false;
        regionInfo.textContent = "已框选 " + region.region.x0 + "," + region.region.y0 +
          " → " + region.region.x1 + "," + region.region.y1 + "（原图像素）";
        setRegionMessage(itemId ? "已绑定当前工程条目；请在检查器确认或保存修订。" : "");
      }
      updateReviewActions();
      if (itemId) {
        setMobilePane("right");
        focusReviewValue();
      }
    },
    onViewChange: (view) => {
      const ratio = Math.round((view.ratio || 1) * 100);
      evidenceZoom.textContent = "缩放 " + ratio + "%　原图 " + view.imageWidth + "×" + view.imageHeight;
    },
  });

  Array.from(document.querySelectorAll("[data-ev]")).forEach((button) => {
    button.addEventListener("click", () => {
      const viewer = state.evidence.viewer;
      const action = button.dataset.ev;
      if (action === "in") viewer.zoomBy(1.25);
      else if (action === "out") viewer.zoomBy(1 / 1.25);
      else if (action === "fit") viewer.fit();
      else if (action === "one") viewer.setZoomRatio(1 / (viewer.getView().fit || 1));
      else if (action === "region") {
        const on = button.getAttribute("aria-pressed") !== "true";
        button.setAttribute("aria-pressed", String(on));
        viewer.setRegionMode(on);
        if (!on) clearRegion();
      }
    });
  });

  document.addEventListener("keydown", (event) => {
    if (libraryDialog && !libraryDialog.hidden && event.key === "Tab") {
      const focusable = Array.from(libraryDialog.querySelectorAll(
        'button:not(:disabled), input:not(:disabled), select:not(:disabled), a[href], [tabindex]:not([tabindex="-1"])'
      )).filter((node) => node.offsetWidth || node.offsetHeight || node.getClientRects().length);
      if (focusable.length) {
        const first = focusable[0];
        const last = focusable[focusable.length - 1];
        if (event.shiftKey && document.activeElement === first) {
          event.preventDefault(); last.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
          event.preventDefault(); first.focus();
        }
      }
    }
    if (event.key !== "Escape") return;
    if (libraryDialog && !libraryDialog.hidden) {
      closeLibrary();
      return;
    }
    if (pageAlert && !pageAlert.hidden) {
      hidePageAlert();
      return;
    }
    selectEvidence(-1);
  });

  fileInput.addEventListener("change", (event) => {
    showFiles(event.target.files);
  });

  ["dragenter", "dragover"].forEach((eventName) => {
    dropZone.addEventListener(eventName, (event) => {
      event.preventDefault();
      dropZone.classList.add("dragging");
    });
  });

  ["dragleave", "drop"].forEach((eventName) => {
    dropZone.addEventListener(eventName, (event) => {
      event.preventDefault();
      dropZone.classList.remove("dragging");
    });
  });

  dropZone.addEventListener("drop", (event) => {
    const files = event.dataTransfer && event.dataTransfer.files;
    if (files && files.length) showFiles(files);
  });

  sampleButtons.forEach((button) => {
    button.addEventListener("click", () => loadSample(button.dataset.sampleId));
  });

  if (clearButton) {
    clearButton.addEventListener("click", clearSelection);
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!guardTaskSwitch()) return;
    markTaskIntent();
    if (state.batch.items.length > 1) {
      runBatch();
      return;
    }
    if (!state.file) {
      setMessage("请先选择一张图纸。");
      showToast("还没有选择图纸");
      return;
    }

    // 提交瞬间固定本次请求的图片与示例标识：
    // 等待期间用户换图，也只能影响到下一次请求，不会把本次文字块画到新图上。
    const snapshot = {
      id: ++requestSeq,
      objectUrl: URL.createObjectURL(state.file),
      sampleId: state.sampleId,
      fileName: state.file.name,
      demoText: demoText ? demoText.value : "",
    };

    const formData = new FormData();
    formData.append("file", state.file);
    if (snapshot.demoText) formData.append("demo_text", snapshot.demoText);

    setLoading(true);
    setMessage("");
    startProcessAnimation();
    try {
      const response = await fetch("/api/recognize", { method: "POST", body: formData });
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.error || "识别失败，请检查服务配置。");
      if (snapshot.id !== requestSeq) { URL.revokeObjectURL(snapshot.objectUrl); return; }
      completeProcessAnimation();
      closeReview();
      clearRegion();
      renderResult(payload, snapshot);
      setMobilePane("center");
      setMessage("识别完成。工程标注是候选；复核工作簿会区分已确认和待复核结果。", false);
      showToast("识别完成");
    } catch (error) {
      URL.revokeObjectURL(snapshot.objectUrl);
      if (snapshot.id !== requestSeq) return;
      processToken += 1;
      processStrip.classList.add("hidden");
      setMessage(error.message || "请求失败，请稍后重试。");
      showToast("识别失败，请查看错误提示");
    } finally {
      if (snapshot.id === requestSeq) setLoading(false);
    }
  });

  function clearArchivedEvidence() {
    state.evidence.items = [];
    state.evidence.indexById = {};
    if (state.evidence.viewer) {
      state.evidence.viewer.setRegionMode(false);
      state.evidence.viewer.clearRegion();
      state.evidence.viewer.setItems([]);
      state.evidence.viewer.setHighlights([]);
      state.evidence.viewer.loadImage("", 0, 0);
    }
    evidenceImage.removeAttribute("src");
    adoptEvidenceUrl("");
    renderEvidenceList();
    renderInspector(-1);
    setEvidenceSource("none", "历史快照 · 原图未载入");
    setEvidenceNote("历史任务已载入；查询接口不返回原图，结构化结果与指定版本导出仍可使用。");
    if (evidenceZoom) evidenceZoom.textContent = "原图未载入";
  }

  async function openArchivedSnapshot(item) {
    if (!guardTaskSwitch()) return;
    const requestSeq = ++archiveLoadSeq;
    const intentSeq = taskIntentSeq;
    const documentAtStart = state.document;
    const documentSeqAtStart = documentSeq;
    setLibraryStatusText("正在载入任务快照…");
    try {
      const response = await fetch("/api/tasks/" + encodeURIComponent(item.task_id) +
        "?result_version=" + encodeURIComponent(item.result_version));
      const payload = await response.json().catch(function () { return {}; });
      if (requestSeq !== archiveLoadSeq || intentSeq !== taskIntentSeq ||
          state.document !== documentAtStart || documentSeq !== documentSeqAtStart) return;
      if (!response.ok) throw new Error(payload.message || payload.error || "任务快照载入失败");
      if (!guardTaskSwitch()) return;
      closeLibrary(false, false);
      closeReview();
      clearRegion();
      clearSelection();
      state.snapshot = null;
      renderResult(payload, null);
      clearArchivedEvidence();
      if (resultStatus) {
        resultStatus.textContent = "历史快照 · v" + item.result_version + " · 原图未载入";
      }
      setMobilePane("center");
      activateResultTab("structured", true);
      showToast("已载入历史快照 v" + item.result_version);
    } catch (error) {
      if (requestSeq !== archiveLoadSeq || intentSeq !== taskIntentSeq ||
          state.document !== documentAtStart || documentSeq !== documentSeqAtStart) return;
      setLibraryStatusText(error.message || "任务快照载入失败，请稍后重试。", "error");
    }
  }

  function setLibraryStatusText(text, kind) {
    if (!libraryStatus) return;
    libraryStatus.textContent = text || "";
    libraryStatus.className = "library-status" + (kind ? " is-" + kind : "");
  }

  function renderLibrary() {
    if (!libraryBody) return;
    libraryBody.replaceChildren();
    const items = state.library.items;
    if (!items.length) {
      const tr = document.createElement("tr");
      const td = document.createElement("td");
      td.colSpan = 7;
      td.className = "library-empty";
      td.textContent = "没有符合条件的图纸。";
      tr.appendChild(td);
      libraryBody.appendChild(tr);
    }
    items.forEach((item) => {
      const tr = document.createElement("tr");
      tr.dataset.taskId = item.task_id;
      tr.dataset.version = String(item.result_version);
      [item.drawing_number, item.name, item.material, "v" + item.result_version,
       MODE_TEXT[item.mode] || item.mode, item.created_at].forEach((value) => {
        const td = document.createElement("td");
        td.textContent = value === null || value === undefined || value === "" ? "—" : String(value);
        tr.appendChild(td);
      });
      const actions = document.createElement("td");
      actions.className = "library-actions";
      const open = document.createElement("button");
      open.type = "button";
      open.className = "btn library-open";
      open.dataset.taskId = item.task_id;
      open.dataset.version = String(item.result_version);
      open.textContent = "载入";
      open.disabled = state.batch.busy;
      open.title = state.batch.busy ? "批量识别完成后可载入其他任务" : "载入该任务版本";
      open.addEventListener("click", () => openArchivedSnapshot(item));
      const libraryExportButton = document.createElement("button");
      libraryExportButton.type = "button";
      libraryExportButton.className = "btn library-export";
      libraryExportButton.dataset.taskId = item.task_id;
      libraryExportButton.dataset.version = String(item.result_version);
      libraryExportButton.textContent = "导出";
      libraryExportButton.addEventListener("click", () => {
        window.location.href = "/api/export/" + encodeURIComponent(item.task_id) +
          "?result_version=" + encodeURIComponent(item.result_version);
      });
      actions.append(open, libraryExportButton);
      tr.appendChild(actions);
      libraryBody.appendChild(tr);
    });
    const pages = Math.max(1, Math.ceil(state.library.total / state.library.pageSize));
    if (libraryTotal) libraryTotal.textContent = "共 " + state.library.total + " 条";
    if (libraryPage) libraryPage.textContent = "第 " + state.library.page + " / " + pages + " 页";
    if (libraryPrev) libraryPrev.disabled = state.library.page <= 1;
    if (libraryNext) libraryNext.disabled = state.library.page >= pages;
  }

  async function loadLibrary(resetPage) {
    if (!libraryBody) return;
    // 查询或翻页代表新的操作意图，旧列表发起的快照不得再切换任务。
    archiveLoadSeq += 1;
    const requestSeq = ++libraryQuerySeq;
    if (resetPage) state.library.page = 1;
    const params = new URLSearchParams({
      page: String(state.library.page),
      page_size: String(state.library.pageSize),
    });
    [["drawing_number", libraryDrawingNumber], ["name", libraryName], ["material", libraryMaterial]]
      .forEach(([key, input]) => {
        const value = input ? input.value.trim() : "";
        if (value) params.set(key, value);
      });
    setLibraryStatusText("正在查询图纸库…");
    try {
      const response = await fetch("/api/drawings?" + params.toString());
      const data = await response.json().catch(function () { return {}; });
      if (requestSeq !== libraryQuerySeq) return;
      if (!response.ok) throw new Error(data.message || data.error || "图纸库查询失败");
      state.library.items = Array.isArray(data.items) ? data.items : [];
      state.library.total = Number(data.total) || 0;
      state.library.page = Number(data.page) || state.library.page;
      state.library.pageSize = Number(data.page_size) || state.library.pageSize;
      renderLibrary();
      const busyMessage = state.batch.busy ? "批量识别进行中：可查询，完成后再载入任务。" : "";
      setLibraryStatusText(busyMessage || (data.items && data.items.length ? "" : "没有符合条件的图纸。"));
    } catch (error) {
      if (requestSeq !== libraryQuerySeq) return;
      state.library.items = [];
      state.library.total = 0;
      renderLibrary();
      setLibraryStatusText(error.message || "图纸库查询失败，请稍后重试。", "error");
    }
  }

  function syncLibraryBatchState() {
    document.querySelectorAll(".library-open").forEach((button) => {
      button.disabled = state.batch.busy;
      button.title = state.batch.busy ? "批量识别完成后可载入其他任务" : "载入该任务版本";
    });
  }

  function openLibrary() {
    if (!libraryDialog) return;
    libraryReturnFocus = document.activeElement;
    libraryDialog.hidden = false;
    if (libraryPageSize) libraryPageSize.value = String(state.library.pageSize);
    setLibraryStatusText("");
    if (libraryDrawingNumber) libraryDrawingNumber.focus();
    loadLibrary(true);
  }

  function closeLibrary(cancelPending = true, restoreFocus = true) {
    if (cancelPending) archiveLoadSeq += 1;
    if (libraryDialog) libraryDialog.hidden = true;
    if (restoreFocus && libraryReturnFocus && document.contains(libraryReturnFocus)) {
      libraryReturnFocus.focus();
    }
    libraryReturnFocus = null;
  }

  function activateResultTab(name, focus) {
    const selected = resultTabs.find((tab) => tab.dataset.tab === name) || resultTabs[0];
    if (!selected) return;
    resultTabs.forEach((tab) => {
      const active = tab === selected;
      tab.classList.toggle("active", active);
      tab.setAttribute("aria-selected", String(active));
      tab.tabIndex = active ? 0 : -1;
    });
    document.querySelectorAll(".tab-panel").forEach((panel) => {
      panel.classList.toggle("active", panel.dataset.panel === selected.dataset.tab);
    });
    if (focus) selected.focus();
  }

  function setMobilePane(target) {
    mobilePaneButtons.forEach((button) => {
      const active = button.dataset.paneTarget === target;
      button.classList.toggle("active", active);
      button.setAttribute("aria-pressed", String(active));
    });
    panes.forEach((pane) => {
      const active = pane.classList.contains("pane-" + target);
      pane.classList.toggle("is-active", active);
    });
  }

  resultTabs.forEach((tab) => {
    tab.addEventListener("click", () => activateResultTab(tab.dataset.tab));
    tab.addEventListener("keydown", (event) => {
      const index = resultTabs.indexOf(tab);
      let next = null;
      if (event.key === "ArrowRight") next = resultTabs[(index + 1) % resultTabs.length];
      else if (event.key === "ArrowLeft") next = resultTabs[(index - 1 + resultTabs.length) % resultTabs.length];
      else if (event.key === "Home") next = resultTabs[0];
      else if (event.key === "End") next = resultTabs[resultTabs.length - 1];
      if (next) {
        event.preventDefault();
        activateResultTab(next.dataset.tab, true);
      }
    });
  });
  if (docIssueSummary) docIssueSummary.addEventListener("click", () => activateResultTab("issues"));
  mobilePaneButtons.forEach((button) => button.addEventListener("click", () => setMobilePane(button.dataset.paneTarget)));
  fieldFilters.forEach((button) => button.addEventListener("click", () => {
    state.fieldFilter = button.dataset.fieldFilter || "all";
    if (state.document) renderFieldList(state.document.fields);
  }));
  if (fieldSearch) fieldSearch.addEventListener("input", () => {
    state.fieldQuery = fieldSearch.value || "";
    if (state.document) renderFieldList(state.document.fields);
  });
  if (reviewValue) reviewValue.addEventListener("input", () => {
    if (state.review.candidate && reviewValue.value !== state.review.candidate.value) clearCandidateSelection();
    updateReviewActions();
    updateReviewDirtyState();
    if (!reviewBusy) setReviewMessage(isReviewDirty() ? "有未保存修改，保存后生效。" : "");
  });
  if (fieldNext) fieldNext.addEventListener("click", goToNextPendingField);
  if (pageAlertClose) pageAlertClose.addEventListener("click", hidePageAlert);
  if (batchExport) batchExport.addEventListener("click", exportBatchSummary);
  if (batchClear) batchClear.addEventListener("click", () => {
    if (state.batch.busy) return;
    clearSelection();
    setMessage("已清空批量队列。", false);
  });
  if (libraryButton) libraryButton.addEventListener("click", openLibrary);
  if (libraryClose) libraryClose.addEventListener("click", closeLibrary);
  if (libraryDialog) libraryDialog.addEventListener("click", (event) => {
    if (event.target === libraryDialog) closeLibrary();
  });
  if (libraryFilters) libraryFilters.addEventListener("submit", (event) => {
    event.preventDefault();
    loadLibrary(true);
  });
  if (libraryReset) libraryReset.addEventListener("click", () => {
    [libraryDrawingNumber, libraryName, libraryMaterial].forEach((input) => { if (input) input.value = ""; });
    loadLibrary(true);
  });
  if (libraryPageSize) libraryPageSize.addEventListener("change", () => {
    state.library.pageSize = Number(libraryPageSize.value) || 20;
    loadLibrary(true);
  });
  if (libraryPrev) libraryPrev.addEventListener("click", () => {
    if (state.library.page > 1) {
      state.library.page -= 1;
      loadLibrary(false);
    }
  });
  if (libraryNext) libraryNext.addEventListener("click", () => {
    const pages = Math.max(1, Math.ceil(state.library.total / state.library.pageSize));
    if (state.library.page < pages) {
      state.library.page += 1;
      loadLibrary(false);
    }
  });
  setMobilePane("left");

  function documentCopyText() {
    const doc = state.document;
    if (!doc) return "";
    const result = (state.payload && state.payload.result) || {};
    const titleField = doc.fields.find(function (field) { return field.type === "title"; });
    const title = result.title || (titleField && titleField.value) || "未命名图纸";
    const lines = [
      "文件：" + (result.file_name || doc.task.task_id || "-"),
      "标题：" + title,
      "版本：v" + (doc.task.result_version || "?"),
    ];
    const seen = new Set(["title"]);
    doc.fields.forEach(function (field) {
      if (field.engineeringItem || field.type === "尺寸" || field.type === "dimensions" || seen.has(field.type)) return;
      seen.add(field.type);
      lines.push((labelOf(field) || field.field_id) + "：" +
                 (emptyValue(field.value) ? "-" : String(field.value)));
    });
    lines.push("工程标注（仅人工确认，整图未签发）：");
    const confirmed = Array.isArray(doc.confirmedEngineering) ? doc.confirmedEngineering : [];
    if (!confirmed.length) lines.push("无已确认条目。");
    else confirmed.forEach((item) => lines.push(item.item_id + "：" + item.raw_text));
    if (doc.engineeringReview) lines.push("待复核候选：" + doc.engineeringReview.pending_count);
    return lines.join("\n");
  }

  copyButton.addEventListener("click", async () => {
    if (!state.payload) return;
    const copyText = documentCopyText();
    try {
      await navigator.clipboard.writeText(copyText);
      showToast("结构化结果已复制");
    } catch (_error) {
      const helper = document.createElement("textarea");
      helper.value = copyText;
      document.body.appendChild(helper);
      helper.select();
      document.execCommand("copy");
      helper.remove();
      showToast("结构化结果已复制");
    }
  });

  exportButton.addEventListener("click", () => {
    const doc = state.document;
    const taskId = (doc && doc.task && doc.task.task_id) || state.jobId;
    if (!taskId) return;
    const version = doc && doc.task ? doc.task.result_version : null;
    if (!Number.isInteger(version) || version < 1) {
      showToast("缺少结果版本，请重新识别后导出。");
      return;
    }
    const query = "?result_version=" + encodeURIComponent(version);
    window.location.href = "/api/export/" + encodeURIComponent(taskId) + query;
  });
})();

