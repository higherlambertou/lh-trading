"""價外限價進場＋停利的檢驗（core/limit_cycle_study.py，發現 87）：成交規則逐項對、不偷看、隨機漫步假陽性少、偷看的金絲雀抓得到、只跑一次。"""
from __future__ import annotations

from datetime import date
from pathlib import Path

import numpy as np
import pytest

import core.limit_cycle_study as lc
from test_trend_study import TX_HEAD, tx_csv, weekdays

ROOT = Path(__file__).resolve().parent.parent
P = 10000.0                      # 價位；σ 設 0.01 → 1σ＝100 點
N = 40


def make_S(bars=None, n=N):
    """平的 K 棒（一直是 P），bars＝{日: (開, 高, 低, 收)} 覆蓋。"""
    O, H, L, C = (np.full(n, P) for _ in range(4))
    for i, (o, h, l, c) in (bars or {}).items():
        O[i], H[i], L[i], C[i] = o, h, l, c
    return {"dates": [str(i) for i in range(n)], "O": O, "H": H, "L": L, "C": C, "valid": np.ones(n, bool), "roll": np.zeros(n, bool)}


def run(bars=None, mode="limit", side=1, depth=1.0, take=1.0, stop=2.0, flip_at=None, S=None):
    S = S or make_S(bars)
    sig = np.full(len(S["C"]), float(side))
    if flip_at is not None:
        sig[flip_at:] = -side
    sg = np.full(len(S["C"]), 0.01)
    return lc.simulate(S, sig, sg, side, mode, depth, take, stop)


I0 = lc.SIGMA_WINDOW + 1          # 第一個會交易的日子（21）：前一日 20 的收盤是 P


def tail(i, price):
    return {j: (price, price, price, price) for j in range(i, N)}


def c2(x):
    return lc.SIDE_COST / x


# ── 成交規則 ─────────────────────────────────────────────────────

def test_a_limit_buy_that_only_touches_the_price_does_not_fill():
    r = run({I0: (P, P, P - 100, P)})                     # 最低價剛好等於限價 9,900：不算成交
    assert r["trades"] == [] and r["orders"] > 0 and r["r"][I0] == 0.0


def test_a_limit_buy_fills_at_its_price_when_traded_one_point_through_but_takes_no_profit_that_day():
    fill = P - 100
    r = run({I0: (P, P + 300, P - 101, fill + 50), I0 + 1: (fill + 50, fill + 60, fill + 40, fill + 55)})
    assert r["r"][I0] == pytest.approx(50 / fill - c2(fill))     # 當天收在成交價 +50，不計停利（最高價雖然到 10,300）
    assert r["r"][I0 + 1] == pytest.approx(5 / (fill + 50) - 0.0)  # 隔天還在場內、照收盤盯市（沒有當天就停利出場）


def test_on_the_fill_day_take_profit_counts_only_when_the_close_finished_above_it():
    fill = P - 100
    tp = fill + 100
    done = run({I0: (P, P + 300, P - 101, tp + 1), **tail(I0 + 1, tp + 1)})
    assert done["trades"][0]["why"] == "停利" and done["r"][I0] == pytest.approx(100 / fill - c2(fill) - c2(tp))
    open_ = run({I0: (P, P + 300, P - 101, tp - 1), **tail(I0 + 1, fill)})
    assert open_["r"][I0] == pytest.approx((tp - 1 - fill) / fill - c2(fill))


def test_limit_buy_fills_at_the_open_when_the_open_is_already_below_it():
    o = P - 150
    tp = o + 100
    r = run({I0: (o, tp + 1, o - 10, tp)})                        # 開盤就低於限價 → 以開盤價成交；和市價一樣，當天可以停利
    assert r["r"][I0] == pytest.approx(100 / o - c2(o) - c2(tp)) and r["trades"][0]["why"] == "停利"


def test_the_next_day_take_profit_needs_one_point_through_and_gap_over_it_fills_at_the_open():
    fill = P - 100
    base = {I0: (P, P, fill - 1, fill)}
    tp = fill + 100
    touch = run({**base, **tail(I0 + 2, fill), I0 + 1: (fill, tp, fill - 5, fill)})                     # 剛好碰到停利價：不算
    through = run({**base, **tail(I0 + 2, fill), I0 + 1: (fill, tp + 1, fill - 5, fill)})
    gap = run({**base, I0 + 1: (tp + 40, tp + 60, tp + 30, tp + 50)})
    assert touch["trades"] == [] and through["trades"][0]["why"] == "停利"
    assert len(through["trades"]) == 1 and through["orders"] == 1 + (N - (I0 + 2))     # 出場那天不會馬上又掛單進場；隔天起每天重掛
    assert gap["r"][I0 + 1] == pytest.approx((tp + 40 - fill) / fill - c2(tp + 40))


