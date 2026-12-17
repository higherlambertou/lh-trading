"use client";

import { useEffect, useRef, useState } from "react";
import { api, apiErrorDetail } from "@/lib/api";
import type { OptCalc } from "@/lib/options";
import { OPT_DELTAS, OPT_MONTHS, ORDER, flatLine, toLine, RETURN_LABEL, maLevel, maxStopPts, optionRisk, pickMonthly, pct, rankPct, sideColor, sideText, signed, staleDays, stopRisk, type TrendChartData, type TrendChips, type TrendData } from "@/lib/trend";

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

export function OptionResult({ r, right, riskPct, equity }: { r: OptCalc; right: "C" | "P"; riskPct: number; equity: number | null }) {
  const leg = r.legs[0], risk = optionRisk(r.max_loss.twd, equity, riskPct), be = r.breakeven[0];
  if (!leg) return null;
  return (
    <div className="space-y-1 text-xs">
      <div className="text-[#e0e0f0]">
        {r.expiry?.slice(5, 10).replace("-", "/")} 到期（剩 {r.days.toFixed(0)} 天）{right === "P" ? "賣權" : "買權"} 履約 <span className="font-mono">{num(leg.strike)}</span>
        ，權利金 <span className="font-mono">{leg.entry}</span> 點（Δ {leg.delta == null ? "—" : Math.abs(leg.delta).toFixed(2)}）
      </div>
      <div className="text-[#e0e0f0]">
        1 口最大虧損 <span className="font-mono">{num(r.max_loss.twd)}</span> 元
        {risk?.equityPct != null && <>，占權益 <span className="font-mono">{Math.round(risk.equityPct * 100)}%</span></>}
        {risk?.lots != null && <>；單筆 {riskPct}% 風險內可買 <span className="font-mono" style={{ color: risk.lots === 0 ? "#ffc107" : undefined }}>{risk.lots} 口</span></>}
        {risk && risk.lots == null && "（權益取不到，不給口數）"}
      </div>
      {be && be.level != null && <div className="text-[#7070a0]">損益兩平 <span className="font-mono">{num(be.level)}</span>（離期貨現價 {pct(be.dist_pct)}）；每天時間價值約 {num(Math.abs(r.greeks.theta_day_twd))} 元</div>}
      {leg.spread_pct != null && <div className="text-[#7070a0]">買賣價差占中價 {(leg.spread_pct * 100).toFixed(0)}%（進出一趟的成本）</div>}
      {r.warnings.slice(0, 2).map((w) => <div key={w} className="text-[#ffc107]">{w}</div>)}
    </div>
  );
}

