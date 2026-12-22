"""「非常明確」爆量訊號加小停利的離線檢驗（update.md 發現 88）：登記的常數、極端門檻與量比有套用、植入的延續找得到、沒有延續時假陽性低、只跑一次、離線專用。"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

import core.signal_clear_study as cs
import core.signal_rules as sr
import core.signal_study as ss
from test_signal_study import hhmm_of

N = ss.N_MIN


def synth(days: int, seed: int, drift: float = 0.0, burst_prob: float = 0.8, sigma: float = 0.00018, jump: float = 0.0040, vol_mult: float = 30.0):
    """同 test_signal_study.synth，但一分鐘內跳 jump（預設 0.40%＝約 188 點）、成交量 ×vol_mult，才夠到登記的極端門檻（100／150 點、量比 3／5）。"""
    rng = np.random.default_rng(seed)
    rows = []
    for d in range(days):
        date = f"{2020 + d // 250}-{(d % 250) // 21 + 1:02d}-{(d % 21) + 1:02d}"
        r = rng.normal(0, sigma, N)
        v = 300 * np.exp(rng.normal(0, 0.35, N))
        if rng.random() < burst_prob:
            m0 = int(rng.integers(40, 250))
            r[m0] += jump
            v[m0] *= vol_mult
            r[m0 + 1:m0 + 16] += drift / 15
        c = 47000.0 * np.cumprod(1 + r)
        o = np.concatenate([[47000.0], c[:-1]])
        for i in range(N):
            rows.append({"date": date, "hhmm": hhmm_of(i), "open": float(o[i]), "high": float(max(o[i], c[i]) * 1.00005), "low": float(min(o[i], c[i]) * 0.99995),
                         "close": float(c[i]), "volume": float(v[i])})
    return rows


@pytest.fixture(autouse=True)
def _cost(monkeypatch):
    monkeypatch.setenv("SHADOW_COST_PTS", "4")


def test_the_registered_constants_are_unchanged():
    assert cs.POINTS == (100, 150) and cs.VOL_RATIOS == (3.0, 5.0) and cs.TP_GRID == (20, 30) and cs.SL_GRID == (30, 50)
    assert cs.T_CRIT == 2.74 and cs.MIN_EVENTS == 100 and sr.MAX_HOLD == 30 and sr.W == 5 and sr.COOLDOWN == 30
    assert len(cs.POINTS) * len(cs.VOL_RATIOS) * len(cs.TP_GRID) * len(cs.SL_GRID) == 16


def test_stricter_thresholds_are_applied():
    p = ss.build_panel(synth(60, seed=3, burst_prob=1.0, jump=0.0040))
    ratio = ss.ratios(p)
    for pts, vr in ((100, 3.0), (150, 3.0), (100, 5.0), (150, 5.0)):
        ev = cs.find_events(p, ratio, pts, vr)
        assert ev and all(abs(e.move) >= pts / sr.REF_PRICE and e.ratio >= vr for _, e in ev)           # 每個事件都真的達到登記的門檻
    small = ss.build_panel(synth(60, seed=3, burst_prob=1.0, jump=0.0005))                                # 0.05%≈24 點：遠不到 100 點門檻
    assert cs.find_events(small, ss.ratios(small), 100, 3.0) == []
    weak_vol = ss.build_panel(synth(60, seed=3, burst_prob=1.0, jump=0.0040, vol_mult=1.0))              # 量沒放大：量比門檻擋掉
    assert cs.find_events(weak_vol, ss.ratios(weak_vol), 100, 3.0) == []


def test_a_planted_continuation_passes_and_a_null_does_not():
    res = cs.run(synth(240, seed=1, drift=0.0030))
    assert res["passes"] and "有線索" in res["verdict"] and len(res["tests"]) == 16
    s = res["tests"][res["passes"][0]]
    assert s["n"] >= cs.MIN_EVENTS and s["t"] >= cs.T_CRIT and s["half1"] > 0 and s["half2"] > 0 and s["mean_net_pts"] > s["control_net_pts"] + 10
    assert s["mean_gross_pts"] - s["mean_net_pts"] == pytest.approx(4.0, abs=0.05)                              # 成本每筆來回 4 點、只扣一次
    null = cs.run(synth(240, seed=2, drift=0.0))
    assert null["passes"] == [] and "沒有任何檢定過關" in null["verdict"]
    done = [x for x in null["tests"].values() if x.get("n")]
    assert done and all(x["t"] < cs.T_CRIT for x in done)
    json.dumps(res)
    assert "門檻 100 點、量比 ≥ 3" in cs.format_report(res)


def test_false_positive_rate_under_the_null(monkeypatch):
    """沒有延續、成本 0：20 次獨立重複，16 個檢定的家族誤報不超過名目 5% 太多。"""
    monkeypatch.setenv("SHADOW_COST_PTS", "0")
    hits = sum(bool(cs.run(synth(140, seed=500 + i, drift=0.0, burst_prob=1.0, sigma=0.00040))["passes"]) for i in range(20))
    assert hits <= 3, hits


def test_pass_needs_every_condition():
    def res(by_day):
        return [(d, sr.Bracket("tp", x + 0.0004, x, 3)) for d, xs in by_day.items() for x in xs]
    good = cs.stats(res({d: [0.0030, 0.0032] for d in range(60)}))
    assert good["pass"] is True
    assert cs.stats(res({d: [0.0006, 0.0007] for d in range(30)}))["pass"] is False                               # 60 筆 < 100
    split = cs.stats(res({**{d: [0.0030, 0.0032] for d in range(30)}, **{d: [-0.0001, -0.0002] for d in range(30, 60)}}))
    assert split["t"] >= cs.T_CRIT and split["half2"] < 0 and split["pass"] is False                              # 兩半不同號
    z = np.random.default_rng(0).normal(0.0002, 0.003, 120)
    weak = cs.stats(res({d: [float(z[2 * d]), float(z[2 * d + 1])] for d in range(60)}))
    assert weak["n"] == 120 and weak["t"] < cs.T_CRIT and weak["pass"] is False
    assert cs.stats([]) == {"n": 0, "pass": False}


def test_the_study_runs_only_once(monkeypatch, tmp_path, capsys):
    path = tmp_path / "clear.json"
    monkeypatch.setattr(cs, "RESULT_PATH", path)
    path.write_text(json.dumps(cs.run(synth(30, seed=8, drift=0.003))))

    class Boom:
        def __init__(self, *a, **k):
            raise AssertionError("已經跑過，不該再讀資料庫")

    import core.market_store as ms
    monkeypatch.setattr(ms, "MarketStore", Boom)
    assert cs.main([]) == 0
    assert "只跑一次" in capsys.readouterr().out


def test_offline_only():
    root = Path(__file__).resolve().parent.parent
    for d in ("strategies", "api", "risk"):
        for f in (root / d).glob("*.py"):
            assert "signal_clear_study" not in f.read_text(encoding="utf-8"), f
    for f in (root / "core").glob("*.py"):
        if f.name != "signal_clear_study.py":
            assert "signal_clear_study" not in f.read_text(encoding="utf-8"), f
    main_py = (root / "main.py").read_text(encoding="utf-8")
    assert "signal_clear_study" not in main_py
