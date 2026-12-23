// 高低點一覽（update.md 發現 91）：lib/levels.ts 的純函式與 KeyLevelsTable（靜態渲染）。
// 用法：node tests/frontend/levels_check.js（需要 frontend/node_modules）；由 tests/test_frontend_levels.py 執行。
const path = require("path"), fs = require("fs"), os = require("os"), Module = require("module");
const ROOT = path.resolve(__dirname, "..", ".."), FRONT = path.join(ROOT, "frontend");
process.env.NODE_PATH = path.join(FRONT, "node_modules"); Module._initPaths();
const ts = require("typescript"), React = require("react"), { renderToStaticMarkup } = require("react-dom/server");
const TMP = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "levels-check-")));
process.on("exit", () => { try { fs.rmSync(TMP, { recursive: true, force: true }); } catch (e) { /* 忽略 */ } });
const transpile = (src, out) => {
  fs.writeFileSync(out, ts.transpileModule(fs.readFileSync(src, "utf8"), { compilerOptions: {
    module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX, target: ts.ScriptTarget.ES2020, esModuleInterop: true } }).outputText);
  return require(out);
};
const map = { "@/lib/levels": path.join(TMP, "levels.js") };
const orig = Module._resolveFilename;
Module._resolveFilename = function (req, ...r) { return map[req] || orig.call(this, req, ...r); };
const L = transpile(path.join(FRONT, "lib", "levels.ts"), path.join(TMP, "levels.js"));
const F = transpile(path.join(FRONT, "lib", "fillPrice.ts"), path.join(TMP, "fillPrice.js"));
const Table = transpile(path.join(FRONT, "components", "KeyLevelsTable.tsx"), path.join(TMP, "table.js")).default;
let fail = 0, pass = 0;
const check = (name, ok, extra = "") => { if (ok) pass++; else { fail++; console.log("FAIL: " + name + "  " + JSON.stringify(extra).slice(0, 700)); } };

const R = (key, label, high, low, o = {}) => ({ key, label, high, high_at: "12-21 夜", low, low_at: "12-23 日", sessions: 1, live: false, ...o });
const D = { last: 37388, taifex_until: "2026-12-22", rows: [
  R("prev_day", "上一個日盤（12-23）", 39090, 37304), R("prev_night", "上一個夜盤（12-22 晚）", 38905, 38058),
  R("week", "本週", 40074, 37304), R("d250", "近 250 個交易日（約一年）", 50265, 27348, { low_at: "2025-12-17 夜" })] };

// ── 設定 ──
check("沒存過：預設打開、勾前日前夜、只列有勾的", JSON.stringify(L.parsePrefs(null)) === JSON.stringify({ open: true, sel: ["prev_day", "prev_night"], all: false }));
check("壞字串：預設", L.parsePrefs("{oops").sel.join() === "prev_day,prev_night");
const p = L.parsePrefs(JSON.stringify({ open: false, sel: ["week", "bogus", 3, "week", "d250"] }));
check("讀回：丟掉不認得的與重複", p.open === false && p.sel.join() === "week,d250", p);
check("顯示全部要記得", L.parsePrefs(JSON.stringify({ all: true })).all === true && L.parsePrefs(JSON.stringify({ all: "yes" })).all === false);
check("空勾選要保留（使用者全部取消）", L.parsePrefs(JSON.stringify({ open: true, sel: [] })).sel.length === 0);
check("勾／取消", L.toggleSel(["a"], "b").join() === "a,b" && L.toggleSel(["a", "b"], "a").join() === "b");

// ── 文字 ──
check("拆標籤", JSON.stringify(L.splitLabel("上一個夜盤（12-22 晚）")) === JSON.stringify(["上一個夜盤", "12-22 晚"])
  && JSON.stringify(L.splitLabel("本週")) === JSON.stringify(["本週", ""]));
check("價差", L.gap(39090, 37388) === 1702 && L.gap(37304, 37388) === -84 && L.gap(1, null) === null && L.gap(1, 0) === null);
check("價差文字", L.gapText(1702) === "+1,702" && L.gapText(-84) === "−84" && L.gapText(0) === "0" && L.gapText(null) === "");
check("位置", L.position({ high: 110, low: 100 }, 105) === 0.5 && L.position({ high: 110, low: 100 }, null) === null
  && L.position({ high: 100, low: 100 }, 100) === null);
check("位置文字", L.positionText(0.456) === "46%" && L.positionText(1.2) === "破高" && L.positionText(-0.1) === "破低"
  && L.positionText(1) === "100%" && L.positionText(0) === "0%" && L.positionText(null) === "—");
check("數字", L.fmt(37388.4) === "37,388" && L.fmt(null) === "—" && L.fmt(NaN) === "—");

// ── 圖上的線 ──
const lines = L.keyLevelLines(D, ["prev_day", "week"]);
check("每列高低各一條、同價合併標題", lines.length === 3
  && lines.find((l) => l.price === 37304).title === "前日低·本週低" && lines.find((l) => l.price === 40074).title === "本週高"
  && lines.find((l) => l.price === 39090).color === L.COLOR.prev_day, lines);
check("沒勾的不畫、沒資料不畫", L.keyLevelLines(D, []).length === 0 && L.keyLevelLines(null, ["week"]).length === 0
  && L.keyLevelLines(D, ["month"]).length === 0);
