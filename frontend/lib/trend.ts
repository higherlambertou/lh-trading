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
