"use client";

import { useState, useEffect, useCallback } from "react";
import { TrendingUp, TrendingDown } from "lucide-react";
import {
  api, Position, Margin, ProfitLoss,
  pointValue, ORDER_PLACED_EVENT,
} from "@/lib/api";
import { CLOSE_REQUEST_EVENT, isFutureCode, planClose } from "@/lib/closeOrder";
import type { Unprotected } from "@/lib/protection";
import { posLimit, staleAge, type Cadence } from "@/lib/staleness";
import UnprotectedBanner from "./UnprotectedBanner";
import ScenarioCard from "./ScenarioCard";

function Num({ value }: { value: number }) {
  const pos = value >= 0;
  return (
    <span className={`font-mono ${pos ? "text-[#00e676]" : "text-[#ff1744]"}`}>
      {pos ? "+" : ""}
      {value.toLocaleString()}
    </span>
  );
}

export default function PositionPanel() {
  const [positions, setPositions] = useState<Position[]>([]);
  const [margin, setMargin] = useState<Margin | null>(null);
  const [pnlList, setPnlList] = useState<ProfitLoss[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [quotes, setQuotes] = useState<Record<string, number>>({});
  const [dataAge, setDataAge] = useState<number>(-1);
  const [posAge, setPosAge] = useState<number>(-1);   // 部位資料多久沒更新（-1 = 從未取得）
  const [unprotected, setUnprotected] = useState<Unprotected[]>([]);   // 沒有停損保護的持倉（後端算好的；取不到就不顯示）
  const [cadence, setCadence] = useState<Cadence | null>(null);        // 後端預期的刷新間隔（發現 69；舊版後端沒有＝用預設 5／60 秒）
  const [closeNote, setCloseNote] = useState<string | null>(null);     // 「平倉」鈕不能帶入的原因

  const loadData = useCallback(async () => {
    const [posResult, marResult, pnlResult, metaResult] = await Promise.allSettled([
      api.position.list(),
      api.position.margin(),
      api.position.pnl(),
      api.position.meta(),
    ]);

    if (posResult.status === "fulfilled") {
      setPositions(posResult.value);
      setError(null);
    } else {
      setError(posResult.reason instanceof Error ? posResult.reason.message : "無法取得部位資料");
    }
    if (marResult.status === "fulfilled") setMargin(marResult.value);
    if (pnlResult.status === "fulfilled") setPnlList(pnlResult.value);
    setDataAge(metaResult.status === "fulfilled" ? metaResult.value.age_sec : -1);
    setPosAge(metaResult.status === "fulfilled" ? (metaResult.value.positions_age_sec ?? -1) : -1);
    setUnprotected(metaResult.status === "fulfilled" ? (metaResult.value.unprotected ?? []) : []);
    setCadence(metaResult.status === "fulfilled" ? { positions_every: metaResult.value.positions_every, margin_every: metaResult.value.margin_every } : null);
  }, []);

  // 部位/保證金：10s 輪詢（後端快取 TTL 10s）＋下單事件立即刷新
  useEffect(() => {
    loadData();
    const id = setInterval(loadData, 10000);
    const onOrder = () => { setTimeout(loadData, 1500); }; // 等成交回報落地再刷
    window.addEventListener(ORDER_PLACED_EVENT, onOrder);
    return () => {
      clearInterval(id);
      window.removeEventListener(ORDER_PLACED_EVENT, onOrder);
    };
  }, [loadData]);

  // 即時報價：2s 輪詢純記憶體端點（零 API 額度），用來重算未實現損益
  useEffect(() => {
    let alive = true;
    const fetchQ = () =>
      api.quote.last().then((m) => { if (alive) setQuotes(m); }).catch(() => {});
    fetchQ();
    const id = setInterval(fetchQ, 2000);
    return () => { alive = false; clearInterval(id); };
  }, []);

  // 即時未實現損益：報價快取有該合約就用現價重算，沒有就退回後端值
  const livePnl = useCallback(
    (p: Position): { pnl: number; last: number } => {
      const last = quotes[p.code];
      if (last == null || !p.price) return { pnl: p.pnl, last: p.last_price };
      const dir = p.direction === "Buy" ? 1 : -1;
      return { pnl: (last - p.price) * dir * p.quantity * pointValue(p.code), last };
    },
    [quotes],
  );

  // 「平倉」只把反向、同口數帶進下單面板（面板會捲過去），這裡不送任何委託
  const requestClose = (p: Position) => {
    const plan = planClose(p, Object.keys(quotes));
    if (!plan.ok) {
      setCloseNote(plan.reason);
      return;
    }
    setCloseNote(null);
    window.dispatchEvent(new CustomEvent(CLOSE_REQUEST_EVENT, { detail: plan.req }));
  };

  const totalPnl = positions.reduce((sum, p) => sum + livePnl(p).pnl, 0);
  const totalRealizedPnl = pnlList.reduce((sum, p) => sum + p.pnl, 0);

  return (
    <div className="bg-[#141420] rounded-xl border border-[#1e1e3a] p-5">
      <h2 className="text-xs font-semibold text-[#7070a0] uppercase tracking-widest mb-4 flex items-center">
        部位 / 損益
        {staleAge(dataAge, posAge, cadence) != null && (
          <span className="ml-auto normal-case tracking-normal text-[10px] text-[#ffc107] bg-[#ffc107]/10 border border-[#ffc107]/20 rounded px-2 py-0.5">
            ⚠ 資料 {Math.round(staleAge(dataAge, posAge, cadence) ?? 0)}s 前（後端可能重啟中）
          </span>
        )}
      </h2>

      {positions.length > 0 && <UnprotectedBanner items={unprotected} />}

      {error ? (
        <p className="text-xs text-[#ff1744]/70 bg-[#ff1744]/5 border border-[#ff1744]/10 rounded p-3">
          {error}
        </p>
      ) : (
        <>
          {/* 空手（部位資料是新的、確定沒有持倉）：一行就好——權益、今天已實現；保證金兩格是 0、未實現是 0，不用各占一格 */}
          {margin && positions.length === 0 && posAge >= 0 && posAge <= posLimit(cadence) && (
            <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1 text-[11px] text-[#7070a0] mb-1">
              <span className="text-sm text-[#404060]">目前無持倉</span>
              <span>權益 <span className="font-mono text-sm text-[#e0e0f0]">{margin.equity.toLocaleString()}</span></span>
              <span>今日已實現 <Num value={totalRealizedPnl} /></span>
            </div>
          )}

          {/* 持倉列：有部位時最先看到（以前排在五格數字與已實現明細的下面，手機要滑兩個螢幕） */}
          {positions.length === 0 ? (
            // 沒有資料 ≠ 沒有持倉：從未取得或已過期時不能說「目前無持倉」（曾因後端沒刷新部位而永遠顯示這句）
            posAge < 0 ? (
              <p className="text-sm text-[#ffc107] text-center py-6">尚未取得部位資料（無法確認是否有持倉）</p>
            ) : posAge > posLimit(cadence) ? (
              <p className="text-sm text-[#ffc107] text-center py-6">
                部位資料已過期（{Math.round(posAge)} 秒前），無法確認是否有持倉
              </p>
            ) : (
              !margin && <p className="text-sm text-[#404060] text-center py-6">目前無持倉</p>      // 有權益數時上面那一行已經寫了
            )
          ) : (
            <div className="space-y-2 mb-4">
              {positions.map((p, i) => {
                const { pnl, last } = livePnl(p);
                return (
                  <div
                    key={i}
                    className="bg-[#0d0d14] rounded-lg px-4 py-3 flex items-center justify-between"
                  >
                    <div className="flex items-center gap-3">
                      <span
                        className={`flex items-center gap-1 text-sm font-semibold ${
                          p.direction === "Buy" ? "text-[#00e676]" : "text-[#ff1744]"
                        }`}
                      >
                        {p.direction === "Buy" ? (
                          <TrendingUp size={14} />
                        ) : (
                          <TrendingDown size={14} />
                        )}
                        {p.direction === "Buy" ? "多" : "空"}
                      </span>
                      <div>
                        <div className="font-mono text-sm text-[#e0e0f0]">{p.code}</div>
                        <div className="text-[11px] text-[#7070a0]">
                          {p.quantity} 口 @ {p.price.toLocaleString()}
                        </div>
                      </div>
                    </div>
                    <div className="ml-auto text-right">
                      <Num value={Math.round(pnl)} />
                      <div className="text-[11px] text-[#7070a0] mt-0.5">
                        現價 {last.toLocaleString()}
                      </div>
                    </div>
                    {isFutureCode(p.code) && (
                      <button
                        type="button"
                        onClick={() => requestClose(p)}
                        className="ml-3 shrink-0 rounded-lg border border-[#3b82f6]/40 px-3 py-2.5 text-xs font-semibold text-[#93c5fd] hover:bg-[#3b82f6]/10"
                      >
                        平倉
                      </button>
                    )}
                  </div>
                );
              })}
            </div>
          )}
          {closeNote && positions.length > 0 && (
            <p role="alert" className="-mt-2 mb-4 rounded border border-[#ffc107]/30 bg-[#ffc107]/10 px-3 py-2 text-xs leading-relaxed text-[#ffc107]">
              {closeNote}
            </p>
          )}

          {/* Margin grid（有部位、或還不確定有沒有部位時的完整版） */}
          {margin && !(positions.length === 0 && posAge >= 0 && posAge <= posLimit(cadence)) && (
            <div className="grid grid-cols-2 sm:grid-cols-3 gap-2 mb-4">
              {[
                { label: "權益數", value: margin.equity.toLocaleString(), plain: true },
                { label: "未實現損益", value: Math.round(totalPnl), plain: false },
                { label: "已實現損益", value: totalRealizedPnl, plain: false },
                { label: "原始保證金", value: margin.initial_margin.toLocaleString(), plain: true },
                { label: "維持保證金", value: margin.maintenance_margin.toLocaleString(), plain: true },
              ].map(({ label, value, plain }) => (
                <div key={label} className="bg-[#0d0d14] rounded-lg p-3">
                  <div className="text-[11px] text-[#7070a0] mb-1">{label}</div>
                  {plain ? (
                    <div className="font-mono text-sm text-[#e0e0f0]">{value}</div>
                  ) : (
                    <Num value={value as number} />
                  )}
                </div>
              ))}
            </div>
          )}

          {positions.length > 0 && <ScenarioCard positions={positions} last={quotes} margin={margin} stale={staleAge(dataAge, posAge, cadence) != null} />}

          {/* Realized PnL detail */}
          {pnlList.length > 0 && (
            <div className="mt-4 mb-4">
              <div className="text-[11px] text-[#7070a0] mb-2">已實現損益明細</div>
              <div className="scroll-x">
                <table className="w-full text-xs font-mono">
                  <thead>
                    <tr className="text-[#404060] border-b border-[#1e1e3a]">
                      <th className="text-left pb-1.5 font-normal">商品</th>
                      <th className="text-right pb-1.5 font-normal">口數</th>
                      <th className="text-right pb-1.5 font-normal">均價</th>
                      <th className="text-right pb-1.5 font-normal">損益</th>
                      <th className="text-right pb-1.5 font-normal">日期</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#0d0d14]">
                    {pnlList.map((pl, i) => (
                      <tr key={pl.dseq || i} className="hover:bg-[#1a1a2e]/40">
                        <td className="py-1.5 text-[#e0e0f0]">{pl.code}</td>
                        <td className="text-right text-[#7070a0]">{pl.quantity}</td>
                        <td className="text-right text-[#7070a0]">{pl.price.toLocaleString()}</td>
                        <td className="text-right"><Num value={pl.pnl} /></td>
                        <td className="text-right text-[#404060]">{pl.date || "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

        </>
      )}
    </div>
  );
}
