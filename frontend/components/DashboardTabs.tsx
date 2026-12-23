"use client";

import { useEffect, useState } from "react";
import PositionPanel from "./PositionPanel";
import StrategyPanel from "./StrategyPanel";
import EntryLabelCard from "./EntryLabelCard";
import OrderPanel from "./OrderPanel";
import TradesPanel from "./TradesPanel";
import MarketStrip from "./MarketStrip";
import MarketStatePanel from "./MarketStatePanel";
import LiveStatePanel from "./LiveStatePanel";
import IndicatorReplayPanel from "./IndicatorReplayPanel";
import BacktestPanel from "./BacktestPanel";
import OptionCalcPanel from "./OptionCalcPanel";
import PremarketPanel from "./PremarketPanel";
import IntelPanel from "./IntelPanel";
import PriceChart from "./PriceChart";
import TrendCard from "./TrendCard";
import NightCarryCard from "./NightCarryCard";
import Folded from "./Folded";
import SystemHealthPanel from "./SystemHealthPanel";
import HelpToggle from "./HelpToggle";
import { isSimMode } from "@/lib/api";

type Tab = "trade" | "market" | "intel" | "analysis";

const TABS: { id: Tab; label: string; hint: string }[] = [
  { id: "trade", label: "交易", hint: "部位、策略、盤中即時、委託、成交" },
  { id: "market", label: "市場", hint: "中長期趨勢、盤前判斷、盤中買賣力道、盤前跨市場快照" },
  { id: "intel", label: "資訊", hint: "事件倒數、全球市場、籌碼、新聞（唯讀自 lh-intel，只顯示、不影響交易）" },
  { id: "analysis", label: "分析", hint: "系統健康、市場指標回放、策略回測、選擇權試算（只試算，不影響交易）" },
];

const isTab = (x: string): x is Tab => TABS.some((t) => t.id === x);
const GRID = "grid grid-cols-1 lg:grid-cols-2 gap-4";
export const WIDE_QUERY = "(min-width: 1280px)";

/** 寬螢幕（≥1280px）：走勢圖與下單面板並排。用 JS 判斷而不是 CSS 隱藏兩份：下單面板只能掛一個（表單、確認狀態、輪詢都不能有兩份）。
 *  分頁內容要等讀到網址才掛載（伺服器端不渲染），所以初值直接讀 matchMedia，不會先掛在下面再搬上來。 */
function useWide(): boolean {
  const [wide, setWide] = useState(() => typeof window !== "undefined" && typeof window.matchMedia === "function" && window.matchMedia(WIDE_QUERY).matches);
  useEffect(() => {
    if (typeof window.matchMedia !== "function") return;
    const m = window.matchMedia(WIDE_QUERY);
    const f = () => setWide(m.matches);
    f();
    m.addEventListener("change", f);
    return () => m.removeEventListener("change", f);
  }, []);
  return wide;
}

/**
 * 四個分頁，用網址的 # 記住在哪一頁（可加書籤；切換正式盤／模擬盤會 reload，也會留在同一頁）。
 *
 * 掛載策略（為什麼不是三頁都直接掛著）：
 *  - 交易：永遠掛著，只用 CSS 隱藏。委託面板有表單輸入與「3 秒內再點一次」的確認狀態，切分頁不能把它洗掉。
 *    〈盤中即時〉也放在這裡（compact 版），所以它在別的分頁時仍每 3 秒輪詢一次；後端是純記憶體讀取，不碰券商。
 *  - 資訊：只在目前這一頁時掛載（每 30 秒讀一次本機資料庫，看不到時沒必要讀）。
 *  - 市場：只在目前這一頁時掛載。兩個面板各自在輪詢（3 秒／15 秒），看不到時沒必要打後端。〈盤中即時〉在這裡是完整版。
 *  - 分析：第一次點進去才掛載，之後保留（隱藏）。回放載入時會讓後端算一次排列檢定，
 *    沒在看就不該算；而且這幾個面板不輪詢，保留下來可以留住你填的參數與結果。
 */
export default function DashboardTabs() {
  const [tab, setTab] = useState<Tab | null>(null);          // null＝還沒讀到網址；先不掛載，避免先掛錯的分頁再切換
  const [analysisOpened, setAnalysisOpened] = useState(false);
  const wide = useWide();

  useEffect(() => {
    const read = () => {
      const h = window.location.hash.slice(1);
      setTab(isTab(h) ? h : "trade");
    };
    read();
    window.addEventListener("hashchange", read);
    return () => window.removeEventListener("hashchange", read);
  }, []);

  useEffect(() => {
    if (tab === "analysis") setAnalysisOpened(true);
  }, [tab]);

  return (
    <>
      <nav role="tablist" aria-label="儀表板分頁" className="px-4 max-w-[1400px] mx-auto flex gap-1 border-b border-[#1e1e3a]">
        {TABS.map((t) => (
          <a
            key={t.id}
            href={`#${t.id}`}
            role="tab"
            aria-selected={tab === t.id}
            title={t.hint}
            className={`px-4 py-2 text-sm -mb-px border-b-2 transition-colors ${
              tab === t.id
                ? "border-[#3b82f6] text-[#e0e0f0] font-semibold"
                : "border-transparent text-[#7070a0] hover:text-[#e0e0f0]"
            }`}
          >{t.label}</a>
        ))}
        <HelpToggle />
      </nav>

      <main className="p-4 max-w-[1400px] mx-auto">
        {tab && (
          <>
            <div className={tab === "trade" ? "space-y-4" : "hidden"}>
              <MarketStrip />
              {/* ≥1280px：走勢圖左、下單面板右（看價格與下單不用上下捲）；較窄維持原本順序（部位、委託、下單在圖下面） */}
              <div className={wide ? "grid grid-cols-[minmax(0,1fr)_440px] gap-4 items-start" : ""}>
                <PriceChart active={tab === "trade"} />
                {wide && <OrderPanel />}
              </div>
              {/* 手動交易的動線：部位＋停損監控／委託在最上面、下單面板緊接著（旁邊是盤中即時，手機預設收起）、研究用的放最後 */}
              {/* items-start：兩欄各自照內容高度，空手時右邊的委託卡不會被撐成一大塊空白 */}
              <div className={`${GRID} lg:items-start`}>
                <PositionPanel />
                <TradesPanel />
                {!wide && <OrderPanel />}
                <LiveStatePanel compact />
                <Folded id="strategy" title="自動策略" defaultOpen={isSimMode()} keepMounted
                  why="7 個策略、154 組參數的回測扣掉成本後都沒有找到優勢（update.md 發現 22、23），正式盤預設收起；收起不會停止任何正在跑的策略。">
                  <StrategyPanel />
                </Folded>
                <EntryLabelCard />
              </div>
            </div>

            {tab === "market" && (
              <div className={GRID}>
                <TrendCard />
                <NightCarryCard />
                <MarketStatePanel />
                <LiveStatePanel />
                <PremarketPanel />
              </div>
            )}

            {tab === "intel" && (
              <div className={GRID}>
                <IntelPanel />
              </div>
            )}

            {(tab === "analysis" || analysisOpened) && (
              <div className={tab === "analysis" ? GRID : "hidden"}>
                <SystemHealthPanel />
                <Folded id="replay" title="市場指標回放（歷史）"
                  why="Hurst＋IV＋買賣力道的組合在歷史上沒有顯著差異（update.md 發現 14），沒有做即時版；展開後後端會算一次排列檢定。">
                  <IndicatorReplayPanel />
                </Folded>
                <BacktestPanel />
                <OptionCalcPanel />
              </div>
            )}
          </>
        )}
      </main>
    </>
  );
}
