"""參考進場訊號的規則（update.md 發現 83）：三個規則、和正式策略類別的對照、不偷看之後、出場與隨機方向對照。"""
from __future__ import annotations

import asyncio
import math
from datetime import datetime

import numpy as np
import pytest

import core.ref_rules as rr
import core.signal_rules as sr

P = 47000.0                                  # 價格在 REF_PRICE 附近時「點」就是點


def arr(close, n=rr.N_DAY, spread=0.0, vol=100.0):
    a = {k: np.full(n, np.nan) for k in ("o", "h", "l", "c", "v")}
    for i, c in enumerate(close):
        if c is None:
            continue
        a["o"][i] = close[i - 1] if i and close[i - 1] is not None else c
        a["c"][i] = c
        a["h"][i] = max(a["o"][i], c) + spread
        a["l"][i] = min(a["o"][i], c) - spread
        a["v"][i] = vol
    return a


def walk(seed, n=rr.N_DAY, sd=15.0):
    rng = np.random.default_rng(seed)
    return arr(list(np.round(P + np.cumsum(rng.normal(0, sd, n)))), spread=8.0)


# ── 開盤區間突破 ─────────────────────────────────────────────

def test_orb_once_per_direction_with_buffer():
    close = [P] * 15 + [P + 4, P + 7, P + 30, P - 4, P - 8, P - 40]
    got = rr.orb(arr(close))
    assert [(s.m, s.direction) for s in got] == [(16, 1), (19, -1)]           # +4 在緩衝內不算；每個方向只有第一次


def test_orb_stops_at_cutoff_and_needs_opening_range():
    close = [P] * rr.ENTRY_CUTOFF + [P + 100]
    assert rr.orb(arr(close)) == []
    close = [P] * (rr.ENTRY_CUTOFF - 1) + [P + 100]
    assert [s.m for s in rr.orb(arr(close))] == [rr.ENTRY_CUTOFF - 1]
    late = [None] * 6 + [P] * 9 + [P + 100]                                    # 前 15 分只有 9 根
    assert rr.orb(arr(late)) == []
    assert rr.orb(arr([None] * 5 + [P] * 10 + [P + 100]))                      # 剛好 10 根就算


# ── VWAP 回歸 ───────────────────────────────────────────────

def test_vwap_warmup_direction_and_rearm():
    close = [P] * 5 + [P + 100] + [P] * 3                                      # 第 10 根之前不評估
    assert rr.vwap_revert(arr(close)) == []
    close = [P] * 20 + [P + 60, P + 70, P + 2, P + 65, P, P - 70]
    got = rr.vwap_revert(arr(close, vol=1000.0))
    assert [(s.m, s.direction) for s in got] == [(20, -1), (23, -1), (25, 1)]  # +70 還沒回到 VWAP 附近不重複；回去之後才重新待命


def test_vwap_below_threshold_is_quiet():
    assert rr.vwap_revert(arr([P] * 20 + [P + 39])) == []


# ── 均線交叉 ────────────────────────────────────────────────

def test_ma_first_value_is_not_a_cross():
    up = [P + 5 * i for i in range(60)]
    assert rr.ma_cross(arr(up)) == []                                          # 一開始就是多頭排列，沒有「交叉」


def test_ma_cross_both_directions_and_cutoff():
    close = [P + 5 * i for i in range(30)] + [P + 150 - 10 * i for i in range(30)] + [P - 150 + 10 * i for i in range(40)]
    got = rr.ma_cross(arr(close))
    assert [s.direction for s in got] == [-1, 1]
    flat_then_move = [P + 5 * i for i in range(rr.ENTRY_CUTOFF)] + [P - 500] * 10
    assert rr.ma_cross(arr(flat_then_move)) == []


# ── 不偷看之後 ──────────────────────────────────────────────

@pytest.mark.parametrize("seed", range(6))
def test_no_lookahead(seed):
    a = walk(seed)
    full = rr.signals(a)
    for cut in (20, 60, 150, 250):
        b = {k: v.copy() for k, v in a.items()}
        for k in b:
            b[k][cut:] = np.nan
        b["c"][cut:] = P + 5000                                                # 之後的資料亂改，先前的訊號不能變
        for k in ("o", "h", "l", "v"):
            b[k][cut:] = P + 5000
        assert [s for s in rr.signals(b) if s.m < cut] == [s for s in full if s.m < cut]


