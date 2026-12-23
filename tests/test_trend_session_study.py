"""先看中長期趨勢、再決定日盤與留倉怎麼做（update.md 發現 89）：趨勢的時點不偷看、三個檢定的定義、植入的現象找得到、沒有現象時誤報低、
前後兩半的條件、系統損益的成本與換月、σ̂ 不偷看、執行時點的精確取價與略過規則、只跑一次、離線專用。"""
from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pytest

import core.drift_timing_study as dt
import core.trend_combo_study as tc
import core.trend_session_study as tss
import core.trend_study as ts


def world(n: int = 520, seed: int = 0, bump_after: int | None = None, jump: float = float(np.log(0.5))):
    """合成的 TX 日行情：每 21 天換一次主力合約（每天兩個合約同價，沒有價差）。bump_after＝k 時，第 k 天以後的價格全部改掉（偷看的金絲雀）。"""
    rng = np.random.default_rng(seed)
    d0 = date(2010, 1, 4)
    dates, x = [], d0
    while len(dates) < n:
        if x.weekday() < 5:
            dates.append(x.isoformat())
        x += timedelta(days=1)
    o_r, d_r = rng.normal(0.0003, 0.006, n), rng.normal(0.0, 0.007, n)
    if bump_after is not None:                                                  # 第 k+1 天跳一大段（崩一半或翻倍）：三個趨勢訊號在那天收盤一定全部翻轉
        o_r[bump_after + 1] = jump
    days, contracts, prev = {}, {}, 10000.0
    for i, d in enumerate(dates):
        k = i // 21
        code, nxt = f"{2010 + k // 12}{k % 12 + 1:02d}", f"{2010 + (k + 1) // 12}{(k + 1) % 12 + 1:02d}"
        op = prev * np.exp(o_r[i])
        cl = op * np.exp(d_r[i])
        days[d] = dt.Day(code, {code: op, nxt: op}, {code: cl, nxt: cl}, {}, {})
        contracts[d] = {code: (op, cl), nxt: (op, cl)}
        prev = cl
    return days, contracts


def regimes(n: int, seed: int) -> np.ndarray:
    """持續性的 ±1 狀態（平均約 60 天換一次），前 50 天未定。"""
    rng = np.random.default_rng(seed)
    s, cur = np.empty(n), 1.0
    for i in range(n):
        if rng.random() < 1 / 60:
            cur = -cur
        s[i] = cur
    s[:50] = np.nan
    return s


def fake_b(n: int = 3000, seed: int = 1, sd: float = 0.01, base: float = 0.0):
    rng = np.random.default_rng(seed)
    s1 = regimes(n, seed + 7)
    s2 = np.concatenate([[np.nan], s1[:-1]])
    dates = [(date(2005, 1, 3) + timedelta(days=i)).isoformat() for i in range(n)]
    return {"O": rng.normal(base, sd, n), "D": rng.normal(base, sd, n), "s1": s1, "s2": s2,
            "date": np.array(dates, dtype=object), "front": np.array(["A"] * n, dtype=object)}


# ── 常數 ──────────────────────────────────────────────────────────

def test_the_registered_constants_are_unchanged():
    assert tss.Z == 2.69 and abs(NormalDist().inv_cdf(1 - 0.05 / 14) - 2.69) < 0.01
    assert tss.COST * tss.PTS == pytest.approx(4.0) and tss.NW_LAG == 10 and tss.VOL_WIN == 60
    assert tss.ENTRIES == (1340, 1345, 1500) and tss.EXITS == (500, 845, 900) and tss.WORST_SHARE == 0.10


# ── 趨勢的時點 ────────────────────────────────────────────────────

