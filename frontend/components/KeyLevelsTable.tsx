"use client";

// 高低點一覽（update.md 發現 91）：走勢圖下面的表格，勾選的列畫成圖上的線（線由 PriceChart 畫）。只顯示、不下單。
import { COLOR, SHORT, fmt, gap, gapText, position, positionText, splitLabel, type LevelsData } from "@/lib/levels";

interface Props {
  d: LevelsData | null;
  err: string | null;
  sel: string[];
  open: boolean;
  all: boolean;              // false：只列有勾的期間
  onToggle: (key: string) => void;
  onOpen: () => void;
  onAll: () => void;
  onPick?: (price: number, label: string) => void;   // 點價位：帶進下單面板的限價（只填欄位）
}

// 手機上日期與點數分兩行（窄）；高點在現價下面、低點在現價上面＝已經破了，點數標黃
function Price({ price, at, last, side, label, onPick }: { price: number; at: string; last: number | null; side: "high" | "low"; label: string;
  onPick?: (price: number, label: string) => void }) {
  const g = gap(price, last);
  const broken = g != null && (side === "high" ? g < 0 : g > 0);
  return (
    <>
      {onPick ? (
        <button type="button" onClick={() => onPick(price, label)} title={`把 ${label} ${fmt(price)} 帶進下單面板的限價（不會送單）`}
          className="font-mono text-[#e0e0f0] underline decoration-dotted decoration-[#5a5a80] underline-offset-2 hover:text-[#93c5fd]">{fmt(price)}</button>
      ) : <div className="font-mono text-[#e0e0f0]">{fmt(price)}</div>}
      <div className="text-[10px] text-[#5a5a80] whitespace-nowrap">
        <span className="block sm:inline">{at}</span>
        {g != null && <span className={`block sm:inline sm:ml-1 ${broken ? "text-[#ffc107]" : "text-[#8c8cb4]"}`}>{gapText(g)}</span>}
      </div>
    </>
  );
}

function Pos({ p }: { p: number | null }) {
  const out = p != null && (p > 1 || p < 0);
  const x = p == null ? null : Math.min(1, Math.max(0, p));
  return (
    <div className="w-12">
      <div className="relative h-1.5 rounded bg-[#1e1e3a]">
        {x != null && <div className="absolute top-[-2px] h-2.5 w-[3px] rounded-sm" style={{ left: `calc(${x * 100}% - 1.5px)`, background: out ? "#ffc107" : "#e0e0f0" }} />}
      </div>
      <div className={`text-[10px] mt-0.5 ${out ? "text-[#ffc107]" : "text-[#7070a0]"}`}>{positionText(p)}</div>
    </div>
  );
}

export default function KeyLevelsTable({ d, err, sel, open, all, onToggle, onOpen, onAll, onPick }: Props) {
  const last = d?.last ?? null;
  const rows = d ? (all ? d.rows : d.rows.filter((r) => sel.includes(r.key))) : [];
  return (
    <div className="mt-3 border-t border-[#1e1e3a] pt-2">
      <div className="flex items-center gap-3 flex-wrap">
      <button type="button" onClick={onOpen} aria-expanded={open} className="flex items-center gap-2 text-xs text-[#c0c0e0] hover:text-[#e0e0f0]">
        <span>{open ? "▾" : "▸"} 高低點一覽</span>
        {last != null && <span className="text-[11px] text-[#7070a0]">現價 <span className="font-mono">{fmt(last)}</span></span>}
      </button>
      {open && d && d.rows.length > 0 && (
        <button type="button" onClick={onAll} aria-pressed={all} className="text-[11px] text-[#4fc3f7] hover:underline">
          {all ? "只看有勾的" : `顯示全部（${d.rows.length}）`}
        </button>
      )}
      </div>
      {open && (
        <>
          <div className="mt-1 text-[10px] text-[#8c8cb4]">勾選的畫在圖上{onPick ? "；點價位帶進下單的限價" : ""}。只是位置，不是進場訊號（前日高低的突破沒有檢驗出方向）。</div>
          {err && <div className="mt-1 text-[11px] text-[#ffc107]">⚠ {err}</div>}
          {!d && !err && <div className="mt-1 text-[11px] text-[#7070a0]">載入中…</div>}
          {d && d.rows.length === 0 && <div className="mt-1 text-[11px] text-[#7070a0]">還沒有資料（期交所日行情與即時記錄都沒有）</div>}
          {d && d.rows.length > 0 && rows.length === 0 && (
            <div className="mt-1 text-[11px] text-[#7070a0]">沒有勾選的期間；按「顯示全部」挑要畫的。</div>
          )}
          {rows.length > 0 && (
            <div className="scroll-x mt-1">
              <table className="w-full max-w-2xl text-[11px] tabular-nums">
                <thead>
                  <tr className="text-[10px] text-[#5a5a80] text-left">
                    <th className="font-normal py-1 pr-1 w-6">畫</th>
                    <th className="font-normal py-1 pr-2">期間</th>
                    <th className="font-normal py-1 pr-2 text-right">高</th>
                    <th className="font-normal py-1 pr-2 text-right">低</th>
                    <th className="font-normal py-1 hidden sm:table-cell">現價位置</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((r) => {
                    const [main, sub] = splitLabel(r.label);
                    const on = sel.includes(r.key);
                    return (
                      <tr key={r.key} className="border-t border-[#1a1a30] align-top">
                        <td className="py-1 pr-1">
                          <input type="checkbox" checked={on} onChange={() => onToggle(r.key)} aria-label={`把${r.label}的高低畫在圖上`}
                            className="mt-0.5 cursor-pointer" style={{ accentColor: COLOR[r.key] }} />
                        </td>
                        <td className="py-1 pr-2">
                          <div className="flex items-center gap-1 text-[#c0c0e0] whitespace-nowrap">
                            <span className="inline-block w-2 h-0.5" style={{ background: COLOR[r.key] }} />{main}
                          </div>
                          {sub && <div className="text-[10px] text-[#5a5a80] pl-3 whitespace-nowrap">{sub}</div>}
                        </td>
                        <td className="py-1 pr-2 text-right"><Price price={r.high} at={r.high_at} last={last} side="high" label={`${SHORT[r.key] ?? r.key}高`} onPick={onPick} /></td>
                        <td className="py-1 pr-2 text-right"><Price price={r.low} at={r.low_at} last={last} side="low" label={`${SHORT[r.key] ?? r.key}低`} onPick={onPick} /></td>
                        <td className="py-1 hidden sm:table-cell"><Pos p={position(r, last)} /></td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
          <div className="help mt-1 text-[10px] text-[#505070]">
            已收完的交易日用期交所台指期日行情（當天量最大的月份，{d?.taifex_until ? `目前到 ${d.taifex_until}` : "每天 15:10 後更新"}）；
            之後的時段（今天、進行中的夜盤）用後端記錄的微台成交，兩者差幾點；後端沒開著的分鐘沒有資料，進行中時段的高低可能少算。
            夜盤一律記在開盤那一晚（週五晚上算那一週、11/30 晚上算 11 月）。高、低下面是日期與「價位減現價」的點數（已經被突破的標黃）；現價位置＝在這段高低之間的百分比（手機上不顯示）。
            圖上的線不會撐開價格軸，離現價太遠的要拖動價格軸才看得到。
          </div>
        </>
      )}
    </div>
  );
}
