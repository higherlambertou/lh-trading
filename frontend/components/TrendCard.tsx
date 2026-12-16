"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { ORDER, RETURN_LABEL, pct, sideColor, sideText, staleDays, type TrendData } from "@/lib/trend";

// 〈中長期趨勢〉：台指日線的四個指標，前三個三取二決定偏多／偏空。只顯示、不影響下單。後端 core/trend_watch.py。
export function TrendView({ t, now }: { t: TrendData; now: Date }) {
  const stale = staleDays(t.date, now);
  return (
    <div className="space-y-3">
      <div className="flex items-baseline gap-3 flex-wrap">
        <span className="text-2xl font-bold" style={{ color: sideColor(t.side) }}>{sideText(t.side)}</span>
        <span className="text-xs text-[#7070a0]">自 <span className="font-mono text-[#e0e0f0]">{t.since}</span></span>
        <span className="text-xs text-[#7070a0]">
          {t.date} 日盤收 <span className="font-mono text-[#e0e0f0]">{t.close == null ? "—" : t.close.toLocaleString("zh-TW")}</span>
        </span>
      </div>
      {stale != null && <div className="text-xs text-[#ffc107]">資料已 {stale} 天沒更新（期交所日行情沒抓到），上面是舊的狀態。</div>}

      <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
        {ORDER.map((k) => {
          const i = t.indicators[k];
          if (!i) return null;
          return (
            <div key={k} className={`rounded-lg border border-[#1e1e3a] p-2 ${i.votes ? "" : "opacity-70"}`}>
              <div className="text-[10px] text-[#7070a0]">{i.name}{i.votes ? "" : "・不計票"}</div>
              <div className="text-sm font-semibold" style={{ color: sideColor(i.side) }}>{sideText(i.side)}</div>
              <div className="text-[10px] font-mono text-[#7070a0]">{i.since ? `自 ${i.since.slice(5)}` : "—"}</div>
            </div>
          );
        })}
      </div>

      <div className="grid grid-cols-3 sm:grid-cols-6 gap-2 text-center">
        {[...RETURN_LABEL.map(([k, label]) => [label, t.returns[k]] as const), ["距 200 日線", t.dist_ma200] as const, ["距一年高", t.from_high] as const].map(([label, v]) => (
          <div key={label}>
            <div className="text-[10px] text-[#7070a0] whitespace-nowrap">{label}</div>
            <div className="text-xs font-mono text-[#e0e0f0]">{pct(v)}</div>
          </div>
        ))}
      </div>
    </div>
  );
}

export default function TrendCard() {
  const [t, setT] = useState<TrendData | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    let stop = false;
    const load = async () => {
      try {
        const d = await api.market.trend();
        if (!stop) { setT(d); setErr(null); }
      } catch {
        if (!stop) setErr("中長期趨勢暫時抓不到（後端要重啟成新版才有這個端點）");
      }
    };
    load();
    const id = setInterval(load, 300000);          // 一天才變一次
    return () => { stop = true; clearInterval(id); };
  }, []);

  return (
    <div className="lg:col-span-2 bg-[#141420] rounded-xl border border-[#1e1e3a] p-5 space-y-3">
      <div className="flex items-center gap-3 flex-wrap">
        <h2 className="text-xs font-semibold text-[#7070a0] uppercase tracking-widest">中長期趨勢（台指日線）</h2>
        <span className="help text-[10px] text-[#404060]">
          前三項三取二，翻轉時發 Telegram（歷史上一年約 7 次，盤整時會連著翻）。落後指標，22 年檢驗沒有過關；只供參考。
        </span>
      </div>
      {err && <div className="text-xs text-[#ff1744]">{err}</div>}
      {t && !t.available && <div className="text-xs text-[#7070a0]">還沒有足夠的日行情可以算。</div>}
      {t && t.available && <TrendView t={t} now={new Date()} />}
      {!t && !err && <div className="text-xs text-[#7070a0]">讀取中…</div>}
    </div>
  );
}
