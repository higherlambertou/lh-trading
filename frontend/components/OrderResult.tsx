"use client";

import { useEffect, useState } from "react";
import { api, notifyOrderPlaced, type Trade } from "@/lib/api";
import { FILL_POLL_MS, FILL_WATCH_MS, fillView, type Tone } from "@/lib/orderResult";

export type OrderOutcome =
  | { kind: "sent"; tradeId: string; what: string; sentAt: string; watchId?: string }
  | { kind: "error"; what: string; sentAt: string; text: string }
  | { kind: "blocked"; text: string };              // 平倉前的檢查沒過，沒有送單

const TONE: Record<Tone, string> = {
  wait: "bg-[#3b82f6]/10 text-[#93c5fd] border-[#3b82f6]/30",
  ok:   "bg-[#00e676]/10 text-[#00e676] border-[#00e676]/20",
  warn: "bg-[#ffc107]/10 text-[#ffc107] border-[#ffc107]/30",
  bad:  "bg-[#ff1744]/10 text-[#ff1744] border-[#ff1744]/20",
};

const box = (tone: Tone) => `mt-3 text-xs px-3 py-2 rounded border leading-relaxed ${TONE[tone]}`;

// 送出鈕下面的結果。留在畫面上直到下一次送單或切換期貨／選擇權（以前 6 秒就消失，沒成交也看不到）。
export default function OrderResult({ result }: { result: OrderOutcome | null }) {
  const [trade, setTrade] = useState<Trade | undefined>(undefined);
  const [expiredId, setExpiredId] = useState<string | null>(null);
  const tradeId = result?.kind === "sent" ? result.tradeId : null;

  useEffect(() => {
    if (!tradeId) return;
    let alive = true;
    let timer: ReturnType<typeof setTimeout>;
    const startedAt = Date.now();
    const poll = async () => {
      let found: Trade | undefined;
      try { found = (await api.order.trades()).find((t) => t.id === tradeId); } catch { /* 下一輪再試 */ }
      if (!alive) return;
      if (found) setTrade(found);
      if (fillView(found).done) { notifyOrderPlaced(); return; }          // 有結果了：讓部位與委託面板立刻刷新
      if (Date.now() - startedAt >= FILL_WATCH_MS) { setExpiredId(tradeId); return; }
      timer = setTimeout(poll, FILL_POLL_MS);
    };
    timer = setTimeout(poll, FILL_POLL_MS);
    return () => { alive = false; clearTimeout(timer); };
  }, [tradeId]);

  if (!result) return null;
  if (result.kind === "blocked") return <div role="alert" className={box("warn")}>沒有送單：{result.text}</div>;
  if (result.kind === "error") {
    return (
      <div role="alert" className={box("bad")}>
        <div className="opacity-70">{result.sentAt} {result.what}</div>
        <div>{result.text}</div>
      </div>
    );
  }

  const view = fillView(trade?.id === tradeId ? trade : undefined);        // 換了一張單，舊單的狀態不能沿用
  const stopped = !view.done && expiredId === tradeId;
  return (
    <div role="status" aria-live="polite" data-tone={view.tone} className={box(view.tone)}>
      <div className="opacity-70">{result.sentAt} {result.what}</div>
      <div className="font-semibold text-sm">{view.text}</div>
      {stopped && <div>畫面不再自動更新，之後看〈委託紀錄〉。</div>}
      {result.watchId && (
        <div>{view.noFill ? "這張單沒成交，停損停利監控會自動移除。" : `停損停利監控已啟動（${result.watchId}）`}</div>
      )}
    </div>
  );
}
