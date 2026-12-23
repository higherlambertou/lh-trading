// 手動下單面板的「當沖」勾選：只有小台／大台看得到、微台不能帶著勾選送出、送出的倉別對不對。
// 前端沒有 DOM 測試工具，做法同 stop_confirm_check.js：hooks 換成替身、直接呼叫元件函式取得元素樹、呼叫 onClick／onChange。
// 由 tests/test_frontend_daytrade.py 執行。用法：node tests/frontend/daytrade_check.js（需要 frontend/node_modules）
const path = require("path"), fs = require("fs"), os = require("os"), Module = require("module");
const ROOT = path.resolve(__dirname, "..", ".."), FRONT = path.join(ROOT, "frontend");
process.env.NODE_PATH = path.join(FRONT, "node_modules"); Module._initPaths();
const ts = require("typescript"), React = require("react");
const TMP = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "daytrade-check-")));   // realpath：macOS 的 /var 是 /private/var 的連結，不然同一個模組會被載入兩份
process.on("exit", () => { try { fs.rmSync(TMP, { recursive: true, force: true }); } catch (e) { /* 忽略 */ } });

const transpile = (src, out) => {
  const js = ts.transpileModule(fs.readFileSync(src, "utf8"), { compilerOptions: {
    module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX, target: ts.ScriptTarget.ES2020, esModuleInterop: true } }).outputText;
  fs.writeFileSync(out, js);
  return require(out);
};

// ── api 換成記錄呼叫的替身（isSimMode=true：模擬盤不用兩段式確認，一次點擊就送）──
const calls = [];
const spy = (name) => (...a) => { calls.push([name, ...a]); return Promise.resolve({ trade_id: "T1", status: "PendingSubmit", code: "X", limit_price: 1 }); };
global.__api_stub = { api: { order: { place: spy("place"), placeOption: spy("placeOption"), optionExpiries: spy("expiries"), optionSeries: spy("series"), optionStrikes: spy("strikes"), optionQuote: spy("quote") },
                             quote: { last: () => Promise.resolve({}) } },
                      isSimMode: () => true, notifyOrderPlaced: () => {}, apiErrorDetail: (e) => String(e) };
fs.writeFileSync(path.join(TMP, "api_stub.js"), "module.exports = global.__api_stub;");
// 〈建議停損停利〉卡（StopSuggestCard）有自己的檢查（stop_suggest_check.js）：這裡換成替身，只驗證它放在哪裡、帶入會填哪兩格
fs.writeFileSync(path.join(TMP, "suggest_stub.js"), "module.exports = { __esModule: true, default: function StopSuggestStub() { return null; } };");
// 〈口數提示〉（SizeHint）也有自己的檢查（size_check.js）：同樣換成替身，只驗證它放在哪裡、吃哪三個值
fs.writeFileSync(path.join(TMP, "size_stub.js"), "module.exports = { __esModule: true, default: function SizeHintStub() { return null; } };");
fs.writeFileSync(path.join(TMP, "precheck_stub.js"), "module.exports = { __esModule: true, default: function PrecheckStub() { return null; } };");
// 〈今日判斷〉一行（TodayHint）：純提醒，在 ui_check.js 檢查文字；這裡換成替身，只驗證它在送出鈕上面
fs.writeFileSync(path.join(TMP, "today_stub.js"), "module.exports = { __esModule: true, default: function TodayHintStub() { return null; } };");
const orig = Module._resolveFilename;
Module._resolveFilename = function (req, ...r) {
  if (req === "@/lib/api") return path.join(TMP, "api_stub.js");
  if (req === "./SizeHint") return path.join(TMP, "size_stub.js");
  if (req === "./PrecheckCard") return path.join(TMP, "precheck_stub.js");
  if (req === "./StopSuggestCard") return path.join(TMP, "suggest_stub.js");
  if (req === "./TodayHint") return path.join(TMP, "today_stub.js");
  if (req === "@/lib/optionSeries") return path.join(TMP, "optionSeries.js");
  // 送出結果（OrderResult）與平倉流程在 close_check.js 檢查
  if (req === "./OrderResult") return path.join(TMP, "result_stub.js");
  for (const lib of ["closeOrder", "orderResult", "staleness", "fillPrice"]) if (req === `@/lib/${lib}`) return path.join(TMP, `${lib}.js`);
  return orig.call(this, req, ...r);
};
const SuggestCard = require(path.join(TMP, "suggest_stub.js")).default;
const SizeHint = require(path.join(TMP, "size_stub.js")).default;
const Precheck = require(path.join(TMP, "precheck_stub.js")).default;
const TodayHint = require(path.join(TMP, "today_stub.js")).default;
transpile(path.join(FRONT, "lib", "optionSeries.ts"), path.join(TMP, "optionSeries.js"));
for (const lib of ["closeOrder", "orderResult", "staleness", "fillPrice"]) transpile(path.join(FRONT, "lib", `${lib}.ts`), path.join(TMP, `${lib}.js`));
fs.writeFileSync(path.join(TMP, "result_stub.js"), "module.exports = { __esModule: true, default: function OrderResultStub() { return null; } };");
const Comp = transpile(path.join(FRONT, "components", "OrderPanel.tsx"), path.join(TMP, "panel.js")).default;

