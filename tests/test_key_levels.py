"""高低點一覽（發現 91）：期交所日行情的時段歸屬、flow_1m 的時段切法、合併優先序、各列的高低與分組。"""
from __future__ import annotations

import ast
import os
from datetime import date, datetime, timedelta
from pathlib import Path

from core import key_levels as kl
from core.daytrade import TAIPEI

ROOT = Path(__file__).resolve().parent.parent
HEADER = "交易日期,契約,到期月份(週別),開盤價,最高價,最低價,收盤價,漲跌價,漲跌%,成交量,結算價,未沖銷契約數,最後最佳買價,最後最佳賣價,歷史最高價,歷史最低價,是否因訊息面暫停交易,交易時段,價差對單式委託成交量"


def csv_row(d, code, o, h, lo, c, vol, sess="一般"):
    return f"{d},TX,{code}  ,{o},{h},{lo},{c},1,1%,{vol},101,10,100,101,200,50,,{sess},"


def write_csv(path, lines):
    path.write_bytes(("\n".join([HEADER, *lines]) + "\n").encode("cp950"))


def ts(y, m, d, hh, mm):
    return datetime(y, m, d, hh, mm, tzinfo=TAIPEI).timestamp()


def bar(t, o, h, lo, c):
    return {"ts": t, "open": o, "high": h, "low": lo, "close": c}


def weekdays(d):
    return d.weekday() < 5


def S(start, kind, h, lo, tdate=None, src="taifex"):
    return kl.Sess(tdate or start, kind, start, (h + lo) / 2, h, lo, (h + lo) / 2, src)


# ── 期交所日行情 ──────────────────────────────────────────────

def test_taifex_front_contract_and_night_belongs_to_the_previous_evening(tmp_path):
    write_csv(tmp_path / "tx_2026_12.csv", [
        csv_row("2026/12/17", "202612", 100, 110, 90, 105, 5000), csv_row("2026/12/17", "202701", 200, 210, 190, 205, 100),
        csv_row("2026/12/17", "202612", 95, 99, 94, 96, 900, "盤後"),
        csv_row("2026/12/18", "202612", 106, 120, 101, 118, 4000),
        csv_row("2026/12/18", "202701", 300, 330, 290, 310, 50, "盤後"),                     # 不是近月的盤後：不用
        csv_row("2026/12/18", "202612", 104, 108, 102, 107, 800, "盤後"),
        csv_row("2026/12/18", "202612/202701", 3, 4, 1, 2, 9999), csv_row("2026/12/18", "202612W4", 500, 900, 1, 600, 99999),
        "2026/12/21,TX,202612  ,-,-,-,-,-,-,0,-,-,-,-,-,-,,一般,",                            # 沒成交：不算
        csv_row("2026/12/21", "202612", 120, 125, 115, 121, 10), csv_row("2026/12/21", "202701", 121, 126, 116, 122, 3000),
        csv_row("2026/12/21", "202701", 119, 123, 117, 120, 600, "盤後"),                    # 週五晚上的夜盤記在週一
    ])
    ss = kl.taifex_sessions(tmp_path)
    assert [(s.tdate, s.kind, s.start, s.h, s.l) for s in ss] == [
        ("2026-12-17", "night", "2026-12-16", 99.0, 94.0),       # 第一晚：前一個平日
        ("2026-12-17", "day", "2026-12-17", 110.0, 90.0),
        ("2026-12-18", "night", "2026-12-17", 108.0, 102.0),
        ("2026-12-18", "day", "2026-12-18", 120.0, 101.0),
        ("2026-12-21", "night", "2026-12-18", 123.0, 117.0),     # 換月：用當天量最大的 202701
        ("2026-12-21", "day", "2026-12-21", 126.0, 116.0),
    ]
    assert all(s.src == "taifex" for s in ss)


def test_taifex_reads_only_the_last_months(tmp_path):
    write_csv(tmp_path / "tx_2026_10.csv", [csv_row("2026/10/01", "202610", 1, 2, 1, 1, 9)])
    write_csv(tmp_path / "tx_2026_11.csv", [csv_row("2026/11/02", "202611", 5, 6, 4, 5, 9)])
    assert [s.tdate for s in kl.taifex_sessions(tmp_path, months_back=1)] == ["2026-11-02"]


