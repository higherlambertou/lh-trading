// 夜盤順風單卡（update.md 發現 90）：lib/nightCarry.ts 的純函式與 NightCarryView（靜態渲染）。
// 用法：node tests/frontend/night_carry_check.js（需要 frontend/node_modules）；由 tests/test_frontend_night_carry.py 執行。
const path = require("path"), fs = require("fs"), os = require("os"), Module = require("module");
const ROOT = path.resolve(__dirname, "..", ".."), FRONT = path.join(ROOT, "frontend");
process.env.NODE_PATH = path.join(FRONT, "node_modules"); Module._initPaths();
const ts = require("typescript"), React = require("react"), { renderToStaticMarkup } = require("react-dom/server");
const TMP = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "carry-check-")));
process.on("exit", () => { try { fs.rmSync(TMP, { recursive: true, force: true }); } catch (e) { /* 忽略 */ } });
const transpile = (src, out) => {
  fs.writeFileSync(out, ts.transpileModule(fs.readFileSync(src, "utf8"), { compilerOptions: {
    module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX, target: ts.ScriptTarget.ES2020, esModuleInterop: true } }).outputText);
  return require(out);
};
const map = { "@/lib/nightCarry": path.join(TMP, "nightCarry.js"), "@/lib/api": path.join(TMP, "api.js") };
const orig = Module._resolveFilename;
Module._resolveFilename = function (req, ...r) { return map[req] || orig.call(this, req, ...r); };
global.localStorage = { getItem: () => null, setItem: () => {} };
transpile(path.join(FRONT, "lib", "api.ts"), path.join(TMP, "api.js"));
const L = transpile(path.join(FRONT, "lib", "nightCarry.ts"), path.join(TMP, "nightCarry.js"));
const { NightCarryView } = transpile(path.join(FRONT, "components", "NightCarryCard.tsx"), path.join(TMP, "card.js"));
let fail = 0, pass = 0;
const check = (name, ok, extra = "") => { if (ok) pass++; else { fail++; console.log("FAIL: " + name + "  " + JSON.stringify(extra).slice(0, 700)); } };
const at = (s) => new Date(s + "+08:00");

// ── 純函式 ──
check("點數帶正負號", L.signedPts(76.4) === "+76" && L.signedPts(-3527) === "−3,527" && L.signedPts(0) === "0" && L.signedPts(null) === "—");
check("比例", L.winText(0.567) === "57%" && L.winText(undefined) === "—");
const night = (o) => ({ date: "2026-12-21", trend_date: "2026-12-18", side: 1, hold: 1, reason: "偏多", entry_price: null, exit_date: null, exit_price: null,
  status: "wait_entry", note: null, net: null, ...o });
check("還沒決定：平日 13:35 前", L.headline(null, at("2026-12-21T10:00:00")).text === "今天 13:35 決定");
check("還沒決定：週末或 13:35 後沒有列", L.headline(null, at("2026-12-26T10:00:00")).text === "今天沒有紀錄" && L.headline(null, at("2026-12-21T14:00:00")).text === "今天沒有紀錄");
check("留倉／不留倉／結算日", L.headline(night({}), at("2026-12-21T13:40:00")).text === "今晚留倉" && L.headline(night({}), at("2026-12-21T13:40:00")).tone === "hold"
  && L.headline(night({ hold: 0, side: -1, reason: "偏空" }), at("2026-12-21T13:40:00")).text === "今晚不留倉"
  && L.headline(night({ hold: 0, status: "skip", reason: "結算日" }), at("2026-12-16T13:40:00")).text === "今晚不記（結算日）");
check("狀態文字", L.statusText(night({})) === "等日盤收盤價" && L.statusText(night({ status: "wait_exit", entry_price: 38949 })).includes("38,949")
  && L.statusText(night({ status: "done", net: 76 })) === "淨 +76 點" && L.statusText(night({ status: "missing", note: "沒有收盤價" })).includes("沒有收盤價")
  && L.statusText(night({ status: "skip", reason: "結算日" })).includes("結算日"));
