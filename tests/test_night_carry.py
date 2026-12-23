"""夜盤順風單（影子紀錄，update.md 發現 90）：決定的規則、趨勢不偷看、取價精確、缺價不湊、時間線、通知、成績、只在正式盤、離線專用。"""
from __future__ import annotations

import ast
import asyncio
import json
from datetime import date, datetime, time, timedelta
from pathlib import Path

import numpy as np
import pytest

import core.night_carry as nc
import core.trend_combo_study as tc
import core.trend_study as ts
from core.daytrade import TAIPEI

ROOT = Path(__file__).resolve().parent.parent
MON, TUE, WED = date(2026, 12, 21), date(2026, 12, 22), date(2026, 12, 23)


def bar(d: date, hh: int, mm: int, o: float, c: float) -> dict:
    return {"ts": int(nc.at(d, time(hh, mm))), "open": o, "close": c}


class Flow:
    def __init__(self, bars: list[dict]) -> None:
        self.bars = sorted(bars, key=lambda b: b["ts"])

    def __call__(self, a: float, b: float) -> list[dict]:
        return [x for x in self.bars if a <= x["ts"] < b]


def now(d: date, hh: int, mm: int, ss: int = 0) -> datetime:
    return datetime.combine(d, time(hh, mm, ss), TAIPEI)


def engine(tmp_path) -> nc.NightCarry:
    return nc.NightCarry(nc.CarryStore(tmp_path / "signals.db"))


LONG = {"date": "2026-12-18", "side": 1}
SHORT = {"date": "2026-12-18", "side": -1}


def run(e, when, flow, trend=LONG, open_days=None, settle=()):
    """flow 只給「那個時間已經收完的分鐘」（假資料裡有未來的 K 棒，真實的資料庫沒有）。"""
    seen = lambda a, b: [x for x in flow(a, b) if x["ts"] + 60 <= when.timestamp()]   # noqa: E731
    return e.step(when, seen, lambda d: open_days is None or d in open_days, lambda d: d in settle, lambda d: trend)


# ── 決定 ──────────────────────────────────────────────────────

def test_decide_rules():
    assert nc.decide(MON, LONG, False, 1.0) | {} == {"date": "2026-12-21", "trend_date": "2026-12-18", "side": 1, "hold": 1, "reason": "偏多",
                                                      "status": "wait_entry", "decided_at": 1.0, "updated_at": 1.0}
    s = nc.decide(MON, SHORT, False, 1.0)
    assert s["hold"] == 0 and s["reason"] == "偏空" and s["status"] == "wait_entry" and s["side"] == -1   # 偏空也記價
    assert nc.decide(MON, LONG, True, 1.0)["status"] == "skip" and nc.decide(MON, LONG, True, 1.0)["hold"] == 0
    no = nc.decide(MON, None, False, 1.0)
    assert no["hold"] == 0 and no["reason"] == "沒有趨勢資料" and no["status"] == "wait_entry"
    same_day = nc.decide(MON, {"date": "2026-12-21", "side": 1}, False, 1.0)               # 趨勢是 T 當天收盤的：偷看，不用
    assert same_day["hold"] == 0 and same_day["side"] is None and same_day["reason"] == "沒有趨勢資料"
    stale = nc.decide(MON, {"date": "2026-12-13", "side": 1}, False, 1.0)                  # 8 天前
    assert stale["hold"] == 0 and stale["reason"] == "趨勢資料過期"
    ok = nc.decide(MON, {"date": "2026-12-14", "side": 1}, False, 1.0)                     # 剛好 7 天
    assert ok["hold"] == 1


def _contracts(n: int = 320, seed: int = 0, jump_on: str | None = None) -> dict:
    rng = np.random.default_rng(seed)
    out, px, d = {}, 10000.0, date(2025, 6, 2)
    while len(out) < n:
        if d.weekday() < 5:
            px *= float(np.exp(rng.normal(0.0004, 0.01)))
            if jump_on and d.isoformat() == jump_on:
                px *= 0.4
            out[d.isoformat()] = {"202701": (px, px)}
        d += timedelta(days=1)
    return out