# ── flow_1m 的時段 ───────────────────────────────────────────

def test_session_key_boundaries():
    k = kl.session_key
    assert k(ts(2026, 12, 23, 8, 44)) is None                    # 盤前試撮
    assert k(ts(2026, 12, 23, 8, 45)) == ("day", date(2026, 12, 23))
    assert k(ts(2026, 12, 23, 13, 45)) == ("day", date(2026, 12, 23))
    assert k(ts(2026, 12, 23, 13, 46)) is None
    assert k(ts(2026, 12, 23, 14, 59)) is None
    assert k(ts(2026, 12, 23, 15, 0)) == ("night", date(2026, 12, 23))
    assert k(ts(2026, 12, 24, 4, 59)) == ("night", date(2026, 12, 23))
    assert k(ts(2026, 12, 24, 5, 0)) is None


def test_flow_sessions_ohlc_night_tdate_and_opening_range():
    rows = [bar(ts(2026, 12, 18, 8, 45), 100, 103, 99, 101), bar(ts(2026, 12, 18, 9, 14), 101, 108, 100, 104),
            bar(ts(2026, 12, 18, 9, 15), 104, 120, 90, 110),           # 開盤 30 分鐘以外
            bar(ts(2026, 12, 18, 13, 45), 110, 111, 109, 112),
            bar(ts(2026, 12, 18, 15, 0), 112, 115, 111, 113), bar(ts(2026, 12, 19, 4, 59), 113, 114, 107, 108),
            {"ts": ts(2026, 12, 19, 1, 0), "open": None, "high": None, "low": None, "close": None},   # 沒成交的分鐘
            bar(ts(2026, 12, 19, 6, 0), 1, 999, 1, 1)]                    # 不在任何時段
    ss, opening = kl.flow_sessions(rows, lambda d: weekdays(d) and d != date(2026, 12, 21))   # 週一休市
    by = {s.kind: s for s in ss}
    assert by["day"] == kl.Sess("2026-12-18", "day", "2026-12-18", 100, 120, 90, 112, "live")
    assert by["night"] == kl.Sess("2026-12-22", "night", "2026-12-18", 112, 115, 107, 108, "live")   # 週五晚上→下一個開盤日
    assert opening == {date(2026, 12, 18): (108, 99)}


# ── 合併、目前時段 ───────────────────────────────────────────

def test_merge_prefers_taifex_and_keeps_live_only_where_missing():
    tx = [S("2026-12-22", "day", 10, 5, src="taifex")]
    live = [S("2026-12-22", "day", 99, 1, src="live"), S("2026-12-22", "night", 30, 20, tdate="2026-12-23", src="live"),
            S("2026-12-23", "day", 40, 35, src="live")]
    m = kl.merge(tx, live)
    assert [(s.tdate, s.kind, s.src, s.h) for s in m] == [("2026-12-22", "day", "taifex", 10), ("2026-12-23", "night", "live", 30),
                                                         ("2026-12-23", "day", "live", 40)]


def test_is_current():
    day = S("2026-12-23", "day", 1, 0, src="live")
    night = S("2026-12-23", "night", 1, 0, tdate="2026-12-24", src="live")
    at = lambda hh, mm, d=23: datetime(2026, 12, d, hh, mm, tzinfo=TAIPEI)   # noqa: E731
    assert kl.is_current(day, at(8, 45)) and kl.is_current(day, at(13, 45))
    assert not kl.is_current(day, at(13, 46)) and not kl.is_current(day, at(8, 44))
    assert not kl.is_current(S("2026-12-23", "day", 1, 0, src="taifex"), at(10, 0))     # 期交所的是收完的
    assert kl.is_current(night, at(15, 0)) and kl.is_current(night, at(4, 59, 24))
    assert not kl.is_current(night, at(5, 0, 24)) and not kl.is_current(night, at(14, 59))


# ── 各列 ─────────────────────────────────────────────────────

def _days(start: date, n: int, base=1000.0):
    """n 個交易日（平日），每個交易日前一晚夜盤＋日盤；高低＝base±交易日序號，不會搶到植入的極值。"""
    out, d, i = [], start, 0
    while i < n:
        if d.weekday() < 5:
            prev = kl._prev_weekday(d).isoformat()
            out += [S(prev, "night", base + 1, base - 1, tdate=d.isoformat()), S(d.isoformat(), "day", base + 1, base - 1)]
            i += 1
        d += timedelta(days=1)
    return out