def test_stop_comes_first_when_one_day_touches_both_sides_and_gap_through_the_stop_exits_at_the_open():
    fill = P - 100
    sl = fill - 200
    base = {I0: (P, P, fill - 1, fill)}
    both = run({**base, I0 + 1: (fill, fill + 500, sl - 1, fill)})
    gapdown = run({**base, I0 + 1: (sl - 80, sl - 70, sl - 90, sl - 75)})
    assert both["trades"][0]["why"] == "停損" and both["r"][I0 + 1] == pytest.approx((sl - fill) / fill - c2(sl))
    assert gapdown["r"][I0 + 1] == pytest.approx((sl - 80 - fill) / fill - c2(sl - 80))


def test_a_stop_hit_on_the_fill_day_counts():
    fill = P - 100
    r = run({I0: (P, P, fill - 250, fill - 100)})
    assert r["trades"][0]["why"] == "停損" and r["r"][I0] == pytest.approx(-200 / fill - c2(fill) - c2(fill - 200))


def test_market_entry_can_take_profit_the_same_day_and_pays_both_sides():
    tp = P + 100
    r = run({I0: (P, tp + 1, P - 50, P + 20)}, mode="market")
    assert r["trades"][0]["why"] == "停利" and r["r"][I0] == pytest.approx(100 / P - c2(P) - c2(tp))


def test_signal_flip_exits_at_the_next_open_and_the_order_is_not_placed_when_the_state_is_wrong():
    fill = P - 100
    r = run({I0: (P, P, fill - 1, fill), I0 + 1: (fill + 30, fill + 40, fill + 20, fill + 35)}, flip_at=I0)       # 第 I0 日收盤後訊號翻空
    assert r["trades"][0]["why"] == "翻向" and r["r"][I0 + 1] == pytest.approx(30 / fill - c2(fill + 30))
    assert r["orders"] == 1                                   # 翻空之後不再掛買單


def test_short_side_mirrors_the_long_side():
    fill = P + 100
    r = run({I0: (P, fill + 1, P, fill - 50)}, side=-1)
    assert r["r"][I0] == pytest.approx(50 / fill - c2(fill))
    tp = fill - 100
    r2 = run({I0: (P, fill + 1, P, fill - 50), I0 + 1: (fill - 50, fill - 40, tp - 1, fill - 60)}, side=-1)
    assert r2["trades"][0]["why"] == "停利"


def test_a_limit_sell_that_only_touches_does_not_fill_and_a_one_day_flip_still_exits():
    assert run({I0: (P, P + 100, P, P)}, side=-1)["fills"] == 0                       # 賣單：最高價剛好等於限價 10,100，不算成交
    assert run({I0: (P, P + 101, P, P)}, side=-1)["fills"] == 1
    fill = P - 100
    S = make_S({I0: (P, P, fill - 1, fill), I0 + 1: (fill + 30, fill + 40, fill + 20, fill + 35)})
    sig = np.ones(N)
    sig[I0] = -1                                                                      # 只翻空一天（收盤後的訊號），隔天又翻回來：還是要在隔天開盤出場
    r = lc.simulate(S, sig, np.full(N, 0.01), 1, "limit", 1.0, 1.0)
    assert r["trades"][0]["why"] == "翻向" and r["r"][I0 + 1] == pytest.approx(30 / fill - c2(fill + 30))


def test_rolling_over_while_holding_costs_two_sides_and_a_data_gap_closes_the_position():
    S = make_S({I0: (P, P, P - 101, P - 100)})
    S["roll"][I0 + 1] = True
    r = lc.simulate(S, np.ones(N), np.full(N, 0.01), 1, "limit", 1.0, 1.0)
    base = lc.simulate(make_S({I0: (P, P, P - 101, P - 100)}), np.ones(N), np.full(N, 0.01), 1, "limit", 1.0, 1.0)
    assert r["r"][I0 + 1] - base["r"][I0 + 1] == pytest.approx(-2 * lc.SIDE_COST / (P - 100))
    S2 = make_S({I0: (P, P, P - 101, P - 100)})
    S2["valid"][I0 + 1] = False
    r2 = lc.simulate(S2, np.ones(N), np.full(N, 0.01), 1, "limit", 1.0, 1.0)
    assert np.isnan(r2["r"][I0 + 1]) and r2["trades"][0]["why"] == "資料缺"