// 狀態順序必須和元件裡 useState 的宣告順序一致
const NAMES = ["mode", "action", "quantity", "orderType", "limitPrice", "stopLoss", "takeProfit", "busy", "result", "armedFor",
               "contract", "priceType", "futPrice", "dayTrade",
               "right", "series", "seriesSel", "strikes", "strike", "exitBuffer", "optLoading", "optErr", "optQuote", "underlying", "autoFill", "closing", "filledFrom"];
const IDX = Object.fromEntries(NAMES.map((n, i) => [n, i]));
// 方向預設是「沒選」（2026-11-12）：既有的案例都要先選好方向，這裡一律預設 Buy；要測沒選的情況就明確傳 action: null
function render(forced = {}) {
  forced = { action: "Buy", ...forced };
  const sets = [];
  let n = 0;
  React.useState = (init) => {
    const i = n++; const v = Object.prototype.hasOwnProperty.call(forced, NAMES[i]) ? forced[NAMES[i]] : init;
    return [v, (x) => sets.push([NAMES[i], typeof x === "function" ? x(v) : x])];
  };
  React.useEffect = () => {}; React.useCallback = (f) => f; React.useRef = (v) => ({ current: v });
  const tree = Comp();
  if (n !== NAMES.length) throw new Error(`useState 數量 ${n} ≠ 測試裡的 ${NAMES.length}：元件的 state 增減了，請同步更新 NAMES`);
  return { tree, sets };
}
function find(node, pred, out = []) {
  if (Array.isArray(node)) node.forEach((c) => find(c, pred, out));
  else if (node && typeof node === "object" && node.props) { if (pred(node)) out.push(node); find(node.props.children, pred, out); }
  return out;
}
const text = (node) => (Array.isArray(node) ? node.map(text).join("") : typeof node === "string" || typeof node === "number" ? String(node) : node && node.props ? text(node.props.children) : "");
const buttons = (tree) => find(tree, (e) => e.type === "button");
const button = (tree, label) => buttons(tree).find((e) => text(e.props.children).trim().startsWith(label));
const checkbox = (tree) => find(tree, (e) => e.type === "input" && e.props.type === "checkbox")[0];
const submit = (tree) => buttons(tree).find((e) => text(e.props.children).trim().startsWith("確認") || text(e.props.children).includes("送出中") || text(e.props.children).includes("真錢下單"));
const tick = () => new Promise((r) => setTimeout(r, 5));
const J = JSON.stringify;
let fail = 0;
const check = (name, ok, extra = "") => { console.log((ok ? "PASS " : "FAIL ") + name + (ok ? "" : "  " + extra)); if (!ok) fail++; };
const lastPlace = () => [...calls].reverse().find((c) => c[0] === "place")?.[1];

