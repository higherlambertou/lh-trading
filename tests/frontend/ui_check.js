// 2026-11-12 的幾個直覺性修正：頁首行情順序固定（微台在前）、說明開關、委託卡空狀態一行、下單面板的「今日判斷」文字。
// hooks 換成替身、靜態渲染。用法：node tests/frontend/ui_check.js（需要 frontend/node_modules）
const path = require("path"), fs = require("fs"), os = require("os"), Module = require("module");
const ROOT = path.resolve(__dirname, "..", ".."), FRONT = path.join(ROOT, "frontend");
process.env.NODE_PATH = path.join(FRONT, "node_modules"); Module._initPaths();
const ts = require("typescript"), React = require("react"), { renderToStaticMarkup } = require("react-dom/server");
const TMP = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "ui-check-")));
process.on("exit", () => { try { fs.rmSync(TMP, { recursive: true, force: true }); } catch (e) { /* 忽略 */ } });
const transpile = (src, out) => {
  fs.writeFileSync(out, ts.transpileModule(fs.readFileSync(src, "utf8"), { compilerOptions: {
    module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX, target: ts.ScriptTarget.ES2020, esModuleInterop: true } }).outputText);
  return require(out);
};
fs.writeFileSync(path.join(TMP, "lucide_stub.js"), "module.exports = new Proxy({}, { get: (_, n) => (p) => require('react').createElement('i', { 'data-icon': String(n) }) });");
fs.writeFileSync(path.join(TMP, "msp_stub.js"), "module.exports = { __esModule: true, STATE_TEXT: { TREND: '趨勢', REVERT: '均值回歸', UNCLEAR: '不明確', IV_LOW: 'IV 偏低', IV_HIGH: 'IV 偏高' } };");
const map = { "@/lib/api": path.join(TMP, "api.js"), "lucide-react": path.join(TMP, "lucide_stub.js"), "./MarketStatePanel": path.join(TMP, "msp_stub.js") };
const orig = Module._resolveFilename;
Module._resolveFilename = function (req, ...r) { return map[req] || orig.call(this, req, ...r); };
transpile(path.join(FRONT, "lib", "api.ts"), path.join(TMP, "api.js"));
const Q = transpile(path.join(FRONT, "components", "QuoteBar.tsx"), path.join(TMP, "quotebar.js"));
const H = transpile(path.join(FRONT, "components", "HelpToggle.tsx"), path.join(TMP, "help.js"));
for (const lib of ["nightCarry", "trend", "backdrop", "precheck"]) { map["@/lib/" + lib] = path.join(TMP, lib + ".js"); }
for (const lib of ["nightCarry", "trend", "backdrop", "precheck"]) transpile(path.join(FRONT, "lib", lib + ".ts"), path.join(TMP, lib + ".js"));
const T = transpile(path.join(FRONT, "components", "TodayHint.tsx"), path.join(TMP, "today.js"));
transpile(path.join(FRONT, "components", "MarketStrip.tsx"), path.join(TMP, "strip.js"));
const Trades = transpile(path.join(FRONT, "components", "TradesPanel.tsx"), path.join(TMP, "trades.js")).default;
const e = React.createElement;
let fail = 0;
const check = (name, ok, extra = "") => { console.log((ok ? "PASS " : "FAIL ") + name + (ok ? "" : "  " + String(extra).slice(0, 700))); if (!ok) fail++; };
const strip = (raw) => raw.replace(/<[^>]+>/g, " ").replace(/&gt;/g, ">").replace(/&amp;/g, "&").replace(/\s+/g, " ");
const text = (el) => strip(renderToStaticMarkup(el));
const BAD = /undefined|NaN|\bnull\b|Infinity|\[object/;
function stub(forced) {                                   // 依宣告順序的 useState 替身
  let n = 0;
  React.useState = (init) => { const i = n++; return [i in forced ? forced[i] : init, () => {}]; };
  React.useEffect = () => {}; React.useCallback = (f) => f; React.useRef = (v) => ({ current: v });
  return () => n;
}

// ── 頁首行情條：順序固定（微台、台指），不看誰先到 ──
check("codeRank：TMF < TXF < MXF < 其他", Q.codeRank("TMFK6") < Q.codeRank("TXFK6") && Q.codeRank("TXFK6") < Q.codeRank("MXFK6") && Q.codeRank("MXFK6") < Q.codeRank("ZZZ"));
const q = (code, close) => ({ code, close, open: close, high: close + 10, low: close - 10, volume: 1, total_volume: 1, change_price: 5, ts: 1 });
for (const order of [["TXFK6", "TMFK6"], ["TMFK6", "TXFK6"]]) {
  const quotes = {}; for (const c of order) quotes[c] = q(c, c.startsWith("TMF") ? 43250 : 43249);
  stub({ 0: quotes, 1: true, 2: {} });
  const t = text(e(Q.default));
  check(`行情條：鍵的順序是 ${order.join(",")} 時，畫面仍是微台在前`, t.indexOf("微台") < t.indexOf("台指") && t.includes("43,250") && !BAD.test(t), t);
}

// ── 說明開關：預設關、按了改 <html data-help> 並記在 localStorage；沒有 localStorage 也不會壞 ──
{
  stub({ 0: false });
  const raw = renderToStaticMarkup(e(H.default));
  check("說明開關：預設顯示「說明：關」、aria-pressed=false", raw.includes("說明：關") && raw.includes('aria-pressed="false"'), raw);
  stub({ 0: true });
  const rawOn = renderToStaticMarkup(e(H.default));
  check("說明開關：開著時顯示「說明：開」、aria-pressed=true", rawOn.includes("說明：開") && rawOn.includes('aria-pressed="true"'), rawOn);
  const store = {};
  global.document = { documentElement: { dataset: {} } };
  global.localStorage = { getItem: (k) => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = v; } };
  H.setHelp(true);
  check("setHelp(true)：<html data-help=on>、localStorage help:on=1", global.document.documentElement.dataset.help === "on" && store["help:on"] === "1" && H.helpOn() === true, JSON.stringify([global.document.documentElement.dataset, store]));
  H.setHelp(false);
  check("setHelp(false)：拿掉屬性、記 0", !("help" in global.document.documentElement.dataset) && store["help:on"] === "0" && H.helpOn() === false);
  global.localStorage = { getItem: () => { throw new Error("blocked"); }, setItem: () => { throw new Error("blocked"); } };
  let threw = false; try { H.setHelp(true); } catch (err) { threw = true; }
  check("localStorage 被擋：setHelp 不丟例外、畫面仍切換", !threw && global.document.documentElement.dataset.help === "on");
  delete global.document; delete global.localStorage;
  check("helpOn：沒有 document（伺服器端）是 false", H.helpOn() === false);
  const css = fs.readFileSync(path.join(FRONT, "app", "globals.css"), "utf8");
  check("CSS：沒開說明時 .help 整個不顯示", /html:not\(\[data-help="on"\]\) \.help \{ display: none !important; \}/.test(css));
  const layout = fs.readFileSync(path.join(FRONT, "app", "layout.tsx"), "utf8");
  check("layout：第一次繪製前就從 localStorage 把 data-help 設回來", layout.includes("localStorage.getItem('help:on')==='1'") && layout.includes("dataset.help='on'") && layout.includes("dangerouslySetInnerHTML={{ __html: HELP_INIT }}"));
}

