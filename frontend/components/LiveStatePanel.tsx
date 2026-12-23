"use client";

import { useState, useEffect, useCallback } from "react";
import { Radio, ChevronDown, ChevronUp } from "lucide-react";
import { api, LiveState, FlowWindow } from "@/lib/api";
import IntradayCards, { CrossFlow } from "./IntradayCards";
import { compactParts } from "@/lib/intraday";

const GREEN = "#00e676";
const RED = "#ff1744";
const MUTED = "#7070a0";
const YELLOW = "#ffc107";

function Chip({ color, text }: { color: string; text: string }) {
  return (
    <span className="text-[10px] px-1.5 py-0.5 rounded border font-mono whitespace-nowrap"
      style={{ color, borderColor: `${color}40`, background: `${color}15` }}>
      {text}
    </span>
  );
}

const pct = (x: number | null) => (x == null ? "—" : `${Math.round(x * 100)}%`);

// 外盤（綠）／內盤（紅）占比條；沒有成交資料時顯示空條
function FlowRow({ label, w, up, down }: { label: string; w: FlowWindow | undefined; up: number; down: number }) {
  const share = w?.share ?? null;
  // 顏色用後端帶遲滯算好的方向（占比在門檻上下來回時不會一直閃）；舊後端沒有 dir 時退回硬門檻
  const dir = w?.dir ?? (share == null ? 0 : share >= up ? 1 : share <= down ? -1 : 0);
  const color = dir > 0 ? GREEN : dir < 0 ? RED : MUTED;
  return (
    <div className="space-y-1">
      <div className="flex items-baseline justify-between text-[11px] font-mono">
        <span className="text-[#7070a0]">{label}</span>
        <span style={{ color }}>
          {share == null ? "尚無成交" : `外盤 ${pct(share)} · 內盤 ${pct(1 - share)}`}
        </span>
      </div>
      <div className="h-1.5 rounded bg-[#0d0d14] overflow-hidden flex">
        {share != null && (
          <>
            <div style={{ width: `${share * 100}%`, background: GREEN, opacity: 0.8 }} />
            <div style={{ width: `${(1 - share) * 100}%`, background: RED, opacity: 0.8 }} />
          </>
        )}
      </div>
      <div className="text-[10px] text-[#404060] font-mono">
        {w && w.n > 0
          ? `${w.n} 筆 · 約 ${w.span_sec} 秒 · 口數外盤 ${pct(w.vol_share)}`
          : "—"}
      </div>
    </div>
  );
}

