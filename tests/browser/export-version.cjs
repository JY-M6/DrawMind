/* 执行现有下载按钮处理函数，验证始终绑定页面所见版本。 */
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const assert = require("node:assert/strict");
const source = fs.readFileSync(path.resolve(__dirname, "../../static/js/app.js"), "utf8");
const start = source.indexOf('  exportButton.addEventListener("click",');
assert.ok(start >= 0);
const end = source.indexOf("\n  });", start);
assert.ok(end > start);
let onClick;
const messages = [];
const context = {
  exportButton: { addEventListener(name, handler) { onClick = handler; } },
  state: { jobId: "abc", document: { task: { result_version: 1 } } },
  window: { location: { href: "" } }, showToast(message) { messages.push(message); },
};
vm.createContext(context);
vm.runInContext(source.slice(start, end + "\n  });".length), context);
onClick();
assert.equal(context.window.location.href, "/api/export/abc?result_version=1");
context.state.document.task.result_version = 2;
onClick();
assert.equal(context.window.location.href, "/api/export/abc?result_version=2");
context.state.document.task.result_version = null;
context.window.location.href = "";
onClick();
assert.equal(context.window.location.href, "");
assert.equal(messages.length, 1);
