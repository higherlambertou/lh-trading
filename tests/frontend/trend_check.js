// 中長期趨勢卡（update.md 發現 84）：lib/trend.ts 的純函式與 TrendView（靜態渲染）。
// 用法：node tests/frontend/trend_check.js（需要 frontend/node_modules）；由 tests/test_frontend_trend.py 執行。
const path = require("path"), fs = require("fs"), os = require("os"), Module = require("module");
const ROOT = path.resolve(__dirname, "..", ".."), FRONT = path.join(ROOT, "frontend");
process.env.NODE_PATH = path.join(FRONT, "node_modules"); Module._initPaths();
const ts = require("typescript"), React = require("react"), { renderToStaticMarkup } = require("react-dom/server");
const TMP = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "trend-check-")));
process.on("exit", () => { try { fs.rmSync(TMP, { recursive: true, force: true }); } catch (e) { /* 忽略 */ } });
const transpile = (src, out) => {
  fs.writeFileSync(out, ts.transpileModule(fs.readFileSync(src, "utf8"), { compilerOptions: {
    module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX, target: ts.ScriptTarget.ES2020, esModuleInterop: true } }).outputText);
  return require(out);
};
const map = { "@/lib/trend": path.join(TMP, "trend.js"), "@/lib/api": path.join(TMP, "api.js") };
const orig = Module._resolveFilename;
Module._resolveFilename = function (req, ...r) { return map[req] || orig.call(this, req, ...r); };
global.localStorage = { getItem: () => null, setItem: () => {} };
transpile(path.join(FRONT, "lib", "api.ts"), path.join(TMP, "api.js"));
const L = transpile(path.join(FRONT, "lib", "trend.ts"), path.join(TMP, "trend.js"));
const { TrendView } = transpile(path.join(FRONT, "components", "TrendCard.tsx"), path.join(TMP, "card.js"));
let fail = 0, pass = 0;
const check = (name, ok, extra = "") => { if (ok) pass++; else { fail++; console.log("FAIL: " + name + "  " + JSON.stringify(extra).slice(0, 700)); } };

check("方向文字與顏色（紅漲綠跌）", L.sideText(1) === "偏多" && L.sideText(-1) === "偏空" && L.sideText(null) === "—" && L.sideColor(1) === "#ff5252" && L.sideColor(-1) === "#00e676");
check("百分比", L.pct(0.232) === "+23.2%" && L.pct(-0.088) === "−8.8%" && L.pct(0) === "+0.0%" && L.pct(undefined) === "—");
const at = (s) => new Date(s + "+08:00");
check("超過 5 天沒更新才提醒", L.staleDays("2026-12-16", at("2026-12-21T15:00:00")) === null && L.staleDays("2026-12-16", at("2026-12-22T15:00:00")) === 6);

const ind = (name, side, votes = true) => ({ name, side, since: "2026-11-16", votes });
const t = { available: true, date: "2026-12-16", close: 36826, side: -1, since: "2026-11-16", dist_ma200: -0.148, dist_ma60: -0.163, from_high: -0.275,
  returns: { "1m": -0.088, "3m": -0.22, "6m": -0.193, "1y": 0.232 },
  indicators: { ma200: ind("200 日線", -1), mom120: ind("120 日動能", -1), ch55: ind("55 日通道", 1), ma60: ind("季線（60 日）", -1, false) } };