// 順勢那一邊改買選擇權：最大虧損＝權利金。只在按下去時查一次選擇權鏈（後端 5 秒快取），不輪詢；不下單。
export function OptionIdea({ t, equity }: { t: TrendData; equity: number | null }) {
  const [months, setMonths] = useState<number>(3);
  const [delta, setDelta] = useState<number>(0.3);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [res, setRes] = useState<{ r: OptCalc; right: "C" | "P"; riskPct: number } | null>(null);
  const right = t.side < 0 ? "P" : "C";
  const word = right === "P" ? "賣權（put）" : "買權（call）";
  const run = async () => {
    setBusy(true); setErr(null);
    try {
      const list = await api.options.series();
      const s = pickMonthly(list, months);
      if (!s) { setRes(null); setErr(`找不到剩 14 天以上的月選`); return; }
      const r = await api.options.calc({ kind: right === "P" ? "put" : "call", category: s.category, delivery_month: s.delivery_month,
        select: "delta", delta, k: 0.5, lots: 1, hold_hours: 0 });
      setRes({ r, right, riskPct: t.risk_pct ?? 1 });
    } catch (e) { setRes(null); setErr(apiErrorDetail(e)); } finally { setBusy(false); }
  };
  const sel = "bg-[#0a0a14] border border-[#1e1e3a] rounded px-1 py-0.5 text-xs";
  return (
    <div className="border-t border-[#1e1e3a] pt-3 space-y-2">
      <div className="text-xs text-[#e0e0f0]">順勢改買選擇權：偏{t.side < 0 ? "空就買進賣權（put）" : "多就買進買權（call）"}，最大虧損就是權利金</div>
      <div className="flex items-center gap-2 flex-wrap">
        <select aria-label="到期月數" value={months} onChange={(e) => setMonths(Number(e.target.value))} className={sel}>
          {OPT_MONTHS.map((m) => <option key={m} value={m}>約 {m} 個月</option>)}
        </select>
        <select aria-label="履約價位置" value={delta} onChange={(e) => setDelta(Number(e.target.value))} className={sel}>
          {OPT_DELTAS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
        <button type="button" onClick={run} disabled={busy}
          className="text-xs px-2 py-1 rounded border border-[#1e1e3a] text-[#e0e0f0] hover:border-[#7070a0] disabled:opacity-50">
          {busy ? "查詢中…" : `試算買 1 口${word}（不下單）`}
        </button>
      </div>
      {err && <div className="text-xs text-[#ff1744]">{err}</div>}
      {res && <OptionResult r={res.r} right={res.right} riskPct={res.riskPct} equity={equity} />}
      <div className="text-xs text-[#ffc107]">不是優勢：時間價值每天流失，離線檢驗買方選擇權平均略虧（發現 30）；這只是「虧損有上限」的另一種放法。</div>
    </div>
  );
}

const C_CLOSE = "#e0e0f0", C_MA200 = "#ffc107", C_MA60 = "#ba68c8", C_FLIP = "#ff7043";

// 日線走勢：收盤、200 日線、季線，加翻轉價橫線。只顯示（資料來自 /api/market/trend 的 chart 欄位）。
export function TrendChart({ chart, flip }: { chart: TrendChartData; flip?: number }) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    let disposed = false, remove = () => {};
    (async () => {
      const lc = await import("lightweight-charts");
      if (disposed || !box.current) return;
      const c = lc.createChart(box.current, {
        autoSize: true, height: 220,
        layout: { background: { type: lc.ColorType.Solid, color: "#0a0a14" }, textColor: "#7070a0", fontSize: 11 },
        grid: { vertLines: { color: "rgba(100, 100, 230, 0.14)" }, horzLines: { color: "rgba(100, 100, 230, 0.14)" } },
        rightPriceScale: { borderColor: "#1e1e3a" }, timeScale: { borderColor: "#1e1e3a" },
        handleScroll: false, handleScale: false,
      });
      const line = (color: string, width: 1 | 2, data: ReturnType<typeof toLine>, dashed = false) => {
        const s = c.addSeries(lc.LineSeries, { color, lineWidth: width, lineStyle: dashed ? 2 : 0, priceLineVisible: false, lastValueVisible: false,
          crosshairMarkerVisible: false, priceFormat: { type: "price", precision: 0, minMove: 1 } });
        s.setData(data);
      };
      line(C_MA60, 1, toLine(chart.dates, chart.ma60));
      line(C_MA200, 1, toLine(chart.dates, chart.ma200));
      if (flip != null && Number.isFinite(flip)) line(C_FLIP, 2, flatLine(chart.dates, flip), true);
      line(C_CLOSE, 2, toLine(chart.dates, chart.close));
      c.timeScale().fitContent();
      remove = () => { try { c.remove(); } catch { /* 已移除 */ } };
    })();
    return () => { disposed = true; remove(); };
  }, [chart, flip]);
  const dot = (color: string, text: string) => <span className="whitespace-nowrap"><span style={{ color }}>━</span> {text}</span>;
  return (
    <div className="space-y-1">
      <div ref={box} style={{ height: 220 }} className="w-full rounded-lg overflow-hidden" />
      <div className="flex gap-3 flex-wrap text-[10px] text-[#7070a0]">
        {dot(C_CLOSE, "日盤收盤")}{dot(C_MA200, "200 日線")}{dot(C_MA60, "季線")}{flip != null && dot(C_FLIP, "翻轉價（虛線）")}
        <span className="help">換月已串接，過去的價位是調整後的，不是當時的成交價。</span>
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

      {t.chart && t.chart.dates.length > 1 && <TrendChart chart={t.chart} flip={t.flip_price} />}
      <StopTable t={t} equity={equity} />
      {t.close != null && <OptionIdea t={t} equity={equity} />}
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
