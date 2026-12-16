"""參考進場訊號的規則（update.md 發現 83）：純函式、只吃 numpy 陣列，不碰資料庫、券商與下單。

歷史成績（core/ref_history.py）與即時訊號（core/ref_signals.py）共用這一份。規則與參數在看任何結果之前寫在 update.md，之後不改。
時段內序號：日盤 08:45＝0，共 300 分鐘；陣列裡沒有成交的分鐘是 NaN。「點」一律 ÷ REF_PRICE 換成百分比（同 core/signal_rules.py）。
每個規則只用「到那一分鐘收完為止」的資料。"""
from __future__ import annotations

import math
from typing import NamedTuple, Optional, Sequence

import numpy as np

from core import signal_rules as sr

N_DAY = 300
ENTRY_CUTOFF = 285                 # 13:30 之後不出訊號
ORB_MINUTES, ORB_MIN_BARS, ORB_BUFFER = 15, 10, 5.0
VWAP_WARMUP, VWAP_DEV, VWAP_REARM = 10, 40.0, 10.0
MA_SHORT, MA_LONG = 5, 20
SIG_WINDOW, SIG_MIN = 30, 25       # σ 用最近幾個 1 分收盤變動
HOLD = 30
K_TP, K_SL = 1.0, 1.5              # 停利／停損＝k × σ × √HOLD

RULES = {"orb": "開盤區間突破", "vwap": "VWAP 回歸", "ma": "均線交叉"}


class Signal(NamedTuple):
    rule: str
    m: int                  # 訊號那一分鐘（收完）的序號
    direction: int          # +1 做多、−1 做空


def _pts(points: float, price: float) -> float:
    return sr.threshold_pct(points) * price


def orb(a: dict[str, np.ndarray]) -> list[Signal]:
    h, lo, c = a["h"], a["l"], a["c"]
    head = np.isfinite(c[:ORB_MINUTES])
    if head.sum() < ORB_MIN_BARS:
        return []
    top, bottom = float(np.nanmax(h[:ORB_MINUTES])), float(np.nanmin(lo[:ORB_MINUTES]))
    out: list[Signal] = []
    done = set()
    for m in range(ORB_MINUTES, min(len(c), ENTRY_CUTOFF)):
        x = c[m]
        if not np.isfinite(x):
            continue
        if 1 not in done and x > top + _pts(ORB_BUFFER, x):
            done.add(1)
            out.append(Signal("orb", m, 1))
        elif -1 not in done and x < bottom - _pts(ORB_BUFFER, x):
            done.add(-1)
            out.append(Signal("orb", m, -1))
    return out


def vwap_series(a: dict[str, np.ndarray]) -> np.ndarray:
    h, lo, c, v = a["h"], a["l"], a["c"], a["v"]
    out = np.full(len(c), np.nan)
    pv = vol = 0.0
    for m in range(len(c)):
        if not np.isfinite(c[m]):
            continue
        q = max(float(v[m]) if np.isfinite(v[m]) else 0.0, 1.0)
        pv += float(h[m] + lo[m] + c[m]) / 3 * q
        vol += q
        out[m] = pv / vol
    return out


def vwap_revert(a: dict[str, np.ndarray]) -> list[Signal]:
    c, vw = a["c"], vwap_series(a)
    out: list[Signal] = []
    seen, armed = 0, True
    for m in range(min(len(c), ENTRY_CUTOFF)):
        x = c[m]
        if not np.isfinite(x):
            continue
        seen += 1
        if seen < VWAP_WARMUP:
            continue
        dev = x - vw[m]
        if not armed:
            armed = abs(dev) <= _pts(VWAP_REARM, x)
            continue
        if abs(dev) >= _pts(VWAP_DEV, x):
            out.append(Signal("vwap", m, -1 if dev > 0 else 1))
            armed = False
    return out


def ma_cross(a: dict[str, np.ndarray]) -> list[Signal]:
    c = a["c"]
    out: list[Signal] = []
    closes: list[float] = []
    prev = 0
    for m in range(len(c)):
        if not np.isfinite(c[m]):
            continue
        closes.append(float(c[m]))
        if len(closes) < MA_LONG:
            continue
        side = 1 if sum(closes[-MA_SHORT:]) / MA_SHORT > sum(closes[-MA_LONG:]) / MA_LONG else -1
        if prev and side != prev and m < ENTRY_CUTOFF:
            out.append(Signal("ma", m, side))
        prev = side
    return out


