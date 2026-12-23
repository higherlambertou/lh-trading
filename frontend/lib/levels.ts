// 高低點一覽（update.md 發現 91）：/api/market/levels 的型別與純函式。只顯示：沒有任何下單或策略引用。
// 前日高低等價位沒有檢驗出方向上的預測力（發現 27 ②），只是位置。

export interface LevelRow {
  key: string;
  label: string;          // 「上一個日盤（12-22）」：括號裡的拆成第二行
  high: number;
  high_at: string;        // 「12-21 夜」；不是今年的帶年份
  low: number;
  low_at: string;
  sessions: number;
  live: boolean;          // 含即時記錄（期交所還沒有）的時段
}

export interface LevelsData {
  last: number | null;
  taifex_until: string | null;
  rows: LevelRow[];
}

export const LEVEL_KEYS = ["cur", "open30", "prev_day", "prev_night", "week", "last_week", "month", "last_month", "d20", "d60", "d250"] as const;
export const DEFAULT_SELECTED: string[] = ["prev_day", "prev_night"];
export const STORE_KEY = "lh_chart_levels";

// 線上的短名（價格軸的標籤很窄）與顏色；表格每列前面的色塊用同一個顏色
export const SHORT: Record<string, string> = {
  cur: "本盤", open30: "開30", prev_day: "前日", prev_night: "前夜", week: "本週", last_week: "上週",
  month: "本月", last_month: "上月", d20: "20日", d60: "60日", d250: "一年",
};
export const COLOR: Record<string, string> = {
  cur: "#ffe082", open30: "#b39ddb", prev_day: "#90caf9", prev_night: "#7986cb", week: "#a5d6a7", last_week: "#66bb6a",
  month: "#ffab91", last_month: "#ff7043", d20: "#f48fb1", d60: "#ce93d8", d250: "#ef9a9a",
};

export interface LevelPrefs { open: boolean; sel: string[]; all: boolean }   // all＝表格列出全部期間（預設只列有勾的，手機上不會把下單面板推太遠）

/** localStorage 的字串 → 設定；壞掉、不認得的 key 丟掉，沒有就用預設。 */
export function parsePrefs(raw: string | null): LevelPrefs {
  const base = { open: true, sel: [...DEFAULT_SELECTED], all: false };
  if (!raw) return base;
  try {
    const o = JSON.parse(raw);
    const sel = Array.isArray(o?.sel) ? o.sel.filter((k: unknown) => typeof k === "string" && (LEVEL_KEYS as readonly string[]).includes(k)) : base.sel;
    return { open: typeof o?.open === "boolean" ? o.open : true, sel: Array.from(new Set(sel as string[])), all: o?.all === true };
  } catch {
    return base;
  }
}

export function toggleSel(sel: string[], key: string): string[] {
  return sel.includes(key) ? sel.filter((k) => k !== key) : [...sel, key];
}

/** 「上一個日盤（12-22）」→ ["上一個日盤", "12-22"] */
export function splitLabel(label: string): [string, string] {
  const m = label.match(/^(.*?)（(.*)）$/);
  return m ? [m[1], m[2]] : [label, ""];
}

export interface Line { price: number; title: string; color: string }

/** 勾選的列 → 圖上的線（每列高、低各一條）；同一個價位只畫一條、標題合併（例「前日高·本週高」）。 */
export function keyLevelLines(d: LevelsData | null, sel: string[]): Line[] {
  if (!d) return [];
  const out = new Map<number, Line>();
  for (const k of LEVEL_KEYS) {
    if (!sel.includes(k)) continue;
    const r = d.rows.find((x) => x.key === k);
    if (!r) continue;
    for (const [p, side] of [[r.high, "高"], [r.low, "低"]] as const) {
      if (!(p > 0)) continue;
      const t = `${SHORT[k] ?? k}${side}`;
      const had = out.get(p);
      out.set(p, had ? { ...had, title: `${had.title}·${t}` } : { price: p, title: t, color: COLOR[k] ?? "#9090c0" });
    }
  }
  return Array.from(out.values());
}

/** 價位減現價（點），帶正負號；沒有現價回 null。 */
export function gap(price: number, last: number | null): number | null {
  return last == null || !(last > 0) ? null : Math.round(price - last);
}

export function gapText(g: number | null): string {
  if (g == null) return "";
  return g > 0 ? `+${g.toLocaleString("en-US")}` : g < 0 ? `−${Math.abs(g).toLocaleString("en-US")}` : "0";
}

/** 現價在這段高低之間的位置（0＝在低點、1＝在高點）；超出就是 <0 或 >1（已經破了）。 */
export function position(r: Pick<LevelRow, "high" | "low">, last: number | null): number | null {
  if (last == null || !(r.high > r.low)) return null;
  return (last - r.low) / (r.high - r.low);
}

export function positionText(p: number | null): string {
  if (p == null) return "—";
  if (p > 1) return "破高";
  if (p < 0) return "破低";
  return `${Math.round(p * 100)}%`;
}

export function fmt(n: number | null | undefined): string {
  return n == null || !Number.isFinite(n) ? "—" : Math.round(n).toLocaleString("en-US");
}