check("表格短字", L.shortResult(night({})) === "等收盤" && L.shortResult(night({ status: "wait_exit" })) === "等開盤" && L.shortResult(night({ status: "done", net: -94 })) === "−94 點"
  && L.shortResult(night({ status: "missing" })) === "缺價" && L.shortResult(night({ status: "skip" })) === "不記");
check("決定文字", L.decisionText(night({})) === "留倉" && L.decisionText(night({ hold: 0 })) === "不留倉" && L.decisionText(night({ status: "skip", hold: 0 })) === "不記");

// ── 渲染 ──
const empty = { n: 0 };
const base = { enabled: true, notify: true, cost_pts: 4, today: night({}), recent: [night({})],
  summary: { rule: empty, every_night: empty, skipped: empty, counts: { wait_entry: 1 }, since: "2026-12-21" },
  reference: { period: ["2003-01-03", "2026-12-22"], scale_pts: 47000,
    rule: { pts_year: 4894, sharpe: 0.99, max_dd: -7783, worst_day: -3527, exposure: 0.74 },
    every_night: { pts_year: 5593, sharpe: 0.8, max_dd: -26474, worst_day: -4972, exposure: 1 } } };
let html = renderToStaticMarkup(React.createElement(NightCarryView, { d: base, now: at("2026-12-21T13:40:00") }));
for (const s of ["今晚留倉", "2026-12-18 收盤", "13:40～13:45 買進 1 口微台", "系統只記錄、不會下單", "沒有被證明", "還沒有完成的晚上", "+4,894", "0.99", "−7,783", "−26,474", "12-21"])
  check("畫面有 " + s, html.includes(s), html);
check("警告看得到（不收在說明裡）", !/class="help[^"]*"[^>]*>[^<]*不會下單/.test(html));
const done = { ...base, today: night({ status: "done", entry_price: 38949, exit_price: 39029, net: 76, exit_date: "2026-12-22" }),
  recent: [night({ status: "done", entry_price: 38949, exit_price: 39029, net: 76 }), night({ date: "2026-12-18", hold: 0, side: -1, reason: "偏空", status: "done", entry_price: 39000, exit_price: 38800, net: -204 }),
    night({ date: "2026-12-17", status: "missing", note: "下一個日盤沒有 08:45 那一分鐘" })],
  summary: { rule: { n: 1, mean: 76, sum: 76, win: 1, worst: 76 }, every_night: { n: 2, mean: -64, sum: -128, win: 0.5, worst: -204 }, skipped: { n: 1, mean: -204, sum: -204, win: 0, worst: -204 },
    counts: { done: 2, missing: 1 }, since: "2026-12-17" } };
html = renderToStaticMarkup(React.createElement(NightCarryView, { d: done, now: at("2026-12-22T09:00:00") }));
for (const s of ["規則（偏多才留倉）", "每晚都留倉", "規則沒留倉的晚上", "+76", "−128", "−204", "50%", "缺價 1 晚", "38,949", "39,029", "不留倉", ">缺價<", "title=\"缺價：下一個日盤沒有 08:45"])
  check("完成的畫面有 " + s, html.includes(s), html);
check("完成之後不再顯示「照規則買進」", !html.includes("13:40～13:45 買進"));
check("不留倉的日子沒有買進指示", !renderToStaticMarkup(React.createElement(NightCarryView, { d: { ...base, today: night({ hold: 0, side: -1, reason: "偏空" }) }, now: at("2026-12-21T13:40:00") })).includes("買進 1 口"));
check("沒有歷史對照也不壞", renderToStaticMarkup(React.createElement(NightCarryView, { d: { ...base, reference: null, recent: [] }, now: at("2026-12-21T13:40:00") })).includes("今晚留倉"));
check("關閉時有提示", renderToStaticMarkup(React.createElement(NightCarryView, { d: { ...base, enabled: false }, now: at("2026-12-21T13:40:00") })).includes("NIGHT_CARRY=false"));

console.log(`${pass} PASS, ${fail} FAIL`);
process.exit(fail ? 1 : 0);