def test_trend_asof_uses_only_closes_before_the_day(monkeypatch):
    base = _contracts()
    dates = sorted(base)
    T = dates[-5]
    monkeypatch.setattr(ts, "load_tx_contracts", lambda _d: base)
    a = nc.trend_asof(date.fromisoformat(T))
    S = ts.build_series(base)
    sig = tc.combo_signal(S["close_index"])
    k = S["dates"].index(T)
    assert a == {"date": dates[k - 1], "side": int(sig[k - 1])}                            # 和發現 89 的 s2 同一個定義
    v_before = a["side"]
    crash = _contracts(jump_on=T)                                                          # T 當天崩 60%：T 的決定不能變，T 之後的才變
    monkeypatch.setattr(ts, "load_tx_contracts", lambda _d: crash)
    assert nc.trend_asof(date.fromisoformat(T)) == a
    nxt = nc.trend_asof(date.fromisoformat(dates[-4]))
    assert nxt["date"] == T and (v_before == -1 or nxt["side"] == -1)
    monkeypatch.setattr(ts, "load_tx_contracts", lambda _d: dict(list(base.items())[:50]))
    assert nc.trend_asof(date.fromisoformat(T)) is None                                    # 資料不夠


# ── 取價 ──────────────────────────────────────────────────────

def test_entry_is_the_last_close_in_the_closing_window():
    bars = [bar(MON, 13, 43, 100, 101), bar(MON, 13, 44, 101, 102), bar(MON, 13, 45, 102, 103)]
    assert nc.entry_from(bars) == (bars[-1]["ts"], 103.0)
    assert nc.entry_from(bars[:2]) == (bars[1]["ts"], 102.0)
    assert nc.entry_from([]) is None


def test_exit_is_the_next_day_session_0845_open():
    night = [bar(TUE, 0, 30, 1, 2), bar(TUE, 4, 59, 3, 4)]                               # 前一晚的夜盤（凌晨）不算
    assert nc.exit_from(night) is None                                                    # 還沒有日盤的分鐘：繼續等
    good = night + [bar(TUE, 8, 45, 500, 501), bar(TUE, 8, 46, 502, 503)]
    assert nc.exit_from(good) == ("2026-12-22", good[2]["ts"], 500.0)
    late = night + [bar(TUE, 8, 46, 502, 503)]
    assert nc.exit_from(late) == "missing"                                                # 第一根日盤不是 08:45：缺價，不拿 08:46 湊
    assert nc.exit_from([bar(TUE, 13, 45, 1, 1)]) == "missing"
    assert nc.exit_from([bar(TUE, 13, 46, 1, 1), bar(TUE, 15, 0, 1, 1)]) is None          # 13:46 之後、夜盤都不是日盤


# ── 時間線 ────────────────────────────────────────────────────

def _week() -> list[dict]:
    return [bar(MON, 13, 44, 20000, 20010), bar(MON, 13, 45, 20010, 20020),
            bar(MON, 15, 0, 20030, 20040), bar(TUE, 4, 59, 20060, 20070),
            bar(TUE, 8, 45, 20100, 20090), bar(TUE, 9, 0, 20080, 20085),
            bar(TUE, 13, 45, 20200, 20210), bar(WED, 8, 45, 20150, 20140)]


def test_timeline_decide_notify_entry_exit(tmp_path):
    e, f = engine(tmp_path), Flow(_week())
    assert run(e, now(MON, 13, 34), f) == [] and e.store.get("2026-12-21") is None          # 13:35 前不決定
    msgs = run(e, now(MON, 13, 35), f)
    assert len(msgs) == 1 and "今晚留倉" in msgs[0][0] and "2026-12-18" in msgs[0][1]
    assert "權益" not in msgs[0][1] and "帳號" not in msgs[0][1]                            # 通知不放帳號與權益
    assert run(e, now(MON, 13, 36), f) == []                                               # 同一天不重複
    assert e.store.get("2026-12-21")["status"] == "wait_entry"
    run(e, now(MON, 13, 48), f)                                                            # 收盤後 5 分鐘內還不讀收盤價
    assert e.store.get("2026-12-21")["status"] == "wait_entry"
    run(e, now(MON, 13, 51, 1), f)
    r = e.store.get("2026-12-21")
    assert r["status"] == "wait_exit" and r["entry_price"] == 20020.0
    run(e, now(TUE, 8, 50), f)
    r = e.store.get("2026-12-21")
    assert r["status"] == "done" and r["exit_price"] == 20100.0 and r["exit_date"] == "2026-12-22"
    assert nc.net_pts(r) == pytest.approx(20100 - 20020 - 4)


