"use client";

import { useEffect, useRef, useState } from "react";
import { ArrowUp, ArrowDown } from "lucide-react";
import { api, apiErrorDetail, isSimMode, notifyOrderPlaced } from "@/lib/api";
import { CLOSE_REQUEST_EVENT, checkClose, type CloseRequest } from "@/lib/closeOrder";
import { FILL_PRICE_EVENT, type FillPrice } from "@/lib/fillPrice";
import { orderErrorText } from "@/lib/orderResult";
import { posLimit } from "@/lib/staleness";
import { defaultSeriesKey, parseSeriesKey, seriesKey, seriesShort, type OptionSeries } from "@/lib/optionSeries";
import OrderResult, { type OrderOutcome } from "./OrderResult";
import PrecheckCard from "./PrecheckCard";
import SizeHint from "./SizeHint";
import StopSuggestCard from "./StopSuggestCard";
import TodayHint from "./TodayHint";

type Action = "Buy" | "Sell";
type PriceType = "MKT" | "LMT";
type Contract = "TMF" | "MXF" | "TXF";
type Mode = "future" | "option";
type Right = "C" | "P";

const CONTRACT_OPTIONS: { value: Contract; label: string; sub: string }[] = [
  { value: "TMF", label: "微台 TMFR1", sub: "10元/點" },
  { value: "MXF", label: "小台 MXFR1", sub: "50元/點" },
  { value: "TXF", label: "大台 TXFR1", sub: "200元/點" },
];

// 期交所「當日沖銷保證金減半」只給小台、大台的日盤（微台不適用）；規則與下單檢查在後端 core/daytrade.py
const DAYTRADE_CONTRACTS: Contract[] = ["MXF", "TXF"];


// 依大盤現價判斷某履約價是價內/價平/價外。atm = 最接近現價的履約價。
function moneyness(strike: number, right: Right, spot: number, atm: number): string {
  if (strike === atm) return "價平";
  if (right === "C") return strike < spot ? "價內" : "價外";
  return strike > spot ? "價內" : "價外"; // Put
}

const VERIFY_TIMEOUT_MS = 4000;

// 平倉單真正送出前，用最新的持倉、監控、委託再看一次（讀後端快取，不向券商查詢）。回傳不能送的原因；null＝可以送。
// 查太久就放棄：不能讓一張單在使用者以為沒事之後才晚到送出。
async function verifyClose(req: CloseRequest, quantity: number): Promise<string | null> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  const timeout = new Promise<never>((_, reject) => { timer = setTimeout(() => reject(new Error("timeout")), VERIFY_TIMEOUT_MS); });
  try {
    const [positions, meta, quotes, watches, trades] = await Promise.race([
      Promise.all([api.position.list(), api.position.meta(), api.quote.last(), api.order.watches(), api.order.trades()]),
      timeout,
    ]);
    return checkClose(req, quantity, {
      positions, watches, trades, quoteCodes: Object.keys(quotes),
      positionsAgeSec: meta.positions_age_sec,
      ageLimitSec: posLimit({ positions_every: meta.positions_every, margin_every: meta.margin_every }),
    });
  } catch {
    return "無法確認目前的持倉。要自己下單請重新選方向。";
  } finally {
    clearTimeout(timer);
  }
}

