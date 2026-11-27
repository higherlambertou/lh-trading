// 持倉列的「平倉」鈕：只把反向、同口數帶進下單面板，仍由使用者按送出。這裡是純函式（tests/frontend/close_check.js）。
// 兩個地方要擋：① 面板下的單固定是近月合約，持倉是別的月份時帶入反向單平不掉、反而多開一個部位；
// ② 帶入到按下送出之間持倉可能變了（停損監控剛平掉、別處平掉），照送會變成反向開倉。

export const CLOSE_REQUEST_EVENT = "lh:close-request";

export type Side = "Buy" | "Sell";
export type FutContract = "TMF" | "MXF" | "TXF";

export interface CloseRequest {
  code: string;            // 持倉的實際代碼，例 TMFL6
  contract: FutContract;
  held: Side;              // 持倉方向
  action: Side;            // 要送的方向（反向）
  quantity: number;        // 帶入時的持倉口數
}

// 期貨代碼：商品＋月份字母 A–L＋年尾碼。選擇權代碼比較長，不會對到。
const FUT = /^(TMF|MXF|TXF)[A-L]\d$/;
export const isFutureCode = (code: string): boolean => FUT.test(code);

export type ClosePlan = { ok: true; req: CloseRequest } | { ok: false; reason: string };

/** quoteCodes＝目前訂閱中的實際合約代碼（/quote/last 的鍵），下單用的近月就是它。認不出來一律不帶入。 */
export function planClose(p: { code: string; direction: string; quantity: number }, quoteCodes: string[]): ClosePlan {
  const no = (reason: string): ClosePlan => ({ ok: false, reason });
  const m = FUT.exec(p.code);
  if (!m) return no("這個部位不是台指期貨，下單面板沒辦法帶入。");
  if (p.direction !== "Buy" && p.direction !== "Sell") return no("看不懂持倉方向，沒有帶入。");
  if (!(Number.isInteger(p.quantity) && p.quantity > 0)) return no("持倉口數不對，沒有帶入。");
  const contract = m[1] as FutContract;
  const near = quoteCodes.filter((c) => FUT.exec(c)?.[1] === contract);
  if (near.length !== 1) return no(`無法確認下單面板用的是哪個月份（${near.length ? near.join("、") : "還沒收到報價"}），沒有帶入。`);
  if (near[0] !== p.code) return no(`這筆是 ${p.code}，下單面板用的是 ${near[0]}。面板下的單平不掉它，會多開一個部位。請改用券商 App 平倉。`);
  return { ok: true, req: { code: p.code, contract, held: p.direction, action: p.direction === "Buy" ? "Sell" : "Buy", quantity: p.quantity } };
}

export interface CloseNow {
  positions: { code: string; direction: string; quantity: number }[];
  positionsAgeSec: number | undefined;      // -1／undefined＝從未取得
  ageLimitSec: number;
  quoteCodes: string[];
  watches: { contract: string; match_code?: string; direction: string; is_option?: boolean; close_attempts?: number; close_gave_up?: boolean }[];
  trades: { action: string; status: string }[];
}

const UNFINISHED = ["PendingSubmit", "PreSubmitted", "Submitted", "PartFilled"];

/** 真正送出前用最新資料再看一次。回傳不能送的原因；null＝可以送。 */
export function checkClose(req: CloseRequest, quantity: number, now: CloseNow): string | null {
  if (!(Number.isInteger(quantity) && quantity >= 1)) return "口數要是 1 以上的整數。";
  const age = now.positionsAgeSec;
  if (age === undefined || age < 0 || age > now.ageLimitSec) return "部位資料太舊或還沒取得，無法確認持倉。";
  const plan = planClose({ code: req.code, direction: req.held, quantity }, now.quoteCodes);
  if (!plan.ok) return plan.reason;
  const held = now.positions.filter((p) => p.code === req.code && p.direction === req.held).reduce((s, p) => s + p.quantity, 0);
  if (held <= 0) return "這筆持倉已經不在了，可能剛被停損監控或在別處平掉。";
  if (quantity > held) return `現在只剩 ${held} 口，送 ${quantity} 口會多開反向部位。`;
  const closing = now.watches.some((w) => !w.is_option && w.direction === req.held && req.code.startsWith(w.match_code || w.contract)
    && (w.close_attempts ?? 0) > 0 && !w.close_gave_up);
  if (closing) return "停損監控正在平這筆持倉，先等它的結果。";
  // 委託紀錄沒有商品欄位：同方向只要還有沒結束的單就先擋（可能是上一張還沒成交的平倉單，兩張都成交會反向開倉）
  if (now.trades.some((t) => t.action === req.action && UNFINISHED.includes(t.status)))
    return `委託紀錄裡還有沒結束的${req.action === "Buy" ? "買" : "賣"}單，兩張都成交可能多開反向部位。先確認或取消它。`;
  return null;
}