def test_short_nights_record_prices_but_do_not_notify(tmp_path):
    e, f = engine(tmp_path), Flow(_week())
    assert run(e, now(MON, 13, 35), f, trend=SHORT) == []
    run(e, now(TUE, 9, 0), f, trend=SHORT)
    r = e.store.get("2026-12-21")
    assert r["hold"] == 0 and r["status"] == "done" and nc.net_pts(r) == pytest.approx(76.0)


def test_late_rows_are_not_notified_and_holidays_are_skipped(tmp_path):
    e, f = engine(tmp_path), Flow(_week())
    assert run(e, now(MON, 13, 50), f) == []                                               # 13:44 以後才建立：來不及照做，不通知
    assert e.store.get("2026-12-21")["hold"] == 1
    e2 = engine(tmp_path / "b")
    assert run(e2, now(MON, 13, 40), f, open_days=set()) == [] and e2.store.rows() == []   # 休市日不記
    sat = date(2026, 12, 26)
    assert run(e2, now(sat, 13, 40), f) == [] and e2.store.rows() == []                    # 週末不記


def test_settlement_day_is_recorded_as_skip(tmp_path):
    e = engine(tmp_path)
    assert run(e, now(MON, 13, 40), Flow(_week()), settle={MON}) == []
    r = e.store.get("2026-12-21")
    assert r["status"] == "skip" and r["reason"] == "結算日" and r["hold"] == 0 and e.store.pending() == []


def test_missing_prices_are_not_patched(tmp_path):
    e = engine(tmp_path)
    run(e, now(MON, 13, 40), Flow([]))
    run(e, now(MON, 14, 0), Flow([]))
    r = e.store.get("2026-12-21")
    assert r["status"] == "missing" and "收盤價" in r["note"]
    e2 = engine(tmp_path / "b")
    f = Flow([bar(MON, 13, 45, 1, 20000), bar(TUE, 8, 46, 20100, 20100)])                  # 隔天第一根是 08:46
    run(e2, now(MON, 13, 40), f)
    run(e2, now(TUE, 9, 0), f)
    r = e2.store.get("2026-12-21")
    assert r["status"] == "missing" and "08:45" in r["note"] and r["exit_price"] is None
    e3 = engine(tmp_path / "c")
    f = Flow([bar(MON, 13, 45, 1, 20000)])
    run(e3, now(MON, 13, 40), f)
    run(e3, now(MON + timedelta(days=5), 12, 0), f)
    assert e3.store.get("2026-12-21")["status"] == "wait_exit"                             # 還在等（長假）
    run(e3, now(MON + timedelta(days=10), 0, 1), f)
    assert e3.store.get("2026-12-21")["status"] == "missing"


def test_weekend_hold_exits_monday(tmp_path):
    fri, mon = date(2026, 12, 18), date(2026, 12, 21)
    f = Flow([bar(fri, 13, 45, 1, 20000), bar(date(2026, 12, 19), 4, 59, 1, 20500), bar(mon, 8, 45, 20300, 20310)])
    e = engine(tmp_path)
    run(e, now(fri, 13, 40), f, trend={"date": "2026-12-17", "side": 1})
    run(e, now(date(2026, 12, 19), 6, 0), f)
    assert e.store.get("2026-12-18")["status"] == "wait_exit"
    run(e, now(mon, 8, 50), f)
    r = e.store.get("2026-12-18")
    assert r["exit_date"] == "2026-12-21" and nc.net_pts(r) == pytest.approx(296.0)


# ── 成績與畫面 ─────────────────────────────────────────────────

def test_summary_splits_rule_every_night_and_skipped():
    rows = [{"date": "a", "hold": 1, "status": "done", "entry_price": 100.0, "exit_price": 150.0},
            {"date": "b", "hold": 1, "status": "done", "entry_price": 100.0, "exit_price": 90.0},
            {"date": "c", "hold": 0, "status": "done", "entry_price": 100.0, "exit_price": 60.0},
            {"date": "d", "hold": 1, "status": "missing", "entry_price": 100.0, "exit_price": None},
            {"date": "e", "hold": 0, "status": "skip", "entry_price": None, "exit_price": None}]
    s = nc.summary(rows)
    assert s["rule"]["n"] == 2 and s["rule"]["sum"] == pytest.approx(46 - 14) and s["rule"]["win"] == 0.5
    assert s["every_night"]["n"] == 3 and s["every_night"]["sum"] == pytest.approx(46 - 14 - 44)
    assert s["skipped"]["n"] == 1 and s["skipped"]["worst"] == pytest.approx(-44)
    assert s["counts"]["missing"] == 1 and s["counts"]["skip"] == 1 and s["since"] == "a"
    assert nc.summary([])["rule"] == {"n": 0}