export default function OrderPanel() {
  const [mode, setMode] = useState<Mode>("future");

  // 共用。方向預設不選：空手一進頁面不會出現「確認買多 1 口（市價）」的亮綠色按鈕，要先按買多或賣空才能送單（2026-11-12）。
  const [action, setAction] = useState<Action | null>(null);
  const [quantity, setQuantity] = useState(1);
  const [orderType, setOrderType] = useState("IOC");
  const [limitPrice, setLimitPrice] = useState("");
  const [stopLoss, setStopLoss] = useState("");
  const [takeProfit, setTakeProfit] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<OrderOutcome | null>(null);
  // 正式盤兩段式確認：第一次點擊只「武裝」按鈕，3 秒內再點一次才真的送單。記的是武裝當下的委託內容，內容一變就不算數
  const [armedFor, setArmedFor] = useState<string | null>(null);
  const armTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  // 期貨專用
  const [contract, setContract] = useState<Contract>("TMF");
  const [priceType, setPriceType] = useState<PriceType>("MKT");
  const [futPrice, setFutPrice] = useState<number | null>(null);
  const [dayTrade, setDayTrade] = useState(false); // 當沖（倉別 DayTrade）：日盤保證金減半，只有小台／大台

  // 選擇權專用
  const [right, setRight] = useState<Right>("C");
  const [series, setSeries] = useState<OptionSeries[]>([]);       // 月選＋週選（發現 70）
  const [seriesSel, setSeriesSel] = useState("");                  // 「類別｜到期月」，例：TXY|202610
  const { category: optCategory, deliveryMonth } = parseSeriesKey(seriesSel);
  const [strikes, setStrikes] = useState<number[]>([]);
  const [strike, setStrike] = useState<number | "">("");
  const [exitBuffer, setExitBuffer] = useState("3");
  const [optLoading, setOptLoading] = useState(false);
  const [optErr, setOptErr] = useState("");
  const [optQuote, setOptQuote] = useState<{
    close: number;
    bid: number;
    ask: number;
    vol: number;
  } | null>(null);
  const [underlying, setUnderlying] = useState<number | null>(null); // 大盤現價（判斷價內外用）

  // 選擇權「帶入限價」帶進來的價格只對當時那個方向與那一檔有效：記下是為誰帶的，換了就清掉（自己打的價格不動）
  const [autoFill, setAutoFill] = useState<string | null>(null);
  // 平倉模式（持倉列的「平倉」鈕帶進來的）
  const [closing, setClosing] = useState<CloseRequest | null>(null);
  // 高低點一覽點進來的價位（發現 91）：只用來在限價欄下面標「帶入的是哪個價位」
  const [filledFrom, setFilledFrom] = useState<FillPrice | null>(null);
  const rootRef = useRef<HTMLDivElement>(null);

  const fillKey = `${action}|${seriesSel}|${strike}|${right}`;
  const staleFill = mode === "option" && autoFill !== null && autoFill !== fillKey;
  const limit = staleFill ? "" : limitPrice;
  useEffect(() => {
    if (staleFill) { setLimitPrice(""); setAutoFill(null); }
  }, [staleFill]);

  // 只有畫面上的合約與方向還是帶入的那樣，才算平倉單（看到什麼就送什麼）
  const closingNow = mode === "future" && closing && closing.contract === contract && closing.action === action ? closing : null;

  // 會跟著委託送出去的內容。確認中任何一項變了就要重按第一下；內容沒變時連點兩下照樣送出
  const orderSig = JSON.stringify([mode, action, contract, quantity, priceType, orderType, limit, stopLoss, takeProfit,
    dayTrade, right, seriesSel, strike, exitBuffer, closingNow?.code ?? ""]);
  const armed = armedFor !== null && armedFor === orderSig;
  const disarm = () => {
    setArmedFor(null);
    if (armTimer.current) clearTimeout(armTimer.current);
  };
  useEffect(() => {
    if (armedFor !== null && armedFor !== orderSig) disarm();        // 改回原值也不能沿用先前那一下
  }, [armedFor, orderSig]);

  // 持倉列按了「平倉」：帶入反向、同口數的市價單並捲到面板。不送單。
  useEffect(() => {
    const onClose = (ev: Event) => {
      const req = (ev as CustomEvent<CloseRequest>).detail;
      setMode("future");
      setContract(req.contract);
      setAction(req.action);
      setQuantity(req.quantity);
      setPriceType("MKT");
      setOrderType("IOC");
      setLimitPrice("");
      setAutoFill(null);
      setStopLoss("");          // 平倉單不能帶停損停利：會替一張出場單另外建立監控
      setTakeProfit("");
      setDayTrade(false);
      setResult(null);
      setClosing(req);
      setArmedFor(null);
      rootRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
    };
    window.addEventListener(CLOSE_REQUEST_EVENT, onClose);
    return () => window.removeEventListener(CLOSE_REQUEST_EVENT, onClose);
  }, []);

  // 高低點一覽點了價位：只帶進限價（ROD），方向與口數不動、不送單；選擇權模式切回期貨（三個期貨合約同一個指數，價位通用）
  useEffect(() => {
    const onFill = (ev: Event) => {
      const req = (ev as CustomEvent<FillPrice>).detail;
      if (!req || !(req.price > 0)) return;
      setMode("future");
      setPriceType("LMT");
      setOrderType("ROD");
      setLimitPrice(String(req.price));
      setAutoFill(null);
      setFilledFrom(req);
      setResult(null);
      rootRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
    };
    window.addEventListener(FILL_PRICE_EVENT, onFill);
    return () => window.removeEventListener(FILL_PRICE_EVENT, onFill);
  }, []);

  // 離開平倉模式：方向一併清掉，免得帶入的反向單被當成新倉送出去
  const leaveClose = () => {
    if (!closing) return;
    setClosing(null);
    setAction(null);
    setQuantity(1);
  };

  // 切到選擇權 → 載入到期序列（月選＋週三／週五週選，發現 70）；預設最近的月選；委託類型預設 ROD（選擇權多為掛單等成交）
  useEffect(() => {
    if (mode !== "option") return;
    setOrderType("ROD");
    if (series.length) return;
    setOptLoading(true);
    setOptErr("");
    api.order
      .optionSeries()
      .then((xs) => {
        setSeries(xs);
        if (xs.length) setSeriesSel((cur) => cur || defaultSeriesKey(xs));
      })
      .catch((e) => setOptErr(e instanceof Error ? e.message : String(e)))
      .finally(() => setOptLoading(false));
  }, [mode, series.length]);

  // 月份 / 買賣權變動 → 載入履約價，預設挑中間（接近價平）
  useEffect(() => {
    if (mode !== "option" || !deliveryMonth) return;
    setOptLoading(true);
    setOptErr("");
    api.order
      .optionStrikes(deliveryMonth, right, optCategory)
      .then((xs) => {
        setStrikes(xs);
        setStrike(xs.length ? xs[Math.floor(xs.length / 2)] : "");
      })
      .catch((e) => setOptErr(e instanceof Error ? e.message : String(e)))
      .finally(() => setOptLoading(false));
  }, [mode, deliveryMonth, optCategory, right]);

  // 選擇權模式：抓大盤現價（讀期貨推播快取，免查詢）判斷價內/價平/價外
  useEffect(() => {
    if (mode !== "option") {
      setUnderlying(null);
      return;
    }
    let alive = true;
    const fetchU = () => {
      api.quote
        .last()
        .then((m) => {
          if (!alive) return;
          // 三檔期貨的價格都等於大盤點數，取任一檔即可
          const hit = Object.entries(m).find(([code]) =>
            ["TXF", "MXF", "TMF"].some((p) => code.startsWith(p)),
          );
          setUnderlying(hit ? hit[1] : null);
        })
        .catch(() => {
          if (alive) setUnderlying(null);
        });
    };
    fetchU();
    const t = setInterval(fetchU, 5000);
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, [mode]);

  // 選好合約 → 顯示參考現價，每 5 秒刷新（選擇權不需每秒，省行情查詢額度）
  useEffect(() => {
    if (mode !== "option" || !deliveryMonth || strike === "") {
      setOptQuote(null);
      return;
    }
    let alive = true;
    const fetchQ = () => {
      api.order
        .optionQuote(deliveryMonth, Number(strike), right, optCategory)
        .then((q) => {
          if (alive) setOptQuote({ close: q.close, bid: q.bid, ask: q.ask, vol: q.total_volume });
        })
        .catch(() => {
          if (alive) setOptQuote(null);
        });
    };
    fetchQ();
    const t = setInterval(fetchQ, 5000);
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, [mode, deliveryMonth, optCategory, strike, right]);

  // 期貨現價：讀後端推播快取（不對永豐發查詢），每 2 秒刷新
  useEffect(() => {
    if (mode !== "future") {
      setFutPrice(null);
      return;
    }
    let alive = true;
    const fetchP = () => {
      api.quote
        .last()
        .then((m) => {
          if (!alive) return;
          const hit = Object.entries(m).find(([code]) => code.startsWith(contract));
          setFutPrice(hit ? hit[1] : null);
        })
        .catch(() => {
          if (alive) setFutPrice(null);
        });
    };
    fetchP();
    const t = setInterval(fetchP, 2000);
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, [mode, contract]);

  // 正式盤需要二次確認；模擬盤直接放行。回傳 true = 已武裝待確認（不送單）。
  const needsArm = (): boolean => {
    if (isSimMode() || armed) {
      disarm();
      return false;
    }
    setArmedFor(orderSig);
    armTimer.current = setTimeout(() => setArmedFor(null), 3000);
    return true;
  };

  // 微台不適用當沖：換到微台、或切到選擇權時，即使 dayTrade 還是 true 也不送當沖
  const dayTradeOn = mode === "future" && dayTrade && DAYTRADE_CONTRACTS.includes(contract);

  const nowText = () => new Date().toLocaleTimeString("zh-TW", { hour12: false });
  const errorOutcome = (e: unknown, what: string, sentAt: string): OrderOutcome =>
    ({ kind: "error", what, sentAt, text: orderErrorText(e instanceof Error ? e.message : String(e), apiErrorDetail(e)) });

  const submitFuture = async () => {
    if (!action) return;
    if (needsArm()) return;
    const close = closingNow;
    const what = futureWhat;
    setBusy(true);
    setResult(null);
    try {
      if (close) {
        const why = await verifyClose(close, quantity);
        if (why) {
          setResult({ kind: "blocked", text: why });
          return;
        }
      }
      const sentAt = nowText();
      try {
        const res = await api.order.place({
          action,
          quantity,
          price: priceType === "LMT" ? Number(limit) : undefined,
          price_type: priceType,
          order_type: orderType as "ROD" | "IOC" | "FOK",
          octype: dayTradeOn ? "DayTrade" : "Auto",
          contract,
          stop_loss_pts: !close && stopLoss ? Number(stopLoss) : undefined,
          take_profit_pts: !close && takeProfit ? Number(takeProfit) : undefined,
        });
        setResult({ kind: "sent", tradeId: res.trade_id, what, sentAt, watchId: res.watch_id });
        notifyOrderPlaced();
      } catch (e: unknown) {
        setResult(errorOutcome(e, what, sentAt));
      }
    } finally {
      setBusy(false);
      // 平倉單不論結果如何都退出：表單停在反向單上，再點兩下就是開新倉
      if (close) {
        setClosing(null);
        setAction(null);
        setQuantity(1);
      }
    }
  };

  const submitOption = async () => {
    if (!action || !deliveryMonth || strike === "" || !limit) return;
    if (needsArm()) return;
    const what = optionWhat;
    const sentAt = nowText();
    setBusy(true);
    setResult(null);
    try {
      const res = await api.order.placeOption({
        delivery_month: deliveryMonth,
        category: optCategory,                 // 週選是另外的類別（TX1／TXY…），不帶就會被當成月選（發現 70）
        strike: Number(strike),
        option_right: right,
        action,
        quantity,
        price: Number(limit),
        order_type: orderType as "ROD" | "IOC" | "FOK",
        stop_loss_pts: stopLoss ? Number(stopLoss) : undefined,
        take_profit_pts: takeProfit ? Number(takeProfit) : undefined,
        exit_buffer_pts: exitBuffer ? Number(exitBuffer) : undefined,
      });
      setResult({ kind: "sent", tradeId: res.trade_id, what: `${what}（送出價 ${res.limit_price}）`, sentAt, watchId: res.watch_id });
      notifyOrderPlaced();
    } catch (e: unknown) {
      setResult(errorOutcome(e, what, sentAt));
    } finally {
      setBusy(false);
    }
  };

  const isBuy = action === "Buy";
  const noSide = action == null;
  const isOption = mode === "option";
  const priceText = priceType === "LMT" ? ` @ ${limit}` : "（市價）";
  const dayText = dayTradeOn ? "【當沖】" : "";
  const closeVerb = isBuy ? "買進" : "賣出";
  // 確認中的按鈕與送出後的結果都寫這一句：方向、口數、商品、價格
  const futureWhat = `${closingNow ? `平倉：${closeVerb}` : isBuy ? "買多" : "賣空"} ${quantity} 口 ${contract}${priceText}${dayText}`;
  const optionWhat = `${isBuy ? "買進" : "賣出"} ${seriesShort(series, seriesSel)} ${strike}${right} ${quantity}口 @ ${limit || "?"}`;
  const confirmText = isOption
    ? `確認${optionWhat}`
    : closingNow
    ? `確認平倉：${closeVerb} ${quantity} 口 ${contract}${priceText}${dayText}`
    : `確認${isBuy ? "買多" : "賣空"} ${quantity} 口${priceText}${dayText}`;
  // 平倉口數不能超過持倉，多的會變成反向開倉
  const closeQtyBad = closingNow != null && !(Number.isInteger(quantity) && quantity >= 1 && quantity <= closingNow.quantity);
  // 最接近大盤現價的履約價 = 價平
  const atmStrike =
    underlying != null && strikes.length
      ? strikes.reduce((a, b) =>
          Math.abs(b - underlying) < Math.abs(a - underlying) ? b : a,
        )
      : null;
  const inputCls =
    "w-full bg-[#0d0d14] border border-[#1e1e3a] rounded px-3 py-2 text-sm text-[#e0e0f0] focus:outline-none focus:border-[#3b82f6]";
  const monoCls =
    "w-full bg-[#0d0d14] border border-[#1e1e3a] rounded px-3 py-2 font-mono text-sm text-[#e0e0f0] focus:outline-none focus:border-[#3b82f6]";

  return (
    <div ref={rootRef} className="bg-[#141420] rounded-xl border border-[#1e1e3a] p-5 scroll-mt-2">
      <h2 className="text-xs font-semibold text-[#7070a0] uppercase tracking-widest mb-4">
        手動下單
      </h2>

      {closingNow && (
        <div role="status" className="mb-4 rounded-lg border border-[#3b82f6]/40 bg-[#3b82f6]/10 px-3 py-2 text-xs leading-relaxed text-[#93c5fd]">
          <div className="flex items-start gap-3">
            <div className="flex-1">
              <div className="font-semibold">平倉：{closingNow.code} {closingNow.held === "Buy" ? "多" : "空"} {closingNow.quantity} 口</div>
              <div>已帶入反向單，按下面的送出鈕才會下單。{DAYTRADE_CONTRACTS.includes(closingNow.contract) ? "開倉時勾了當沖，這裡也要勾。" : ""}</div>
            </div>
            <button type="button" onClick={leaveClose} className="shrink-0 rounded border border-[#3b82f6]/40 px-2 py-1.5 hover:bg-[#3b82f6]/20">
              取消平倉
            </button>
          </div>
          {closeQtyBad && <div className="mt-1 text-[#ffc107]">口數要在 1 到 {closingNow.quantity} 之間，超過會多開反向部位。</div>}
        </div>
      )}

      {/* 期貨 / 選擇權 模式切換 */}
      <div className="flex gap-2 mb-4">
        {(["future", "option"] as Mode[]).map((m) => {
          const active = mode === m;
          return (
            <button
              key={m}
              onClick={() => {
                if (m !== mode) leaveClose();
                setMode(m);
                setResult(null);
                // 切換時把限價清掉，避免把期貨點數誤當權利金送出
                setLimitPrice("");
                setAutoFill(null);
                if (m === "future") setOrderType("IOC");
              }}
              className="flex-1 py-2 rounded-lg border text-xs font-semibold transition-colors"
              style={{
                borderColor: active ? "#a855f780" : "#1e1e3a",
                backgroundColor: active ? "#a855f718" : "transparent",
                color: active ? "#d8b4fe" : "#404060",
              }}
            >
              {m === "future" ? "期貨" : "選擇權"}
            </button>
          );
        })}
      </div>

      {/* ── 期貨：合約選擇 ── */}
      {!isOption && (
        <div className="flex gap-2 mb-4">
          {CONTRACT_OPTIONS.map((c) => {
            const active = contract === c.value;
            return (
              <button
                key={c.value}
                onClick={() => {
                  if (closing && c.value !== closing.contract) leaveClose();
                  setContract(c.value);
                  if (!DAYTRADE_CONTRACTS.includes(c.value)) setDayTrade(false); // 微台沒有當沖優惠，不帶著勾選過去
                }}
                className="flex-1 flex flex-col items-center py-2 rounded-lg border text-xs transition-colors"
                style={{
                  borderColor: active ? "#3b82f680" : "#1e1e3a",
                  backgroundColor: active ? "#3b82f618" : "transparent",
                  color: active ? "#93c5fd" : "#404060",
                }}
              >
                <span className="font-semibold">{c.value}</span>
                <span className="text-[10px] opacity-70">{c.sub}</span>
              </button>
            );
          })}
        </div>
      )}

      {/* 期貨現價（每 2 秒，讀快取不發查詢） */}
      {!isOption && (
        <div className="flex items-center gap-3 text-xs bg-[#0d0d14] border border-[#1e1e3a] rounded px-3 py-2 mb-4">
          <span className="text-[#7070a0]">{contract} 現價</span>
          <span className="font-mono text-[#ffc107]">
            {futPrice != null ? futPrice.toLocaleString() : "—"}
          </span>
          <button
            type="button"
            onClick={() => {
              if (futPrice == null) return;
              setPriceType("LMT");
              setOrderType("ROD");
              setLimitPrice(String(futPrice));
              setAutoFill(null);
            }}
            disabled={futPrice == null}
            className="ml-auto px-2 py-1 rounded border border-[#3b82f660] text-[#93c5fd] hover:bg-[#3b82f618] disabled:opacity-40"
          >
            帶入限價
          </button>
        </div>
      )}

      {/* 當沖：期交所保證金減半只給小台、大台的日盤 */}
      {!isOption && DAYTRADE_CONTRACTS.includes(contract) && (
        <div className="mb-4 text-xs bg-[#0d0d14] border border-[#1e1e3a] rounded px-3 py-2">
          <label className="flex items-center gap-2 text-[#e0e0f0] cursor-pointer">
            <input
              type="checkbox"
              checked={dayTrade}
              onChange={(e) => setDayTrade(e.target.checked)}
            />
            當沖（日盤保證金減半）
          </label>
          {dayTrade && (
            <p className="mt-1.5 text-[11px] leading-relaxed text-[#ffb74d]">
              只限日盤 08:45–13:45；開倉和平倉都要勾（停損停利監控會自動用當沖平倉）；收盤前約 15
              分鐘須沖掉，否則期貨商強制沖銷；需已向永豐申請當沖資格。
            </p>
          )}
        </div>
      )}
      {!isOption && !DAYTRADE_CONTRACTS.includes(contract) && (
        <p className="mb-4 text-[10px] text-[#404060]">
          微台沒有當沖保證金減半（期交所只給小台、大台的日盤）
        </p>
      )}

      {/* ── 選擇權：買權/賣權 + 月份 + 履約價 ── */}
      {isOption && (
        <div className="mb-4 space-y-3">
          <div className="flex gap-2">
            {(["C", "P"] as Right[]).map((r) => {
              const active = right === r;
              const color = r === "C" ? "#00e676" : "#ff1744";
              return (
                <button
                  key={r}
                  onClick={() => setRight(r)}
                  className="flex-1 py-2 rounded-lg border text-xs font-semibold transition-colors"
                  style={{
                    borderColor: active ? `${color}60` : "#1e1e3a",
                    backgroundColor: active ? `${color}18` : "transparent",
                    color: active ? color : "#404060",
                  }}
                >
                  {r === "C" ? "買權 Call" : "賣權 Put"}
                </button>
              );
            })}
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="text-[11px] text-[#7070a0] block mb-1">到期日（月選／週選）</label>
              <select
                value={seriesSel}
                onChange={(e) => setSeriesSel(e.target.value)}
                disabled={optLoading || !series.length}
                className={inputCls}
              >
                {!series.length && <option value="">載入中…</option>}
                {series.map((s) => (
                  <option key={seriesKey(s)} value={seriesKey(s)}>
                    {s.label}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="text-[11px] text-[#7070a0] block mb-1">履約價</label>
              <select
                value={strike === "" ? "" : String(strike)}
                onChange={(e) => setStrike(e.target.value ? Number(e.target.value) : "")}
                disabled={optLoading || !strikes.length}
                className={monoCls}
              >
                {!strikes.length && <option value="">—</option>}
                {strikes.map((s) => {
                  const tag =
                    underlying != null && atmStrike != null
                      ? moneyness(s, right, underlying, atmStrike)
                      : "";
                  return (
                    <option key={s} value={s}>
                      {s}
                      {tag ? `　${tag}` : ""}
                    </option>
                  );
                })}
              </select>
            </div>
          </div>

          {/* 大盤基準 + 所選履約價價內外 */}
          {strike !== "" && (
            <div className="flex items-center gap-3 text-xs text-[#7070a0]">
              <span>
                大盤<span className="font-mono text-[#e0e0f0] ml-1">{underlying ?? "—"}</span>
              </span>
              {underlying != null && atmStrike != null && (
                <span className="text-[#a855f7]">
                  此履約價：{moneyness(Number(strike), right, underlying, atmStrike)}
                </span>
              )}
            </div>
          )}

          {/* 參考現價（每 5 秒刷新） */}
          {strike !== "" && (
            <div className="flex items-center gap-3 text-xs bg-[#0d0d14] border border-[#1e1e3a] rounded px-3 py-2">
              <span className="text-[#7070a0]">現價</span>
              <span className="font-mono text-[#ffc107]">{optQuote?.close || "—"}</span>
              <span className="text-[#7070a0]">
                買<span className="font-mono text-[#00e676] ml-1">{optQuote?.bid || "—"}</span>
              </span>
              <span className="text-[#7070a0]">
                賣<span className="font-mono text-[#ff1744] ml-1">{optQuote?.ask || "—"}</span>
              </span>
              <button
                type="button"
                onClick={() => {
                  // 買進帶賣價、賣出帶買價：沒選方向就不知道該帶哪一邊
                  if (!optQuote || !action) return;
                  const v =
                    action === "Buy"
                      ? optQuote.ask || optQuote.close
                      : optQuote.bid || optQuote.close;
                  if (v) { setLimitPrice(String(v)); setAutoFill(fillKey); }
                }}
                disabled={!optQuote || noSide}
                className="ml-auto px-2 py-1 rounded border border-[#3b82f660] text-[#93c5fd] hover:bg-[#3b82f618] disabled:opacity-40"
              >
                {noSide ? "先選買賣" : "帶入限價"}
              </button>
            </div>
          )}
        </div>
      )}

      {/* 買 / 賣 */}
      <div className="flex gap-2 mb-4">
        {(["Buy", "Sell"] as Action[]).map((a) => {
          const active = action === a;
          const color = a === "Buy" ? "#00e676" : "#ff1744";
          const label = isOption
            ? a === "Buy"
              ? "買進（買方）"
              : "賣出（賣方）"
            : a === "Buy"
            ? "買多"
            : "賣空";
          return (
            <button
              key={a}
              onClick={() => {
                if (closing && a !== closing.action) { setClosing(null); setQuantity(1); }
                setAction(a);
              }}
              aria-pressed={active}
              className="flex-1 flex items-center justify-center gap-1.5 py-2.5 rounded-lg text-sm font-semibold border transition-colors"
              style={{
                borderColor: active ? `${color}60` : "#1e1e3a",
                backgroundColor: active ? `${color}18` : "transparent",
                color: active ? color : "#404060",
              }}
            >
              {a === "Buy" ? <ArrowUp size={14} /> : <ArrowDown size={14} />}
              {label}
            </button>
          );
        })}
      </div>

      {/* 欄位 */}
      <div className="grid grid-cols-2 gap-3 mb-4">
        <div>
          <label className="text-[11px] text-[#7070a0] block mb-1">口數</label>
          <input
            type="number"
            min={1}
            value={quantity}
            onChange={(e) => setQuantity(Number(e.target.value))}
            className={monoCls}
          />
        </div>

        {/* 期貨：價格類型；選擇權：一律限價，這格放委託類型 */}
        {!isOption ? (
          <div>
            <label className="text-[11px] text-[#7070a0] block mb-1">價格類型</label>
            <select
              value={priceType}
              onChange={(e) => {
                const pt = e.target.value as PriceType;
                setPriceType(pt);
                if (pt === "LMT") setOrderType("ROD");
                if (pt === "MKT") setOrderType("IOC");
              }}
              className={inputCls}
            >
              <option value="MKT">市價</option>
              <option value="LMT">限價</option>
            </select>
          </div>
        ) : (
          <div>
            <label className="text-[11px] text-[#7070a0] block mb-1">委託類型</label>
            <select
              value={orderType}
              onChange={(e) => setOrderType(e.target.value)}
              className={inputCls}
            >
              <option value="ROD">ROD（當日有效）</option>
              <option value="IOC">IOC（立即成交）</option>
              <option value="FOK">FOK（全部成交）</option>
            </select>
          </div>
        )}

        {/* 限價 / 權利金限價 */}
        {(isOption || priceType === "LMT") && (
          <div className="col-span-2">
            <label className="text-[11px] text-[#7070a0] block mb-1">
              {isOption ? "權利金限價（必填）" : "限價（點）"}
            </label>
            <input
              type="number"
              value={limit}
              onChange={(e) => { setLimitPrice(e.target.value); setAutoFill(null); }}
              placeholder={isOption ? "例：120" : "例：21500"}
              className={monoCls}
            />
            {!isOption && filledFrom && limit === String(filledFrom.price) && (
              <div className="mt-1 text-[10px] text-[#8c8cb4]">帶入自高低點一覽：{filledFrom.label} {filledFrom.price.toLocaleString()}（方向自己選）</div>
            )}
          </div>
        )}

        {/* 期貨委託類型（選擇權已移到上面那格） */}
        {!isOption && (
          <div>
            <label className="text-[11px] text-[#7070a0] block mb-1">委託類型</label>
            <select
              value={orderType}
              onChange={(e) => setOrderType(e.target.value)}
              className={inputCls}
            >
              <option value="IOC">IOC（立即成交）</option>
              <option value="ROD">ROD（當日有效）</option>
              <option value="FOK">FOK（全部成交）</option>
            </select>
          </div>
        )}

        {/* 選擇權平倉讓價 */}
        {isOption && (
          <div>
            <label className="text-[11px] text-[#7070a0] block mb-1">平倉讓價（點）</label>
            <input
              type="number"
              min={0}
              value={exitBuffer}
              onChange={(e) => setExitBuffer(e.target.value)}
              placeholder="例：3"
              className={monoCls}
            />
          </div>
        )}

        {!closingNow && (<>
          <div>
            <label className="text-[11px] text-[#ff1744] block mb-1">
              停損點數{isOption ? "（權利金）" : ""}（留空=停用）
            </label>
            <input
              type="number"
              min={0}
              value={stopLoss}
              onChange={(e) => setStopLoss(e.target.value)}
              placeholder="例：30"
              className="w-full bg-[#0d0d14] border border-[#1e1e3a] rounded px-3 py-2 font-mono text-sm text-[#e0e0f0] focus:outline-none focus:border-[#ff1744]"
            />
          </div>
          <div>
            <label className="text-[11px] text-[#00e676] block mb-1">
              停利點數{isOption ? "（權利金）" : ""}（留空=停用）
            </label>
            <input
              type="number"
              min={0}
              value={takeProfit}
              onChange={(e) => setTakeProfit(e.target.value)}
              placeholder="例：50"
              className="w-full bg-[#0d0d14] border border-[#1e1e3a] rounded px-3 py-2 font-mono text-sm text-[#e0e0f0] focus:outline-none focus:border-[#00e676]"
            />
          </div>
        </>)}
      </div>

      {!isOption && !closingNow && <SizeHint contract={contract} stopLoss={stopLoss} quantity={quantity} />}

      {optErr && isOption && (
        <div className="mb-3 text-xs px-3 py-2 rounded border bg-[#ff1744]/10 text-[#ff1744] border-[#ff1744]/20">
          選擇權合約載入失敗：{optErr}
        </div>
      )}

      {/* 今日判斷（盤前的結論，純提醒）：下單前再看一眼，不用捲回頁首 */}
      {!isOption && !closingNow && <TodayHint />}

      {/* 送出：緊接在欄位下面（表單從方向鈕到這裡一個畫面看得完；參考資料放在下面）。
          不用 sticky：貼底的鈕在卡片剛捲進畫面時會蓋在標題與欄位上，反而擋到要按的東西。 */}
      <div>
        <button
          onClick={isOption ? submitOption : submitFuture}
          disabled={
            busy || noSide || closeQtyBad ||
            (!isOption && priceType === "LMT" && !limit) ||
            (isOption && (!deliveryMonth || strike === "" || !limit))
          }
          className="w-full whitespace-pre-line leading-relaxed py-3 px-2 rounded-lg font-semibold text-sm transition-colors disabled:opacity-40"
          style={{
            backgroundColor: noSide ? "#1e1e3a" : armed ? "#ff9800" : isBuy ? "#00e676" : "#ff1744",
            color: noSide ? "#7070a0" : armed || !isBuy ? "#fff" : "#0d0d14",
          }}
        >
          {noSide
            ? `先選${isOption ? "買進或賣出" : "買多或賣空"}`
            : busy
            ? "送出中..."
            : armed
            ? `⚠ 真錢下單：${isOption ? optionWhat : futureWhat}\n3 秒內再點一次送出`
            : confirmText}
        </button>

        <OrderResult result={result} />
      </div>

      {/* 參考資料：放在送出鈕下面、預設收成一行摘要，表單本身一個畫面就看得完 */}
      {!isOption && !closingNow && (
        <div className="mt-4 space-y-3">
          <PrecheckCard />
          <StopSuggestCard contract={contract} onApply={(sl, tp) => { setStopLoss(sl); setTakeProfit(tp); }} />
        </div>
      )}
    </div>
  );
}
