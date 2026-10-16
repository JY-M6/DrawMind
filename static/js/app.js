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
  };

  let processToken = 0;
  let toastTimer = null;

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
  const loadDemoButton = document.getElementById("load-demo-button");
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
  const qualityScore = document.getElementById("quality-score");
  const scoreRing = document.getElementById("score-ring");
  const metricBlocks = document.getElementById("metric-blocks");
  const metricConfidence = document.getElementById("metric-confidence");
  const metricFields = document.getElementById("metric-fields");
  const fieldCards = document.getElementById("field-cards");
  const resultTableBody = document.getElementById("result-table-body");
  const blockList = document.getElementById("block-list");
  const rawText = document.getElementById("raw-text");
  const jsonText = document.getElementById("json-text");
  const copyButton = document.getElementById("copy-button");
  const exportButton = document.getElementById("export-button");
  const toast = document.getElementById("toast");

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

  function setMessage(message, isError = true) {
    formMessage.textContent = message || "";
    formMessage.style.color = isError ? "#d75868" : "#20a46b";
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

  function showFile(file, sampleId = "") {
    if (!file) return;
    const allowed = /\.(png|jpe?g|bmp|tiff?|webp)$/i.test(file.name);
    if (!allowed) {
      state.file = null;
      setMessage("仅支持 PNG、JPG、BMP、TIFF、WEBP 图片。");
      return;
    }

    state.file = file;
    state.sampleId = sampleId;
    setSampleActive(sampleId);
    fileName.textContent = file.name;
    fileSize.textContent = humanSize(file.size);
    previewWrap.classList.remove("hidden");
    resetPreviewUrl();
    state.previewUrl = URL.createObjectURL(file);
    preview.src = state.previewUrl;
    setMessage("");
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
      showToast("示例图纸已加载，可以直接开始识别");
    } catch (error) {
      setMessage(error.message || "示例加载失败。");
    }
  }

  // 同步接口可观测的事实只有「已提交」和「已返回」两件。
  // 除本地文件校验外，不按定时器伪造 OCR、字段提取等阶段（方案4.4：页面不得伪造阶段进度）。
  function startProcessAnimation() {
    processToken += 1;
    processStrip.classList.remove("hidden");
    processItems.forEach((item) => { item.className = "process-item"; });
    processStrip.querySelector('[data-process="upload"]').classList.add("done");
    ["ocr", "parse", "done"].forEach((stage) => {
      processStrip.querySelector(`[data-process="${stage}"]`).classList.add("waiting");
    });
    if (processNote) {
      processNote.textContent =
        "已提交到服务端，等待同步识别返回；本指示只表示请求进行中，不表示云端已完成的内部阶段。";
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
    if (processNote) processNote.textContent = "服务端已返回结果。";
  }

  function setLoading(loading) {
    submitButton.disabled = loading;
    buttonLabel.textContent = loading ? "正在解析图纸..." : "开始智能识别";
    buttonSpinner.classList.toggle("hidden", !loading);
  }

  function emptyValue(value) {
    return !value || value === "未识别" || (Array.isArray(value) && value.length === 0);
  }

  function isMainField(field) {
    return ["标题", "零件号", "尺寸", "材料", "备注/技术要求"].includes(field);
  }

  // 必要字段及其分母由结果口径给出，前端不臆造权重。
  const REQUIRED_FIELDS = ["title", "part_numbers", "dimensions", "materials", "remarks"];

  // 完整度＝已识别的适用必要字段数 ÷ 适用必要字段总数（方案6.2）。
  // 不掺入置信度、不设最低分：缺失就如实低分，分母为零记为不适用。
  function completenessOf(result) {
    const total = REQUIRED_FIELDS.length;
    const recognized = REQUIRED_FIELDS.filter((key) => !emptyValue(result[key])).length;
    return { recognized, total, ratio: total ? recognized / total : null };
  }

  // 以服务端返回的 provider 为准区分真实识别与演示样例，前端不改写、不推测。
  function describeProvider(provider) {
    const name = String(provider || "").trim();
    if (!name || name === "demo") {
      return {
        demo: true,
        label: "演示样例（预置文本）",
        detail: "本次结果来自内置演示文本，不是真实识别结果，不能作为识别效果或准确率证据。",
      };
    }
    return {
      demo: false,
      label: "真实识别",
      detail: `服务端返回 provider=${name}；请同时核对调用时间与输入摘要。`,
    };
  }

  function renderResultMode(payload) {
    const banner = document.getElementById("result-mode-banner");
    if (!banner) return;
    const info = describeProvider(payload.provider);
    const sample = samples.find((item) => item.id === state.sampleId);
    banner.dataset.mode = info.demo ? "demo" : "live";
    document.getElementById("result-mode-text").textContent = info.label;
    document.getElementById("result-mode-detail").textContent =
      (sample ? `来源：示例图纸「${sample.name}」。` : "") + info.detail;
  }

  function renderFieldCards(rows) {
    fieldCards.replaceChildren();
    rows.forEach((row) => {
      const meta = CARD_META[row.field] || ["数", "#246bfd", "#edf3ff"];
      const card = document.createElement("article");
      card.className = `field-card${emptyValue(row.value) ? " empty" : ""}`;
      card.style.setProperty("--card-color", meta[1]);
      card.style.setProperty("--card-tint", meta[2]);

      const head = document.createElement("div");
      head.className = "field-card-head";
      const icon = document.createElement("span");
      icon.className = "field-card-icon";
      icon.textContent = meta[0];
      const status = document.createElement("span");
      status.textContent = emptyValue(row.value) ? "未命中" : "已识别";
      head.append(icon, status);

      const value = document.createElement("strong");
      value.textContent = emptyValue(row.value) ? "未识别" : row.value;
      card.append(head, value);

      if (!emptyValue(row.value)) {
        const badge = document.createElement("span");
        badge.className = "field-card-badge";
        badge.textContent = isMainField(row.field) ? "核心字段" : "扩展字段";
        card.appendChild(badge);
      }
      fieldCards.appendChild(card);
    });
  }

  function renderTable(rows) {
    resultTableBody.replaceChildren();
    rows.forEach((row) => {
      const tr = document.createElement("tr");
      const field = document.createElement("td");
      const value = document.createElement("td");
      const status = document.createElement("td");
      field.textContent = row.field;
      value.className = "value-cell";
      value.textContent = row.value || "未识别";
      status.className = "status-cell";
      status.textContent = emptyValue(row.value) ? "待补充" : "已提取";
      if (emptyValue(row.value)) status.style.color = "#9aa8b7";
      tr.append(field, value, status);
      resultTableBody.appendChild(tr);
    });
  }

  function renderBlocks(blocks) {
    blockList.replaceChildren();
    if (!blocks.length) {
      const empty = document.createElement("p");
      empty.textContent = "没有返回 OCR 文本块。";
      blockList.appendChild(empty);
      return;
    }
    blocks.forEach((block, index) => {
      const item = document.createElement("article");
      item.className = "block-item";

      const number = document.createElement("span");
      number.className = "block-index";
      number.textContent = String(index + 1).padStart(2, "0");

      const text = document.createElement("span");
      text.className = "block-text";
      text.title = block.text || "";
      text.textContent = block.text || "";

      const meta = document.createElement("span");
      meta.className = "block-meta";
      const confidence = Number.isFinite(block.confidence) ? `${Math.round(block.confidence * 100)}%` : "未提供";
      meta.textContent = `${Math.round(block.left || 0)},${Math.round(block.top || 0)} · ${confidence}`;

      item.append(number, text, meta);
      blockList.appendChild(item);
    });
  }

  function renderResult(payload) {
    const result = payload.result || {};
    const rows = Array.isArray(result.rows) ? result.rows : [];
    const blocks = Array.isArray(payload.blocks) ? payload.blocks : [];
    const completeness = completenessOf(result);

    renderResultMode(payload);
    if (completeness.ratio === null) {
      scoreRing.style.setProperty("--score-angle", "0deg");
      qualityScore.textContent = "不适用";
    } else {
      scoreRing.style.setProperty("--score-angle", `${completeness.ratio * 360}deg`);
      qualityScore.textContent = `${Math.round(completeness.ratio * 100)}%`;
    }
    resultFileName.textContent = result.file_name || "工程图纸";
    resultTitle.textContent = result.title || "未命名图纸";
    metricBlocks.textContent = blocks.length;
    metricConfidence.textContent = Number.isFinite(result.confidence)
      ? `${(result.confidence * 100).toFixed(1)}%`
      : "未提供";
    metricFields.textContent = `${completeness.recognized}/${completeness.total}`;

    renderFieldCards(rows);
    renderTable(rows);
    renderBlocks(blocks);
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
    state.file = null;
    state.sampleId = "";
    fileInput.value = "";
    previewWrap.classList.add("hidden");
    resetPreviewUrl();
    setSampleActive("");
    setMessage("");
  }

  fileInput.addEventListener("change", (event) => {
    showFile(event.target.files && event.target.files[0]);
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
    if (files && files.length) showFile(files[0]);
  });

  sampleButtons.forEach((button) => {
    button.addEventListener("click", () => loadSample(button.dataset.sampleId));
  });

  if (loadDemoButton) {
    loadDemoButton.addEventListener("click", () => loadSample(samples[0] && samples[0].id));
  }

  if (clearButton) {
    clearButton.addEventListener("click", clearSelection);
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!state.file) {
      setMessage("请先上传图片，或点击上方示例图纸。");
      showToast("还没有选择图纸");
      return;
    }

    const formData = new FormData();
    formData.append("file", state.file);
    if (demoText) formData.append("demo_text", demoText.value);

    setLoading(true);
    setMessage("");
    startProcessAnimation();
    try {
      const response = await fetch("/api/recognize", { method: "POST", body: formData });
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.error || "识别失败，请检查服务配置。");
      completeProcessAnimation();
      renderResult(payload);
      setMessage("识别完成，结构化和 Excel 已准备就绪。", false);
      showToast("识别完成");
    } catch (error) {
      processToken += 1;
      processStrip.classList.add("hidden");
      setMessage(error.message || "请求失败，请稍后重试。");
      showToast("识别失败，请查看错误提示");
    } finally {
      setLoading(false);
    }
  });

  document.querySelectorAll(".tab").forEach((tab) => {
    tab.addEventListener("click", () => {
      document.querySelectorAll(".tab").forEach((item) => item.classList.remove("active"));
      document.querySelectorAll(".tab-panel").forEach((panel) => panel.classList.remove("active"));
      tab.classList.add("active");
      const panel = document.querySelector(`[data-panel="${tab.dataset.tab}"]`);
      if (panel) panel.classList.add("active");
    });
  });

  copyButton.addEventListener("click", async () => {
    if (!state.payload) return;
    const result = state.payload.result || {};
    const lines = [
      `文件：${result.file_name || "-"}`,
      `标题：${result.title || "-"}`,
      `零件号：${(result.part_numbers || []).join("；") || "-"}`,
      `尺寸：${(result.dimensions || []).join("；") || "-"}`,
      `材料：${(result.materials || []).join("；") || "-"}`,
      `备注：${(result.remarks || []).join("；") || "-"}`,
    ];
    const copyText = lines.join("\n");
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
    if (!state.jobId) return;
    window.location.href = `/api/export/${encodeURIComponent(state.jobId)}`;
  });
})();