def test_snapshot_and_reference(tmp_path, monkeypatch):
    e, f = engine(tmp_path), Flow(_week())
    run(e, now(MON, 13, 40), f)
    ref = tmp_path / "ts.json"
    ref.write_text(json.dumps({"first": "2003-01-03", "last": "2026-12-22", "systems": {
        "S1 每晚留倉": {"pts_year": 5593, "sharpe": 0.8, "max_dd": -26474, "worst_day": -4972, "exposure": 1.0},
        "S3 偏多才留倉過夜": {"pts_year": 4894, "sharpe": 0.99, "max_dd": -7783, "worst_day": -3527, "exposure": 0.74}}}), encoding="utf-8")
    monkeypatch.setattr(nc, "STUDY_PATH", ref)
    snap = nc.snapshot(e.store)
    json.dumps(snap)
    assert snap["recent"][0]["date"] == "2026-12-21" and snap["recent"][0]["hold"] == 1
    assert snap["reference"]["rule"]["sharpe"] == 0.99 and snap["reference"]["every_night"]["worst_day"] == -4972
    monkeypatch.setattr(nc, "STUDY_PATH", tmp_path / "nope.json")
    assert nc.snapshot(e.store)["reference"] is None
    assert nc.CarryStore(tmp_path / "none" / "x.db").rows() == []


# ── 只在正式盤、開關 ───────────────────────────────────────────

def test_loop_does_nothing_in_simulation_or_when_disabled(monkeypatch):
    called = []
    monkeypatch.setattr(nc.night_carry, "step", lambda *a, **k: called.append(1) or [])
    monkeypatch.setenv("SIMULATION", "true")
    asyncio.run(asyncio.wait_for(nc.night_carry_loop(object(), lambda d: True, lambda d: False), 1))
    monkeypatch.setenv("SIMULATION", "false")
    monkeypatch.setenv("NIGHT_CARRY", "false")
    asyncio.run(asyncio.wait_for(nc.night_carry_loop(object(), lambda d: True, lambda d: False), 1))
    assert called == []


def test_loop_sends_messages_only_when_notify_is_on(monkeypatch):
    sent = []
    monkeypatch.setenv("SIMULATION", "false")
    monkeypatch.setenv("NIGHT_CARRY", "true")
    monkeypatch.setattr(nc, "notify", lambda t, b, **k: sent.append((t, k.get("key"))))
    monkeypatch.setattr(nc.night_carry, "step", lambda *a, **k: [("標題", "內容")])
    monkeypatch.setattr(nc, "POLL_SEC", 0.01)

    async def once():
        task = asyncio.create_task(nc.night_carry_loop(object(), lambda d: True, lambda d: False))
        await asyncio.sleep(0.05)
        task.cancel()
    asyncio.run(once())
    assert sent and sent[0] == ("標題", "night_carry")
    sent.clear()
    monkeypatch.setenv("NIGHT_CARRY_NOTIFY", "false")
    asyncio.run(once())
    assert sent == []


# ── 離線專用、不碰下單 ─────────────────────────────────────────

def _imports(p: Path) -> list[str]:
    tree = ast.parse(p.read_text(encoding="utf-8"))
    names = [x.name for n in ast.walk(tree) if isinstance(n, ast.Import) for x in n.names]
    names += [n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)]
    names += [x.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for x in n.names]
    return names


def test_no_trading_module_reads_it_and_it_does_not_touch_orders():
    allowed = {ROOT / "main.py", ROOT / "api" / "routes_market.py", ROOT / "core" / "night_carry.py"}
    for p in [*ROOT.glob("strategies/*.py"), *ROOT.glob("core/*.py"), *ROOT.glob("api/*.py"), ROOT / "main.py"]:
        if p in allowed:
            continue
        assert not any("night_carry" in n for n in _imports(p)), p
    mine = _imports(ROOT / "core" / "night_carry.py")
    assert not any(k in n for n in mine for k in ("broker", "order", "strategies", "manual_monitor", "risk"))
