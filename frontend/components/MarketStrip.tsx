"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { carryPart, flipText, trendPart } from "@/lib/backdrop";
import type { NightCarryData } from "@/lib/nightCarry";
import { summaryLine, type Precheck } from "@/lib/precheck";
import type { TrendData } from "@/lib/trend";

// 交易頁頂端「今天的背景」（2026-12-23 改）：中長期趨勢與翻轉價、夜盤順風單今晚留不留倉、下單前檢查的摘要（IV、事件、預期振幅）。
// 原本的 Hurst 狀態與「建議 scalp、vwap_revert」沒通過檢驗，移到〈市場〉分頁（lib/backdrop.ts 有說明）。
// 純顯示；取不到的項目就不寫，不影響交易面板。都是本機資料，60 秒讀一次。
export function StripView({ t, c, p, now }: { t: TrendData | null; c: NightCarryData | null; p: Precheck | null; now: Date }) {
  const tr = trendPart(t), flip = flipText(t), carry = carryPart(c, now);
  const empty = !tr && !carry && !p;
  return (
    <div className="flex items-center gap-x-3 gap-y-1 flex-wrap bg-[#141420] rounded-xl border border-[#1e1e3a] px-4 py-2.5 text-[11px]">
      <span className="text-[10px] text-[#7070a0] uppercase tracking-widest">今天的背景</span>
      {empty && <span className="text-[#404060]">載入中…</span>}
      {tr && <span className="font-semibold" style={{ color: tr.color }}>{tr.text}</span>}
      {flip && <span className="text-[#7070a0]">{flip}</span>}
      {carry && <span className="text-[#7070a0]">夜盤順風單 <span style={{ color: carry.color }}>{carry.text}</span></span>}
      {p && <span className="text-[#a0a0c0]">{summaryLine(p)}</span>}
      <span className="help text-[#404060]">只是背景，不是進場訊號；趨勢條件只到「線索」（發現 85）。</span>
      <a href="#market" className="ml-auto text-[#3b82f6] hover:underline">詳情 →</a>
    </div>
  );
}

export default function MarketStrip() {
  const [t, setT] = useState<TrendData | null>(null);
  const [c, setC] = useState<NightCarryData | null>(null);
  const [p, setP] = useState<Precheck | null>(null);
  const [now, setNow] = useState(() => new Date());

  useEffect(() => {
    let alive = true;
    const load = async () => {
      const [a, b, d] = await Promise.allSettled([api.market.trend(), api.market.nightCarry(), api.market.precheck()]);
      if (!alive) return;
      if (a.status === "fulfilled") setT(a.value);
      if (b.status === "fulfilled") setC(b.value);
      if (d.status === "fulfilled") setP(d.value);
      setNow(new Date());
    };
    load();
    const id = setInterval(load, 60000);
    return () => { alive = false; clearInterval(id); };
  }, []);

  return <StripView t={t} c={c} p={p} now={now} />;
}