// compact：放在「交易」分頁時用——只占一欄、卡片排兩欄、免責說明縮成一行（完整說明在「市場」分頁的同一個面板）。
// 2026-12-23 起 compact 在所有寬度都預設收成一行（振幅、價差、均價、離收盤多久；lib/intraday.ts 的 compactParts），
// 外內盤、各合約占比、五檔失衡、與盤前判斷都沒有方向上的預測力（發現 13、14、36），按「展開」才看六張卡片。
export default function LiveStatePanel({ compact = false }: { compact?: boolean }) {
  const [st, setSt] = useState<LiveState | null>(null);
  const [err, setErr] = useState(false);
  const [open, setOpen] = useState(false);                     // 只在 compact 有作用：預設收成一行

  const load = useCallback(async () => {
    try {
      setSt(await api.market.live());
      setErr(false);
    } catch {
      setErr(true);
    }
  }, []);

  useEffect(() => {
    load();
    const id = setInterval(load, 3000);
    return () => clearInterval(id);
  }, [load]);

  const th = st?.thresholds ?? { flow_up: 0.6, flow_down: 0.4, big_move: 1.5, quiet: 0.6 };
  const cohColor = st?.coherence === 1 ? GREEN : st?.coherence === -1 ? RED : MUTED;
  const cohText = st?.coherence === 1 ? "協調" : st?.coherence === -1 ? "矛盾" : st?.coherence === 0 ? "中性" : "—";
  const rangeColor = st?.range_label === "大波動" ? YELLOW : st?.range_label === "正常" ? GREEN : MUTED;

  const cols = compact ? "grid grid-cols-1 sm:grid-cols-2 gap-3" : "grid grid-cols-1 md:grid-cols-3 gap-3";
  return (
    <div className={`${compact ? "" : "lg:col-span-2 "}bg-[#141420] rounded-xl border border-[#1e1e3a] p-5 space-y-4`}>
      <div className="flex items-center gap-2">
        <Radio size={14} className="text-[#00e676]" />
        <h2 className="text-xs font-semibold text-[#7070a0] uppercase tracking-widest">盤中即時</h2>
        <span className="text-[11px] text-[#7070a0] font-mono">
          {st?.prefix ?? "TMF"}
          {st?.last != null && ` · 最新 ${st.last.toLocaleString()}`}
          {st?.last_age != null && st.last_age > 30 && (
            <span className="text-[#ffc107]"> · {Math.round(st.last_age)} 秒前</span>
          )}
        </span>
        <span className="ml-auto text-[10px] text-[#404060]">
          {err ? "連線中斷，顯示舊資料" : "每 3 秒更新"}
        </span>
        {compact && (
          <button type="button" onClick={() => setOpen((o) => !o)} aria-expanded={open}
            className="flex items-center gap-0.5 text-[11px] text-[#7070a0] hover:text-[#e0e0f0]">
            {open ? "收起" : "展開"}{open ? <ChevronUp size={12} /> : <ChevronDown size={12} />}
          </button>
        )}
      </div>

      {compact && !open && (
        <div className="text-[11px] text-[#a0a0c0] font-mono flex flex-wrap gap-x-3 gap-y-0.5">
          {!st?.ready ? <span className="text-[#404060]">尚未收到行情</span>
            : compactParts(st).map((t) => <span key={t}>{t}</span>)}
          {st?.ready && st.partial && <span className="text-[#ffc107]">振幅資料自 {st.since} 起（可能少算開盤段）</span>}
        </div>
      )}
      <div className={compact && !open ? "hidden" : "space-y-4"}>
      {!st?.ready ? (
        <p className="text-[11px] text-[#404060]">尚未收到行情（券商連線並有成交後會顯示）。</p>
      ) : (
        <div className={cols}>
          <div className="bg-[#0d0d14] rounded-lg border border-[#1e1e3a] p-3 space-y-3">
            <div className="text-[10px] text-[#7070a0] uppercase tracking-widest">外/內盤（只算真實成交）</div>
            {(["20", "100", "300"] as const).map((k) => (
              <FlowRow key={k} label={`最近 ${k} 筆`} w={st.flow[k]} up={th.flow_up} down={th.flow_down} />
            ))}
            <CrossFlow st={st} />
          </div>

          <div className="bg-[#0d0d14] rounded-lg border border-[#1e1e3a] p-3 space-y-1.5">
            <div className="text-[10px] text-[#7070a0] uppercase tracking-widest">{st.in_session ? "日盤振幅" : "今日日盤振幅（已收）"}</div>
            {st.range != null ? (
              <>
                <div className="flex items-baseline gap-2">
                  <span className={`font-mono text-2xl ${st.in_session ? "" : "text-[#a0a0c0]"}`}>{st.range_ratio != null ? `${st.range_ratio.toFixed(2)}×` : `${st.range} 點`}</span>
                  {st.range_label && <Chip color={st.in_session ? rangeColor : MUTED} text={st.range_label} />}
                </div>
                <div className="text-[11px] text-[#7070a0] font-mono">
                  高 {st.high?.toLocaleString()} · 低 {st.low?.toLocaleString()} · 振幅 {st.range} 點
                </div>
                <div className="text-[11px] text-[#404060] font-mono">
                  {st.avg_range != null ? `近 20 日均 ${st.avg_range} 點` : "近 20 日均：資料不足"}
                </div>
                {st.partial && (
                  <div className="text-[11px] text-[#ffc107]">
                    資料自 {st.since} 起（重啟後重新累計，可能少算開盤段）
                  </div>
                )}
                {st.range_source === "exchange" && (
                  <div className="help text-[11px] text-[#7070a0]">
                    高低取自交易所（後端在開盤後才啟動，自己累計的不完整）
                  </div>
                )}
              </>
            ) : (
              <div className="text-[11px] text-[#404060]">
                {st.in_session ? "今日日盤尚無資料" : "非日盤時段（日盤 08:45~13:45）"}
              </div>
            )}
          </div>

          <div className="bg-[#0d0d14] rounded-lg border border-[#1e1e3a] p-3 space-y-1.5">
            <div className="text-[10px] text-[#7070a0] uppercase tracking-widest">與盤前判斷 <span className="help normal-case tracking-normal text-[#ffc107]/80">僅供參考：協調／矛盾在歷史上沒有差異（發現 14）</span></div>
            <div className="flex items-center gap-2">
              <Chip color={cohColor} text={cohText} />
              <span className="text-[11px] text-[#7070a0] font-mono">
                {st.pre.want === 1 ? "盤前偏向做多" : st.pre.want === -1 ? "盤前偏向做空" : "盤前不偏向任何方向"}
              </span>
            </div>
            <div className="text-sm text-[#e0e0f0]">{st.coherence_text}</div>
            {st.pre.hint && <div className="text-[11px] text-[#404060]">盤前建議：{st.pre.hint}</div>}
          </div>
        </div>
      )}

      {st?.ready && <IntradayCards st={st} cols={cols} />}

      {compact ? (
        <p className="help text-[10px] text-[#404060]">只顯示、不影響下單；判讀門檻尚未經過歷史驗證，僅供參考（完整說明在「市場」分頁）。</p>
      ) : (
      <p className="help text-[10px] text-[#404060] leading-relaxed">
        只顯示、不影響下單。五檔、均價、基差與時段脈絡是報價事件本來就帶的資料，同樣未驗證能不能當進出場訊號（預期振幅的歷史檢驗見 update.md 發現 28）。判讀門檻（100 筆外盤占比 ≥{Math.round(th.flow_up * 100)}% 買方主動、≤{Math.round(th.flow_down * 100)}% 賣方主動{th.flow_margin != null && `，轉向要多超過 ${+(th.flow_margin * 100).toFixed(1)} 個百分點、回到門檻內才解除，避免在門檻上下閃爍`}；
        振幅比 ≥{th.big_move}× 大波動、≤{th.quiet}× 清淡）尚未經過歷史驗證，僅供參考。
      </p>
      )}
      </div>
    </div>
  );
}
