"""中長期趨勢（update.md 發現 84）：只顯示、多空翻轉時通知。不下單，策略／風控／下單不得引用。

指標定義直接用發現 27 ⑤ 檢驗過的那三個（core/trend_study.py：200 日線、120 日動能、55 日收盤通道），**三取二**決定偏多／偏空；
季線（60 日）只顯示、不參與。資料是期交所 TX 日行情（data/taifex/tx，日盤收盤，15:10 後自動下載），換月用同一合約算報酬串接。
只有正式盤記狀態與通知（模擬盤的通知本來就不送，若也寫狀態檔，正式盤會以為翻轉已經看過）。TREND_WATCH=false 整個關閉。"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from pathlib import Path
from typing import Any, Optional

import numpy as np

from core import trend_study as ts
from core.notify import notify

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
TX_DIR = ROOT / "data" / "taifex" / "tx"
STATE_PATH = ROOT / "data" / "trend_state.json"
POLL_SEC = 600.0
FIRST_DELAY_SEC = 30.0

VOTERS = {"ma200": "200 日線", "mom120": "120 日動能", "ch55": "55 日通道"}
NAMES = {**VOTERS, "ma60": "季線（60 日）"}
RETURNS = (("1m", 21), ("3m", 63), ("6m", 126), ("1y", 250))
YEAR = 250
NEAR_PCT = 0.05            # 離翻轉價 5% 內提醒一次
NEAR_REARM_PCT = 0.07      # 拉開到 7% 以外才重新武裝（避免在 5% 附近來回抖動一直通知）
CHART_DAYS = 260           # 走勢圖：約一年的日線


def enabled() -> bool:
    return os.getenv("TREND_WATCH", "true").lower() != "false"


def is_live() -> bool:
    return os.getenv("SIMULATION", "false").lower() != "true"


def signals(c: np.ndarray) -> dict[str, np.ndarray]:
    return {"ma200": ts.signal_ma(c, ts.MA_WINDOW), "mom120": ts.signal_tsmom(c, ts.TS_LOOKBACK),
            "ch55": ts.signal_donchian(c, ts.DONCHIAN), "ma60": ts.signal_ma(c, 60)}


def verdicts(sig: dict[str, np.ndarray]) -> np.ndarray:
    """每一天三取二：+1 偏多、−1 偏空；任一個還不能判斷就是 NaN。"""
    total = sum(sig[k] for k in VOTERS)
    return np.where(np.isnan(total), np.nan, np.where(total > 0, 1.0, -1.0))


def _since(s: np.ndarray, dates: list[str]) -> str:
    j = len(s) - 1
    while j > 0 and s[j - 1] == s[-1]:
        j -= 1
    return dates[j]


def flip_level(c: np.ndarray, ch_state: float) -> float:
    """明天收盤高於這個價＝三取二偏多、不高於＝偏空。三個指標各有一個「過了就投多」的門檻（200 日線：前 199 日平均；
    120 日動能：第 120 個收盤之前那天；55 日通道：目前偏空要過前 55 日高、目前偏多守住前 55 日低），三取二＝取中位數。"""
    ma = float(c[-(ts.MA_WINDOW - 1):].mean())
    mom = float(c[-ts.TS_LOOKBACK])
    ch = float(c[-ts.DONCHIAN:].max() if ch_state < 0 else c[-ts.DONCHIAN:].min())
    return float(np.median([ma, mom, ch]))


def rolling_mean(c: np.ndarray, n: int) -> np.ndarray:
    """n 日簡單移動平均；前 n−1 天不足為 NaN。"""
    out = np.full(len(c), np.nan)
    if len(c) >= n:
        cs = np.cumsum(np.insert(c.astype(float), 0, 0.0))
        out[n - 1:] = (cs[n:] - cs[:-n]) / n
    return out


def chart_series(dates: list[str], c: np.ndarray, scale: float = 1.0, days: int = CHART_DAYS) -> dict[str, Any]:
    """走勢圖資料（最近 days 天）：串接指數 × scale 換成實際點數的收盤、200 日線、季線（和翻轉價同一個換算，所以線和價位對得上）。"""
    ma200, ma60 = rolling_mean(c, ts.MA_WINDOW), rolling_mean(c, 60)
    k = max(0, len(c) - days)

    def cut(a: np.ndarray) -> list[Optional[float]]:
        return [None if np.isnan(x) else round(float(x) * scale, 1) for x in a[k:]]

    return {"dates": dates[k:], "close": cut(c), "ma200": cut(ma200), "ma60": cut(ma60)}


def analyze(dates: list[str], c: np.ndarray) -> Optional[dict[str, Any]]:
    """dates／c：逐日的連續收盤指數（舊到新）。資料不足以算三個指標就回 None。"""
    if len(c) < ts.MA_WINDOW:
        return None
    sig = signals(c)
    v = verdicts(sig)
    if np.isnan(v[-1]):
        return None
    ind = {k: {"name": NAMES[k], "side": None if np.isnan(s[-1]) else int(s[-1]), "since": None if np.isnan(s[-1]) else _since(s, dates),
               "votes": k in VOTERS} for k, s in sig.items()}
    return {"date": dates[-1], "side": int(v[-1]), "since": _since(v, dates), "indicators": ind,
            "flip_pct": flip_level(c, sig["ch55"][-1]) / float(c[-1]) - 1,
            "dist_ma200": float(c[-1] / c[-ts.MA_WINDOW:].mean() - 1), "dist_ma60": float(c[-1] / c[-60:].mean() - 1),
            "returns": {k: float(c[-1] / c[-1 - n] - 1) for k, n in RETURNS if len(c) > n},
            "from_high": float(c[-1] / c[-YEAR:].max() - 1)}


def compute(directory: Path = TX_DIR) -> Optional[dict[str, Any]]:
    contracts = ts.load_tx_contracts(directory)
    if len(contracts) < ts.MA_WINDOW:
        return None
    series = ts.build_series(contracts)
    out = analyze(series["dates"], series["close_index"])
    if out:
        last = contracts[out["date"]]
        out["close"] = last[min(last)][1]                       # 顯示用：最近月的實際收盤價
        out["flip_price"] = out["close"] * (1 + out["flip_pct"])   # 串接指數的比例換回實際點數
        out["chart"] = chart_series(series["dates"], series["close_index"], out["close"] / float(series["close_index"][-1]))
    return out


def side_text(side: int) -> str:
    return "偏多" if side > 0 else "偏空"


def flip_text(r: dict[str, Any]) -> str:
    """「收盤站上 X（+Y%）才翻多」；還沒有實際價位回空字串。"""
    px = r.get("flip_price")
    if not px:
        return ""
    verb = "站上" if r["side"] < 0 else "跌破"
    return f"日盤收盤{verb} {px:,.0f}（{r['flip_pct']:+.1%}）才翻{'多' if r['side'] < 0 else '空'}"


def flip_message(r: dict[str, Any]) -> tuple[str, str]:
    parts = "、".join(f"{v['name']} {'多' if v['side'] > 0 else '空'}" for v in r["indicators"].values() if v["votes"] and v["side"])
    return (f"📊 台指中長期趨勢翻轉：{side_text(-r['side'])} → {side_text(r['side'])}",
            f"到 {r['date']} 日盤收盤 {r.get('close', 0):,.0f}。{parts}（三取二）。距 200 日線 {r['dist_ma200']:+.1%}、近 3 個月 {r['returns'].get('3m', 0):+.1%}。\n"
            f"{flip_text(r)}。\n這是落後指標，只說現在的方向；歷史檢驗沒有過關。只是參考，沒有下單。")


def _load_state(path: Path) -> dict[str, Any]:
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_state(path: Path, d: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(d), encoding="utf-8")
    tmp.replace(path)


def check_flip(r: dict[str, Any], path: Path = STATE_PATH) -> bool:
    """和上次記的方向不同就通知。第一次（或狀態檔壞掉）只記基準；比上次舊的資料不動。回傳有沒有通知。"""
    st = _load_state(path)
    try:
        old_side, old_date = int(st["side"]), str(st["date"])
    except (KeyError, ValueError, TypeError):
        old_side, old_date = None, ""
    if r["date"] <= old_date:
        return False
    flipped = old_side is not None and r["side"] != old_side
    if flipped:
        title, body = flip_message(r)
        notify(title, body, key=f"trend:tx:{r['date']}", cooldown=86400.0, priority="default")
    _save_state(path, {**st, "date": r["date"], "side": r["side"]})          # 保留 near 等其他欄位
    return flipped


def near_message(r: dict[str, Any]) -> tuple[str, str]:
    return (f"📍 台指接近趨勢翻轉價（差 {abs(r['flip_pct']):.1%}）",
            f"到 {r['date']} 日盤收盤 {r.get('close', 0):,.0f}，目前{side_text(r['side'])}；{flip_text(r)}。\n"
            "差距這麼小時，一兩天的波動就可能翻轉。這是落後指標、只是提醒，沒有下單。")


def check_near(r: dict[str, Any], path: Path = STATE_PATH, flipped: bool = False) -> bool:
    """離翻轉價 NEAR_PCT 內通知一次；拉開到 NEAR_REARM_PCT 外才重新武裝。翻轉當天不另外發（翻轉通知已經帶了新的翻轉價），
    但記成「已在附近」，免得翻轉後緊接著又發一則。一天只看一次（比上次處理的日期舊或同日不動）。回傳有沒有通知。"""
    px = r.get("flip_price")
    if not px or r.get("flip_pct") is None:
        return False
    st = _load_state(path)
    if str(r["date"]) <= str(st.get("near_date", "")):
        return False
    gap = abs(float(r["flip_pct"]))
    was_near = bool(st.get("near", False))
    notified = False
    if gap <= NEAR_PCT:
        if not was_near and not flipped:
            title, body = near_message(r)
            notify(title, body, key=f"trend_near:tx:{r['date']}", cooldown=86400.0, priority="default")
            notified = True
        near = True
    elif gap > NEAR_REARM_PCT:
        near = False
    else:
        near = was_near
    _save_state(path, {**st, "near": near, "near_date": r["date"]})
    return notified


def stamp(directory: Path = TX_DIR) -> Optional[tuple[str, float]]:
    """最新的月檔（名稱, 修改時間）：變了才重算。"""
    files = sorted(directory.glob("*.csv"))
    return (files[-1].name, files[-1].stat().st_mtime) if files else None


class TrendWatch:
    def __init__(self, directory: Path = TX_DIR, state_path: Path = STATE_PATH) -> None:
        self.directory, self.state_path = directory, state_path
        self._stamp: Optional[tuple[str, float]] = None
        self._result: Optional[dict[str, Any]] = None

    def result(self) -> Optional[dict[str, Any]]:
        """目前的結果（同步；資料沒變就用快取）。在 event loop 上要用 asyncio.to_thread 呼叫。"""
        now = stamp(self.directory)
        if now != self._stamp:
            self._result = compute(self.directory) if now else None
            self._stamp = now
        return self._result

    def tick(self) -> None:
        try:
            r = self.result()
            if r and is_live():
                flipped = check_flip(r, self.state_path)
                check_near(r, self.state_path, flipped=flipped)
        except Exception:  # noqa: BLE001
            logger.exception("中長期趨勢檢查失敗（已忽略）")


trend_watch = TrendWatch()


async def trend_loop() -> None:
    if not enabled():
        logger.info("中長期趨勢已關閉（TREND_WATCH=false）")
        return
    await asyncio.sleep(FIRST_DELAY_SEC)
    while True:
        await asyncio.to_thread(trend_watch.tick)
        await asyncio.sleep(POLL_SEC)
