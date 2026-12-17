"""後端恢復通知（update.md 發現 86）：不是正常關閉、停超過 10 分鐘才通知；正常關閉／短暫重啟／第一次啟動都不吵；
訊息不放帳號與權益；只通知（不得引用下單／策略）；main.py 有登記進 task_watch。"""
from __future__ import annotations

import ast
import asyncio
import json
from pathlib import Path

import pytest

import core.outage_notice as on

ROOT = Path(__file__).resolve().parent.parent
T0 = 1_800_000_000.0


@pytest.fixture
def sent(monkeypatch):
    out = []
    monkeypatch.setattr(on, "notify", lambda title, body, **kw: out.append((title, body, kw)))
    return out


def write(p, ts, clean=False):
    p.write_text(json.dumps({"ts": ts, "clean": clean}))


def test_unclean_long_gap_notifies_once_with_minutes_and_span(tmp_path, sent):
    p = tmp_path / "hb.json"
    write(p, T0)
    assert on.check_recovery(p, T0 + 31 * 60) is True and len(sent) == 1
    title, body, kw = sent[0]
    assert "停了約 31 分鐘" in title and "沒有在跑" in body and kw["key"] == f"outage:{int(T0)}" and kw["priority"] == "high"


def test_short_gap_clean_stop_first_start_and_broken_file_are_quiet(tmp_path, sent):
    p = tmp_path / "hb.json"
    assert on.check_recovery(p, T0) is False                                  # 沒有心跳檔（第一次啟動）
    write(p, T0)
    assert on.check_recovery(p, T0 + 9 * 60) is False                         # watchdog 凍結後重啟、換證重啟的長度
    write(p, T0, clean=True)
    assert on.check_recovery(p, T0 + 5 * 3600) is False                       # 正常關閉（有計畫的停止）
    p.write_text("not json")
    assert on.check_recovery(p, T0 + 5 * 3600) is False
    write(p, T0 + 1000)
    assert on.check_recovery(p, T0) is False                                  # 時鐘倒退不通知
    write(p, T0)
    assert on.check_recovery(p, T0 + 40 * 86400) is False                     # 舊過一個月就不是這一次的事
    assert sent == []


def test_exactly_at_threshold_and_multi_day_span(tmp_path, sent):
    p = tmp_path / "hb.json"
    write(p, T0)
    assert on.check_recovery(p, T0 + on.GAP_NOTIFY_SEC) is True
    write(p, T0)
    assert on.check_recovery(p, T0 + 2 * 86400) is True and "停了約 2880 分鐘" in sent[-1][0]


def test_message_has_no_account_or_equity():
    title, body = on.gap_message({"ts": T0, "clean": False}, T0 + 3600)
    for bad in ("權益", "帳戶", "帳號", "保證金", "損益"):
        assert bad not in title + body


def test_beat_and_mark_clean_roundtrip_and_survive_bad_path(tmp_path, monkeypatch):
    p = tmp_path / "d" / "hb.json"
    on.beat(p, T0)
    assert on.read(p) == {"ts": T0, "clean": False}
    on.mark_clean(p)
    assert on.read(p)["clean"] is True
    blocked = tmp_path / "file"
    blocked.write_text("x")
    on.beat(blocked / "hb.json", T0)                                           # 父路徑是檔案：只記 WARNING、不丟例外


def test_heartbeat_path_follows_mode(monkeypatch):
    monkeypatch.setenv("SIMULATION", "true")
    assert on.heartbeat_path().name == "heartbeat_sim.json"
    monkeypatch.setenv("SIMULATION", "false")
    assert on.heartbeat_path().name == "heartbeat_live.json"


def test_errors_are_swallowed(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("x")
    monkeypatch.setattr(on, "read", boom)
    assert on.check_recovery(tmp_path / "hb.json", T0) is False


def test_loop_checks_then_beats_and_reports_a_stall(tmp_path, sent, monkeypatch):
    p = tmp_path / "hb.json"
    write(p, T0 - 3600)                                                        # 上次心跳一小時前、不是正常關閉
    times = iter([T0, T0, T0 + 10, T0 + 10 + 20 * 60, T0 + 10 + 20 * 60])      # check_recovery、prev、第一圈、（睡眠 20 分鐘）第二圈…
    clock = lambda: next(times)
    n = {"sleeps": 0}

    async def fake_sleep(sec):
        n["sleeps"] += 1
        if n["sleeps"] >= 2:
            raise asyncio.CancelledError
    monkeypatch.setattr(on.asyncio, "sleep", fake_sleep)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(on.heartbeat_loop(p, clock))
    assert len(sent) == 2 and "停了約 60 分鐘" in sent[0][0] and "停了約 20 分鐘" in sent[1][0]
    assert on.read(p)["ts"] == pytest.approx(T0 + 10 + 20 * 60)


def test_disabled_does_nothing(tmp_path, sent, monkeypatch):
    monkeypatch.setenv("OUTAGE_NOTICE", "false")
    p = tmp_path / "hb.json"
    write(p, T0 - 3600)
    asyncio.run(on.heartbeat_loop(p, lambda: T0))
    assert sent == [] and on.read(p)["ts"] == T0 - 3600


def test_display_only_and_wired_into_main():
    imports = set()
    for n in ast.walk(ast.parse((ROOT / "core" / "outage_notice.py").read_text(encoding="utf-8"))):
        if isinstance(n, ast.Import):
            imports |= {a.name for a in n.names}
        elif isinstance(n, ast.ImportFrom):
            imports.add(n.module or "")
    assert not {i for i in imports if i.startswith(("strategies", "api", "core.broker", "core.manual_monitor", "core.risk"))}, imports
    main = (ROOT / "main.py").read_text(encoding="utf-8")
    assert "outage_notice.heartbeat_loop()" in main and "outage_notice.mark_clean()" in main and '("恢復通知心跳", outage_task)' in main
