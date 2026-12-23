"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { hintText, trendPart } from "@/lib/backdrop";
import type { NightCarryData } from "@/lib/nightCarry";
import type { TrendData } from "@/lib/trend";

// 下單面板裡的「背景」一行（頁首那條的精簡版），放在送出鈕上面：中長期趨勢與夜盤順風單今晚留不留倉。
// 2026-12-23 前是盤前的 Hurst 狀態與「建議 scalp」，那些沒通過檢驗，已拿掉（lib/backdrop.ts 有說明）。
// 純提醒：不擋單、不改任何欄位；取不到就不顯示。
export default function TodayHint() {
  const [t, setT] = useState<TrendData | null>(null);
  const [c, setC] = useState<NightCarryData | null>(null);
  useEffect(() => {
    let alive = true;
    const load = async () => {
      const [a, b] = await Promise.allSettled([api.market.trend(), api.market.nightCarry()]);
      if (!alive) return;
      if (a.status === "fulfilled") setT(a.value);
      if (b.status === "fulfilled") setC(b.value);
    };
    load();
    const id = setInterval(load, 60000);
    return () => { alive = false; clearInterval(id); };
  }, []);
  const text = hintText(t, c, new Date());
  if (!text) return null;
  return (
    <div className="mb-3 flex items-baseline gap-2 text-[11px]">
      <span className="text-[#7070a0] whitespace-nowrap">背景</span>
      <span style={{ color: trendPart(t)?.color ?? "#a0a0c0" }}>{text}</span>
      <span className="text-[#404060] whitespace-nowrap">只提醒</span>
    </div>
  );
}