// ── 背景那一行（下單面板，2026-12-23 起）：中長期趨勢＋夜盤順風單；不再是 Hurst 狀態與「建議 scalp」──
{
  const B = require(path.join(TMP, "backdrop.js"));
  const tr = { available: true, side: -1, since: "2026-11-16", flip_price: 48512.4, date: "2026-12-23" };
  const carry = (o) => ({ enabled: true, today: { date: "2026-12-23", hold: 0, status: "wait_exit", reason: "偏空", ...o } });
  const now = new Date("2026-12-23T15:00:00+08:00");
  check("hintText：趨勢＋今晚不留倉", B.hintText(tr, carry({}), now) === "中長期偏空（自 11/16） · 夜盤順風單：今晚不留倉", B.hintText(tr, carry({}), now));
  check("hintText：偏多、今晚留倉", B.hintText({ ...tr, side: 1 }, carry({ hold: 1 }), now) === "中長期偏多（自 11/16） · 夜盤順風單：今晚留倉");
  check("hintText：只有其中一個也寫、兩個都沒有回 null", B.hintText(tr, null, now) === "中長期偏空（自 11/16）" && B.hintText(null, carry({}), now) === "夜盤順風單：今晚不留倉"
    && B.hintText(null, null, now) === null && B.hintText({ ...tr, available: false }, { enabled: false }, now) === null);
  check("翻轉價：偏空看站上、偏多看跌破、沒有就不寫", B.flipText(tr) === "日盤收盤站上 48,512 才翻多" && B.flipText({ ...tr, side: 1 }) === "日盤收盤跌破 48,512 才翻空"
    && B.flipText({ ...tr, flip_price: undefined }) === null && B.flipText(null) === null);
  check("顏色：偏空綠、偏多紅；留倉紅", B.trendPart(tr).color === "#00e676" && B.trendPart({ ...tr, side: 1 }).color === "#ff5252" && B.carryPart(carry({ hold: 1 }), now).color === "#ff5252");
  stub({ 0: null, 1: null });
  check("TodayHint：還沒載到就什麼都不畫", renderToStaticMarkup(e(T.default)) === "");
  stub({ 0: tr, 1: carry({}) });
  const rawT = renderToStaticMarkup(e(T.default)), t = strip(rawT);
  check("TodayHint：一行「背景 中長期偏空（自 11/16） · 夜盤順風單：今晚不留倉 只提醒」", t.includes("背景") && t.includes("中長期偏空（自 11/16） · 夜盤順風單：今晚不留倉") && t.includes("只提醒") && !BAD.test(t), t);
  check("TodayHint：不再出現 Hurst 狀態與建議策略", !/建議|均值回歸|scalp|今日判斷/.test(t), t);
  check("TodayHint：偏空用綠色", rawT.includes("color:#00e676"), rawT);
  // 頁首那條
  const S = require(path.join(TMP, "strip.js"));
  const pc = { day_range: { expect: { lo: 400, mid: 520, hi: 650 }, r20: 600 }, iv: { value: 36.1, percentile: 77, label: "正常", history_n: 252, note: "" }, events: [], events_note: null, event_hours: 36, as_of: 0 };
  const st = strip(renderToStaticMarkup(e(S.StripView, { t: tr, c: carry({}), p: pc, now })));
  check("頁首：趨勢、翻轉價、今晚、下單前檢查摘要、詳情", ["今天的背景", "中長期偏空（自 11/16）", "日盤收盤站上 48,512 才翻多", "夜盤順風單 今晚不留倉", "IV 第 77 百分位", "36 小時內無重要事件", "詳情"].every((k) => st.includes(k)) && !BAD.test(st), st);
  check("頁首：不再出現建議策略", !/建議|scalp|vwap_revert|均值回歸/.test(st), st);
  const st0 = strip(renderToStaticMarkup(e(S.StripView, { t: null, c: null, p: null, now })));
  check("頁首：都還沒載到寫載入中", st0.includes("載入中") && !BAD.test(st0), st0);
}