# ── 和正式的策略類別同一套規則 ──────────────────────────────

def drive(name, a, monkeypatch):
    """把 K 棒餵給真的策略類別，記下它每次想進場的（分鐘, 方向）。下單換成空操作。"""
    from core.bar_builder import Bar
    from strategies.bar_base import BarStrategy
    if name == "orb":
        from strategies.orb import ORBStrategy as C
    elif name == "vwap":
        from strategies.vwap_revert import VWAPRevertStrategy as C
    else:
        from strategies.ma_cross import MACrossStrategy as C
    s = C()
    got, now = [], {"m": 0}

    async def go(direction, price):
        got.append((now["m"], direction))

    monkeypatch.setattr(s, "_go", go)
    t0 = datetime(2026, 10, 14, 8, 45).timestamp()

    async def run():
        for m in range(rr.N_DAY):
            now["m"] = m
            if isinstance(s, BarStrategy):
                await s.on_bar(Bar("TMFJ6", int(t0 + 60 * m), a["o"][m], a["h"][m], a["l"][m], a["c"][m], int(a["v"][m])))
            else:
                await s.on_quote({"code": "TMFJ6", "close": a["c"][m]})

    asyncio.run(run())
    return got


@pytest.mark.parametrize("seed", range(8))
def test_orb_matches_strategy(seed, monkeypatch):
    monkeypatch.setattr(rr, "_pts", lambda points, price: points)
    a = walk(seed)
    theirs = [(m, d) for m, d in drive("orb", a, monkeypatch) if m < rr.ENTRY_CUTOFF]
    assert [(s.m, s.direction) for s in rr.orb(a)] == theirs


@pytest.mark.parametrize("seed", range(8))
def test_vwap_first_signal_matches_strategy(seed, monkeypatch):
    monkeypatch.setattr(rr, "_pts", lambda points, price: points)
    a = walk(seed)
    theirs = drive("vwap", a, monkeypatch)                                     # 策略的 state.position 不會變（_go 換掉了）＝每根都重新判斷
    mine = rr.vwap_revert(a)
    assert theirs and (mine[0].m, mine[0].direction) == theirs[0]
    assert set((s.m, s.direction) for s in mine) <= set(theirs)


@pytest.mark.parametrize("seed", range(8))
def test_ma_matches_strategy(seed, monkeypatch):
    a = walk(seed)
    s = drive("ma", a, monkeypatch)
    # 策略的 _go 換掉後 position 恆為 0，每次切換都會呼叫；第一次是初始值不是交叉
    assert [(x.m, x.direction) for x in rr.ma_cross(a)] == [(m, d) for m, d in s[1:] if m < rr.ENTRY_CUTOFF]


def test_point_thresholds_scale_with_price():
    close = [23500.0] * 15 + [23503.0]                                         # 價格減半 → 5 點門檻變 2.5 點
    assert rr.orb(arr(close))
    assert not rr.orb(arr([P] * 15 + [P + 3]))


# ── σ、停損停利、出場 ──────────────────────────────────────

def test_sigma_pads_with_previous_session_without_the_gap():
    prev = np.full(rr.N_DAY, np.nan)
    prev[-40:] = P + np.tile([0.0, 10.0], 20)                                  # 每分鐘 ±10
    close = np.full(rr.N_DAY, np.nan)
    close[:5] = P + 3000 + np.tile([0.0, 10.0], 3)[:5]                          # 今天跳空 3,000 點
    s = rr.sigma(prev, close, 4)
    assert s is not None and 9 < s < 11                                        # 跳空沒有算進去
    assert rr.sigma(None, close, 4) is None                                    # 只有 4 個變動


def test_levels():
    tp, sl = rr.levels(10.0, P, 1)
    u = 10 * math.sqrt(30)
    assert (tp, sl) == pytest.approx((P + u, P - 1.5 * u))
    tp, sl = rr.levels(10.0, P, -1)
    assert (tp, sl) == pytest.approx((P - u, P + 1.5 * u))