def signals(a: dict[str, np.ndarray]) -> list[Signal]:
    """一個日盤的全部訊號，依時間排序。"""
    return sorted(orb(a) + vwap_revert(a) + ma_cross(a), key=lambda s: (s.m, s.rule))


def changes(close: np.ndarray, upto: int) -> list[float]:
    """到第 upto 分鐘（含）為止的 1 分收盤變動（兩端都有成交才算）。"""
    c = close[: upto + 1]
    d = np.diff(c)
    return [float(x) for x in d[np.isfinite(d)]]


def sigma(prev_close: Optional[np.ndarray], close: np.ndarray, m: int) -> Optional[float]:
    """訊號當下的 σ（點／分鐘）：今天到第 m 分鐘的變動，不足 SIG_WINDOW 個用前一個日盤尾段補；不含跨時段的跳空。"""
    d = changes(close, m)
    if len(d) < SIG_WINDOW and prev_close is not None:
        d = changes(prev_close, len(prev_close) - 1)[-(SIG_WINDOW - len(d)):] + d
    d = d[-SIG_WINDOW:]
    if len(d) < SIG_MIN:
        return None
    s = float(np.std(d, ddof=1))
    return s if s > 0 else None


def levels(sig: float, price: float, direction: int) -> tuple[float, float]:
    """（停利價, 停損價），以 price 為進場參考。"""
    u = sig * math.sqrt(HOLD)
    return price + direction * K_TP * u, price - direction * K_SL * u


def path(a: dict[str, np.ndarray], start: int, last_close: float, end: int) -> tuple[list[float], list[float], list[float], list[float]]:
    """第 start～end−1 分鐘的開高低收；沒有成交的分鐘沿用前一個收盤（價格沒動）。"""
    o, h, lo, c = [], [], [], []
    for m in range(start, end):
        if np.isfinite(a["c"][m]):
            row = (a["o"][m], a["h"][m], a["l"][m], a["c"][m])
            last_close = float(row[3])
        else:
            row = (last_close,) * 4
        o.append(float(row[0])); h.append(float(row[1])); lo.append(float(row[2])); c.append(float(row[3]))
    return o, h, lo, c


def evaluate(a: dict[str, np.ndarray], s: Signal, sig: float, direction: Optional[int] = None, cost: Optional[float] = None) -> Optional[sr.Bracket]:
    """這個訊號的結果（下一分鐘開盤進場、停利停損、最多 HOLD 分鐘或到收盤）。direction 可覆寫（算「隨機方向」對照用）。
    進場那一分鐘沒有成交、或訊號在最後一分鐘就回 None。"""
    i = s.m + 1
    if i >= len(a["c"]) or not np.isfinite(a["o"][i]):
        return None
    end = min(i + HOLD, len(a["c"]))
    o, h, lo, c = path(a, i, float(a["c"][s.m]), end)
    entry = o[0]
    u = sig * math.sqrt(HOLD)
    return sr.bracket(entry, direction or s.direction, o, h, lo, c, K_TP * u / entry, K_SL * u / entry, max_hold=end - i, cost=cost)


def stats(rows: Sequence[dict]) -> dict:
    """rows 每筆要有 net、rand_net（點）、win、rand_win、day。回傳次數、勝率、平均淨點數、隨機方向對照、依天分群的 t。"""
    n = len(rows)
    if not n:
        return {"n": 0}
    from core.signal_study import cluster_t
    net = np.array([r["net"] for r in rows], float)
    _, t, days = cluster_t(net, np.array([r["day"] for r in rows]))
    return {"n": n, "days": int(days), "win": float(np.mean([r["win"] for r in rows])), "net": float(net.mean()),
            "rand_win": float(np.mean([r["rand_win"] for r in rows])), "rand_net": float(np.mean([r["rand_net"] for r in rows])),
            "t": None if not np.isfinite(t) else float(t)}


def scored(a: dict[str, np.ndarray], s: Signal, sig: float, day: int, cost: Optional[float] = None) -> Optional[dict]:
    """一個訊號的成績列：自己的方向，加上「同一時間點隨機方向」的期望（多、空各一半）。點數換算到 REF_PRICE。"""
    mine, other = evaluate(a, s, sig, cost=cost), evaluate(a, s, sig, direction=-s.direction, cost=cost)
    if mine is None or other is None:
        return None
    k = sr.REF_PRICE
    return {"net": mine.net * k, "win": 1.0 if mine.net > 0 else 0.0, "reason": mine.reason, "day": day,
            "rand_net": (mine.net + other.net) / 2 * k, "rand_win": ((mine.net > 0) + (other.net > 0)) / 2}