def _set(ss, start, kind, h=None, lo=None, src=None):
    out = []
    for s in ss:
        if s.start == start and s.kind == kind:
            s = s._replace(h=h if h is not None else s.h, l=lo if lo is not None else s.l, src=src or s.src)
        out.append(s)
    return out


def test_compute_rows_group_by_session_start():
    ss = _days(date(2026, 9, 1), 80)                           # 9/1～12/21
    ss = _set(ss, "2026-12-18", "night", h=2000)               # 上週五晚上：算上週（雖然期交所記在週一）
    ss = _set(ss, "2026-12-21", "day", lo=500)                 # 本週一
    ss = _set(ss, "2026-11-30", "night", h=3000)               # 11/30 晚上：算 11 月
    ss = _set(ss, "2026-12-01", "day", lo=400)
    ss += [S("2026-12-21", "night", 1003, 999, tdate="2026-12-22", src="live"), S("2026-12-22", "day", 1010, 990, src="live")]
    now = datetime(2026, 12, 22, 10, 0, tzinfo=TAIPEI)
    rows = {r["key"]: r for r in kl.compute(ss, {date(2026, 12, 22): (1005, 995)}, now)}
    assert list(rows) == ["cur", "open30", "prev_day", "prev_night", "week", "last_week", "month", "last_month", "d20", "d60"]
    assert (rows["cur"]["label"], rows["cur"]["high"], rows["cur"]["low"], rows["cur"]["live"]) == ("目前日盤", 1010, 990, True)
    assert (rows["open30"]["label"], rows["open30"]["high"], rows["open30"]["low"]) == ("開盤 30 分鐘（12-22）", 1005, 995)
    assert (rows["prev_day"]["label"], rows["prev_day"]["low"], rows["prev_day"]["low_at"]) == ("上一個日盤（12-21）", 500, "12-21 日")
    assert (rows["prev_night"]["label"], rows["prev_night"]["high"]) == ("上一個夜盤（12-21 晚）", 1003)
    assert (rows["week"]["high"], rows["week"]["low"], rows["week"]["low_at"]) == (1010, 500, "12-21 日")
    assert (rows["last_week"]["high"], rows["last_week"]["high_at"]) == (2000, "12-18 夜")
    assert (rows["month"]["high"], rows["month"]["low"]) == (2000, 400)
    assert (rows["last_month"]["high"], rows["last_month"]["high_at"]) == (3000, "11-30 夜")
    assert "d250" not in rows                                  # 資料不夠就不顯示
    assert rows["d20"]["sessions"] == 40 and (rows["d20"]["high"], rows["d20"]["low"]) == (3000, 400)   # 12-01 的夜盤（11-30 晚）在近 20 日內


def test_windows_count_trading_days_and_drop_older_extremes():
    ss = _days(date(2026, 1, 5), 25)
    first = sorted({s.tdate for s in ss})
    ss = _set(ss, first[4], "day", h=9999)                     # 第 5 個交易日：不在最近 20 個
    ss = _set(ss, first[5], "day", lo=1)                       # 第 6 個：在
    now = datetime(2026, 2, 20, 15, 30, tzinfo=TAIPEI)
    r = {x["key"]: x for x in kl.compute(ss, {}, now)}["d20"]
    assert r["high"] == 1001 and r["low"] == 1 and r["sessions"] == 40 and r["live"] is False


def test_no_current_session_between_sessions_and_previous_day_is_today():
    ss = _days(date(2026, 12, 1), 10) + [S("2026-12-15", "day", 1050, 950, src="live")]
    now = datetime(2026, 12, 15, 14, 0, tzinfo=TAIPEI)
    rows = {r["key"]: r for r in kl.compute(ss, {}, now)}
    assert "cur" not in rows and "open30" not in rows
    assert rows["prev_day"]["label"] == "上一個日盤（12-15）" and rows["prev_day"]["high"] == 1050


def test_dates_from_other_years_carry_the_year():
    s = S("2025-12-17", "night", 1, 0)
    assert kl.at_text(s, 2026) == "2025-12-17 夜" and kl.at_text(s, 2025) == "12-17 夜"