(async () => {
  // ── 看得到什麼 ──
  for (const c of ["MXF", "TXF"]) {
    const { tree } = render({ contract: c });
    const cb = checkbox(tree);
    check(`${c}：有當沖勾選，預設沒勾`, !!cb && cb.props.checked === false, J(cb && cb.props));
    check(`${c}：沒勾的時候不顯示注意事項`, !text(tree).includes("只限日盤"));
    check(`${c}：不顯示「微台沒有當沖」`, !text(tree).includes("微台沒有當沖"));
  }
  {
    const { tree } = render({ contract: "TMF" });
    check("TMF：沒有勾選，改顯示微台沒有當沖保證金減半", !checkbox(tree) && text(tree).includes("微台沒有當沖保證金減半"));
  }
  {
    const { tree } = render({ contract: "MXF", dayTrade: true });
    const t = text(tree);
    check("勾了當沖：顯示注意事項（日盤、開倉平倉都要勾、收盤前沖掉、永豐資格）",
      ["只限日盤 08:45–13:45", "開倉和平倉都要勾", "強制沖銷", "永豐"].every((s) => t.includes(s)), t.slice(0, 400));
    check("勾了當沖：送出鈕標示【當沖】", text(submit(tree).props.children).includes("【當沖】"));
    check("勾選框反映狀態", checkbox(tree).props.checked === true);
  }
  {
    const { tree } = render({ mode: "option" });
    check("選擇權模式：沒有當沖勾選也沒有微台說明", !checkbox(tree) && !text(tree).includes("微台沒有當沖"));
  }
  {
    const { tree } = render({ mode: "option", contract: "MXF", dayTrade: true });     // 上次期貨選的是小台：切到選擇權也不能出現當沖
    check("選擇權模式（上次期貨選小台）：沒有當沖勾選與注意事項", !checkbox(tree) && !text(tree).includes("只限日盤"));
  }

  // ── 兩段確認只認「武裝當下的內容」：就算解除的 effect 還沒跑，內容不同的那一幀也不能顯示成已確認 ──
  {
    const t = render({ armedFor: "別的內容" }).tree;
    check("armedFor 和目前內容不同 → 不算已確認", !text(submit(t).props.children).includes("真錢下單"), text(submit(t).props.children));
  }

  // ── 點勾選框 ──
  {
    const { tree, sets } = render({ contract: "MXF" });
    checkbox(tree).props.onChange({ target: { checked: true } });
    check("點勾選框 → 設成 true", J(sets) === J([["dayTrade", true]]), J(sets));
  }
  {
    const { tree, sets } = render({ contract: "MXF", dayTrade: true });
    checkbox(tree).props.onChange({ target: { checked: false } });
    check("取消勾選 → 設成 false", J(sets) === J([["dayTrade", false]]), J(sets));
  }

  // ── 換合約 ──
  {
    const { tree, sets } = render({ contract: "MXF", dayTrade: true });
    button(tree, "TMF").props.onClick();
    check("勾著當沖時換到微台 → 取消勾選（不帶著過去）", J(sets) === J([["contract", "TMF"], ["dayTrade", false]]), J(sets));
  }
  for (const c of ["MXF", "TXF"]) {
    const { tree, sets } = render({ contract: "MXF", dayTrade: true });
    button(tree, c).props.onClick();
    check(`勾著當沖時換到${c} → 勾選保留`, J(sets) === J([["contract", c]]), J(sets));
  }

  // ── 送出的倉別 ──
  const sendWith = async (forced) => { calls.length = 0; const { tree } = render(forced); await submit(tree).props.onClick(); await tick(); return lastPlace(); };
  for (const c of ["MXF", "TXF"]) {
    const p = await sendWith({ contract: c, dayTrade: true });
    check(`${c} 勾當沖 → octype=DayTrade，合約不變`, p && p.octype === "DayTrade" && p.contract === c, J(p));
  }
  for (const c of ["MXF", "TXF", "TMF"]) {
    const p = await sendWith({ contract: c });
    check(`${c} 沒勾 → octype=Auto（跟以前一樣）`, p && p.octype === "Auto" && p.contract === c, J(p));
  }
  {
    const p = await sendWith({ contract: "TMF", dayTrade: true });          // 殘留的 true（例如以程式改狀態）也不能送當沖
    check("微台就算 dayTrade 殘留 true 也送 Auto", p && p.octype === "Auto" && p.contract === "TMF", J(p));
    const { tree } = render({ contract: "TMF", dayTrade: true });
    check("微台殘留 true 時送出鈕不標【當沖】", !text(submit(tree).props.children).includes("當沖"));
  }
  {
    const p = await sendWith({ contract: "MXF", dayTrade: true, stopLoss: "30", takeProfit: "50", action: "Sell", quantity: 2, priceType: "LMT", limitPrice: "49000", orderType: "ROD" });
    check("當沖單的其他欄位照常帶出（停損停利、口數、限價）",
      p && p.octype === "DayTrade" && p.stop_loss_pts === 30 && p.take_profit_pts === 50 && p.quantity === 2 && p.action === "Sell" && p.price === 49000 && p.price_type === "LMT", J(p));
  }
  {
    calls.length = 0;
    const { tree } = render({ mode: "option", seriesSel: "TXO|202610", strike: 49800, limitPrice: "120", dayTrade: true });
    await submit(tree).props.onClick(); await tick();
    const o = calls.find((c) => c[0] === "placeOption");
    check("選擇權下單不帶 octype（就算 dayTrade 殘留 true）", !!o && !("octype" in o[1]), J(o));
  }
  {
    // 週選（發現 70）：類別要跟著送出，否則會被當成月選；確認按鈕寫出到期日與種類，不會分不出是哪一個
    calls.length = 0;
    const SERIES = [{ category: "TXY", delivery_month: "202610", delivery_date: "2026-10-23", kind: "weekly_fri", kind_text: "週五週選", days: 1, label: "10/23（五）週選・明天到期", n: 374 }];
    const { tree } = render({ mode: "option", series: SERIES, seriesSel: "TXY|202610", strike: 46200, limitPrice: "35" });
    const btn = submit(tree);
    check("週選：確認按鈕寫「10/23 週五週選」", JSON.stringify(btn.props.children).includes("10/23 週五週選 46200C"), JSON.stringify(btn.props.children));
    await btn.props.onClick(); await tick();
    const o = calls.find((c) => c[0] === "placeOption");
    check("週選：下單帶 category=TXY、到期月 202610", !!o && o[1].category === "TXY" && o[1].delivery_month === "202610" && o[1].strike === 46200, J(o));
    const sel = find(tree, (e) => e.type === "select" && Array.isArray(e.props.children) && JSON.stringify(e.props.children).includes("10/23（五）週選・明天到期"));
    check("週選：到期日選單列出序列的標籤", sel.length === 1, J(sel.length));
    const src = fs.readFileSync(path.join(FRONT, "components", "OrderPanel.tsx"), "utf8");
    check("週選：查履約價與報價也帶類別", src.includes(".optionStrikes(deliveryMonth, right, optCategory)") && src.includes(".optionQuote(deliveryMonth, Number(strike), right, optCategory)"));
  }

  // ── 〈建議停損停利〉卡：只在期貨模式、帶入會填停損與停利兩格 ──
  for (const c of ["TMF", "MXF", "TXF"]) {
    const { tree } = render({ contract: c });
    const cards = find(tree, (e) => e.type === SuggestCard);
    check(`${c}：期貨模式有建議停損停利卡，帶的是目前的合約`, cards.length === 1 && cards[0].props.contract === c, J(cards.map((x) => x.props.contract)));
  }
  check("選擇權模式沒有建議停損停利卡（權利金的停損停利不是這樣算的）", find(render({ mode: "option" }).tree, (e) => e.type === SuggestCard).length === 0);
  // ── 〈口數提示〉：只在期貨模式、吃目前的合約、停損欄位與口數 ──
  for (const c of ["TMF", "MXF", "TXF"]) {
    const hints = find(render({ contract: c, stopLoss: "30", quantity: 3 }).tree, (e) => e.type === SizeHint);
    check(`${c}：期貨模式有口數提示，帶的是目前的合約、停損與口數`, hints.length === 1 && J(hints[0].props) === J({ contract: c, stopLoss: "30", quantity: 3 }), J(hints.map((x) => x.props)));
  }
  check("期貨模式最上面有下單前檢查、選擇權模式沒有", find(render({ contract: "TMF" }).tree, (e) => e.type === Precheck).length === 1 && find(render({ mode: "option" }).tree, (e) => e.type === Precheck).length === 0);
  check("選擇權模式沒有口數提示（買方最大虧損是權利金，不是停損距離）", find(render({ mode: "option" }).tree, (e) => e.type === SizeHint).length === 0);

  // ── 方向預設不選（2026-11-12）：送出鈕灰掉、寫「先選買多或賣空」、按了也不送；選了才變成「確認買多…」 ──
  {
    const { tree } = render({ action: null, contract: "TMF" });
    const btn = buttons(tree).find((b) => text(b.props.children).includes("先選"));
    check("沒選方向：送出鈕寫「先選買多或賣空」、disabled、灰底", !!btn && btn.props.disabled === true && btn.props.style.backgroundColor === "#1e1e3a" && !submit(tree), btn && J([text(btn.props.children), btn.props.disabled, btn.props.style]));
    calls.length = 0; if (btn) await btn.props.onClick(); await tick();
    check("沒選方向：就算呼叫 onClick 也不送單", calls.filter((c) => c[0] === "place").length === 0, J(calls));
    const o = render({ action: null, mode: "option", seriesSel: "TXO|202610", strike: 49800, limitPrice: "120" }).tree;
    check("選擇權沒選方向：寫「先選買進或賣出」", buttons(o).some((b) => text(b.props.children).includes("先選買進或賣出") && b.props.disabled === true));
    const dirs = buttons(render({ action: null }).tree).filter((b) => ["買多", "賣空"].includes(text(b.props.children).trim()));
    check("沒選方向：買多、賣空兩個鈕都沒有被選取（aria-pressed=false）", dirs.length === 2 && dirs.every((b) => b.props["aria-pressed"] === false), J(dirs.map((b) => b.props["aria-pressed"])));
    const t2 = render({ action: "Buy" }).tree;
    check("選了買多：送出鈕變成「確認買多 1 口（市價）」、綠底、可按", !!submit(t2) && submit(t2).props.disabled === false && submit(t2).props.style.backgroundColor === "#00e676");
    const t3 = render({ action: "Sell", quantity: 2 }).tree;
    check("選了賣空：紅底、寫 2 口", text(submit(t3).props.children).startsWith("確認賣空 2 口") && submit(t3).props.style.backgroundColor === "#ff1744");
  }
  // ── 動線（2026-11-12）：表單 → 口數提示 → 今日判斷 → 送出鈕 → 下單前檢查、建議停損停利（參考資料在送出鈕下面、不再切開表單） ──
  {
    const { tree } = render({ contract: "TMF", stopLoss: "30" });
    const order = [];
    (function walk(n) { if (Array.isArray(n)) return n.forEach(walk); if (!n || typeof n !== "object") return;
      if (n.type === SizeHint) order.push("size"); if (n.type === TodayHint) order.push("today"); if (n.type === Precheck) order.push("precheck"); if (n.type === SuggestCard) order.push("suggest");
      if (n.type === "button" && text(n.props.children).startsWith("確認")) order.push("submit"); if (n.type === "input" && n.props.placeholder === "例：50") order.push("tp");
      walk(n.props && n.props.children); })(tree);
    check("順序：停利欄 → 口數提示 → 今日判斷 → 送出鈕 → 下單前檢查 → 建議停損停利", J(order) === J(["tp", "size", "today", "submit", "precheck", "suggest"]), J(order));
    const src = fs.readFileSync(path.join(FRONT, "components", "OrderPanel.tsx"), "utf8");
    check("送出鈕不用 sticky（會蓋住標題與欄位）", !src.includes('className="sticky'));
    check("選擇權模式沒有今日判斷那一行（它是期貨方向的盤前結論）", find(render({ mode: "option" }).tree, (e) => e.type === TodayHint).length === 0 && find(render({}).tree, (e) => e.type === TodayHint).length === 1);
  }
  {
    const { tree, sets } = render({ contract: "TMF", stopLoss: "5", takeProfit: "6" });
    find(tree, (e) => e.type === SuggestCard)[0].props.onApply("102", "68");
    check("帶入：把建議的停損、停利填進兩個欄位（字串）", J(sets.filter(([n]) => n === "stopLoss" || n === "takeProfit")) === J([["stopLoss", "102"], ["takeProfit", "68"]]), J(sets));
  }

  console.log(fail ? `\n${fail} 項失敗` : "\n全部通過");
  process.exit(fail ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(2); });