const html = renderToStaticMarkup(React.createElement(TrendView, { t, now: at("2026-12-16T18:00:00") }));
for (const s of ["偏空", "2026-11-16", "36,826", "200 日線", "120 日動能", "55 日通道", "季線（60 日）・不計票", "偏多", "+23.2%", "−27.5%", "距 200 日線", "−14.8%"]) check("畫面有 " + s, html.includes(s), html);
check("沒過期就沒有警告", !html.includes("沒更新"));
check("檢驗結果看得到（不收在說明裡）", html.includes("沒過關") && html.includes("做空那一邊合計是賠的"));
check("過期有警告", renderToStaticMarkup(React.createElement(TrendView, { t, now: at("2026-12-30T18:00:00") })).includes("沒更新"));
check("順序：200 日線在前、季線最後", html.indexOf("200 日線") < html.indexOf("55 日通道") && html.indexOf("55 日通道") < html.indexOf("季線"));
check("缺值不壞掉", renderToStaticMarkup(React.createElement(TrendView, { t: { ...t, close: undefined, returns: {}, indicators: { ma200: { ...ind("200 日線", null), since: null } } }, now: at("2026-12-16T18:00:00") })).includes("—"));
// 抱單風險試算
const near = (a, b) => Math.abs(a - b) < 1e-9;
const s = L.stopRisk(43226, 36826, -1, 52000, 1);
check("空單停損在上方：點數、金額、占權益、口數", s.dist === 6400 && s.loss === 64000 && near(s.equityPct, 64000 / 52000) && s.lots === 0, s);
check("多單停損在下方", L.stopRisk(36800, 36826, 1, 1000000, 1).lots === 38 && L.stopRisk(36800, 36826, 1, 1000000, 1).loss === 260);
check("停損在獲利那一側就不算", L.stopRisk(36000, 36826, -1, 52000, 1) === null && L.stopRisk(37000, 36826, 1, 52000, 1) === null && L.stopRisk(36826, 36826, 1, 52000, 1) === null);
check("壞輸入不算", L.stopRisk(NaN, 36826, -1, 52000, 1) === null && L.stopRisk(0, 36826, 1, 52000, 1) === null);
check("權益取不到：只有金額", L.stopRisk(43226, 36826, -1, null, 1).lots === null && L.stopRisk(43226, 36826, -1, 0, 1).equityPct === null);
check("1% 風險最多放幾點", L.maxStopPts(52000, 1) === 52 && L.maxStopPts(null, 1) === null);
check("均線價位", Math.round(L.maLevel(36826, -0.148)) === 43223);
const full = { ...t, flip_price: 47530, flip_pct: 0.291, risk_pct: 1 };
const h2 = renderToStaticMarkup(React.createElement(TrendView, { t: full, now: at("2026-12-16T18:00:00"), equity: 52000 }));
for (const x of ["47,530", "+29.1%", "才會翻多", "照趨勢做空", "43,223", "43,998", "6,397", "63,970", "123%", "0 口", "最多放 52 點", "自己填"]) check("試算有 " + x, h2.includes(x), h2);
const h3 = renderToStaticMarkup(React.createElement(TrendView, { t: full, now: at("2026-12-16T18:00:00") }));
check("沒有權益：照樣列金額、不給口數", h3.includes("63,970") && h3.includes("權益取不到") && !h3.includes("0 口"), h3);
check("舊版後端沒有翻轉價就不顯示試算", !html.includes("抱單風險試算"));
// 中長期籌碼
check("帶正負號", L.signed(200) === "+200" && L.signed(-23748) === "−23,748" && L.signed(0) === "0" && L.signed(null) === "—" && L.rankPct(0.027) === "3%" && L.rankPct(null) === "—");
const chips = { available: true, foreign: { date: "2026-12-16", since: "2023-10-25", net_lots: -99388, rank: 0.022, chg20: 200, chg60: -23748 },
  margin: { date: "2026-12-15", since: "2005-01-04", balance_100m: 4180.5, chg20: -0.178, chg60: -0.282, rank20: 0.027, rank60: 0.043, index20: -0.0995, index60: -0.207 } };
const h4 = renderToStaticMarkup(React.createElement(TrendView, { t: full, now: at("2026-12-16T18:00:00"), chips }));
for (const x of ["−99,388", "+200", "−23,748", "4,181", "−17.8%", "−28.2%", "同期加權指數", "−20.7%", "第 2% 百分位", "第 3%／4% 百分位"]) check("籌碼有 " + x, h4.includes(x), h4);
check("讀不到籌碼就整塊不顯示", !renderToStaticMarkup(React.createElement(TrendView, { t: full, now: at("2026-12-16T18:00:00"), chips: { available: false } })).includes("中長期籌碼") && !h2.includes("中長期籌碼"));
console.log(`${pass} PASS, ${fail} FAIL`);
process.exit(fail ? 1 : 0);
