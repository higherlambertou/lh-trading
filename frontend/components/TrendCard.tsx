"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { ORDER, RETURN_LABEL, maLevel, maxStopPts, pct, rankPct, sideColor, sideText, signed, staleDays, stopRisk, type TrendChips, type TrendData } from "@/lib/trend";

// 〈中長期趨勢〉：台指日線的四個指標，前三個三取二決定偏多／偏空。只顯示、不影響下單。後端 core/trend_watch.py。
const num = (x: number) => Math.round(x).toLocaleString("zh-TW");

function StopTable({ t, equity }: { t: TrendData; equity: number | null }) {
  const [own, setOwn] = useState("");
  if (t.close == null || t.flip_price == null) return null;
  const close = t.close, riskPct = t.risk_pct ?? 1, maxPts = maxStopPts(equity, riskPct);
  const rows: [string, number | null][] = [
    ["季線（60 日）", maLevel(close, t.dist_ma60)],
    ["200 日線", maLevel(close, t.dist_ma200)],
    ["翻轉價", t.flip_price],
    ["自己填", own.trim() === "" ? null : Number(own)],
  ];
  return (
    <div className="border-t border-[#1e1e3a] pt-3 space-y-2">
      <div className="text-xs text-[#e0e0f0]">
        日盤收盤{t.side < 0 ? "站上" : "跌破"} <span className="font-mono">{num(t.flip_price)}</span>（{pct(t.flip_pct)}）才會翻{t.side < 0 ? "多" : "空"}
      </div>
      <div className="text-[10px] text-[#7070a0]">
        抱單風險試算：照趨勢{t.side < 0 ? "做空" : "做多"} 1 口微台，用收盤 {num(close)} 進場（小台 ×5、大台 ×20）
      </div>
      <div className="scroll-x">
        <table className="w-full text-xs whitespace-nowrap">
          <thead>
            <tr className="text-[10px] text-[#7070a0] text-right">
              <th className="text-left font-normal py-1">停損放在</th><th className="font-normal px-1">點數</th>
              <th className="font-normal px-1">賠多少</th><th className="font-normal px-1">占權益</th><th className="font-normal pl-1">可下</th>
            </tr>
          </thead>
          <tbody className="font-mono text-right text-[#e0e0f0]">
            {rows.map(([label, price]) => {
              const r = price == null ? null : stopRisk(price, close, t.side, equity, riskPct);
              return (
                <tr key={label} className="border-t border-[#1e1e3a]">
                  <td className="text-left font-sans py-1 pr-1">
                    {label}
                    {label === "自己填"
                      ? <input type="number" inputMode="numeric" value={own} onChange={(e) => setOwn(e.target.value)} placeholder="價位" aria-label="自己填停損價"
                          className="ml-1 w-20 bg-[#0a0a14] border border-[#1e1e3a] rounded px-1 py-0.5 text-right font-mono" />
                      : <div className="font-mono text-[10px] text-[#7070a0]">{num(price as number)}</div>}
                  </td>
                  {r ? (
                    <>
                      <td className="px-1">{num(r.dist)}</td>
                      <td className="px-1">{num(r.loss)}</td>
                      <td className="px-1">{r.equityPct == null ? "—" : `${Math.round(r.equityPct * 100)}%`}</td>
                      <td style={{ color: r.lots === 0 ? "#ffc107" : undefined }}>{r.lots == null ? "—" : `${r.lots} 口`}</td>
                    </>
                  ) : (
                    <td colSpan={4} className="font-sans text-[#7070a0] whitespace-normal">{price == null ? "—" : "價位在獲利那一側，不能當停損"}</td>
                  )}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <div className="text-xs text-[#ffc107]">
        {maxPts == null ? "權益取不到，只列金額。" : `單筆 ${riskPct}% 風險：1 口微台的停損最多放 ${num(maxPts)} 點。`}
        跳空與夜盤波動可能賠得更多；抱過結算要換月。
      </div>
    </div>
  );
}

export function ChipsView({ c }: { c: TrendChips }) {
  const f = c.foreign, m = c.margin;
  if (!c.available || (!f && !m)) return null;
  return (
    <div className="border-t border-[#1e1e3a] pt-3 space-y-1">
      <div className="text-xs text-[#e0e0f0]">中長期籌碼</div>
      <div className="scroll-x">
        <table className="w-full text-xs whitespace-nowrap">
          <thead>
            <tr className="text-[10px] text-[#7070a0] text-right">
              <th className="text-left font-normal py-1"></th><th className="font-normal px-1">目前</th><th className="font-normal px-1">20 日變化</th><th className="font-normal">60 日變化</th>
            </tr>
          </thead>
          <tbody className="font-mono text-right text-[#e0e0f0]">
            {f && (
              <tr className="border-t border-[#1e1e3a]">
                <td className="text-left font-sans py-1">外資淨部位（口）</td>
                <td className="px-1">{signed(f.net_lots)}</td><td className="px-1">{signed(f.chg20)}</td><td>{signed(f.chg60)}</td>
              </tr>
            )}
            {m && (
              <>
                <tr className="border-t border-[#1e1e3a]">
                  <td className="text-left font-sans py-1">融資餘額（億元）</td>
                  <td className="px-1">{Math.round(m.balance_100m).toLocaleString("zh-TW")}</td><td className="px-1">{pct(m.chg20)}</td><td>{pct(m.chg60)}</td>
                </tr>
                <tr className="text-[#7070a0]">
                  <td className="text-left font-sans py-1">同期加權指數</td>
                  <td className="px-1"></td><td className="px-1">{pct(m.index20)}</td><td>{pct(m.index60)}</td>
                </tr>
              </>
            )}
          </tbody>
        </table>
      </div>
      <div className="text-[10px] text-[#7070a0]">
        {f && <>外資淨部位在 {f.since.slice(0, 7)} 以來的第 {rankPct(f.rank)} 百分位（越低＝空單越多）。</>}
        {m && <>融資 20／60 日變化在 {m.since.slice(0, 4)} 年以來的第 {rankPct(m.rank20)}／{rankPct(m.rank60)} 百分位（越低＝減得越兇）。</>}
      </div>
      <div className="help text-[10px] text-[#404060]">
        大台當量＝大台＋小台/4＋微台/20，資料 {f?.date ?? "—"}（期交所）。外資期貨空單常是在避現股的險，不等於看空。融資 {m?.date ?? "—"}（證交所，當天是暫定值）。只描述現況，沒有檢驗過預測力。
      </div>
    </div>
  );
}

export function TrendView({ t, now, equity = null, chips = null }: { t: TrendData; now: Date; equity?: number | null; chips?: TrendChips | null }) {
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
      <div className="text-xs text-[#ffc107]">2003 年起檢驗：有一點跡象但沒過關，風險調整後還輸買進持有；<span className="whitespace-nowrap">做空那一邊合計是賠的</span>。</div>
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

      <StopTable t={t} equity={equity} />
      {chips && <ChipsView c={chips} />}
    </div>
  );
}

export default function TrendCard() {
  const [t, setT] = useState<TrendData | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [equity, setEquity] = useState<number | null>(null);
  const [chips, setChips] = useState<TrendChips | null>(null);

  useEffect(() => {
    let stop = false;
    const load = async () => {
      try {
        const d = await api.market.trend();
        if (!stop) { setT(d); setErr(null); }
      } catch {
        if (!stop) setErr("中長期趨勢暫時抓不到（後端要重啟成新版才有這個端點）");
      }
      try {
        const c = await api.intel.trendChips();
        if (!stop) setChips(c);
      } catch {
        if (!stop) setChips(null);                      // 舊版後端沒有這個端點：整塊不顯示
      }
      try {
        const m = await api.position.margin();          // 後端快取，不會多打券商
        if (!stop) setEquity(m.equity);
      } catch {
        if (!stop) setEquity(null);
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
          前三項三取二，翻轉時發 Telegram（歷史上一年約 7 次，盤整時會連著翻）。落後指標，只供參考。
        </span>
      </div>
      {err && <div className="text-xs text-[#ff1744]">{err}</div>}
      {t && !t.available && <div className="text-xs text-[#7070a0]">還沒有足夠的日行情可以算。</div>}
      {t && t.available && <TrendView t={t} now={new Date()} equity={equity} chips={chips} />}
      {!t && !err && <div className="text-xs text-[#7070a0]">讀取中…</div>}
    </div>
  );
}
