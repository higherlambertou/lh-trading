// 下單面板與持倉的操作流程（2026-11-27）：兩段確認內容一變就重按、選擇權帶入價、持倉列「平倉」、送出後的成交結果、委託卡的失敗訊息。
// 前端沒有 DOM 測試工具：這裡用一個很小的 hooks 執行器讓 state 在多次渲染間留著，直接呼叫元素的 onClick／onChange；時間用假時鐘。
// 後端回的欄位（監控、委託）由 tests/test_frontend_close.py 用真的後端程式產生（CLOSE_FIXTURES）。
// 用法：CLOSE_FIXTURES=<dir> node tests/frontend/close_check.js（需要 frontend/node_modules）
const path = require("path"), fs = require("fs"), os = require("os"), Module = require("module");
const ROOT = path.resolve(__dirname, "..", ".."), FRONT = path.join(ROOT, "frontend");
process.env.NODE_PATH = path.join(FRONT, "node_modules"); Module._initPaths();
const ts = require("typescript"), React = require("react");
if (!process.env.CLOSE_FIXTURES) { console.error("需要環境變數 CLOSE_FIXTURES（由 tests/test_frontend_close.py 產生）"); process.exit(2); }
const fx = JSON.parse(fs.readFileSync(path.join(process.env.CLOSE_FIXTURES, "fixtures.json"), "utf8"));
const TMP = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "close-check-")));
process.on("exit", () => { try { fs.rmSync(TMP, { recursive: true, force: true }); } catch (e) { /* 忽略 */ } });
const transpile = (src, name) => {
  const out = path.join(TMP, name + ".js");
  fs.writeFileSync(out, ts.transpileModule(fs.readFileSync(src, "utf8"), { compilerOptions: {
    module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX, target: ts.ScriptTarget.ES2020, esModuleInterop: true } }).outputText);
  return out;
};

// ── api 替身 ──
const calls = [];
let sim = false, notified = 0;
const server = {};
function resetServer() {
  Object.assign(server, {
    positions: [{ code: "TMFL6", direction: "Buy", quantity: 2, price: 38800, last_price: 38900, pnl: 2000 }],
    meta: { positions_age_sec: 2, age_sec: 2, positions_every: 5, margin_every: 60 },
    quotes: { TMFL6: 38900, MXFL6: 38900, TXFL6: 38910 },
    watches: [], trades: [], hang: false, fail: null,
    placeError: null, placed: { trade_id: "T1", status: "PendingSubmit" },
  });
}
resetServer();
const rec = (name, fn) => (...a) => { calls.push([name, ...a]); return server.hang ? new Promise(() => {}) : new Promise((res, rej) => { try { res(fn(...a)); } catch (e) { rej(e); } }); };
const boom = (key, v) => () => { if (server.fail === key) throw new Error("500 — {\"detail\":\"壞了\"}"); return typeof v === "function" ? v() : v; };
global.__api_stub = {
  api: {
    order: {
      place: (d) => { calls.push(["place", d]); return server.placeError ? Promise.reject(new Error(server.placeError)) : Promise.resolve(server.placed); },
      placeOption: (d) => { calls.push(["placeOption", d]); return Promise.resolve({ ...server.placed, code: "TXO", limit_price: d.price }); },
      trades: rec("trades", boom("trades", () => server.trades)),
      watches: rec("watches", boom("watches", () => server.watches)),
      cancel: rec("cancel", boom("cancel", {})), updateWatch: rec("updateWatch", boom("updateWatch", {})), removeWatch: rec("removeWatch", boom("removeWatch", {})),
      optionSeries: () => Promise.resolve([]), optionStrikes: () => Promise.resolve([]), optionQuote: () => Promise.resolve({ close: 0, bid: 0, ask: 0, total_volume: 0 }),
    },
    position: { list: rec("positions", boom("positions", () => server.positions)), meta: rec("meta", boom("meta", () => server.meta)),
                margin: () => Promise.reject(new Error("x")), pnl: () => Promise.resolve([]) },
    quote: { last: rec("quotes", boom("quotes", () => server.quotes)) },
  },
  isSimMode: () => sim, notifyOrderPlaced: () => { notified++; }, ORDER_PLACED_EVENT: "lh:order-placed",
  pointValue: () => 10,
  apiErrorDetail: (e) => { const raw = e instanceof Error ? e.message : String(e); const b = raw.replace(/^\d+ — /, ""); try { return JSON.parse(b).detail; } catch (x) { return b; } },
};
fs.writeFileSync(path.join(TMP, "api.js"), "module.exports = global.__api_stub;");
fs.writeFileSync(path.join(TMP, "lucide.js"), "module.exports = new Proxy({}, { get: (_, n) => (p) => require('react').createElement('i', { 'data-icon': String(n) }) });");
const map = { "@/lib/api": path.join(TMP, "api.js"), "lucide-react": path.join(TMP, "lucide.js") };
for (const stub of ["PrecheckCard", "SizeHint", "StopSuggestCard", "TodayHint", "UnprotectedBanner", "ScenarioCard"]) {
  fs.writeFileSync(path.join(TMP, stub + ".js"), `module.exports = { __esModule: true, default: function ${stub}() { return null; } };`);
  map["./" + stub] = path.join(TMP, stub + ".js");
}
for (const lib of ["closeOrder", "orderResult", "staleness", "optionSeries", "protection", "fillPrice"]) map["@/lib/" + lib] = transpile(path.join(FRONT, "lib", lib + ".ts"), lib);
map["./OrderResult"] = path.join(TMP, "OrderResultCmp.js");      // macOS 不分大小寫：不能和 lib/orderResult 轉出同名檔
const orig = Module._resolveFilename;
Module._resolveFilename = function (req, ...r) { return map[req] || orig.call(this, req, ...r); };
transpile(path.join(FRONT, "components", "OrderResult.tsx"), "OrderResultCmp");
const L = require(map["@/lib/closeOrder"]), R = require(map["@/lib/orderResult"]);
const OrderResult = require(map["./OrderResult"]).default;
const OrderPanel = require(transpile(path.join(FRONT, "components", "OrderPanel.tsx"), "OrderPanel")).default;
const PositionPanel = require(transpile(path.join(FRONT, "components", "PositionPanel.tsx"), "PositionPanel")).default;
const TradesPanel = require(transpile(path.join(FRONT, "components", "TradesPanel.tsx"), "TradesPanel")).default;
const StopSuggest = require(map["./StopSuggestCard"]).default, SizeHint = require(map["./SizeHint"]).default,
      TodayHint = require(map["./TodayHint"]).default, Precheck = require(map["./PrecheckCard"]).default;

