/* normalizeQuad 回归用例（零依赖，可直接 node 运行）
 *
 * 覆盖评审提出的退化输入：[{0,1},{1,0},{2,1},{1,2}] 是菱形，
 * 旧实现按 x+y / y-x 取极值会重复取到 (1,2) 并丢掉 (2,1)，证据框退化成三角形。
 *
 * 运行：node tests/browser/quad.test.cjs
 */
const path = require("path");
const mod = require(path.resolve(__dirname, "../../static/js/evidence.js"));
const { normalizeQuad } = mod.DrawMindEvidence;

let failed = 0;
function check(name, ok, extra) {
  if (!ok) failed += 1;
  console.log((ok ? "PASS  " : "FAIL  ") + name + (extra ? "  :: " + extra : ""));
}

function distinct(points) {
  return new Set(points.map((p) => p.x + "," + p.y)).size;
}

function startsAtTopLeft(points) {
  const start = points[0];
  return points.every((p) =>
    p.y > start.y + 1e-9 || (Math.abs(p.y - start.y) <= 1e-9 && p.x >= start.x - 1e-9));
}

const cases = [
  ["菱形（评审用例）", [{ x: 0, y: 1 }, { x: 1, y: 0 }, { x: 2, y: 1 }, { x: 1, y: 2 }]],
  ["旋转矩形", [{ x: 10, y: 20 }, { x: 30, y: 10 }, { x: 40, y: 30 }, { x: 20, y: 40 }]],
  ["打乱顺序的轴对齐矩形", [{ x: 100, y: 60 }, { x: 0, y: 0 }, { x: 100, y: 0 }, { x: 0, y: 60 }]],
  ["顺时针输入", [{ x: 5, y: 5 }, { x: 45, y: 8 }, { x: 42, y: 33 }, { x: 3, y: 30 }]],
  ["逆时针输入", [{ x: 3, y: 30 }, { x: 42, y: 33 }, { x: 45, y: 8 }, { x: 5, y: 5 }]],
  ["细长倾斜矩形", [{ x: 0, y: 0 }, { x: 200, y: 12 }, { x: 198, y: 22 }, { x: -2, y: 10 }]],
];

cases.forEach(([name, points]) => {
  const quad = normalizeQuad(points);
  check(name + "：保留 4 个独立顶点", quad.length === 4 && distinct(quad) === 4, JSON.stringify(quad));
  check(name + "：起点为最上、其次最左", startsAtTopLeft(quad), JSON.stringify(quad[0]));
});

// 顶点簇：旋转后仍应保持环状顺序（相邻两点共享一条边，不应该出现自交的对角跳跃）
const diamond = normalizeQuad([{ x: 0, y: 1 }, { x: 1, y: 0 }, { x: 2, y: 1 }, { x: 1, y: 2 }]);
check("菱形：起点为 (1,0)", diamond[0].x === 1 && diamond[0].y === 0, JSON.stringify(diamond[0]));
check("菱形：环状顺序不交叉",
  JSON.stringify(diamond) === JSON.stringify([{ x: 1, y: 0 }, { x: 2, y: 1 }, { x: 1, y: 2 }, { x: 0, y: 1 }]),
  JSON.stringify(diamond));

// 非四点输入保持原样，不抛错
const three = normalizeQuad([{ x: 0, y: 0 }, { x: 1, y: 0 }, { x: 0, y: 1 }]);
check("三点输入原样返回", three.length === 3, String(three.length));
const withNaN = normalizeQuad([{ x: 0, y: 0 }, { x: NaN, y: 1 }, { x: 1, y: 1 }, { x: 1, y: 0 }]);
check("非法坐标被过滤后返回 3 点", withNaN.length === 3, String(withNaN.length));

console.log("\n===== " + (failed ? "失败 " + failed + " 项" : "全部通过") + " =====");
process.exit(failed ? 1 : 0);