def test_week_rows_across_new_year():
    ss = _days(date(2025, 12, 15), 15)
    ss = _set(ss, "2025-12-31", "day", h=7777)                 # 2026-01-01 是週四，ISO 週 2026-W01 從 12-29 開始
    now = datetime(2026, 1, 2, 10, 0, tzinfo=TAIPEI)
    rows = {r["key"]: r for r in kl.compute(ss, {}, now)}
    assert rows["week"]["high"] == 7777 and rows["week"]["high_at"] == "2025-12-31 日"
    assert rows["last_month"]["high"] == 7777


# ── snapshot、快取 ───────────────────────────────────────────

def test_snapshot_uses_taifex_and_live_and_reloads_when_the_file_changes(tmp_path):
    f = tmp_path / "tx_2026_12.csv"
    write_csv(f, [csv_row("2026/12/22", "202612", 100, 110, 90, 105, 5000)])
    kl._cache.update(stamp=None, sessions=[])
    flow = [bar(ts(2026, 12, 22, 9, 0), 1, 999, 1, 1),                      # 期交所有 12-22 日盤：不用即時的
            bar(ts(2026, 12, 23, 8, 45), 106, 112, 104, 111), bar(ts(2026, 12, 23, 8, 46), 111, 113, 109, 110)]
    now = datetime(2026, 12, 23, 8, 47, tzinfo=TAIPEI)
    snap = kl.snapshot(flow, now, weekdays, tmp_path)
    rows = {r["key"]: r for r in snap["rows"]}
    assert snap["last"] == 110 and snap["taifex_until"] == "2026-12-22"
    assert (rows["cur"]["high"], rows["cur"]["low"]) == (113, 104)
    assert (rows["prev_day"]["high"], rows["prev_day"]["low"]) == (110, 90)
    write_csv(f, [csv_row("2026/12/22", "202612", 100, 150, 90, 105, 5000)])
    os.utime(f, (f.stat().st_atime, f.stat().st_mtime + 10))
    rows = {r["key"]: r for r in kl.snapshot(flow, now, weekdays, tmp_path)["rows"]}
    assert rows["prev_day"]["high"] == 150
    kl._cache.update(stamp=None, sessions=[])


def test_snapshot_without_files_or_flow():
    kl._cache.update(stamp=None, sessions=[])
    snap = kl.snapshot([], datetime(2026, 12, 23, 10, 0, tzinfo=TAIPEI), weekdays, Path("/nonexistent-dir-xyz"))
    assert snap == {"last": None, "taifex_until": None, "rows": []}
    kl._cache.update(stamp=None, sessions=[])


# ── 不碰下單 ─────────────────────────────────────────────────

def _imports(p: Path) -> list[str]:
    tree = ast.parse(p.read_text(encoding="utf-8"))
    names = [x.name for n in ast.walk(tree) if isinstance(n, ast.Import) for x in n.names]
    names += [n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)]
    names += [x.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for x in n.names]
    return names


def test_display_only_and_no_trading_module_reads_it():
    allowed = {ROOT / "api" / "routes_market.py", ROOT / "core" / "key_levels.py"}
    for p in [*ROOT.glob("strategies/*.py"), *ROOT.glob("core/*.py"), *ROOT.glob("api/*.py"), ROOT / "main.py"]:
        if p not in allowed:
            assert not any("key_levels" in n for n in _imports(p)), p
    mine = _imports(ROOT / "core" / "key_levels.py")
    assert not any(k in n for n in mine for k in ("broker", "order", "strategies", "manual_monitor", "risk", "shioaji", "intel"))


def test_on_sunday_last_week_is_the_previous_monday_to_sunday():
    ss = _days(date(2026, 12, 1), 20)                          # 到 12-28
    ss = [s for s in ss if s.start <= "2026-12-25"]
    ss = _set(ss, "2026-12-14", "day", h=5555)                 # 上上週一：週日看的「上週」是 12-14～12-20
    ss = _set(ss, "2026-12-21", "day", h=6666)                 # 本週一
    now = datetime(2026, 12, 27, 12, 0, tzinfo=TAIPEI)         # 週日
    rows = {r["key"]: r for r in kl.compute(ss, {}, now)}
    assert rows["week"]["high"] == 6666 and rows["last_week"]["high"] == 5555