check("每個 key 都有短名與顏色", L.LEVEL_KEYS.every((k) => L.SHORT[k] && /^#[0-9a-f]{6}$/.test(L.COLOR[k])));
check("順序依表格不依勾選", L.keyLevelLines(D, ["week", "prev_day"]).map((l) => l.title).join() === lines.map((l) => l.title).join());

// ── 渲染 ──
const html = (props) => renderToStaticMarkup(React.createElement(Table, { d: D, err: null, sel: ["prev_day"], open: true, all: true, onToggle: () => {}, onOpen: () => {}, onAll: () => {}, ...props }));
const h = html();
check("每列一行", (h.match(/<tr class="border-t/g) || []).length === 4, h);
check("標籤拆成兩行", h.includes("</span>上一個夜盤</div>") && h.includes(">12-22 晚</div>"), h);
check("價位與距離", h.includes("39,090") && h.includes("+1,702") && h.includes("−84"));
check("跨年帶年份", h.includes("2025-12-17 夜"));
check("勾選狀態", (h.match(/checked=""/g) || []).length === 1);
check("警告在 help 外", /只是位置，不是進場訊號/.test(h.replace(/<div class="help[^"]*">[\s\S]*?<\/div>/, "")));
check("資料來源在 help 裡", /class="help[^"]*">[^<]*期交所/.test(h) && h.includes("目前到 2026-12-22"));
check("可橫捲", h.includes("scroll-x"));
check("現價", h.includes("現價") && h.includes("37,388"));
check("收起時只剩標題", !html({ open: false }).includes("<table") && html({ open: false }).includes("高低點一覽"));
check("錯誤", html({ d: null, err: "連不到後端" }).includes("連不到後端"));
check("載入中", html({ d: null }).includes("載入中"));
check("沒資料", html({ d: { last: null, taifex_until: null, rows: [] } }).includes("還沒有資料"));
const few = html({ all: false, sel: ["prev_day", "week"] });
check("預設只列有勾的", (few.match(/<tr class="border-t/g) || []).length === 2 && few.includes("顯示全部（4）") && !few.includes("上一個夜盤"), few);
check("全部模式的按鈕", html().includes("只看有勾的") && (html().match(/<tr class="border-t/g) || []).length === 4);
const none = html({ all: false, sel: [] });
check("一個都沒勾：提示去顯示全部", none.includes("沒有勾選的期間") && !none.includes("<table"), none);
check("收起時沒有顯示全部按鈕", !html({ open: false }).includes("顯示全部") && !html({ open: false }).includes("只看有勾的"));
// ── 點價位帶進下單面板（只填限價）──
check("帶入的價位取整數點", JSON.stringify(F.fillRequest(37304.6, "前日低")) === JSON.stringify({ price: 37305, label: "前日低" }));
check("不合格的價位不帶", F.fillRequest(0, "x") === null && F.fillRequest(-1, "x") === null && F.fillRequest(NaN, "x") === null);
const sent = [];
global.CustomEvent = class { constructor(type, init) { this.type = type; this.detail = init.detail; } };
global.window = { dispatchEvent: (e) => sent.push(e) };
check("送出帶入事件", F.requestFillPrice(37305, "前日低") === true && sent.length === 1 && sent[0].type === F.FILL_PRICE_EVENT && sent[0].detail.price === 37305);
check("不合格不送", F.requestFillPrice(0, "x") === false && sent.length === 1);
delete global.window;
const picked = [];
const ph = html({ onPick: (p, l) => picked.push([p, l]) });
check("有 onPick 時價位是按鈕、說明有寫", (ph.match(/<button type="button" title="把 /g) || []).length === 8 && ph.includes("點價位帶進下單的限價") && ph.includes("不會送單"), ph);
check("沒有 onPick 時價位不是按鈕", !html().includes('title="把 ') && !html().includes("點價位帶進下單"));
// 按鈕的 onClick：直接呼叫元件裡的 Price（用 React 元素樹找）
const tree = Table({ d: D, err: null, sel: ["prev_day"], open: true, all: false, onToggle: () => {}, onOpen: () => {}, onAll: () => {}, onPick: (p, l) => picked.push([p, l]) });
const findAll = (el, pred, out = []) => { if (el == null || typeof el !== "object") return out; if (Array.isArray(el)) { el.forEach((x) => findAll(x, pred, out)); return out; }
  if (pred(el)) out.push(el); if (el.props) findAll(el.props.children, pred, out); return out; };
const prices = findAll(tree, (e) => e.props && e.props.side && e.props.onPick);
prices.forEach((p) => p.type(p.props).props.children[0].props.onClick());
check("點了帶入那一列的高、低與標籤", JSON.stringify(picked) === JSON.stringify([[39090, "前日高"], [37304, "前日低"]]), picked);
const broke = html({ d: { ...D, last: 41000 } });
check("破高標黃", broke.includes("破高") && broke.includes("#ffc107"));
check("已突破的點數標黃（低點在現價上面）", /text-\[#ffc107\]">\+670</.test(h) && /text-\[#8c8cb4\]">−84</.test(h) && /text-\[#8c8cb4\]">\+1,702</.test(h), h);
check("高點在現價下面也標黃", /text-\[#ffc107\]">−1,910</.test(broke), broke);
check("手機不顯示位置欄", (h.match(/hidden sm:table-cell/g) || []).length === 5);

console.log(`levels_check: ${pass} PASS, ${fail} FAIL`);
process.exit(fail ? 1 : 0);
