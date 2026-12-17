// 中長期趨勢（後端 core/trend_watch.py，發現 84）：只顯示。
export interface TrendIndicator { name: string; side: 1 | -1 | null; since: string | null; votes: boolean }
export interface TrendData {
  available: boolean;
  date: string;
  close?: number;
  side: 1 | -1;
  since: string;
  dist_ma200: number;
  dist_ma60: number;
  from_high: number;
  returns: Partial<Record<"1m" | "3m" | "6m" | "1y", number>>;
  indicators: Record<string, TrendIndicator>;
  flip_price?: number;      // 日盤收盤過了這個價，三取二才會改方向
  flip_pct?: number;
  risk_pct?: number;        // 單筆風險占權益上限（%），和口數提示同一個設定
}

export const ORDER = ["ma200", "mom120", "ch55", "ma60"] as const;
export const RETURN_LABEL: [keyof TrendData["returns"], string][] = [["1m", "近 1 月"], ["3m", "近 3 月"], ["6m", "近 6 月"], ["1y", "近 1 年"]];

export const sideText = (s: 1 | -1 | null): string => (s == null ? "—" : s > 0 ? "偏多" : "偏空");
export const sideColor = (s: 1 | -1 | null): string => (s == null ? "#7070a0" : s > 0 ? "#ff5252" : "#00e676");   // 台股慣例：紅漲綠跌
export const pct = (x: number | undefined | null): string => (x == null ? "—" : `${x >= 0 ? "+" : "−"}${Math.abs(x * 100).toFixed(1)}%`);

// 資料超過幾天沒更新要提醒（週末＋連假約 5 天以內屬正常）
export function staleDays(date: string, now: Date): number | null {
  const d = Math.floor((now.getTime() - new Date(`${date}T14:00:00+08:00`).getTime()) / 86400000);
  return d > 5 ? d : null;
}

// ── 抱單風險試算（只顯示）──
export const TMF_POINT = 10;                                                       // 微台每點 10 元（小台 ×5、大台 ×20）
export interface StopRisk { dist: number; loss: number; equityPct: number | null; lots: number | null }

// 照趨勢方向進場、停損放在 stop：停損在虧損那一側才算得出來（空單要高於現價、多單要低於現價），否則回 null
export function stopRisk(stop: number, close: number, side: 1 | -1, equity: number | null, riskPct: number): StopRisk | null {
  if (!Number.isFinite(stop) || stop <= 0) return null;
  const dist = Math.round((close - stop) * side);
  if (dist <= 0) return null;
  const loss = dist * TMF_POINT, ok = equity != null && equity > 0;
  return { dist, loss, equityPct: ok ? loss / equity : null, lots: ok ? Math.floor((equity * riskPct) / 100 / loss) : null };
}

export const maxStopPts = (equity: number | null, riskPct: number): number | null =>
  equity != null && equity > 0 ? Math.floor((equity * riskPct) / 100 / TMF_POINT) : null;
export const maLevel = (close: number, dist: number): number => close / (1 + dist);   // dist＝現價比均線高多少

// ── 中長期籌碼（後端 core/intel_reader.trend_chips）：只描述現況 ──
export interface TrendChips {
  available: boolean;
  foreign?: { date: string; since: string; net_lots: number; rank: number; chg20: number | null; chg60: number | null } | null;
  margin?: { date: string; since: string; balance_100m: number; chg20: number | null; chg60: number | null;
             rank20: number | null; rank60: number | null; index20: number | null; index60: number | null } | null;
}
export const signed = (x: number | null | undefined): string => (x == null ? "—" : `${x > 0 ? "+" : x < 0 ? "−" : ""}${Math.abs(x).toLocaleString("zh-TW")}`);
export const rankPct = (x: number | null | undefined): string => (x == null ? "—" : `${Math.round(x * 100)}%`);
