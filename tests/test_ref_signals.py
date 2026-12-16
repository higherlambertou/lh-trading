"""參考訊號的即時引擎（update.md 發現 83）：記錄不重複、只通知新鮮的、只用收完的分鐘、結算、缺資料不計、API、不得被交易路徑引用。
用假的 flow_1m、暫存資料庫與假的 notify。"""
from __future__ import annotations

import ast
import asyncio
import json
from pathlib import Path

import numpy as np
import pytest

import core.ref_rules as rr
import core.ref_signals as rs
import core.signal_shadow as sh

ROOT = Path(__file__).resolve().parent.parent
P = 47000.0
TODAY = "2026-10-14"
START = sh.session_start_ts("day", TODAY)


def bar(start, m, close, o=None, h=None, lo=None):
    o = close if o is None else o
    return {"ts": start + 60 * m, "open": o, "high": h or max(o, close), "low": lo or min(o, close), "close": close,
            "buy_vol": 50, "sell_vol": 50, "unk_vol": 0}


def prior():
    s = sh.session_start_ts("day", "2026-10-13")
    return [bar(s, m, P + (10 if m % 2 else 0)) for m in range(rr.N_DAY)]


class Flow:
    def __init__(self, rows):
        self.all = rows

    def flow_1m(self, code, since_ts=None, until_ts=None):
        return [r for r in self.all if (since_ts is None or r["ts"] >= since_ts) and (until_ts is None or r["ts"] < until_ts)]


def today(n=120):
    """開盤 15 分在 P±10，第 20 分鐘突破做多，之後一路小漲。"""
    out = [bar(START, m, P + (10 if m % 2 else 0)) for m in range(20)]
    out += [bar(START, m, P + 30 + (m - 20) * 1.0) for m in range(20, n)]
    return out