def test_trend_lags_are_exact():
    days, contracts = world()
    b = tss.align(days, contracts)
    S = ts.build_series(contracts)
    sig = tc.combo_signal(S["close_index"])
    idx = {d: k for k, d in enumerate(S["dates"])}
    flips = [k for k in range(3, len(sig)) if np.isfinite(sig[k - 1]) and sig[k] != sig[k - 1]]
    assert len(flips) >= 3                                                      # 要在訊號翻轉的那幾天檢查，平常的日子 sig[k]＝sig[k−1] 分不出落後幾天
    pos = {d: i for i, d in enumerate(b["date"])}
    for k in flips:
        for j in (0, 1, 2):
            i = pos[S["dates"][k + j]] if k + j < len(S["dates"]) else None
            if i is not None:
                assert b["s1"][i] == sig[k + j - 1] and b["s2"][i] == sig[k + j - 2]
    assert np.isnan(b["s1"][:150]).all()                                    # MA200 還不能判斷的時候是 NaN
    assert set(np.unique(b["s1"][np.isfinite(b["s1"])])) <= {-1.0, 1.0}
    assert list(b["front"][:3]) == [days[d].front for d in b["date"][:3]]


def test_trend_does_not_peek_at_the_future():
    """金絲雀：第 k+1 天的價格跳一大段（和當時的趨勢反向），第 k+1 天的 s1、第 k+2 天的 s2 都不能變；再下一天才翻。"""
    k = 400
    a = tss.align(*world())
    dates = list(a["date"])
    i1 = dates.index(sorted(world()[0])[k + 1])
    v = a["s1"][i1]
    z = tss.align(*world(bump_after=k, jump=float(np.log(0.5 if v == 1 else 2.0))))
    i2 = i1 + 1
    assert np.array_equal(a["s1"][:i1 + 1], z["s1"][:i1 + 1], equal_nan=True) and np.array_equal(a["s2"][:i2 + 1], z["s2"][:i2 + 1], equal_nan=True)
    assert a["s1"][i1 + 1] == v and z["s1"][i1 + 1] == -v                   # 跳的那天收盤之後就翻（金絲雀有作用）
    assert z["s2"][i2 + 1] == -v


# ── 檢定 ──────────────────────────────────────────────────────────

def test_planted_effects_are_found_by_the_right_test():
    b = fake_b()
    up = b["s1"] == 1
    b["D"] = b["D"] + np.where(up, 0.003, 0.0)
    h = tss.tests(b)
    assert h["H1"]["pass"] and not h["H2"]["pass"] and not h["H3"]["pass"]
    b = fake_b(seed=2)
    b["D"] = b["D"] - np.where(b["s1"] == -1, 0.004, 0.0)
    h = tss.tests(b)
    assert h["H2"]["pass"] and not h["H1"]["pass"]
    b = fake_b(seed=3)
    b["O"] = b["O"] + np.where(b["s2"] == 1, 0.003, 0.0)
    h = tss.tests(b)
    assert h["H3"]["pass"] and h["H3"]["b"] == pytest.approx(0.003, abs=0.0012) and h["H3"]["n_long"] + h["H3"]["n_short"] == int(np.isfinite(b["s2"]).sum())


def test_h3_uses_s2_not_s1():
    b = fake_b(seed=4)
    b["O"] = b["O"] + np.where(b["s2"] == 1, 0.003, 0.0)
    swapped = dict(b, s2=-b["s2"])
    assert tss.tests(b)["H3"]["pass"] and not tss.tests(swapped)["H3"]["pass"]


def test_cost_is_charged_in_h1_and_h2():
    b = fake_b(seed=5, sd=1e-6)
    b["D"] = np.full(len(b["D"]), 3.0 / tss.PTS)                               # 每天日盤 +3 點：做多扣 4 點後是 −1，做空是 −7
    h = tss.tests(b)
    assert h["H1"]["mean"] * tss.PTS == pytest.approx(-1.0) and h["H2"]["mean"] * tss.PTS == pytest.approx(-7.0)
    assert not h["H1"]["pass"] and not h["H2"]["pass"]


def test_false_positive_rate_under_the_null():
    """日盤、過夜都剛好賺回成本（淨平均 0）、趨勢沒有資訊：30 次獨立重複 × 3 個檢定，誤報不超過 3 次。"""
    hits = 0
    for i in range(30):
        b = fake_b(seed=100 + i, base=tss.COST)
        b["D"] = np.where(b["s1"] == -1, b["D"] - 2 * tss.COST, b["D"])      # 做空那邊的淨平均也是 0
        h = tss.tests(b)
        hits += sum(h[k]["pass"] for k in ("H1", "H2", "H3"))
    assert hits <= 3, hits


