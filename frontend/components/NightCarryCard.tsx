"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { decisionText, headline, num, shortResult, signedPts, statusText, winText, type CarryStats, type NightCarryData } from "@/lib/nightCarry";

// 〈夜盤順風單〉影子紀錄：依中長期趨勢決定今晚要不要留倉、每晚記價累積前向成績。只顯示、不下單。後端 core/night_carry.py（發現 90）。
const TONE = { hold: "#ff5252", flat: "#7070a0", none: "#7070a0" } as const;

function StatsRow({ label, s, dim = false }: { label: string; s: CarryStats; dim?: boolean }) {
  return (
    <tr className={`border-t border-[#1e1e3a] ${dim ? "text-[#7070a0]" : ""}`}>
      <td className="text-left font-sans py-1 pr-1">{label}</td>
      <td className="px-1">{s.n}</td>
      <td className="px-1">{signedPts(s.mean)}</td>
      <td className="px-1">{signedPts(s.sum)}</td>
      <td className="px-1">{winText(s.win)}</td>
      <td>{signedPts(s.worst)}</td>
    </tr>
  );
}

export function NightCarryView({ d, now }: { d: NightCarryData; now: Date }) {
  const h = headline(d.today, now), t = d.today, s = d.summary, ref = d.reference;
  const anyDone = s.every_night.n > 0;
  return (
    <div className="space-y-3">
      <div className="flex items-baseline gap-3 flex-wrap">
        <span className="text-2xl font-bold" style={{ color: TONE[h.tone] }}>{h.text}</span>
        {t && t.trend_date && <span className="text-xs text-[#7070a0]">趨勢{t.side == null ? "—" : t.side > 0 ? "偏多" : "偏空"}（{t.trend_date} 收盤）</span>}
        {t && t.status !== "skip" && <span className="text-xs text-[#7070a0]">{statusText(t)}</span>}
      </div>
      {t && t.hold === 1 && t.status === "wait_entry" && (
        <div className="text-xs text-[#e0e0f0]">照規則：日盤收盤前 13:40～13:45 買進 1 口微台，明天 08:45 開盤賣出。</div>
      )}
      <div className="text-xs text-[#ffc107]">
        系統只記錄、不會下單。趨勢條件沒有被證明（發現 89）；歷史上最差一晚約 −3,500 點（約 3.5 萬元），1 口要約 35 萬權益才承受得住。
      </div>

      <div className="space-y-1">
        <div className="text-xs text-[#e0e0f0]">前向成績（1 口微台、淨點數）{s.since && <span className="text-[10px] text-[#7070a0]">・{s.since} 起</span>}</div>
        {anyDone ? (
          <div className="scroll-x">
            <table className="w-full text-xs whitespace-nowrap">
              <thead>
                <tr className="text-[10px] text-[#7070a0] text-right">
                  <th className="text-left font-normal py-1"></th><th className="font-normal px-1">晚數</th><th className="font-normal px-1">平均</th>
                  <th className="font-normal px-1">合計</th><th className="font-normal px-1">賺的比例</th><th className="font-normal">最差</th>
                </tr>
              </thead>
              <tbody className="font-mono text-right text-[#e0e0f0]">
                <StatsRow label="規則（偏多才留倉）" s={s.rule} />
                <StatsRow label="每晚都留倉" s={s.every_night} dim />
                <StatsRow label="規則沒留倉的晚上" s={s.skipped} dim />
              </tbody>
            </table>
          </div>
        ) : (
          <div className="text-xs text-[#7070a0]">還沒有完成的晚上（每晚隔天 08:45 開盤才算完成）。</div>
        )}
        {(s.counts.missing ?? 0) > 0 && <div className="text-[10px] text-[#ffc107]">缺價 {s.counts.missing} 晚（後端那時沒開），不計入。</div>}
      </div>

      {ref && (
        <div className="text-[10px] text-[#7070a0]">
          歷史對照（{ref.period[0].slice(0, 4)}～{ref.period[1].slice(0, 4)}，換到 {num(ref.scale_pts)} 點）：
          規則每年 <span className="font-mono">{signedPts(ref.rule.pts_year)}</span> 點、夏普 <span className="font-mono">{ref.rule.sharpe.toFixed(2)}</span>、
          最大回落 <span className="font-mono">{signedPts(ref.rule.max_dd)}</span>；每晚留倉 <span className="font-mono">{signedPts(ref.every_night.pts_year)}</span>、
          <span className="font-mono">{ref.every_night.sharpe.toFixed(2)}</span>、<span className="font-mono">{signedPts(ref.every_night.max_dd)}</span>。
        </div>
      )}

      {d.recent.length > 0 && (
        <div className="scroll-x">
          <table className="w-full text-xs whitespace-nowrap">
            <thead>
              <tr className="text-[10px] text-[#7070a0] text-right">
                <th className="text-left font-normal py-1">日期</th><th className="font-normal px-1">決定</th><th className="font-normal px-1">進場</th>
                <th className="font-normal px-1">出場</th><th className="font-normal">結果</th>
              </tr>
            </thead>
            <tbody className="font-mono text-right text-[#e0e0f0]">
              {d.recent.slice(0, 10).map((r) => (
                <tr key={r.date} className="border-t border-[#1e1e3a]">
                  <td className="text-left py-1">{r.date.slice(5)}</td>
                  <td className="px-1 font-sans" style={{ color: r.hold ? TONE.hold : TONE.flat }}>{decisionText(r)}</td>
                  <td className="px-1">{num(r.entry_price)}</td>
                  <td className="px-1">{num(r.exit_price)}</td>
                  <td className="font-sans" style={{ color: r.net == null ? "#7070a0" : r.net > 0 ? "#ff5252" : "#00e676" }} title={statusText(r)}>
                    {shortResult(r)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {!d.enabled && <div className="text-xs text-[#ffc107]">後端已關閉這個紀錄（NIGHT_CARRY=false）。</div>}
    </div>
  );
}

export default function NightCarryCard() {
  const [d, setD] = useState<NightCarryData | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    let stop = false;
    const load = async () => {
      try {
        const x = await api.market.nightCarry();
        if (!stop) { setD(x); setErr(null); }
      } catch {
        if (!stop) setErr("夜盤順風單暫時抓不到（後端要重啟成新版才有這個端點）");
      }
    };
    load();
    const id = setInterval(load, 60000);           // 只讀本機資料庫
    return () => { stop = true; clearInterval(id); };
  }, []);

  return (
    <div className="lg:col-span-2 bg-[#141420] rounded-xl border border-[#1e1e3a] p-5 space-y-3">
      <div className="flex items-center gap-3 flex-wrap">
        <h2 className="text-xs font-semibold text-[#7070a0] uppercase tracking-widest">夜盤順風單（影子紀錄）</h2>
        <span className="help text-[10px] text-[#404060]">
          台指的漲幅大多發生在收盤到隔天開盤之間（發現 72）。規則：每個交易日 13:35 看前一天收盤的中長期趨勢，偏多就留倉過夜；進場價＝微台日盤收盤、出場價＝下一個日盤 08:45 開盤，扣來回 4 點。每晚都記價，所以能和「每晚都留倉」比；結算日不記；後端沒開時記缺價、不拿別的價格湊。
        </span>
      </div>
      {err && <div className="text-xs text-[#ff1744]">{err}</div>}
      {d && <NightCarryView d={d} now={new Date()} />}
      {!d && !err && <div className="text-xs text-[#7070a0]">讀取中…</div>}
    </div>
  );
}
