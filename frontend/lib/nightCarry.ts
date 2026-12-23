// 夜盤順風單（影子紀錄，後端 core/night_carry.py，發現 90）：只顯示，不下單。
export type CarryStatus = "wait_entry" | "wait_exit" | "done" | "missing" | "skip";
export interface CarryNight {
  date: string;
  trend_date: string | null;
  side: 1 | -1 | null;
  hold: 0 | 1;
  reason: string;
  entry_price: number | null;
  exit_date: string | null;
  exit_price: number | null;
  status: CarryStatus;
  note: string | null;
  net: number | null;           // 淨點數（已扣來回成本），只有 done 才有
}
export interface CarryStats { n: number; mean?: number; sum?: number; win?: number; worst?: number; best?: number; sd?: number | null }
export interface CarryRefRow { pts_year: number; sharpe: number; max_dd: number; worst_day: number; exposure: number }
export interface NightCarryData {
  enabled: boolean;
  notify: boolean;
  cost_pts: number;
  today: CarryNight | null;
  recent: CarryNight[];
  summary: { rule: CarryStats; every_night: CarryStats; skipped: CarryStats; counts: Partial<Record<CarryStatus, number>>; since: string | null };
  reference: { period: [string, string]; scale_pts: number; every_night: CarryRefRow; rule: CarryRefRow } | null;
}

export const num = (x: number | null | undefined): string => (x == null ? "—" : Math.round(x).toLocaleString("zh-TW"));
export const signedPts = (x: number | null | undefined): string =>
  x == null ? "—" : `${x > 0 ? "+" : x < 0 ? "−" : ""}${Math.abs(Math.round(x)).toLocaleString("zh-TW")}`;
export const winText = (x: number | undefined): string => (x == null ? "—" : `${Math.round(x * 100)}%`);

// 今天的大字：還沒決定／今晚留倉／今晚不留倉／不記
export function headline(today: CarryNight | null, now: Date): { text: string; tone: "hold" | "flat" | "none" } {
  if (!today) {
    const wd = now.getDay(), hm = now.getHours() * 100 + now.getMinutes();
    if (wd >= 1 && wd <= 5 && hm < 1335) return { text: "今天 13:35 決定", tone: "none" };
    return { text: "今天沒有紀錄", tone: "none" };
  }
  if (today.status === "skip") return { text: `今晚不記（${today.reason}）`, tone: "none" };
  return today.hold ? { text: "今晚留倉", tone: "hold" } : { text: "今晚不留倉", tone: "flat" };
}

// 一晚的狀態文字
export function statusText(r: CarryNight): string {
  switch (r.status) {
    case "wait_entry": return "等日盤收盤價";
    case "wait_exit": return `已記進場 ${num(r.entry_price)}，等下一個日盤 08:45`;
    case "done": return `淨 ${signedPts(r.net)} 點`;
    case "missing": return `缺價：${r.note ?? "—"}`;
    case "skip": return `不記：${r.reason}`;
  }
}

// 表格裡的短字（手機寬度放得下；缺價的原因另外在表格上方說明）
export function shortResult(r: CarryNight): string {
  switch (r.status) {
    case "wait_entry": return "等收盤";
    case "wait_exit": return "等開盤";
    case "done": return `${signedPts(r.net)} 點`;
    case "missing": return "缺價";
    case "skip": return "不記";
  }
}

export const decisionText = (r: CarryNight): string => (r.status === "skip" ? "不記" : r.hold ? "留倉" : "不留倉");
