// 走勢圖的純邏輯（update.md 發現 42）：合併 K 棒、換週期、均線、VWAP、場次水位、持倉／停損線。
// 不碰 DOM、不碰 lightweight-charts，所以可以用 node 直接測（tests/frontend/chart_check.js）。
import type { Position, Watch } from "./api";
import { isBandKey, type BandKey, type Kind } from "./range";

export interface Bar {
  t: number;   // 分鐘起點（epoch 秒）
  o: number;
  h: number;
  l: number;
  c: number;
  v: number;   // 成交口數
  b: number;   // 外盤口數（買方主動）
  s: number;   // 內盤口數（賣方主動）
  n: number;   // 成交筆數
  f?: number;  // 1＝後端沒記到、盤後用券商 1 分 K 回補的（沒有外內盤，畫成灰色；update.md 發現 66）
}

export interface BarsResponse {
  contract: string;
  interval: number;
  now: number;
  bars: Bar[];
  live: Bar | null;
  fills_at?: number;   // 最近一次回補的時間：變了就要整段重抓（回補的是舊的分鐘，增量抓不到）
}

/** 回補的 K 棒（f＝1）用的顏色。 */
export const FILL_COLOR = "#5a5a7a";

/** 這次的 fills_at 比上次大 → 有新的回補，下一次要整段重抓。 */
export const needsReload = (prev: number, next: number | undefined): boolean => (next ?? 0) > prev;

/** lightweight-charts 的時間軸一律當 UTC 顯示；加 8 小時就是台北時間。 */
export const TZ_OFFSET = 8 * 3600;

/** 兩根 K 棒相隔超過這麼久就算不同場次（日盤收 13:45、夜盤 15:00 開，中間 75 分鐘；盤中不會有這麼久的空檔）。 */
export const SESSION_GAP_SEC = 3600;

/** 把新抓到的 K 棒合進既有的（同一分鐘以新的為準）；live 是進行中那一根，同一分鐘就取代、較新就補上。回傳依時間排序的新陣列。 */
export function mergeBars(base: Bar[], incoming: Bar[], live: Bar | null): Bar[] {
  const m = new Map<number, Bar>();
  for (const b of base) m.set(b.t, b);
  for (const b of incoming) m.set(b.t, b);
  if (live) m.set(live.t, live);
  return Array.from(m.values()).sort((a, b) => a.t - b.t);
}

/** 兩份 K 棒陣列內容一樣嗎（長度、頭尾與最後三根的每個欄位）；沒變就不必重畫。 */
export function sameBars(a: Bar[], b: Bar[]): boolean {
  if (a.length !== b.length) return false;
  const k = (x: Bar) => `${x.t}|${x.o}|${x.h}|${x.l}|${x.c}|${x.v}|${x.b}|${x.s}|${x.n}|${x.f ?? 0}`;
  const n = a.length;
  if (n === 0) return true;
  if (a[0].t !== b[0].t) return false;
  for (let i = Math.max(0, n - 3); i < n; i++) if (k(a[i]) !== k(b[i])) return false;
  return true;
}

/** 1 分 K 合成 N 分 K（桶＝epoch 秒除以 N 分鐘取整；日盤 08:45、夜盤 15:00 都是 5、15 的倍數，不會跨場次）。 */
export function aggregate(bars: Bar[], minutes: number): Bar[] {
  if (minutes <= 1) return bars;
  const size = minutes * 60;
  const out: Bar[] = [];
  for (const b of bars) {
    const t = Math.floor(b.t / size) * size;
    const last = out[out.length - 1];
    if (last && last.t === t) {
      last.h = Math.max(last.h, b.h);
      last.l = Math.min(last.l, b.l);
      last.c = b.c;
      last.v += b.v; last.b += b.b; last.s += b.s; last.n += b.n;
      if (b.f) last.f = 1;                                            // 只要有一分鐘是回補的，這根就標回補
    } else {
      out.push({ ...b, t });
    }
  }
  return out;
}

/** 簡單移動平均；前 n−1 根是 null。 */
export function sma(closes: number[], n: number): (number | null)[] {
  const out: (number | null)[] = [];
  let sum = 0;
  for (let i = 0; i < closes.length; i++) {
    sum += closes[i];
    if (i >= n) sum -= closes[i - n];
    out.push(i >= n - 1 ? sum / n : null);
  }
  return out;
}

/** 依時間空檔切成場次。 */
export function splitSessions(bars: Bar[], gapSec: number = SESSION_GAP_SEC): Bar[][] {
  const out: Bar[][] = [];
  for (const b of bars) {
    const cur = out[out.length - 1];
    if (cur && b.t - cur[cur.length - 1].t < gapSec) cur.push(b);
    else out.push([b]);
  }
  return out;
}

/** 每個場次內累計的 VWAP（用 (高+低+收)/3 當代表價、成交口數加權——是用 1 分 K 估的，不是交易所的 VWAP）；沒有成交量的棒沿用前一個值。 */
export function vwap(bars: Bar[], gapSec: number = SESSION_GAP_SEC): (number | null)[] {
  const out: (number | null)[] = [];
  let pv = 0, vol = 0, prevT = -Infinity;
  for (const b of bars) {
    if (b.t - prevT >= gapSec) { pv = 0; vol = 0; }
    prevT = b.t;
    pv += ((b.h + b.l + b.c) / 3) * b.v;
    vol += b.v;
    out.push(vol > 0 ? pv / vol : null);
  }
  return out;
}

/** 每個新場次第一根的索引（和前一根差 ≥ gapSec；不含整串的第一根）。VWAP 每個場次重算，線要在這裡斷開，
 *  否則會從上一個場次的 VWAP 直直連到新場次（看起來像價格暴跌）。 */