def test_the_order_uses_the_sigma_known_at_the_previous_close():
    S = make_S({I0: (P, P, P - 150, P)})                       # 最低價 9,850
    sig = np.ones(N)
    sg = np.full(N, 0.01)
    sg[I0 - 1] = 0.02                                          # 前一日收盤時的 σ＝2% → 1σ＝200 → 限價 9,800：沒碰到
    sg[I0] = 0.01                                              # 當天的 σ（收盤才知道）若被拿去用，限價變 9,900 → 會成交
    assert lc.simulate(S, sig, sg, 1, "limit", 1.0, 1.0)["trades"] == [] and lc.simulate(S, sig, sg, 1, "limit", 1.0, 1.0)["fills"] == 0


# ── 不偷看 ───────────────────────────────────────────────────────

def test_changing_bars_after_a_day_does_not_change_earlier_returns():
    rng = np.random.default_rng(2)
    bars = {i: (P * (1 + rng.normal(0, 0.003)), P * 1.01, P * 0.99, P * (1 + rng.normal(0, 0.004))) for i in range(I0, N)}
    a = run(bars)
    changed = {i: (b if i <= 30 else (P * 1.5, P * 2, P * 0.5, P * 0.9)) for i, b in bars.items()}
    b = run(changed)
    np.testing.assert_array_equal(a["r"][:31], b["r"][:31])


def test_sigma_and_signal_use_only_data_up_to_that_close():
    rng = np.random.default_rng(4)
    c = np.cumprod(1 + rng.normal(0, 0.01, 400))
    c2_ = c.copy()
    c2_[300:] *= 3
    np.testing.assert_array_equal(lc.sigmas(c)[:300], lc.sigmas(c2_)[:300])
    a, b = lc.combo_signal(c), lc.combo_signal(c2_)
    np.testing.assert_array_equal(a[:300], b[:300])


# ── 資料 ─────────────────────────────────────────────────────────

def test_loader_reads_high_and_low_and_skips_after_hours_spreads_and_no_volume(tmp_path):
    def line(d, exp, o, h, l, c, vol=100, session="一般"):
        return f"{d},TX,{exp}  ,{o},{h},{l},{c},0,0.00%,{vol},{c},-,-,-,1,1,,{session},,"
    (tmp_path / "a.csv").write_bytes(tx_csv([
        line("2017/06/01", "201706", 200, 230, 190, 210), line("2017/06/01", "201706", 1, 9, 0.5, 2, session="盤後"),
        line("2017/06/01", "201706/201707", 5, 6, 4, 5), line("2017/06/02", "201706", 200, 230, 190, 210, vol=0)]))
    assert lc.load_ohlc(tmp_path) == {"2017-06-01": {"201706": (200.0, 230.0, 190.0, 210.0)}}


def synth(drifts, seed, vol=0.012, dip=None, steps=1000, start=date(2010, 1, 4)):
    """單一長期合約的 OHLC：一天走 steps 步（布朗運動，步數要夠細：太粗會在穿越限價時「跳過去」，成交價比實際價位高、限價單被系統性地吃虧——
    20 步時零漂移下的平均差達 −3%／年，改 1,000 步就回到 0 附近），開盤＝前一日收盤×(1+小跳空)；高低價取自這條路徑（盤中是 martingale，價外限價沒有隱藏的優勢或劣勢）。drifts＝每天的漂移；dip＝植入的現象：每天盤中先殺到開盤下 dip（收盤不變）。"""
    rng = np.random.default_rng(seed)
    out, pc = {}, 10000.0
    for d, mu in zip(weekdays(len(drifts), start), drifts):
        o = pc * (1 + rng.normal(0, 0.002))
        path = o * np.cumprod(1 + rng.normal(mu / steps, vol / np.sqrt(steps), steps))
        c, h, l = path[-1], max(o, path.max()), min(o, path.min())
        if dip:
            l = min(l, o * (1 - dip))
        out[d.isoformat()] = {"209912": (o, h, l, c)}
        pc = c
    return out