// ── 假時鐘、假 window ──
let now = 0, seq = 0; const timers = new Map();
global.setTimeout = (fn, ms) => { const id = ++seq; timers.set(id, { fn, at: now + (ms || 0) }); return id; };
global.clearTimeout = (id) => { timers.delete(id); };
global.setInterval = () => 0; global.clearInterval = () => {};
Date.now = () => now;
const settle = async () => { for (let i = 0; i < 20; i++) await new Promise((r) => setImmediate(r)); };
async function advance(ms) {
  const end = now + ms;
  for (;;) {
    await settle();
    const due = [...timers].filter(([, t]) => t.at <= end).sort((a, b) => a[1].at - b[1].at)[0];
    if (!due) break;
    timers.delete(due[0]); now = due[1].at; due[1].fn();
  }
  now = end; await settle();
}
const listeners = {}, dispatched = [];
global.window = {
  addEventListener: (n, f) => { (listeners[n] ||= new Set()).add(f); }, removeEventListener: (n, f) => { listeners[n] && listeners[n].delete(f); },
  dispatchEvent: (ev) => { dispatched.push(ev); (listeners[ev.type] || []).forEach((f) => f(ev)); return true; },
};

// ── 迷你 hooks 執行器 ──
function mount(Comp, props = {}) {
  const hooks = []; let idx = 0, pending = [], dirty = false, tree = null;
  const impl = {
    useState(init) { const i = idx++; if (!(i in hooks)) hooks[i] = { v: typeof init === "function" ? init() : init };
      const h = hooks[i]; h.set ||= (x) => { const nv = typeof x === "function" ? x(h.v) : x; if (!Object.is(nv, h.v)) { h.v = nv; dirty = true; } }; return [h.v, h.set]; },
    useRef(v) { const i = idx++; if (!(i in hooks)) hooks[i] = { ref: { current: v } }; return hooks[i].ref; },
    useEffect(f, deps) { const i = idx++; const p = hooks[i]; if (!p || !deps || deps.some((d, k) => !Object.is(d, p.deps[k]))) pending.push({ i, f, deps }); },
    useCallback(f) { return f; },
  };
  const m = {
    props,
    render() {
      let guard = 0;
      do {
        dirty = false; idx = 0; pending = [];
        Object.assign(React, impl);
        tree = Comp(m.props);
        for (const e of pending) { hooks[e.i] && hooks[e.i].cleanup && hooks[e.i].cleanup(); const c = e.f(); hooks[e.i] = { deps: e.deps, cleanup: typeof c === "function" ? c : undefined }; }
        if (++guard > 20) throw new Error("render loop");
      } while (dirty);
      return tree;
    },
    get tree() { return tree; },
    unmount() { hooks.forEach((h) => h && h.cleanup && h.cleanup()); },
  };
  m.render();
  return m;
}
function find(node, pred, out = []) {
  if (Array.isArray(node)) node.forEach((c) => find(c, pred, out));
  else if (node && typeof node === "object" && node.props) { if (pred(node)) out.push(node); find(node.props.children, pred, out); }
  return out;
}
const text = (n) => (Array.isArray(n) ? n.map(text).join("") : typeof n === "string" || typeof n === "number" ? String(n) : n && n.props ? text(n.props.children) : "");
const buttons = (m) => find(m.tree, (e) => e.type === "button");
const button = (m, label) => buttons(m).find((b) => text(b).trim() === label);
const submit = (m) => buttons(m).find((b) => /^(確認|先選|⚠ 真錢下單|送出中)/.test(text(b).trim()));
const label = (m) => text(submit(m)).trim();
const inputByLabel = (m, start) => {
  const box = find(m.tree, (e) => e.type === "div" && Array.isArray(e.props.children) && e.props.children.some((c) => c && c.type === "label" && text(c).startsWith(start)))[0];
  return box && find(box, (e) => e.type === "input" || e.type === "select")[0];
};
const flush = async (m) => { for (let i = 0; i < 4; i++) { await settle(); m.render(); } };     // 一個 effect 的結果常常觸發下一個
const click = async (m, el) => { if (!el) throw new Error("找不到要按的元素"); if (el.props.disabled) return false; el.props.onClick(); m.render(); await flush(m); return true; };
const change = async (m, el, value) => { el.props.onChange({ target: { value, checked: value } }); m.render(); await flush(m); };
const result = (m) => find(m.tree, (e) => e.type === OrderResult)[0].props.result;
const places = () => calls.filter((c) => c[0] === "place").map((c) => c[1]);
const J = JSON.stringify;
let fail = 0;
const check = (name, ok, extra = "") => { console.log((ok ? "PASS " : "FAIL ") + name + (ok ? "" : "  " + String(extra).slice(0, 600))); if (!ok) fail++; };
const fresh = () => { resetServer(); calls.length = 0; timers.clear(); notified = 0; dispatched.length = 0; for (const k of Object.keys(listeners)) delete listeners[k]; sim = false; };
const side = (m, s) => click(m, button(m, s));

