/* 消费真实接口测试响应，复用页面函数验证模式显示和矩形回退。 */
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const assert = require("node:assert/strict");
const root = path.resolve(__dirname, "../..");
const source = fs.readFileSync(path.join(root, "static/js/app.js"), "utf8");
const evidence = fs.readFileSync(path.join(root, "static/js/evidence.js"), "utf8");
const input = JSON.parse(fs.readFileSync(0, "utf8"));

function functionSource(text, name) {
  const start = text.indexOf("  function " + name + "(");
  assert.ok(start >= 0, "页面函数必须存在：" + name);
  const end = text.indexOf("\n  function ", start + 1);
  return text.slice(start, end < 0 ? text.length : end);
}

const elements = {};
function element(id) {
  return elements[id] ||= { style: {}, dataset: {}, classList: { add() {}, remove() {} } };
}
const context = {
  payload: input.payload, state: {}, samples: [],
  document: { getElementById: element }, window: { innerWidth: 1400 },
  MODE_TEXT: { live: "真实识别", demo: "演示样例" },
  REQUIRED_FIELDS: ["title", "part_numbers", "dimensions", "materials", "remarks"],
  renderFieldList() {}, renderTable() {}, renderEngineeringReview() {}, mountEvidence() {},
  normalizeQuad: require(path.join(root, "static/js/evidence.js")).DrawMindEvidence.normalizeQuad,
  toQuad: require(path.join(root, "static/js/evidence.js")).DrawMindEvidence.toQuad,
};
for (const name of ["qualityBar", "qualityScore", "resultFileName", "resultTitle",
  "metricProvider", "metricMode", "metricBlocks", "metricConfidence", "metricFields",
  "resultStatus", "rawText", "jsonText", "emptyState", "resultContent", "copyButton", "exportButton"]) {
  context[name] = element(name);
}
vm.createContext(context);
vm.runInContext([
  // 展示名映射直接读取生产源码，避免夹具与页面口径分叉。
  source.match(/^  const PROVIDER_TEXT = .*$/m)[0],
  ...["emptyValue", "completenessOf", "describeProvider", "providerOf", "renderResultMode",
    "rectPolygon", "adaptDocument", "completenessOfDocument", "renderResult"]
    .map((name) => functionSource(source, name)),
  "renderResult(payload);",
].join("\n"), context);
assert.equal(context.metricProvider.textContent,
  vm.runInContext("PROVIDER_TEXT[payload.provider] || payload.provider", context));
assert.equal(context.metricMode.textContent, input.mode === "live" ? "真实识别" : "演示样例");
assert.equal(elements["result-mode-banner"].dataset.mode, input.mode);
input.quads.forEach((expected, index) => {
  const block = context.state.document.blocks[index];
  assert.equal(context.rectPolygon(block).length, expected, "矩形回退：" + index);
  assert.equal(context.toQuad(block).length, expected, "证据绘制：" + index);
});

