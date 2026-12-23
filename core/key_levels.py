"""高低點一覽（update.md 發現 91）：目前時段、開盤 30 分鐘、上一個日盤／夜盤、本週／上週、本月／上月、近 20／60／250 個交易日的最高與最低。只顯示。

資料：
  - 已收完的交易日用期交所 TX 日行情（data/taifex/tx，15:10 後自動下載；當天成交量最大的月合約，日盤「一般」＋前一晚夜盤「盤後」）。
    期交所把夜盤記在「它之後那個交易日」（週五晚上的夜盤記成週一）；這裡一律改用**夜盤開始的那天**標示與分週、分月（週五晚上算那一週）。
  - 期交所還沒有的時段（今天、正在進行的夜盤）用微台 flow_1m（後端記錄的真實成交）；微台與 TX 同一個指數，價差通常幾點。
    後端沒開著的那幾分鐘沒有資料，進行中時段的高低可能少算一段。
只讀本機檔案與資料庫，不查券商、不碰下單；策略／風控／下單模組不得引用（tests/test_key_levels.py 靜態檢查）。
前日高低等價位**沒有檢驗出方向上的預測力**（發現 27 ②：突破後略為失敗、不顯著），只是位置。"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any, Callable, NamedTuple, Optional, Sequence

from core.daytrade import TAIPEI
from core.oi_study import TX_HEADER, _iso, _num, _rows

ROOT = Path(__file__).resolve().parent.parent
TX_DIR = ROOT / "data" / "taifex" / "tx"
FLOW_CODE = "TMF"
MONTHS_BACK = 14                         # 讀最近幾個月檔（250 個交易日約 12 個月）
FLOW_DAYS = 6                            # 讀最近幾天的 flow_1m（期交所還沒有的時段＋開盤 30 分鐘）
DAY_FROM, DAY_TO = 8 * 60 + 45, 13 * 60 + 45        # 日盤的分鐘（flow_1m 的 ts＝分鐘起點）
NIGHT_FROM, NIGHT_TO = 15 * 60, 4 * 60 + 59         # 夜盤：15:00 起到隔天 04:59 那一分鐘
OPEN_RANGE_MIN = 30                      # 開盤區間：日盤前 30 分鐘（08:45～09:14 那幾根）
WINDOWS = (20, 60, 250)


class Sess(NamedTuple):
    tdate: str          # 交易日（期交所的歸屬：夜盤屬於它之後那個日盤）
    kind: str           # "day"｜"night"
    start: str          # 時段開始的那天（夜盤＝晚上 15:00 那天）
    o: float
    h: float
    l: float
    c: float
    src: str            # "taifex"｜"live"


# ── 讀資料 ────────────────────────────────────────────────────

def taifex_sessions(directory: Path = TX_DIR, months_back: int = MONTHS_BACK) -> list[Sess]:
    files = sorted(directory.glob("*.csv"))[-months_back:]
    day: dict[str, dict[str, tuple[float, float, float, float, float]]] = {}
    night: dict[str, dict[str, tuple[float, float, float, float]]] = {}
    for f in files:
        for r in _rows(f, TX_HEADER):
            code = (r.get("到期月份(週別)") or "").strip()
            if not code.isdigit() or len(code) != 6:
                continue
            o, h, lo, c = (_num(r.get(k, "")) for k in ("開盤價", "最高價", "最低價", "收盤價"))
            if not (o and h and lo and c) or min(o, h, lo, c) <= 0:
                continue
            d, sess = _iso(r["交易日期"]), (r.get("交易時段") or "一般").strip()
            if sess in ("一般", ""):
                day.setdefault(d, {})[code] = (o, h, lo, c, _num(r.get("成交量", "")) or 0.0)
            elif sess == "盤後":
                night.setdefault(d, {})[code] = (o, h, lo, c)
    out: list[Sess] = []
    dates = sorted(day)
    for i, d in enumerate(dates):
        v = day[d]
        front = max(v, key=lambda k: v[k][4])
        n = night.get(d, {}).get(front)
        if n:
            start = dates[i - 1] if i > 0 else _prev_weekday(date.fromisoformat(d)).isoformat()
            out.append(Sess(d, "night", start, *n, "taifex"))
        out.append(Sess(d, "day", d, *v[front][:4], "taifex"))
    return out


def _prev_weekday(d: date) -> date:
    d -= timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def next_open(d: date, is_open: Callable[[date], bool]) -> date:
    x = d + timedelta(days=1)
    for _ in range(15):
        if x.weekday() < 5 and is_open(x):
            return x
        x += timedelta(days=1)
    return x


def session_key(ts: float) -> Optional[tuple[str, date]]:
    """flow_1m 一根的時段：("day", 那天)｜("night", 夜盤開始那天)｜None（盤前試撮、午休等）。"""
    t = datetime.fromtimestamp(ts, TAIPEI)
    m = t.hour * 60 + t.minute
    if DAY_FROM <= m <= DAY_TO:
        return "day", t.date()
    if m >= NIGHT_FROM:
        return "night", t.date()
    if m <= NIGHT_TO:
        return "night", t.date() - timedelta(days=1)
    return None


def flow_sessions(rows: Sequence[dict[str, Any]], is_open: Callable[[date], bool]) -> tuple[list[Sess], dict[date, tuple[float, float]]]:
    """flow_1m（舊到新）→ 各時段的開高低收；另外回傳每個日盤前 30 分鐘的（高, 低）。"""
    acc: dict[tuple[str, date], list[float]] = {}
    opening: dict[date, list[float]] = {}
    for r in rows:
        if not (r.get("open") and r.get("high") and r.get("low") and r.get("close")):
            continue
        k = session_key(float(r["ts"]))
        if k is None:
            continue
        o, h, lo, c = float(r["open"]), float(r["high"]), float(r["low"]), float(r["close"])
        a = acc.get(k)
        if a is None:
            acc[k] = [o, h, lo, c]
        else:
            a[1], a[2], a[3] = max(a[1], h), min(a[2], lo), c
        if k[0] == "day":
            t = datetime.fromtimestamp(float(r["ts"]), TAIPEI)
            if t.hour * 60 + t.minute < DAY_FROM + OPEN_RANGE_MIN:
                x = opening.setdefault(k[1], [h, lo])
                x[0], x[1] = max(x[0], h), min(x[1], lo)
    out = []
    for (kind, start), (o, h, lo, c) in acc.items():
        td = start if kind == "day" else next_open(start, is_open)
        out.append(Sess(td.isoformat(), kind, start.isoformat(), o, h, lo, c, "live"))
    return out, {d: (v[0], v[1]) for d, v in opening.items()}


def merge(taifex: list[Sess], live: list[Sess]) -> list[Sess]:
    """期交所有的時段用期交所的；沒有的（今天、進行中）用即時記錄的。依交易日、夜盤在前排序。"""
    have = {(s.tdate, s.kind) for s in taifex}
    allx = list(taifex) + [s for s in live if (s.tdate, s.kind) not in have]
    return sorted(allx, key=lambda s: (s.tdate, 0 if s.kind == "night" else 1))


# ── 計算 ──────────────────────────────────────────────────────

def is_current(s: Sess, now: datetime) -> bool:
    if s.src != "live":
        return False
    m, today = now.hour * 60 + now.minute, now.date().isoformat()
    if s.kind == "day":
        return s.start == today and DAY_FROM <= m <= DAY_TO
    if m >= NIGHT_FROM:
        return s.start == today
    return m <= NIGHT_TO and s.start == (now.date() - timedelta(days=1)).isoformat()


def at_text(s: Sess, year: int) -> str:
    """「MM-DD 日／夜」；不是今年的帶上年份（近 250 個交易日會跨年）。"""
    d = s.start[5:] if s.start[:4] == str(year) else s.start
    return f"{d} {'日' if s.kind == 'day' else '夜'}"


def row(key: str, label: str, ss: Sequence[Sess], year: int) -> Optional[dict[str, Any]]:
    if not ss:
        return None
    hi = max(ss, key=lambda s: s.h)
    lo = min(ss, key=lambda s: s.l)
    return {"key": key, "label": label, "high": hi.h, "high_at": at_text(hi, year), "low": lo.l, "low_at": at_text(lo, year), "sessions": len(ss),
            "live": any(s.src == "live" for s in ss)}


def compute(sessions: list[Sess], opening: dict[date, tuple[float, float]], now: datetime) -> list[dict[str, Any]]:
    y = now.year
    cur = [s for s in sessions if is_current(s, now)]
    done = [s for s in sessions if not is_current(s, now)]
    rows: list[Optional[dict[str, Any]]] = []
    if cur:
        rows.append(row("cur", f"目前{'日盤' if cur[-1].kind == 'day' else '夜盤'}", cur[-1:], y))
    days = [s for s in sessions if s.kind == "day" and date.fromisoformat(s.start) in opening]
    if days:
        d0 = date.fromisoformat(days[-1].start)
        h, lo = opening[d0]
        rows.append({"key": "open30", "label": f"開盤 30 分鐘（{d0.isoformat()[5:]}）", "high": h, "high_at": f"{d0.isoformat()[5:]} 日", "low": lo,
                     "low_at": f"{d0.isoformat()[5:]} 日", "sessions": 1, "live": True})
    pd = [s for s in done if s.kind == "day"][-1:]
    pn = [s for s in done if s.kind == "night"][-1:]
    rows.append(row("prev_day", f"上一個日盤（{pd[0].start[5:]}）" if pd else "上一個日盤", pd, y))
    rows.append(row("prev_night", f"上一個夜盤（{pn[0].start[5:]} 晚）" if pn else "上一個夜盤", pn, y))
    wk = now.date().isocalendar()[:2]
    lwk = (now.date() - timedelta(days=7)).isocalendar()[:2]
    rows.append(row("week", "本週", [s for s in sessions if date.fromisoformat(s.start).isocalendar()[:2] == wk], y))
    rows.append(row("last_week", "上週", [s for s in sessions if date.fromisoformat(s.start).isocalendar()[:2] == lwk], y))
    mo = now.date().isoformat()[:7]
    lmo = (now.date().replace(day=1) - timedelta(days=1)).isoformat()[:7]
    rows.append(row("month", "本月", [s for s in sessions if s.start[:7] == mo], y))
    rows.append(row("last_month", "上月", [s for s in sessions if s.start[:7] == lmo], y))
    tdates = sorted({s.tdate for s in sessions})
    for n in WINDOWS:
        keep = set(tdates[-n:])
        ss = [s for s in sessions if s.tdate in keep]
        r = row(f"d{n}", f"近 {n} 個交易日" if n != 250 else "近 250 個交易日（約一年）", ss, y) if len(tdates) >= n else None
        rows.append(r)
    return [r for r in rows if r]


# ── 快取與畫面 ───────────────────────────────────────────────

_cache: dict[str, Any] = {"stamp": None, "sessions": []}


def _stamp(directory: Path) -> Optional[tuple[str, float]]:
    files = sorted(directory.glob("*.csv"))
    return (files[-1].name, files[-1].stat().st_mtime) if files else None


def taifex_cached(directory: Path = TX_DIR) -> list[Sess]:
    st = _stamp(directory)
    if st != _cache["stamp"]:
        try:
            _cache["sessions"] = taifex_sessions(directory) if st else []
        except (OSError, ValueError):
            _cache["sessions"] = []
        _cache["stamp"] = st
    return _cache["sessions"]


def snapshot(flow_rows: Sequence[dict[str, Any]], now: datetime, is_open: Callable[[date], bool], directory: Path = TX_DIR) -> dict[str, Any]:
    """同步（讀檔、可能查休市日曆），在 event loop 上要丟執行緒。flow_rows＝最近幾天的 flow_1m（舊到新，可以加上進行中那一根）。"""
    tx = taifex_cached(directory)
    live, opening = flow_sessions(flow_rows, is_open)
    sessions = merge(tx, live)
    last = next((float(r["close"]) for r in reversed(flow_rows) if r.get("close")), None)
    return {"last": last, "taifex_until": tx[-1].tdate if tx else None, "rows": compute(sessions, opening, now)}