def test_evaluate_entry_next_open_tp_sl_and_time():
    a = arr([P] * 40)
    sig = rr.Signal("orb", 10, 1)
    a["o"][11] = P + 2
    a["h"][13] = P + 2 + 60                                                    # σ=10：停利 54.8、停損 82.2
    r = rr.evaluate(a, sig, 10.0, cost=0.0)
    assert r.reason == "tp" and r.gross == pytest.approx(10 * math.sqrt(30) / (P + 2))
    a["l"][12] = P - 90
    assert rr.evaluate(a, sig, 10.0).reason == "sl"
    b = arr([P] * 40 + [P] * 5)
    r = rr.evaluate(b, rr.Signal("orb", 10, 1), 10.0)
    assert r.reason == "time" and r.minutes == rr.HOLD


def test_evaluate_stops_at_session_end_and_fills_gaps():
    a = arr([P] * 300)
    r = rr.evaluate(a, rr.Signal("orb", 284, 1), 10.0)
    assert r.minutes == 15                                                     # 13:30～13:44
    a["c"][295:] = np.nan
    assert rr.evaluate(a, rr.Signal("orb", 284, 1), 10.0) is not None          # 沒成交的分鐘沿用前一個收盤
    a["o"][285] = np.nan
    assert rr.evaluate(a, rr.Signal("orb", 284, 1), 10.0) is None
    assert rr.evaluate(a, rr.Signal("orb", 299, 1), 10.0) is None


def test_scored_random_control_is_the_average_of_both_sides():
    a = arr([P] * 10 + [P + 4 * i for i in range(40)])                         # 一路漲：做多碰停利、做空碰停損
    r = rr.scored(a, rr.Signal("orb", 9, 1), 10.0, 1, cost=0.0)
    u = 10 * math.sqrt(30)
    assert r["win"] == 1 and r["rand_win"] == 0.5
    assert r["net"] == pytest.approx(u, rel=0.01)
    assert r["rand_net"] == pytest.approx((u - 1.5 * u) / 2, rel=0.01)


def test_cost_is_deducted():
    a = arr([P] * 50)
    r = rr.scored(a, rr.Signal("orb", 10, 1), 10.0, 1)
    assert r["net"] == pytest.approx(-sr.cost_pts(), rel=0.01)
    assert r["win"] == 0 and r["rand_net"] == pytest.approx(-sr.cost_pts(), rel=0.01)


# ── 成績彙整：植入的優勢找得到、隨機漫步上沒有 ──────────────

def run(days):
    rows = {k: [] for k in rr.RULES}
    prev = None
    for d, a in enumerate(days):
        for s in rr.signals(a):
            sig = rr.sigma(prev, a["c"], s.m)
            if sig is None:
                continue
            r = rr.scored(a, s, sig, d)
            if r:
                rows[s.rule].append(r)
        prev = a["c"]
    return {k: rr.stats(v) for k, v in rows.items()}


def test_random_walk_has_no_edge():
    got = run([walk(1000 + i) for i in range(250)])
    for k, x in got.items():
        assert x["n"] > 100, k
        assert abs(x["net"] - x["rand_net"]) < 8, (k, x)                        # 和隨機方向沒有差別
        assert -12 < x["net"] < 4, (k, x)                                       # 大約虧成本


def test_planted_breakout_follow_through_is_found():
    days = []
    for i in range(80):
        rng = np.random.default_rng(i)
        side = 1 if i % 2 else -1
        noise = rng.normal(0, 8, rr.N_DAY)
        drift = np.where(np.arange(rr.N_DAY) >= 15, side * 6.0, 0.0)
        days.append(arr(list(np.round(P + np.cumsum(noise + drift))), spread=4.0))
    x = run(days)["orb"]
    assert x["net"] > x["rand_net"] + 30 and x["t"] > 5


# ── 歷史成績的跑法 ──────────────────────────────────────────

def test_history_compute_places_bars_by_start_time():
    from core import ref_history as rh
    t0 = datetime(2026, 10, 14, 8, 45).timestamp()
    bars = [(t0 + 60 * m, P, P + 5, P - 5, P, 10) for m in range(40)] + [(t0 + 60 * 40, P, P + 60, P, P + 50, 10)] + \
           [(t0 + 60 * m, P + 50, P + 55, P + 45, P + 50, 10) for m in range(41, 300)]
    a = rh.to_arrays(bars)
    assert a["c"][0] == P and a["c"][40] == P + 50
    res = rh.compute({"2026-10-14": bars})
    assert res["sessions"] == 1 and res["rules"]["orb"]["n"] == 1 and res["rules"]["orb"]["recent"]["n"] == 1
    assert rh.load(rh.Path("/nonexistent")) is None