def test_pass_needs_both_halves():
    b = fake_b(seed=6)
    idx = np.flatnonzero(b["s1"] == 1)                                         # 兩半是「偏多日」這個子集合依日期切的
    b["D"][idx[: len(idx) // 2]] += 0.008
    b["D"][idx[len(idx) // 2:]] -= 0.003
    h = tss.tests(b)["H1"]
    assert h["t"] >= tss.Z and h["second"] < 0 and h["pass"] is False


# ── 系統 ──────────────────────────────────────────────────────────

def test_pnl_costs_and_roll_by_hand():
    c = tss.COST
    b = {"O": np.array([0.01, 0.02, 0.03, 0.04]), "D": np.array([0.001, 0.002, 0.003, 0.004]), "front": np.array(["A", "A", "B", "B"], dtype=object)}
    # 一直抱：只有第 0 天進場（半個來回）與第 2 天換月（一個來回）
    x = tss.pnl(b, np.ones(4), np.ones(4))
    assert x == pytest.approx([0.011 - c / 2, 0.022, 0.033 - c, 0.044])
    # 只留倉過夜：每天一個來回，換月那天不另外扣（收盤才進新合約）
    x = tss.pnl(b, np.ones(4), np.zeros(4))
    assert x == pytest.approx([0.01 - c, 0.02 - c, 0.03 - c, 0.04 - c])
    # 第 1 天開盤翻多抱到底：開盤進場半個來回，第 2 天換月帶過去一個來回
    x = tss.pnl(b, np.array([0, 0, 1, 1.0]), np.array([0, 1, 1, 1.0]))
    assert x == pytest.approx([0.0, 0.002 - c / 2, 0.033 - c, 0.044])


def test_systems_definitions():
    b = fake_b(seed=7)
    sy = tss.systems(b)
    assert sy["S1 每晚留倉"] == pytest.approx(b["O"] - tss.COST)
    assert sy["S3 偏多才留倉過夜"] == pytest.approx(np.where(b["s2"] == 1, b["O"] - tss.COST, 0.0))
    w = tss.vol_weights(b["O"])
    assert ((w >= 0) & (w <= 1)).all() and (w[:tss.VOL_WIN] == 0).all()
    assert sy["S4 S3＋依風險調口數"] == pytest.approx(np.where(b["s2"] == 1, w * (b["O"] - tss.COST), 0.0))
    s2 = sy["S2 偏多才抱"]
    on = (b["s1"] == 1) & (b["s2"] == 1) & (np.concatenate([[np.nan], b["s1"][:-1]]) == 1)
    assert s2[on] == pytest.approx((b["O"] + b["D"])[on])                     # 一直偏多的日子沒有成本
    assert set(sy) == {"S0 一直抱", "S1 每晚留倉", "S2 偏多才抱", "S3 偏多才留倉過夜", "S4 S3＋依風險調口數"}


def test_trailing_sd_does_not_peek():
    O = np.random.default_rng(8).normal(0, 0.01, 300)
    a = tss.trailing_sd(O)
    O2 = O.copy()
    O2[200:] *= 5
    z = tss.trailing_sd(O2)
    assert np.array_equal(a[:201], z[:201], equal_nan=True) and a[201] != z[201]
    assert a[60] == pytest.approx(np.std(O[:60], ddof=1)) and np.isnan(a[59])


def test_metrics_by_hand():
    x = np.array([10, -30, 5, -10, 40]) / tss.PTS
    m = tss.metrics(x, ["2020-01-01", "2020-06-01", "2021-01-01", "2021-02-01", "2022-01-01"])
    assert m["max_dd"] == pytest.approx(-35.0) and m["worst_day"] == pytest.approx(-30.0)
    assert m["worst_year"] == ["2020", pytest.approx(-20.0)] and m["by_year"]["2022"] == pytest.approx(40.0)
    assert m["equity_for_worst"] == pytest.approx(30 * 10 / 0.10) and m["exposure"] == 1.0
    assert m["pts_year"] == pytest.approx(np.mean([10, -30, 5, -10, 40]) * 252)
    assert tss.metrics(np.array([-50, 20, -10]) / tss.PTS, ["2020-01-01"] * 3)["max_dd"] == pytest.approx(-50.0)   # 一開始就賠也算回落（起點是 0）


# ── 執行時點 ──────────────────────────────────────────────────────

def _day(d: str, base: float):
    return [{"date": d, "hhmm": h, "open": base + h / 10000, "close": base + h / 1000} for h in (846, 900, 1340, 1345)]


def _night(d: str, o: float, c: float, complete: bool = True):
    rows = [{"date": d, "seq": 1, "hhmm": 1501, "open": o, "close": o}]
    rows.append({"date": d, "seq": 840, "hhmm": 500 if complete else 459, "open": c, "close": c})
    return rows


def test_execution_prices_are_exact_and_skips_apply():
    day_rows = _day("2026-01-05", 20000) + _day("2026-01-06", 20100) + _day("2026-01-07", 20200) + _day("2026-01-21", 20300) + _day("2026-01-22", 20400)
    night_rows = _night("2026-01-05", 20010, 20050) + _night("2026-01-06", 20110, 20150, complete=False) + _night("2026-01-07", 20210, 20250) \
        + _night("2026-01-21", 20310, 20350)                                  # 01-06 夜盤不完整、01-21 是月結算日（第三個週三）
    ex = tss.execution(day_rows, night_rows)
    assert ex["days"] == 2                                                     # 01-05→01-06、01-07→01-21
    c = ex["combos"]
    e1345, x0845 = 20000 + 1.345, 20100 + 0.0846
    first = (x0845 / e1345 - 1) * tss.PTS
    e1500_2, x0500_2 = 20210, 20250
    second_n = (x0500_2 / e1500_2 - 1) * tss.PTS
    assert c["1345->0845"]["n"] == 2 and c["1345->0845"]["mean"] == pytest.approx(np.mean([first, (20300.0846 / 20201.345 - 1) * tss.PTS]))
    assert c["1500->0500"]["mean"] == pytest.approx(np.mean([(20050 / 20010 - 1) * tss.PTS, second_n]))
    assert c["1340->0900"]["mean"] == pytest.approx(np.mean([(20100.9 / 20001.34 - 1) * tss.PTS, (20300.9 / 20201.34 - 1) * tss.PTS]))
    assert c["1345->0845"]["net"] == pytest.approx(c["1345->0845"]["mean"] - 4.0)
    assert len(c) == 9 and tss.settlement_day("2026-01-21") and not tss.settlement_day("2026-01-14")


# ── 全部、只跑一次、離線 ─────────────────────────────────────────

def test_run_end_to_end_and_report():
    days, contracts = world()
    r = tss.run(days, contracts, _day("2026-01-05", 20000) + _day("2026-01-06", 20100), _night("2026-01-05", 20010, 20050))
    json.dumps(r)
    assert set(r["verdict"]) == {"H1", "H2", "H3"} and r["states"]["long"] + r["states"]["short"] + r["states"]["unknown"] == r["n"]
    txt = tss.format_report(r)
    assert "H1 偏多時日盤做多" in txt and "S3 偏多才留倉過夜" in txt and "1345->0845" in txt


def test_the_study_runs_only_once(monkeypatch, tmp_path, capsys):
    path = tmp_path / "ts.json"
    monkeypatch.setattr(tss, "RESULT_PATH", path)
    path.write_text(json.dumps(tss.run(*world())), encoding="utf-8")

    def boom(*a, **k):
        raise AssertionError("已經跑過，不該再讀資料")
    monkeypatch.setattr(dt, "load_tx", boom)
    assert tss.main([]) == 0
    assert "只跑一次" in capsys.readouterr().out


def test_offline_only():
    root = Path(__file__).resolve().parent.parent
    for d in ("strategies", "api", "risk"):
        for f in (root / d).glob("*.py"):
            assert "trend_session_study" not in f.read_text(encoding="utf-8"), f
    for f in (root / "core").glob("*.py"):
        if f.name != "trend_session_study.py":
            assert "trend_session_study" not in f.read_text(encoding="utf-8"), f
    assert "trend_session_study" not in (root / "main.py").read_text(encoding="utf-8")
