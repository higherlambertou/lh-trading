// 中長期趨勢（後端 core/trend_watch.py，發現 84）：只顯示。
import type { OptionSeries } from "./optionSeries";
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
  chart?: TrendChartData;   // 走勢圖（約一年的日線，已換成實際點數）
}
export interface TrendChartData { dates: string[]; close: (number | null)[]; ma200: (number | null)[]; ma60: (number | null)[] }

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

// ── 順勢那一邊改買選擇權（只顯示、不下單）──
// 偏空買賣權、偏多買買權；最大虧損＝權利金，一開始就知道。選項月數用月選（TXO）裡剩餘天數最接近的一個。
export const OPT_MONTHS = [2, 3, 6] as const;
export const OPT_DELTAS: [number, string][] = [[0.3, "價外（Δ 0.3）"], [0.5, "價平（Δ 0.5）"]];

export function pickMonthly(list: OptionSeries[], months: number): OptionSeries | null {
  const target = months * 30;
  const ok = list.filter((s) => s.kind === "monthly" && s.days >= 14);        // 剩不到兩週的月選時間價值流失太快，不拿來當「N 個月」
  if (!ok.length) return null;
  return ok.reduce((a, b) => (Math.abs(b.days - target) < Math.abs(a.days - target) ? b : a));
}

export interface OptRisk { lossTwd: number; equityPct: number | null; lots: number | null }
// 1 口的權利金（元）→ 占權益、單筆風險上限內買得起幾口；權益取不到一律不給口數（fail-closed）
export function optionRisk(perLotTwd: number, equity: number | null, riskPct: number): OptRisk | null {
  if (!Number.isFinite(perLotTwd) || perLotTwd <= 0) return null;
  const ok = equity != null && equity > 0;
  return { lossTwd: Math.round(perLotTwd), equityPct: ok ? perLotTwd / equity : null, lots: ok ? Math.floor((equity * riskPct) / 100 / perLotTwd) : null };
}

// ── 走勢圖（只顯示）──
export interface LinePoint { time: string; value: number }
export const toLine = (dates: string[], values: (number | null)[]): LinePoint[] =>
  dates.flatMap((d, i) => (Number.isFinite(values[i]) ? [{ time: d, value: values[i] as number }] : []));
// 翻轉價畫成一條橫線（用資料線而不是價格線：這樣座標軸會把它包進去，一眼看出離現價多遠）
export const flatLine = (dates: string[], value: number): LinePoint[] => dates.map((d) => ({ time: d, value }));
