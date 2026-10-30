/* 用C的固定提交函数访问临时Flask服务，验证真实请求与冲突消费。 */
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const assert = require("node:assert/strict");
const input = JSON.parse(fs.readFileSync(0, "utf8"));
assert.ok(/^http:\/\/127\.0\.0\.1:\d+$/.test(input.origin));
const payload = input.payload;
const field = payload.fields.find((item) => item.type === "material");
const messages = [];
const requests = [];
const context = {
  state: { review: { field }, document: { task: payload.task, fields: payload.fields }, jobId: payload.job_id,
    region: { value: { polygon: [{x:1,y:1},{x:7,y:1},{x:7,y:7},{x:1,y:7}], image_width:8, image_height:8 } } },
  fetch: async (url, options) => {
    assert.equal(url, "/api/tasks/" + payload.job_id + "/fields");
    requests.push(JSON.parse(options.body));
    return fetch(input.origin + url, options);
  },
  setReviewMessage(message, kind) { messages.push({ message, kind }); },
  setRegionMessage(message, kind) { messages.push({ message, kind }); },
  renderFieldList() {}, renderTable() {}, openReview() {},
};
vm.createContext(context);
vm.runInContext(fs.readFileSync(path.join(__dirname, "../fixtures/contract/c-review-functions.js"), "utf8"), context);
(async () => {
  await context.patchField({ value: "45钢", value_origin: "manual", review_status: "confirmed" });
  assert.equal(context.state.document.task.result_version, 2);
  assert.equal(field.value, "45钢");
  assert.equal(messages.at(-1).kind, "ok");
  context.state.document.task.result_version = 1;
  await context.patchField({ value: "铝合金", value_origin: "manual", review_status: "confirmed" });
  assert.ok(messages.at(-1).message.includes("当前版本 v2"));
  assert.equal(field.value, "45钢");
  context.state.document.task.result_version = 2;
  await context.submitRegion();
  assert.equal(messages.at(-1).kind, "ok");
  console.log(JSON.stringify({ requests, messages }));
})().catch((error) => { console.error(error); process.exitCode = 1; });