def regimes(n, seed, drift=0.004, block=300):
    return list(np.repeat([1, -1] * (n // block + 1), block)[:n] * drift)


def test_build_is_continuous_across_a_rollover_and_closes_match_the_stitched_index():
    days = [d.isoformat() for d in weekdays(6, date(2020, 3, 2))]
    # 次月合約比近月貴 5%：展期不能冒出假跳空
    contracts = {days[0]: {"202003": (100, 101, 99, 100)}, days[1]: {"202003": (100, 103, 99, 102), "202004": (105, 106, 104, 105)},
                 days[2]: {"202003": (102, 104, 101, 103), "202004": (105, 108, 105, 107)}, days[3]: {"202004": (107, 109, 106, 108)},
                 days[4]: {"202004": (108, 110, 107, 109)}, days[5]: {"202004": (109, 111, 108, 110)}}
    S = lc.build(contracts)
    ts_close = lc.ts.build_series({d: {e: (v[0], v[3]) for e, v in m.items()} for d, m in contracts.items()})["close_index"]
    np.testing.assert_allclose(S["C"], ts_close * 100)                    # 水準＝第一天的真實點數（100）× 串接指數：成本的「點」才有正確的比例
    assert S["C"][0] == 100
    assert S["O"][3] == pytest.approx(S["C"][2])                 # 第 3 日開盤（次月 107）接在第 2 日收盤（次月 107）上，沒有 5% 的假跳空
    assert S["roll"].tolist().count(True) == 1 and S["roll"][3]


# ── 統計 ─────────────────────────────────────────────────────────

def test_hac_mean_matches_the_plain_t_at_lag_zero_and_is_wider_for_persistent_series():
    x = np.random.default_rng(0).normal(0.1, 1, 400)
    m, se, t = lc.hac_mean(x, lag=0)
    assert m == pytest.approx(x.mean()) and se == pytest.approx(x.std(ddof=0) / np.sqrt(400)) and t == pytest.approx(m / se)
    y = np.convolve(np.random.default_rng(1).normal(0, 1, 2000), np.ones(10) / 10, "same")
    assert lc.hac_mean(y, 20)[1] > 2 * lc.hac_mean(y, 0)[1]


def test_judge_needs_the_threshold_and_both_halves_to_agree():
    assert lc.judge(0.1, 2.6, 0.1, 0.1) == "限價較好" and lc.judge(-0.1, -2.6, -0.1, -0.1) == "市價較好"
    assert lc.judge(0.1, 2.4, 0.1, 0.1) == "沒有" and lc.judge(0.1, 2.6, -0.1, 0.1) == "沒有" and lc.judge(-0.1, -2.6, 0.1, -0.1) == "沒有"


# ── 整個檢驗（植入、假陽性、金絲雀）────────────────────────────────

def verdicts(res, side="偏多"):
    return {k: v["verdict"] for k, v in res["sides"][side].items()}


def test_random_walks_rarely_claim_a_difference():
    claims = 0
    for s in range(30):
        res = lc.study(synth(np.zeros(2200), s))
        claims += any(v != "沒有" for v in verdicts(res).values())
    assert claims <= 3                                          # 4 個檢定 Bonferroni 後，30 次裡最多偶爾 1～2 次（實測 40 次中 1 次）


def test_the_peeking_canary_is_caught():
    contracts = synth(np.zeros(2200), 5)
    honest = lc.study(contracts)
    cheat = lc.study(contracts, cheat=True)                      # 限價改掛當天最低價（偷看）
    assert set(verdicts(honest).values()) == {"沒有"}
    assert "限價較好" in verdicts(cheat).values()
    assert all(v["verdict"] is None for v in cheat["sides"]["偏空（描述）"].values())          # 偏空只描述


def test_a_planted_intraday_dip_makes_the_limit_entry_better_when_it_fills():
    """植入：偏多的趨勢裡每天都先殺下去再拉回收漲 → 價外限價每天都成交、成本價比開盤低，應該贏過市價。"""
    contracts = synth(regimes(2400, 9, drift=0.003), 9, vol=0.01, dip=0.02)
    res = lc.study(contracts)
    cells = res["sides"]["偏多"]
    assert set(verdicts(res).values()) == {"限價較好"} and all(v["diff_pct_per_year"] > 50 for v in cells.values())
    assert all(v["limit"]["fill_rate"] > 0.9 for v in cells.values())


# ── 只跑一次、不被交易程式引用 ───────────────────────────────────

def test_runs_only_once(tmp_path, monkeypatch):
    monkeypatch.setattr(lc, "OUT", tmp_path / "r.json")
    (tmp_path / "r.json").write_text("{}")
    monkeypatch.setattr(lc, "study", lambda c: (_ for _ in ()).throw(AssertionError("不該重跑")))
    assert lc.main() == 1


def test_offline_only_and_the_cheat_switch_is_off_in_the_real_run():
    for f in [*ROOT.glob("strategies/*.py"), *ROOT.glob("core/*.py"), *ROOT.glob("api/*.py"), ROOT / "main.py"]:
        if f.name != "limit_cycle_study.py":
            assert "limit_cycle_study" not in f.read_text(encoding="utf-8"), f
    src = (ROOT / "core" / "limit_cycle_study.py").read_text(encoding="utf-8")
    assert "cheat: bool = False" in src and "cheat=True" not in src and "study(load_ohlc(ts.DEFAULT_DIR" in src