@pytest.fixture
def env(tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr(rs, "notify", lambda title, body, **kw: sent.append((title, body, kw)))
    monkeypatch.delenv("REF_SIGNAL_NOTIFY", raising=False)
    hist = tmp_path / "h.json"
    hist.write_text(json.dumps({"first": "2020-03-02", "last": "2026-12-16", "rules": {
        "orb": {"n": 2494, "win": 0.531, "net": -5.3, "rand_win": 0.528, "rand_net": -5.2}}}), encoding="utf-8")
    eng = rs.RefEngine(rs.RefStore(tmp_path / "s.db"), hist)
    return eng, sent, hist


def check(eng, now, flow):
    return asyncio.run(eng.check(now, flow))


def test_detects_records_once_and_notifies_with_record(env):
    eng, sent, _ = env
    flow = Flow(prior() + today())
    now = START + 60 * 21 + 5
    new = check(eng, now, flow)
    orb = [x for x in new if x["rule"] == "orb"]
    assert len(orb) == 1 and orb[0]["direction"] == 1 and orb[0]["m"] == 20
    assert orb[0]["tp"] > orb[0]["price"] > orb[0]["sl"]
    mine = [s for s in sent if "開盤區間突破" in s[0]]
    assert len(mine) == 1 and "做多" in mine[0][0]
    body = mine[0][1]
    assert "2,494 次" in body and "隨機方向 53%" in body and "-5 點" in body and "沒有下單" in body
    assert mine[0][2]["key"] == f"ref:orb:{START + 1200}"
    n = len(sent)
    assert check(eng, now + 15, flow) == [] and len(sent) == n


def test_unfinished_minute_is_not_used(env):
    eng, _, _ = env
    flow = Flow(prior() + today())
    assert not [x for x in check(eng, START + 60 * 20 + 30, flow) if x["rule"] == "orb"]        # 第 20 分鐘還沒收完


def test_stale_signals_are_recorded_but_not_notified(env):
    eng, sent, _ = env
    new = check(eng, START + 60 * 21 + rs.FRESH_SEC + 30, Flow(prior() + today()))
    assert [x for x in new if x["rule"] == "orb"] and not [s for s in sent if "開盤區間" in s[0]]


def test_notify_env_filters_rules(env, monkeypatch):
    eng, sent, _ = env
    monkeypatch.setenv("REF_SIGNAL_NOTIFY", "off")
    assert check(eng, START + 60 * 21 + 5, Flow(prior() + today())) and sent == []
    monkeypatch.setenv("REF_SIGNAL_NOTIFY", "ma, vwap ,xx")
    assert rs.notify_rules() == {"ma", "vwap"}
    monkeypatch.delenv("REF_SIGNAL_NOTIFY")
    assert rs.notify_rules() == set(rr.RULES)


def test_finalizes_after_hold_and_scores(env):
    eng, _, hist = env
    flow = Flow(prior() + today())
    check(eng, START + 60 * 21 + 5, flow)
    end = START + 60 * (21 + rr.HOLD)
    check(eng, end + 60, flow)
    assert [r for r in eng.store.rows() if r["rule"] == "orb"][0]["done"] == 0                  # 還在等寬限
    check(eng, end + rs.DONE_GRACE_SEC + 5, flow)
    r = [r for r in eng.store.rows() if r["rule"] == "orb"][0]
    assert r["done"] == 1 and r["net"] is not None and r["reason"] in ("tp", "sl", "time")
    snap = rs.snapshot(end + 600, eng.store, hist)
    assert snap["today"] and snap["day"] == TODAY and snap["rules"]["orb"]["forward"]["n"] == 1
    assert snap["rules"]["orb"]["history"]["n"] == 2494 and snap["signals"][0]["tp"] is not None


def test_missing_data_is_not_scored_as_flat(env):
    eng, _, _ = env
    check(eng, START + 60 * 21 + 5, Flow(prior() + today()))
    check(eng, START + 3600 * 6, Flow(prior() + today(25)))                                    # 後端之後沒開
    r = [r for r in eng.store.rows() if r["rule"] == "orb"][0]
    assert r["done"] == 1 and r["net"] is None


def test_no_sigma_means_no_levels_and_no_score(env):
    eng, sent, _ = env
    new = check(eng, START + 60 * 21 + 5, Flow(today()))                                       # 沒有前一天 → σ 不夠
    orb = [x for x in new if x["rule"] == "orb"][0]
    assert orb["tp"] is None and "不給停損停利" in [s for s in sent if "開盤區間" in s[0]][0][1]
    assert [r for r in eng.store.rows() if r["rule"] == "orb"][0]["done"] == 1


def test_weekend_and_errors_are_quiet(env):
    eng, sent, _ = env
    sat = sh.session_start_ts("day", "2026-10-17")
    assert check(eng, sat + 3600, Flow(today())) == []

    class Boom:
        def flow_1m(self, *a, **k):
            raise RuntimeError("x")

    assert check(eng, START + 3600, Boom()) == [] and sent == []


def test_only_live_data_and_display_only():
    """交易路徑不得引用參考訊號；參考訊號不得引用券商、策略、下單。"""
    def imports(path):
        out = set()
        for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(n, ast.Import):
                out |= {a.name for a in n.names}
            elif isinstance(n, ast.ImportFrom) and n.module:
                out |= {n.module} | {f"{n.module}.{a.name}" for a in n.names}
        return out

    trading = [*(ROOT / "strategies").glob("*.py"), ROOT / "api" / "routes_order.py", ROOT / "api" / "routes_position.py",
               ROOT / "core" / "manual_monitor.py", ROOT / "core" / "position_size.py", ROOT / "core" / "precheck.py",
               ROOT / "core" / "broker.py", ROOT / "core" / "protection.py"]
    for p in trading:
        assert not [m for m in imports(p) if "ref_signals" in m or "ref_rules" in m], p
    for name in ("ref_rules", "ref_signals", "ref_history"):
        bad = [m for m in imports(ROOT / "core" / f"{name}.py")
               if m.startswith(("strategies", "core.broker", "core.manual_monitor", "api"))]
        assert bad == [], (name, bad)