(async () => {
  // ════ 1. 兩段確認 ════
  fresh();
  let m = mount(OrderPanel);
  await side(m, "買多");
  await click(m, submit(m));
  check("正式盤第一下：不送單、按鈕寫出方向、口數、商品、價格", places().length === 0 && label(m) === "⚠ 真錢下單：買多 1 口 TMF（市價）\n3 秒內再點一次送出", label(m));
  await click(m, submit(m));
  check("內容沒變、立刻再點（連點兩下）：照樣送出一次", places().length === 1 && places()[0].action === "Buy" && places()[0].quantity === 1, J(places()));
  m.unmount();

  const changes = [
    ["改口數", async (m) => change(m, inputByLabel(m, "口數"), "3")],
    ["改方向", async (m) => side(m, "賣空")],
    ["改商品", async (m) => click(m, buttons(m).find((b) => text(b).startsWith("MXF")))],
    ["改價格類型", async (m) => change(m, inputByLabel(m, "價格類型"), "LMT")],
    ["改委託類型", async (m) => change(m, inputByLabel(m, "委託類型"), "ROD")],
    ["改停損", async (m) => change(m, inputByLabel(m, "停損點數"), "50")],
    ["改停利", async (m) => change(m, inputByLabel(m, "停利點數"), "80")],
    ["建議卡帶入停損停利", async (m) => { find(m.tree, (e) => e.type === StopSuggest)[0].props.onApply("100", "60"); m.render(); }],
  ];
  for (const [name, fn] of changes) {
    fresh(); m = mount(OrderPanel); await side(m, "買多"); await click(m, submit(m));
    await fn(m);
    const after = label(m);
    if (!submit(m).props.disabled) await click(m, submit(m));
    check(`確認中${name}：回到未確認、下一下只是重新確認、沒有送單`, after.startsWith("確認") && places().length === 0, `${after} ${J(places())}`);
    m.unmount();
  }
  fresh(); m = mount(OrderPanel); await side(m, "買多"); await click(m, submit(m)); await side(m, "賣空"); await side(m, "買多");
  check("改掉又改回原值：先前那一下不算數", label(m) === "確認買多 1 口（市價）", label(m));
  await click(m, submit(m));
  check("改回後第一下仍不送單", places().length === 0);
  m.unmount();
  // 舊計時器不能提早解除新的確認
  fresh(); m = mount(OrderPanel); await side(m, "買多"); await click(m, submit(m)); await advance(2000);
  await change(m, inputByLabel(m, "口數"), "2"); await click(m, submit(m)); await advance(1500); m.render();
  check("改內容後重新確認：3 秒從這一下起算（上一輪計時器不會提早解除）", label(m).startsWith("⚠ 真錢下單：買多 2 口"), label(m));
  await advance(1600); m.render();
  check("超過 3 秒：解除確認", label(m) === "確認買多 2 口（市價）", label(m));
  m.unmount();

  // ════ 2. 選擇權帶入限價 ════
  const OPT = async () => {
    const m = mount(OrderPanel);
    await click(m, button(m, "選擇權"));
    return m;
  };
  // 沒有真的合約清單：直接把 state 設到「已選好序列與履約價、有報價」——用 optionStrikes／optionQuote 的替身回資料
  const apiStub = global.__api_stub.api.order;
  apiStub.optionSeries = () => Promise.resolve([{ category: "TXO", delivery_month: "202612", delivery_date: "2026-12-16", kind: "monthly", kind_text: "月選", days: 19, label: "12/16 月選", n: 10 }]);
  apiStub.optionStrikes = () => Promise.resolve([39000, 39100, 39200]);
  apiStub.optionQuote = () => Promise.resolve({ close: 110, bid: 100, ask: 120, total_volume: 5 });
  const fillBtn = (m) => buttons(m).find((b) => ["帶入限價", "先選買賣"].includes(text(b).trim()));
  const premium = (m) => inputByLabel(m, "權利金限價");
  fresh(); m = await OPT();
  check("選擇權沒選方向：帶入鈕不能按、寫「先選買賣」", !!fillBtn(m) && fillBtn(m).props.disabled === true && text(fillBtn(m)) === "先選買賣", fillBtn(m) && J([text(fillBtn(m)), fillBtn(m).props.disabled]));
  fillBtn(m).props.onClick(); m.render();
  check("沒選方向就算呼叫 onClick 也不帶價格", premium(m).props.value === "", premium(m).props.value);
  await side(m, "買進（買方）"); await click(m, fillBtn(m));
  check("買進帶賣價", premium(m).props.value === "120", premium(m).props.value);
  await side(m, "賣出（賣方）");
  check("帶入後改方向：舊價格清掉、不能送", premium(m).props.value === "" && submit(m).props.disabled === true, J([premium(m).props.value, submit(m).props.disabled]));
  await click(m, fillBtn(m));
  check("賣出帶買價", premium(m).props.value === "100", premium(m).props.value);
  await change(m, inputByLabel(m, "履約價"), "39200");
  check("帶入後改履約價：舊價格清掉", premium(m).props.value === "", premium(m).props.value);
  await click(m, fillBtn(m)); await click(m, button(m, "賣權 Put"));
  check("帶入後改買賣權：舊價格清掉", premium(m).props.value === "", premium(m).props.value);
  await change(m, premium(m), "55"); await side(m, "買進（買方）");
  check("自己打的價格：改方向不清掉", premium(m).props.value === "55", premium(m).props.value);
  await click(m, submit(m));
  check("選擇權確認中：按鈕寫出方向、合約、口數、權利金", /^⚠ 真錢下單：買進 .*P 1口 @ 55\n3 秒內再點一次送出$/.test(label(m)), label(m));
  await change(m, premium(m), "56");
  check("確認中改權利金：回到未確認", label(m).startsWith("確認買進") && calls.filter((c) => c[0] === "placeOption").length === 0, label(m));
  await click(m, submit(m)); await click(m, submit(m));
  check("選擇權送出：價格正確、結果進入追蹤", calls.filter((c) => c[0] === "placeOption").length === 1 && calls.find((c) => c[0] === "placeOption")[1].price === 56 && result(m).kind === "sent" && result(m).tradeId === "T1", J(result(m)));
  await click(m, button(m, "期貨"));
  check("切到期貨：結果清掉", result(m) === null);
  m.unmount();

  // ════ 3. planClose／checkClose ════
  const Q = ["TMFL6", "MXFL6", "TXFL6"];
  const pl = L.planClose({ code: "TMFL6", direction: "Buy", quantity: 2 }, Q);
  check("planClose：多 2 口 → 賣出 2 口 TMF", pl.ok && J(pl.req) === J({ code: "TMFL6", contract: "TMF", held: "Buy", action: "Sell", quantity: 2 }), J(pl));
  check("planClose：空單 → 買進", L.planClose({ code: "MXFL6", direction: "Sell", quantity: 1 }, Q).req.action === "Buy");
  for (const [name, p, q, word] of [
    ["遠月持倉", { code: "TMFA7", direction: "Buy", quantity: 1 }, Q, "TMFL6"], ["還沒有報價", { code: "TMFL6", direction: "Buy", quantity: 1 }, [], "還沒收到報價"],
    ["同商品兩個月份的報價", { code: "TMFL6", direction: "Buy", quantity: 1 }, ["TMFK6", "TMFL6"], "無法確認"], ["選擇權代碼", { code: "TXO39000L6", direction: "Buy", quantity: 1 }, Q, "不是台指期貨"],
    ["週選代碼", { code: "TXY39000L6", direction: "Buy", quantity: 1 }, Q, "不是台指期貨"], ["方向看不懂", { code: "TMFL6", direction: "?", quantity: 1 }, Q, "方向"], ["口數 0", { code: "TMFL6", direction: "Buy", quantity: 0 }, Q, "口數"]]) {
    const r = L.planClose(p, q);
    check(`planClose 擋：${name}`, !r.ok && r.reason.includes(word), J(r));
  }
  const base = () => ({ positions: [{ code: "TMFL6", direction: "Buy", quantity: 2 }], positionsAgeSec: 2, ageLimitSec: 30, quoteCodes: Q, watches: [], trades: [] });
  const ck = (patch, qty = 2) => L.checkClose(pl.req, qty, { ...base(), ...patch });
  check("checkClose：一切正常 → 可以送", ck({}) === null, ck({}));
  check("checkClose：部分平倉可以", ck({}, 1) === null);
  check("checkClose：持倉不見了", String(ck({ positions: [] })).includes("已經不在了"));
  check("checkClose：持倉方向反了（已反手）", String(ck({ positions: [{ code: "TMFL6", direction: "Sell", quantity: 2 }] })).includes("已經不在了"));
  check("checkClose：只剩 1 口卻要送 2 口", String(ck({ positions: [{ code: "TMFL6", direction: "Buy", quantity: 1 }] })).includes("只剩 1 口"));
  for (const age of [-1, undefined, 31]) check(`checkClose：部位資料年齡 ${age} → 擋`, String(ck({ positionsAgeSec: age })).includes("太舊"), ck({ positionsAgeSec: age }));
  check("checkClose：口數 0 或小數 → 擋", !!ck({}, 0) && !!ck({}, 1.5));
  // 監控與委託用後端真的輸出格式
  check("fixtures：後端監控欄位", fx.watch_idle.match_code === "TMF" && fx.watch_idle.direction === "Buy" && "close_attempts" in fx.watch_idle && "close_gave_up" in fx.watch_idle, J(fx.watch_idle));
  check("checkClose：監控還沒觸發 → 不擋", ck({ watches: [fx.watch_idle] }) === null);
  check("checkClose：監控正在平倉 → 擋", String(ck({ watches: [fx.watch_closing] })).includes("停損監控正在平"), ck({ watches: [fx.watch_closing] }));
  check("checkClose：監控放棄了 → 要讓人手動平", ck({ watches: [fx.watch_gave_up] }) === null);
  check("checkClose：別的商品或反方向的監控在平倉 → 不擋", ck({ watches: [{ ...fx.watch_closing, match_code: "MXF", contract: "MXF" }, { ...fx.watch_closing, direction: "Sell" }] }) === null);
  check("checkClose：同方向有沒結束的委託 → 擋", String(ck({ trades: [fx.trades.Submitted] })).includes("沒結束的賣單"), ck({ trades: [fx.trades.Submitted] }));
  check("checkClose：已結束的、反方向的委託不擋", ck({ trades: [fx.trades.Filled, fx.trades.Cancelled, { ...fx.trades.Submitted, action: "Buy" }] }) === null);

  // ════ 4. 面板的平倉模式 ════
  const startClose = async (p = server.positions[0]) => {
    const m = mount(OrderPanel);
    let scrolled = 0; m.tree.props.ref.current = { scrollIntoView: () => { scrolled++; } };
    window.dispatchEvent(new CustomEvent(L.CLOSE_REQUEST_EVENT, { detail: L.planClose(p, Object.keys(server.quotes)).req }));
    m.render(); await settle(); m.render();
    m.scrolled = () => scrolled;
    return m;
  };
  fresh(); m = mount(OrderPanel);
  await click(m, buttons(m).find((b) => text(b).startsWith("MXF")));
  await change(m, inputByLabel(m, "停損點數"), "40"); await change(m, inputByLabel(m, "停利點數"), "60"); await change(m, inputByLabel(m, "價格類型"), "LMT");
  let scrolled = 0; m.tree.props.ref.current = { scrollIntoView: () => { scrolled++; } };
  window.dispatchEvent(new CustomEvent(L.CLOSE_REQUEST_EVENT, { detail: pl.req })); m.render(); await settle(); m.render();
  check("帶入平倉：商品、口數、方向、市價；不送單、捲到面板", label(m) === "確認平倉：賣出 2 口 TMF（市價）" && places().length === 0 && scrolled === 1 && inputByLabel(m, "委託類型").props.value === "IOC", `${label(m)} ${scrolled}`);
  check("平倉模式：停損停利欄、建議卡、口數提示、今日判斷、下單前檢查都收起", !inputByLabel(m, "停損點數") && !inputByLabel(m, "停利點數") && [StopSuggest, SizeHint, TodayHint, Precheck].every((C) => find(m.tree, (e) => e.type === C).length === 0));
  check("平倉模式：橫幅寫出持倉、可取消", text(m.tree).includes("平倉：TMFL6 多 2 口") && !!button(m, "取消平倉"));
  await click(m, submit(m));
  check("平倉第一下：只確認，還沒去查也沒送", places().length === 0 && calls.every((c) => c[0] !== "positions") && label(m).startsWith("⚠ 真錢下單：平倉：賣出 2 口 TMF"), label(m));
  calls.length = 0;
  await click(m, submit(m));
  const sent = places()[0];
  check("第二下：先查持倉、監控、委託、報價，再送一次", places().length === 1 && ["positions", "meta", "quotes", "watches", "trades"].every((n) => calls.findIndex((c) => c[0] === n) >= 0 && calls.findIndex((c) => c[0] === n) < calls.findIndex((c) => c[0] === "place")), J(calls.map((c) => c[0])));
  check("平倉單內容：賣出 2 口、不帶停損停利（舊欄位的值不會跟著走）", !!sent && sent.action === "Sell" && sent.quantity === 2 && sent.contract === "TMF" && sent.price_type === "MKT" && sent.octype === "Auto" && sent.stop_loss_pts === undefined && sent.take_profit_pts === undefined, J(sent));
  check("送出後退出平倉模式：方向清空、送出鈕灰掉（再連點不會開反向新倉）", label(m).startsWith("先選") && submit(m).props.disabled === true && !button(m, "取消平倉") && inputByLabel(m, "口數").props.value === 1, label(m));
  check("停損停利欄回來且是空的", inputByLabel(m, "停損點數").props.value === "" && inputByLabel(m, "停利點數").props.value === "");
  check("結果是追蹤中、寫明平倉", result(m).kind === "sent" && result(m).what.startsWith("平倉：賣出 2 口 TMF"), J(result(m)));
  m.unmount();

  // ════ 4b. 高低點一覽點價位：只填限價（發現 91 之後的改善）════
  {
    const F = require(map["@/lib/fillPrice"]);
    fresh(); m = mount(OrderPanel);
    await click(m, buttons(m).find((b) => text(b).includes("買多")));
    await change(m, inputByLabel(m, "口數"), 3); await change(m, inputByLabel(m, "停損點數"), "40");
    let sc = 0; m.tree.props.ref.current = { scrollIntoView: () => { sc++; } };
    window.dispatchEvent(new CustomEvent(F.FILL_PRICE_EVENT, { detail: F.fillRequest(37304.6, "前日低") })); m.render(); await settle(); m.render();
    check("點價位：換成限價 ROD、填價、捲到面板", inputByLabel(m, "價格類型").props.value === "LMT" && inputByLabel(m, "委託類型").props.value === "ROD"
      && inputByLabel(m, "限價（點）").props.value === "37305" && sc === 1, `${inputByLabel(m, "價格類型").props.value} ${sc}`);
    check("點價位：方向、口數、停損不動，也沒送單", label(m).includes("買") && inputByLabel(m, "口數").props.value === 3 && inputByLabel(m, "停損點數").props.value === "40" && places().length === 0, label(m));
    check("點價位：標出帶入的是哪個價位", text(m.tree).includes("帶入自高低點一覽：前日低 37,305"), text(m.tree));
    await change(m, inputByLabel(m, "限價（點）"), "37310");
    check("自己改了價就不再標帶入", !text(m.tree).includes("帶入自高低點一覽"));
    m.unmount();
  }

  const blockedCases = [
    ["持倉在確認期間不見了", () => { server.positions = []; }, "已經不在了"],
    ["停損監控正在平", () => { server.watches = [fx.watch_closing]; }, "停損監控正在平"],
    ["查持倉失敗", () => { server.fail = "positions"; }, "無法確認"],
    ["部位資料過期", () => { server.meta = { ...server.meta, positions_age_sec: 99 }; }, "太舊"],
    ["近月換掉了", () => { server.quotes = { TMFA7: 1 }; }, "TMFA7"],
  ];
  for (const [name, breakIt, word] of blockedCases) {
    fresh(); m = await startClose(); await click(m, submit(m)); breakIt(); await click(m, submit(m));
    check(`${name} → 不送單、說明原因、退出平倉模式`, places().length === 0 && result(m) && result(m).kind === "blocked" && result(m).text.includes(word) && label(m).startsWith("先選"), `${J(places())} ${J(result(m))} ${label(m)}`);
    m.unmount();
  }
  fresh(); m = await startClose(); await click(m, submit(m)); server.hang = true; await click(m, submit(m));
  check("查詢中：按鈕寫送出中、不能再按", label(m) === "送出中..." && submit(m).props.disabled === true, label(m));
  await advance(4100); m.render();
  check("查詢超過 4 秒：放棄、不送單", places().length === 0 && result(m).kind === "blocked" && label(m).startsWith("先選"), J(result(m)));
  server.hang = false; await advance(60000);
  check("之後也不會晚到送出", places().length === 0);
  m.unmount();

  fresh(); m = await startClose(); await change(m, inputByLabel(m, "口數"), "3");
  check("口數超過持倉：不能按、有說明", submit(m).props.disabled === true && text(m.tree).includes("超過會多開反向部位"), label(m));
  await change(m, inputByLabel(m, "口數"), "1");
  check("改成 1 口（部分平倉）：可以按", submit(m).props.disabled === false && label(m) === "確認平倉：賣出 1 口 TMF（市價）", label(m));
  await side(m, "買多");
  check("平倉中改按另一個方向：退出平倉模式、口數回 1、一般下單字樣", !button(m, "取消平倉") && label(m) === "確認買多 1 口（市價）" && !!inputByLabel(m, "停損點數"), label(m));
  await side(m, "賣空");
  check("退出後再按回原方向：不會偷偷回到平倉模式", !button(m, "取消平倉") && label(m) === "確認賣空 1 口（市價）", label(m));
  m.unmount();
  for (const [name, fn] of [["換商品", (m) => click(m, buttons(m).find((b) => text(b).startsWith("MXF")))], ["取消平倉", (m) => click(m, button(m, "取消平倉"))], ["切到選擇權再切回", async (m) => { await click(m, button(m, "選擇權")); await click(m, button(m, "期貨")); }]]) {
    fresh(); m = await startClose(); await fn(m);
    check(`${name}：退出平倉模式、方向清空`, !button(m, "取消平倉") && label(m).startsWith("先選") && inputByLabel(m, "口數").props.value === 1, label(m));
    m.unmount();
  }
  fresh(); m = await startClose(); server.placeError = "503 — {\"detail\":\"下單逾時（券商連線忙碌）\"}"; await click(m, submit(m)); await click(m, submit(m));
  check("平倉單送出逾時：講明可能已送到、退出平倉模式（不能直接重按）", result(m).kind === "error" && result(m).text.includes("下單逾時（券商連線忙碌）") && result(m).text.includes("可能已經送到券商") && label(m).startsWith("先選"), J(result(m)));
  m.unmount();

  // ════ 5. 成交結果 ════
  for (const [status, tone, done, word] of [["Filled", "ok", true, "已成交 1 口，均價 38,905"], ["Cancelled", "warn", true, "沒有成交，委託已取消"], ["Failed", "bad", true, "委託失敗：保證金不足"],
    ["Submitted", "wait", false, "掛單中，還沒成交"], ["PendingSubmit", "wait", false, "送出中"], ["PartFilled", "wait", false, "部分成交 1/2 口"], ["IocPartial", "warn", true, "部分成交 1/2 口"]]) {
    const v = R.fillView(fx.trades[status]);
    check(`成交結果（後端格式）${status}`, v.tone === tone && v.done === done && v.text.includes(word), J(v));
  }
  check("成交結果：還查不到", R.fillView(undefined).done === false && R.fillView(undefined).text.includes("等成交回報"));
  check("成交結果：不認得的狀態照原字、不當成交", R.fillView({ ...fx.trades.Filled, status: "Weird" }).done === false && R.fillView({ ...fx.trades.Filled, status: "Weird" }).text.includes("Weird"));
  for (const code of ["400", "422"]) check(`錯誤 ${code}：沒有送出`, R.orderErrorText(`${code} — x`, "當沖只限日盤").startsWith("沒有送出：當沖只限日盤"));
  for (const raw of ["503 — x", "500 — x", "Failed to fetch"]) check(`錯誤 ${raw}：可能已送出`, R.orderErrorText(raw, "d").includes("可能已經送到券商"));

  const sentResult = (id, watchId) => ({ kind: "sent", tradeId: id, what: "買多 1 口 TMF（市價）", sentAt: "10:00:00", watchId });
  fresh(); let r = mount(OrderResult, { result: sentResult("Filled", "W1") });
  check("追蹤：一開始等回報", text(r.tree).includes("已送出，等成交回報") && text(r.tree).includes("買多 1 口 TMF"), text(r.tree));
  await advance(2000); r.render();
  check("清單裡還沒有：繼續等", text(r.tree).includes("等成交回報") && notified === 0);
  server.trades = [{ ...fx.trades.Submitted, id: "Filled" }]; await advance(2000); r.render();
  check("掛單中：顯示掛單中", text(r.tree).includes("掛單中"), text(r.tree));
  server.trades = [fx.trades.Filled]; await advance(2000); r.render();
  check("成交：顯示口數均價、通知其他面板刷新一次、監控 id", text(r.tree).includes("已成交 1 口，均價 38,905") && r.tree.props["data-tone"] === "ok" && notified === 1 && text(r.tree).includes("停損停利監控已啟動（W1）"), text(r.tree));
  const n = calls.length; await advance(60000);
  check("有結果後不再輪詢", calls.length === n);
  server.trades = [fx.trades.Filled, fx.trades.Cancelled]; r.props = { result: sentResult("Cancelled", "W2") }; r.render();
  check("換一張單：不沿用上一張的結果", text(r.tree).includes("等成交回報") && !text(r.tree).includes("已成交"), text(r.tree));
  await advance(2000); r.render();
  check("沒成交：黃色、監控會自動移除", text(r.tree).includes("沒有成交，委託已取消") && r.tree.props["data-tone"] === "warn" && text(r.tree).includes("監控會自動移除"), text(r.tree));
  r.unmount();
  fresh(); server.trades = [fx.trades.Submitted]; r = mount(OrderResult, { result: sentResult("Submitted") }); await advance(66000); r.render();
  check("超過 60 秒還在掛：停止更新並說明", text(r.tree).includes("掛單中") && text(r.tree).includes("不再自動更新"), text(r.tree));
  const k = calls.length; await advance(60000);
  check("停止後不再查", calls.length === k);
  r.unmount();
  fresh(); r = mount(OrderResult, { result: sentResult("Filled") }); r.unmount(); await advance(10000);
  check("卸載後不再查", calls.filter((c) => c[0] === "trades").length === 0);
  check("沒有結果：什麼都不畫", mount(OrderResult, { result: null }).tree === null);
  check("擋下：寫「沒有送單」", text(mount(OrderResult, { result: { kind: "blocked", text: "原因" } }).tree) === "沒有送單：原因");
  fresh(); m = mount(OrderPanel); await side(m, "買多"); await click(m, submit(m)); await click(m, submit(m)); await advance(30000); m.render();
  check("下單面板：結果不會幾秒後自己消失", result(m) && result(m).kind === "sent");
  m.unmount();

  // ════ 6. 持倉列的平倉鈕 ════
  fresh(); sim = false;
  const POS = [{ code: "TMFL6", direction: "Buy", quantity: 2, price: 38800, last_price: 38900, pnl: 2000 }, { code: "TXO39000L6", direction: "Buy", quantity: 1, price: 200, last_price: 210, pnl: 500 }];
  server.positions = POS;
  let p = mount(PositionPanel); await settle(); p.render();
  const closeBtns = () => buttons(p).filter((b) => text(b).trim() === "平倉");
  check("只有期貨那一列有平倉鈕（選擇權沒有）", closeBtns().length === 1, closeBtns().length);
  await click(p, closeBtns()[0]);
  const ev = dispatched.filter((d) => d.type === L.CLOSE_REQUEST_EVENT);
  check("按平倉：只發帶入事件，不下單", ev.length === 1 && J(ev[0].detail) === J(pl.req) && calls.every((c) => !["place", "placeOption"].includes(c[0])), J(ev.map((x) => x.detail)));
  p.unmount();
  fresh(); server.positions = [{ ...POS[0], code: "TMFA7" }]; p = mount(PositionPanel); await settle(); p.render();
  await click(p, closeBtns()[0]);
  check("遠月持倉按平倉：不發事件、顯示原因", dispatched.filter((d) => d.type === L.CLOSE_REQUEST_EVENT).length === 0 && text(p.tree).includes("面板下的單平不掉它"), text(p.tree));
  p.unmount();

  // ════ 7. 委託卡的失敗訊息 ════
  const WATCH = { ...fx.watch_idle, id: "W9" };
  fresh(); server.watches = [WATCH]; server.trades = [fx.trades.Submitted];
  let t = mount(TradesPanel); await settle(); t.render();
  const alertText = () => text(find(t.tree, (e) => e.props && e.props.role === "alert"));
  const rowEl = () => find(t.tree, (e) => typeof e.type === "function" && e.type.name === "WatchRow")[0];
  const row = mount(rowEl().type, rowEl().props);
  const act = async (title) => { row.props = rowEl().props; row.render(); const b = find(row.tree, (e) => e.type === "button" && e.props.title === title)[0]; b.props.onClick(); await settle(); row.render(); t.render(); };
  check("一開始沒有錯誤訊息", alertText() === "");
  server.fail = "removeWatch"; calls.length = 0; await act("移除監控");
  check("移除失敗：說出原因與後果、重讀清單", alertText().includes("移除停損監控 W9 失敗（壞了）") && alertText().includes("仍會自動平倉") && calls.some((c) => c[0] === "watches"), alertText());
  server.fail = null; await act("移除監控");
  check("移除成功：清掉訊息、一點就移除（沒有加確認）", alertText() === "" && calls.filter((c) => c[0] === "removeWatch").length === 2, alertText());
  find(row.tree, (e) => e.type === "input")[0].props.onChange({ target: { value: "99" } }); row.render();
  server.fail = "updateWatch"; await act("儲存");
  check("儲存失敗：說明生效的可能仍是舊數字、打勾鈕還在", alertText().includes("可能沒有存成功（壞了）") && find(row.tree, (e) => e.type === "button" && e.props.title === "儲存").length === 1, alertText());
  server.fail = "cancel"; await click(t, find(t.tree, (e) => e.type === "button" && e.props.title === "取消委託")[0]);
  check("取消委託失敗：說明委託可能還掛著", alertText().includes("取消委託失敗（壞了）") && alertText().includes("可能還掛著"), alertText());
  await click(t, button(t, "知道了"));
  check("按「知道了」關掉訊息", alertText() === "");
  t.unmount(); row.unmount();

  console.log(fail ? `\n${fail} FAIL` : "\n全部通過, 0 FAIL");
  process.exit(fail ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(2); });
