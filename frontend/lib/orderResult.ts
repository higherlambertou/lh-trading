// 下單之後的結果判讀（純函式，tests/frontend/close_check.js）。「委託送出」不等於「成交」：IOC 可能整張取消、限價單可能一直掛著。

export const FILL_POLL_MS = 2000;       // 讀後端快取（/order/trades），不向券商查詢
export const FILL_WATCH_MS = 60000;     // 後端約 8 秒更新一次委託狀態；超過這個時間還沒結束就不再自動更新

export type Tone = "wait" | "ok" | "warn" | "bad";
export interface FillView { tone: Tone; text: string; done: boolean; noFill: boolean }

export interface FillTrade { status: string; quantity: number; deal_quantity: number; deal_price: number; msg?: string }

export function fillView(t: FillTrade | undefined): FillView {
  const v = (tone: Tone, text: string, done = false, noFill = false): FillView => ({ tone, text, done, noFill });
  if (!t) return v("wait", "已送出，等成交回報");
  const got = t.deal_quantity || 0;
  const at = t.deal_price > 0 ? `，均價 ${t.deal_price.toLocaleString()}` : "";
  switch (t.status) {
    case "Filled":
      return v("ok", `已成交 ${got || t.quantity} 口${at}`, true);
    case "PartFilled":
      return v("wait", `部分成交 ${got}/${t.quantity} 口${at}，其餘還在掛單`);
    case "Submitted":
    case "PreSubmitted":
      return v("wait", "掛單中，還沒成交");
    case "PendingSubmit":
      return v("wait", "送出中，等券商回應");
    case "Cancelled":
    case "Canceled":
    case "Inactive":
      return got > 0
        ? v("warn", `部分成交 ${got}/${t.quantity} 口${at}，其餘已取消`, true)
        : v("warn", "沒有成交，委託已取消", true, true);
    case "Failed":
      return got > 0
        ? v("bad", `部分成交 ${got}/${t.quantity} 口${at}，其餘失敗${t.msg ? `：${t.msg}` : ""}`, true)
        : v("bad", `委託失敗${t.msg ? `：${t.msg}` : ""}`, true, true);
    default:
      return v("wait", `委託狀態：${t.status}`);
  }
}

/** 送單丟出錯誤時要講清楚「到底有沒有送出」。400／422 是後端在送出前就擋下；其他（逾時、500、連不上）都可能已經送到券商。 */
export function orderErrorText(raw: string, detail: string): string {
  const m = /^(\d{3}) — /.exec(raw);
  const code = m ? Number(m[1]) : null;
  if (code === 400 || code === 422) return `沒有送出：${detail}`;
  return `${detail}。委託可能已經送到券商，先看〈委託紀錄〉和持倉，再決定要不要重送。`;
}
