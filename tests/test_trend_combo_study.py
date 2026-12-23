"""三取二趨勢合成的檢驗（core/trend_combo_study.py，發現 85）：植入趨勢找得到、隨機漫步假陽性少、不偷看、只跑一次。"""
from __future__ import annotations

from pathlib import Path

import numpy as np

import core.trend_combo_study as tc
import core.trend_study as ts
from test_trend_study import make_contracts

ROOT = Path(__file__).resolve().parent.parent


def regime_returns(n, seed, drift=0.004, block=300, vol=0.01):
    rng = np.random.default_rng(seed)
    sign = np.repeat([1, -1] * (n // block), block)[:n]
    return list(sign * drift + rng.normal(0, vol, len(sign)))


def test_combo_is_the_majority_of_the_three_and_waits_for_all():
    rng = np.random.default_rng(1)
    c = np.cumprod(1 + rng.normal(0, 0.02, 500))
    s = tc.combo_signal(c)
    parts = [fn(c) for fn in ts.SIGNALS.values()]
    assert np.isnan(s[:ts.MA_WINDOW - 1]).all()
    for j in range(ts.MA_WINDOW - 1, 500):
        assert s[j] == (1 if sum(p[j] > 0 for p in parts) >= 2 else -1)


def test_same_definition_as_the_dashboard_card():
    from core import trend_watch
    c = np.cumprod(1 + np.random.default_rng(3).normal(0, 0.02, 600))
    np.testing.assert_array_equal(tc.combo_signal(c)[ts.MA_WINDOW:], trend_watch.verdicts(trend_watch.signals(c))[ts.MA_WINDOW:])


def test_planted_trends_are_found():
    r = tc.study(make_contracts(regime_returns(3000, 7)))
    assert r["verdict"] == "過關" and r["alpha_pct_per_year"] > 20 and r["long_pct_per_year"] > 0 and r["short_pct_per_year"] > 0


def test_random_walks_rarely_pass():
    rng = np.random.default_rng(11)
    passed = sum(tc.study(make_contracts(list(rng.normal(0.0003, 0.012, 1200))))["verdict"] == "過關" for _ in range(60))
    assert passed <= 3


def test_changing_the_future_does_not_change_earlier_positions():
    base = regime_returns(900, 5)
    changed = base[:600] + [-x for x in base[600:]]
    a, b = (ts.positions_from_signal(tc.combo_signal(ts.build_series(make_contracts(r))["close_index"])) for r in (base, changed))
    np.testing.assert_array_equal(a[:600], b[:600])


def test_judge_needs_all_three_conditions():
    assert tc.judge(0.1, 2.6, 0.1, 0.1) == "過關"
    assert tc.judge(0.1, 2.6, -0.1, 0.2) == "線索" and tc.judge(0.1, 2.4, 0.1, 0.1) == "線索"
    assert tc.judge(0.1, 1.9, 0.1, 0.1) == "沒有" and tc.judge(-0.1, -3.0, -0.1, -0.1) == "沒有"
    assert (tc.Z_PASS, tc.Z_HINT) == (2.50, 2.0)


def test_runs_only_once(tmp_path, monkeypatch):
    monkeypatch.setattr(tc, "OUT", tmp_path / "r.json")
    (tmp_path / "r.json").write_text("{}")
    monkeypatch.setattr(tc, "study", lambda c: (_ for _ in ()).throw(AssertionError("不該重跑")))
    assert tc.main() == 1


def test_offline_only():
    for f in [*ROOT.glob("strategies/*.py"), *ROOT.glob("core/*.py"), *ROOT.glob("api/*.py"), ROOT / "main.py"]:
        if f.name not in ("trend_combo_study.py", "limit_cycle_study.py", "trend_session_study.py"):   # 後兩個是另外的離線研究，借用同一份三取二訊號
            assert "trend_combo_study" not in f.read_text(encoding="utf-8"), f