export function sessionBreaks(bars: Bar[], gapSec: number = SESSION_GAP_SEC): Set<number> {
  const out = new Set<number>();
  for (let i = 1; i < bars.length; i++) if (bars[i].t - bars[i - 1].t >= gapSec) out.add(i);
  return out;
}

// 線在斷點斷開：lightweight-charts 會跳過空白點、照樣把線接起來，而且一段線的顏色取「起點」那一點；
// 所以把每個斷點前最後一個有值的點挑出來（畫成透明），換盤那一段就看不到（2026-12-23 預覽實測）。
export function gapBefore(vals: (number | null)[], breaks: Set<number>): Set<number> {
  const out = new Set<number>();
  let last = -1;
  for (let i = 0; i < vals.length; i++) {
    if (breaks.has(i) && last >= 0) out.add(last);
    if (vals[i] != null) last = i;
  }
  return out;
}

export interface Levels {
  prevClose: number | null;   // 上一個場次的最後一個收盤
  open: number | null;        // 目前場次第一根的開盤
  high: number | null;        // 目前場次的最高
  low: number | null;
}

/** 目前（最後一個）場次的開、高、低，以及上一個場次的收盤。 */
export function sessionLevels(bars: Bar[], gapSec: number = SESSION_GAP_SEC): Levels {
  const s = splitSessions(bars, gapSec);
  const cur = s[s.length - 1];
  if (!cur) return { prevClose: null, open: null, high: null, low: null };
  const prev = s[s.length - 2];
  return {
    prevClose: prev ? prev[prev.length - 1].c : null,
    open: cur[0].o,
    high: Math.max(...cur.map((b) => b.h)),
    low: Math.min(...cur.map((b) => b.l)),
  };
}

export interface PriceLine {
  price: number;
  title: string;
  kind: "entry" | "stop" | "take";
}

/** 期貨持倉（前綴 TMF…）的均價線，以及對應的停損／停利價（用手動停損監看登記的進場價與點數，與後端監看的算法相同）。選擇權不畫。 */
export function positionLines(positions: Position[] | null | undefined, watches: Watch[] | null | undefined, prefix = "TMF"): PriceLine[] {
  const out: PriceLine[] = [];
  for (const p of positions || []) {
    if (!(p.quantity > 0) || !p.code.startsWith(prefix) || !(p.price > 0)) continue;
    const buy = p.direction === "Buy";
    out.push({ price: p.price, kind: "entry", title: `持倉 ${buy ? "多" : "空"} ${p.quantity} 口` });
    for (const w of watches || []) {
      if (w.is_option || w.direction !== p.direction) continue;
      const mc = w.match_code || w.contract || "";
      if (!mc || !p.code.startsWith(mc)) continue;
      const d = buy ? 1 : -1;
      if (w.stop_loss_pts > 0) out.push({ price: w.entry_price - d * w.stop_loss_pts, kind: "stop", title: `停損 ${w.stop_loss_pts} 點` });
      if (w.take_profit_pts > 0) out.push({ price: w.entry_price + d * w.take_profit_pts, kind: "take", title: `停利 ${w.take_profit_pts} 點` });
      break;
    }
  }
  return out;
}

export const MA_PERIODS = [5, 20, 60] as const;
export const INTERVALS = [1, 5, 15] as const;
export type Interval = (typeof INTERVALS)[number];

export interface Toggles {
  ma5: boolean;
  ma20: boolean;
  ma60: boolean;
  vwap: boolean;
  levels: boolean;
  position: boolean;
  band: boolean;     // 機率範圍帶（update.md 發現 48）
  profile: boolean;  // 價量分布（update.md 發現 77）：右側每個價位的成交量＋前一個日盤的 POC／價值區線
}

// levels（開高低昨收）2026-12-23 起預設關：和走勢圖下的高低點一覽「目前盤」重複，開著時價格軸上的標籤擠成一團
export const DEFAULT_TOGGLES: Toggles = { ma5: false, ma20: true, ma60: false, vwap: true, levels: false, position: true, band: false, profile: true };
export const PREFS_VERSION = 2;          // 2：開高低昨收改預設關，舊版（沒有 v）存的那個開關不沿用，其他照舊

export interface Prefs {
  interval: Interval;
  toggles: Toggles;
  bandKey: BandKey;     // 範圍帶看哪個時間（5／15／30／60 分鐘或到收盤）
  bandKind: Kind;       // 落點範圍或期間範圍
}

/** 從 localStorage 讀回來的字串還原成設定；壞掉或缺欄位的用預設。 */
export function parseToggles(raw: string | null): Prefs {
  const base: Prefs = { interval: 1 as Interval, toggles: { ...DEFAULT_TOGGLES }, bandKey: "15", bandKind: "term" };
  if (!raw) return base;
  try {
    const o = JSON.parse(raw);
    const interval = (INTERVALS as readonly number[]).includes(o?.interval) ? (o.interval as Interval) : 1;
    const toggles = { ...DEFAULT_TOGGLES };
    for (const k of Object.keys(DEFAULT_TOGGLES) as (keyof Toggles)[]) {
      if (typeof o?.toggles?.[k] === "boolean") toggles[k] = o.toggles[k];
    }
    if (!(Number(o?.v) >= 2)) toggles.levels = DEFAULT_TOGGLES.levels;
    return { interval, toggles, bandKey: isBandKey(o?.bandKey) ? o.bandKey : "15", bandKind: o?.bandKind === "path" ? "path" : "term" };
  } catch {
    return base;
  }
}