// ── 委託卡：沒有內容時標題和「無…」同一行、沒有表格；有內容才有表格（可橫捲） ──
{
  stub({ 0: [], 1: [], 2: null });
  const raw = renderToStaticMarkup(e(Trades)), t = strip(raw);
  check("委託卡（空）：兩個標題合成一行、沒有 <table>（2026-12-23）", t.includes("停損監控・委託 沒有監控中的部位，今天也沒有委託") && !t.includes("今日無委託紀錄") && !t.includes("無監控中的部位") && !raw.includes("<table"), t);
  stub({ 0: [{ id: "T1", action: "Buy", price: 0, deal_price: 43000, quantity: 1, deal_quantity: 1, status: "Filled", deal_time: "10:00:00" }], 1: [], 2: null });
  const raw2 = renderToStaticMarkup(e(Trades)), t2 = strip(raw2);
  check("委託卡（有委託）：表格在可橫捲的容器裡、不寫「今日無委託紀錄」", raw2.includes('class="scroll-x"') && raw2.includes("<table") && t2.includes("43,000") && !t2.includes("今日無委託紀錄") && t2.includes("無監控中的部位"), t2);
}
console.log(fail ? `\n${fail} FAIL` : "\n全部通過, 0 FAIL");
process.exit(fail ? 1 : 0);
