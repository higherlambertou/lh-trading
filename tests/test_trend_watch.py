"""中長期趨勢（update.md 發現 84）：三取二、翻轉才通知、只有正式盤記狀態、不偷看、不得被交易路徑引用。"""
from __future__ import annotations

import ast
import asyncio
import json
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pytest

import core.trend_watch as tw

ROOT = Path(__file__).resolve().parent.parent


def days(n):
    d0 = date(2025, 1, 1)
    return [(d0 + timedelta(days=i)).isoformat() for i in range(n)]


def up(n=300):
    return np.linspace(100.0, 200.0, n)


def down(n=300):
    return np.linspace(200.0, 100.0, n)


@pytest.fixture
def sent(monkeypatch):
    out = []
    monkeypatch.setattr(tw, "notify", lambda title, body, **kw: out.append((title, body, kw)))
    return out


def test_trending_up_and_down():
    r = tw.analyze(days(300), up())
    assert r["side"] == 1 and all(v["side"] == 1 for v in r["indicators"].values())
    assert r["dist_ma200"] > 0 and r["from_high"] == 0 and r["returns"]["1y"] > 0
    r = tw.analyze(days(300), down())
    assert r["side"] == -1 and r["from_high"] < 0 and r["returns"]["3m"] < 0
    assert tw.analyze(days(199), up(199)) is None


def test_majority_of_three_ma60_does_not_vote():
    s = {k: np.array([1.0]) for k in ("ma200", "mom120", "ch55", "ma60")}
    s["ch55"][0] = -1
    s["ma60"][0] = -1
    assert tw.verdicts(s)[0] == 1
    s["mom120"][0] = -1
    s["ma60"][0] = 1
    assert tw.verdicts(s)[0] == -1
    s["ch55"][0] = np.nan
    assert np.isnan(tw.verdicts(s)[0])


def test_since_and_no_lookahead():
    c = np.concatenate([up(300), np.linspace(200, 90, 150)])
    d = days(len(c))
    full = tw.analyze(d, c)
    assert full["side"] == -1
    flip = d.index(full["since"])
    assert tw.analyze(d[:flip], c[:flip])["side"] == 1                     # 翻轉前一天還是偏多
    assert tw.analyze(d[:flip + 1], c[:flip + 1])["since"] == full["since"]  # 之後的資料不改變翻轉日


def test_notifies_only_on_flip_and_never_twice(tmp_path, sent):
    p = tmp_path / "s.json"
    r = tw.analyze(days(300), up())
    assert not tw.check_flip(r, p) and sent == []                          # 第一次只記基準
    assert not tw.check_flip(r, p)
    later = {**tw.analyze(days(300), down()), "date": "2027-01-05", "close": 36826}
    assert tw.check_flip(later, p) and len(sent) == 1
    title, body, kw = sent[0]
    assert "偏多 → 偏空" in title and "200 日線 空" in body and "沒有下單" in body and "季線" not in body
    assert kw["key"] == "trend:tx:2027-01-05"
    assert not tw.check_flip(later, p) and len(sent) == 1
    older = {**r, "date": "2026-01-01"}
    assert not tw.check_flip(older, p) and json.loads(p.read_text())["side"] == -1   # 舊資料不能把狀態翻回去


def test_broken_state_file_is_baseline(tmp_path, sent):
    p = tmp_path / "s.json"
    p.write_text("not json")
    assert not tw.check_flip(tw.analyze(days(300), up()), p) and sent == []
    assert json.loads(p.read_text())["side"] == 1


def write_tx(directory, dates, closes):
    directory.mkdir(parents=True, exist_ok=True)
    lines = ["交易日期,契約,到期月份(週別),開盤價,收盤價,成交量,交易時段"]
    lines += [f"{d.replace('-', '/')},TX,202712,{c:.2f},{c:.2f},100,一般" for d, c in zip(dates, closes)]
    (directory / "tx_2026_01.csv").write_text("\n".join(lines) + "\n", encoding="cp950")


def test_reads_tx_files_caches_and_only_live_keeps_state(tmp_path, sent, monkeypatch):
    d = tmp_path / "tx"
    w = tw.TrendWatch(d, tmp_path / "s.json")
    assert w.result() is None
    write_tx(d, days(260), up(260) * 100)
    r = w.result()
    assert r["side"] == 1 and r["close"] == pytest.approx(20000) and r["date"] == days(260)[-1]
    calls = []
    monkeypatch.setattr(tw, "compute", lambda directory: calls.append(1))
    assert w.result() is r and calls == []                                  # 檔案沒變不重算
    monkeypatch.setenv("SIMULATION", "true")
    w.tick()
    assert not (tmp_path / "s.json").exists()
    monkeypatch.setenv("SIMULATION", "false")
    w.tick()
    assert (tmp_path / "s.json").exists()


def test_errors_are_swallowed(tmp_path, monkeypatch):
    w = tw.TrendWatch(tmp_path, tmp_path / "s.json")
    monkeypatch.setattr(w, "result", lambda: (_ for _ in ()).throw(RuntimeError("x")))
    w.tick()


def test_display_only():
    def imports(path):
        out = set()
        for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(n, ast.Import):
                out |= {a.name for a in n.names}
            elif isinstance(n, ast.ImportFrom) and n.module:
                out |= {n.module} | {f"{n.module}.{a.name}" for a in n.names}
        return out

    for p in [*(ROOT / "strategies").glob("*.py"), ROOT / "api" / "routes_order.py", ROOT / "api" / "routes_position.py",
              ROOT / "core" / "manual_monitor.py", ROOT / "core" / "position_size.py", ROOT / "core" / "precheck.py",
              ROOT / "core" / "broker.py", ROOT / "core" / "protection.py"]:
        assert not [m for m in imports(p) if "trend_watch" in m], p
    assert not [m for m in imports(ROOT / "core" / "trend_watch.py")
                if m.startswith(("strategies", "core.broker", "core.manual_monitor", "api"))]


@pytest.mark.parametrize("seed", range(25))
def test_flip_level_matches_brute_force(seed):
    """翻轉價：明天收盤在它上面就偏多、下面就偏空（和把那個價接上去重算一次一致）。"""
    rng = np.random.default_rng(seed)
    c = 100 * np.cumprod(1 + rng.normal(0.001 if seed % 2 else -0.001, 0.02, 320))
    d = days(321)
    level = tw.flip_level(c, tw.signals(c)["ch55"][-1])
    for p in (level * 1.001, level * 0.999, level * 1.3, level * 0.7):
        got = tw.analyze(d, np.append(c, p))["side"]
        assert got == (1 if p > level else -1), (seed, p, level)


def test_flip_text():
    assert tw.flip_text({"side": -1, "flip_price": 40000.4, "flip_pct": 0.0861}) == "日盤收盤站上 40,000（+8.6%）才翻多"
    assert tw.flip_text({"side": 1, "flip_price": 35000, "flip_pct": -0.05}) == "日盤收盤跌破 35,000（-5.0%）才翻空"
    assert tw.flip_text({"side": 1}) == ""
