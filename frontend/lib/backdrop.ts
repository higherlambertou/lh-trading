// 交易頁頂端與下單面板的「今天的背景」（2026-12-23 改）：原本放盤前的 Hurst＋IV 狀態與「建議 scalp、vwap_revert」，
// 但那兩個策略回測扣成本後沒有優勢（發現 22、23）、Hurst 判斷自己也標「統計上不顯著」。改放有根據、會影響怎麼抱單的：
// 中長期趨勢（三取二，發現 85）、夜盤順風單今晚留不留倉（發現 90，影子紀錄）、下單前檢查的摘要（IV、事件、預期振幅）。
// 只顯示：不擋單、不改任何欄位，也不是進場訊號。
import { headline, type NightCarryData } from "./nightCarry";
import { sideColor, sideText, type TrendData } from "./trend";

const md = (d?: string): string => (d ? `${Number(d.slice(5, 7))}/${Number(d.slice(8, 10))}` : "");
const n0 = (x: number): string => Math.round(x).toLocaleString("en-US");

export interface Part { text: string; color: string }

/** 「中長期偏空（自 11/16）」；沒有資料回 null。 */
export function trendPart(t: TrendData | null): Part | null {
  if (!t || !t.available) return null;
  return { text: `中長期${sideText(t.side)}（自 ${md(t.since)}）`, color: sideColor(t.side) };
}

/** 「收盤站上 48,512 才翻多」：偏空時看站上、偏多時看跌破。 */
export function flipText(t: TrendData | null): string | null {
  if (!t || !t.available || !(t.flip_price && t.flip_price > 0)) return null;
  return t.side < 0 ? `日盤收盤站上 ${n0(t.flip_price)} 才翻多` : `日盤收盤跌破 ${n0(t.flip_price)} 才翻空`;
}

/** 「今晚不留倉」等（夜盤順風單的影子紀錄）；沒有資料回 null。 */
export function carryPart(c: NightCarryData | null, now: Date): Part | null {
  if (!c || !c.enabled) return null;
  const h = headline(c.today, now);
  return { text: h.text, color: h.tone === "hold" ? "#ff5252" : "#a0a0c0" };
}

/** 下單面板那一行：「中長期偏空（自 11/16）· 夜盤順風單：今晚不留倉」。 */
export function hintText(t: TrendData | null, c: NightCarryData | null, now: Date): string | null {
  const a = trendPart(t), b = carryPart(c, now);
  if (!a && !b) return null;
  return [a?.text, b ? `夜盤順風單：${b.text}` : null].filter(Boolean).join(" · ");
}
