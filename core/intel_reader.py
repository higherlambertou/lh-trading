"""〈資訊〉面板的資料：**唯讀**讀另一個 repo（lh-intel）的 intel.db（籌碼、總經事件、全球市場、新聞、收集器狀態）。只供顯示。

鐵則（lh-intel 的 SCHEMA.md 契約）
  - **唯讀**開啟（`file:…?mode=ro`），絕不寫入；找不到、打不開、版本比認得的新、讀到一半出錯，一律回 `{"available": False, "reason": …}`，**不丟例外、不影響交易**。
  - **這裡是「顯示現在」，不是「重播過去」**：只用 `fetched_at ≤ t` 的列（t＝現在），多版取最新版；**事後回補的列（`backfilled=1`）也照樣顯示**——它們現在確實已經知道了，面板要的是「目前最新的資料」。
    ⚠ lh-intel 的 `as_of` 規則（回補列預設不可見，除非 `published_at` 明確且 ≤ t）是給**分析與決策**用的，防止偷看未來；任何拿這些資料做研究、回測、進決策的程式都必須照那個規則（lh-intel/intel/read.py），**不能用這個模組**。
    `tests/test_intel_reader.py` 有跟 lh-intel 真正 schema 與寫入函式對照的測試（lh-intel 在旁邊時）。
  - **沒有任何策略、風控、下單、券商模組可以讀它**（`tests/test_intel_reader.py` 靜態檢查）；要讓它進決策之前，必須先登記驗證標準、用保留期驗證一次。
  - 日期的意義：籌碼的 event_date 是台北交易日；全球市場的 event_date 是「該市場當地的交易日」（美股收盤是台北隔天早上）；事件的 scheduled_date 是事件所在國家當地日期。
資料庫位置：環境變數 `INTEL_DB`，沒設就用同一層目錄的 `../lh-intel/data/intel.db`。"""
from __future__ import annotations

import json
import logging
import os
import sqlite3
import time
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Optional
from zoneinfo import ZoneInfo

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
TAIPEI = ZoneInfo("Asia/Taipei")
SUPPORTED_SCHEMA = 1
CACHE_SEC = 10.0

OBS_VISIBLE = "fetched_at<=:t"                                           # 顯示「現在」：fetched_at 不晚於 t 的都算（含事後回補的）；研究用的 as_of 規則更嚴，見檔頭

# (代號, 名稱, source, series, 單位, 類型)；類型 rate＝殖利率（變動用「點」不用百分比）
MARKETS = (
    ("TAIEX", "加權指數", "twse", "taiex.close", "points", "price"),
    ("VIXTW", "臺指選擇權波動率指數", "taifex", "vixtw.close", "index", "price"),
    ("VIX", "VIX 恐慌指數", "cboe", "VIX.close", "points", "price"),
    ("SOX", "費城半導體", "nasdaq", "SOX.close", "points", "price"),
    ("TSM", "台積電 ADR", "nasdaq", "TSM.close", "usd", "price"),
    ("SPX", "S&P 500", "fred", "SP500", "points", "price"),
    ("NDX", "那斯達克綜合", "fred", "NASDAQCOM", "points", "price"),
    ("US10Y", "美國 10 年公債殖利率", "fred", "DGS10", "pct", "rate"),
    ("US2Y", "美國 2 年公債殖利率", "fred", "DGS2", "pct", "rate"),
    ("USDTWD", "美元兌台幣", "fred", "DEXTAUS", "twd", "price"),
    ("DXY", "美元指數（廣義）", "fred", "DTWEXBGS", "index", "price"),
    ("WTI", "WTI 原油", "fred", "DCOILWTICO", "usd", "price"),
    ("N225", "日經 225", "yahoo", "N225.close", "points", "price"),
    ("HSI", "恒生指數", "yahoo", "HSI.close", "points", "price"),
    ("KS11", "KOSPI", "yahoo", "KS11.close", "points", "price"),
)
# 備援序列：Nasdaq 從 2026-12-18 起擋 lh-intel 的 IP，lh-intel 另外從 Yahoo 收同一批（source 'yahoo'）。比較新的那條才用；一樣新用主要的
FALLBACK = {("nasdaq", "SOX.close"): ("yahoo", "SOX.close"), ("nasdaq", "TSM.close"): ("yahoo", "TSM.close")}
FUT_COMMODITIES = (("TX", "臺股期貨（大台）"), ("MTX", "小型臺指"), ("TMF", "微型臺指"))
WHO = (("foreign", "外資"), ("dealer", "自營商"), ("trust", "投信"))
SOURCE_LABEL = {"cna": "中央社"}

_cache: dict[str, Any] = {"key": None, "at": 0.0, "data": None}


def default_path() -> Path:
    env = os.getenv("INTEL_DB", "").strip()
    return Path(env).expanduser() if env else ROOT.parent / "lh-intel" / "data" / "intel.db"


def connect_ro(path: Path) -> sqlite3.Connection:
    """唯讀連線（SQLite 的 mode=ro）：寫入一律失敗。資料庫是 WAL 模式，lh-intel 寫入時不會擋住讀取。"""
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
    conn.row_factory = sqlite3.Row
    return conn


def latest_points(conn: sqlite3.Connection, source: str, series: str, t: float, n: int = 2) -> list[sqlite3.Row]:
    """某條日序列「在 t 時已經抓到」的最近 n 個不同日期，每個日期取已抓到的最新版，新 → 舊。（顯示用；研究要用 lh-intel 的 as_of。）"""
    return conn.execute(
        f"SELECT o.* FROM observations o JOIN (SELECT event_date AS d, max(revision) AS r FROM observations WHERE source=:s AND series=:se AND event_date IS NOT NULL AND {OBS_VISIBLE} "
        "GROUP BY event_date ORDER BY event_date DESC LIMIT :n) m ON o.event_date=m.d AND o.revision=m.r WHERE o.source=:s AND o.series=:se ORDER BY o.event_date DESC",
        {"s": source, "se": series, "t": t, "n": n}).fetchall()


def best_points(conn: sqlite3.Connection, source: str, series: str, t: float, n: int = 2) -> tuple[str, list[sqlite3.Row]]:
    """latest_points，但有備援序列（FALLBACK）時取最新日期比較新的那條；回傳（用到的 source, 列）。兩條不混用（變動用同一個來源的前後兩天）。"""
    rows = latest_points(conn, source, series, t, n)
    alt = FALLBACK.get((source, series))
    if alt:
        other = latest_points(conn, alt[0], alt[1], t, n)
        if other and (not rows or other[0]["event_date"] > rows[0]["event_date"]):
            return alt[0], other
    return source, rows


def _vals(rows: list[sqlite3.Row]) -> list[tuple[str, Optional[float]]]:
    return [(r["event_date"], r["value"]) for r in rows]


def _round(x: Optional[float], nd: int = 2) -> Optional[float]:
    return None if x is None else round(x, nd)


def _delta(cur: Optional[float], prev: Optional[float]) -> Optional[float]:
    return None if cur is None or prev is None else cur - prev


# ── 各區塊 ───────────────────────────────────────────────────────

def markets(conn: sqlite3.Connection, t: float, today: date) -> list[dict[str, Any]]:
    out = []
    for key, label, source, series, unit, kind in MARKETS:
        source, rows = best_points(conn, source, series, t, 2)
        pts = _vals(rows)
        if not pts:
            out.append({"key": key, "label": label, "source": source, "unit": unit, "kind": kind, "value": None, "date": None})
            continue
        d, v = pts[0]
        prev = pts[1][1] if len(pts) > 1 else None
        chg = _delta(v, prev)
        out.append({"key": key, "label": label, "source": source, "unit": unit, "kind": kind, "value": _round(v, 4), "prev": _round(prev, 4), "chg": _round(chg, 4),
                    "chg_pct": None if chg is None or not prev else _round(chg / prev * 100, 3), "date": d, "prev_date": pts[1][0] if len(pts) > 1 else None,
                    "age_days": (today - date.fromisoformat(d)).days})
    return out


def chips(conn: sqlite3.Connection, t: float, today: date) -> dict[str, Any]:
    out: dict[str, Any] = {"futures": [], "options": None, "pcr": None, "inst": None, "margin": None, "market": None}
    for code, label in FUT_COMMODITIES:
        rows, day = [], None
        for who, who_label in WHO:
            pts = _vals(latest_points(conn, "taifex", f"futinst.{code}.{who}.net_oi_lots", t, 2))
            if not pts:
                continue
            day = day or pts[0][0]
            longs = _vals(latest_points(conn, "taifex", f"futinst.{code}.{who}.long_oi_lots", t, 1))
            shorts = _vals(latest_points(conn, "taifex", f"futinst.{code}.{who}.short_oi_lots", t, 1))
            rows.append({"who": who, "label": who_label, "date": pts[0][0], "net_oi": pts[0][1], "chg": _delta(pts[0][1], pts[1][1] if len(pts) > 1 else None),
                         "long_oi": longs[0][1] if longs else None, "short_oi": shorts[0][1] if shorts else None})
        if rows:
            out["futures"].append({"commodity": code, "label": label, "date": day, "rows": rows})
    orows, oday = [], None
    for who, who_label in WHO:
        c = _vals(latest_points(conn, "taifex", f"optinst.TXO.CALL.{who}.net_oi_lots", t, 2))
        p = _vals(latest_points(conn, "taifex", f"optinst.TXO.PUT.{who}.net_oi_lots", t, 2))
        if c and p:
            oday = oday or c[0][0]
            orows.append({"who": who, "label": who_label, "date": c[0][0], "call_net_oi": c[0][1], "call_chg": _delta(c[0][1], c[1][1] if len(c) > 1 else None),
                          "put_net_oi": p[0][1], "put_chg": _delta(p[0][1], p[1][1] if len(p) > 1 else None)})
    if orows:
        out["options"] = {"date": oday, "rows": orows}
    oi, vol = _vals(latest_points(conn, "taifex", "pcr.oi_ratio_pct", t, 2)), _vals(latest_points(conn, "taifex", "pcr.vol_ratio_pct", t, 2))
    if oi:
        out["pcr"] = {"date": oi[0][0], "oi_ratio": oi[0][1], "oi_ratio_prev": oi[1][1] if len(oi) > 1 else None,
                      "vol_ratio": vol[0][1] if vol else None, "vol_ratio_prev": vol[1][1] if len(vol) > 1 else None}
    out["inst"] = _inst(conn, t)
    out["margin"] = _margin(conn, t)
    out["market"] = _market(conn, t)
    return out


def _inst(conn: sqlite3.Connection, t: float) -> Optional[dict[str, Any]]:
    """證交所三大法人買賣超（億元）：今天與最近 5 個交易日合計。自營商＝自行買賣＋避險（2017 年後的格式；舊格式是單一列）。"""
    def net(series: str) -> list[tuple[str, Optional[float]]]:
        return _vals(latest_points(conn, "twse", series, t, 5))
    parts = {"foreign": net("inst.foreign.net"), "trust": net("inst.trust.net"), "dealer_self": net("inst.dealer_self.net"), "dealer_hedge": net("inst.dealer_hedge.net"),
             "dealer": net("inst.dealer.net"), "total": net("inst.total.net")}
    if not parts["foreign"]:
        return None
    day = parts["foreign"][0][0]

    def at(series: str, d: str) -> Optional[float]:
        return next((v for dd, v in parts[series] if dd == d), None)

    dates = [d for d, _ in parts["foreign"]]
    rows = []
    for key, label, comps in (("foreign", "外資", ("foreign",)), ("trust", "投信", ("trust",)), ("dealer", "自營商", ("dealer_self", "dealer_hedge")), ("total", "三大法人合計", ("total",))):
        def one(d: str) -> Optional[float]:
            vals = [at(c, d) for c in comps]
            if all(v is None for v in vals) and key == "dealer":
                vals = [at("dealer", d)]                                       # 舊格式的單一列
            return None if any(v is None for v in vals) else sum(vals) / 1e8
        today_v = one(day)
        five = [one(d) for d in dates]
        rows.append({"who": key, "label": label, "net": _round(today_v, 1), "net5": None if any(v is None for v in five) else _round(sum(five), 1), "days5": len(five)})
    return {"date": day, "rows": rows}


def _market(conn: sqlite3.Connection, t: float) -> Optional[dict[str, Any]]:
    """大盤：最新一天的成交金額（億元）與「前面最多 20 個交易日平均」的倍數（至少要 10 天；實際用了幾天在 turnover_days）、股票的漲跌家數（漲停與跌停另列）。成交金額與漲跌家數各有自己的日期（來源不同天公布）。缺值就是 None，不補 0。"""
    turn = _vals(latest_points(conn, "twse", "market.turnover_twd", t, 21))
    out: dict[str, Any] = {"date": None, "turnover_100m": None, "turnover_ratio20": None, "turnover_days": None, "breadth_date": None, "up": None, "down": None, "flat": None, "limit_up": None, "limit_down": None}
    if turn and turn[0][1] is not None:
        prev = [v for _, v in turn[1:] if v is not None]
        out.update(date=turn[0][0], turnover_100m=_round(turn[0][1] / 1e8, 1), turnover_ratio20=_round(turn[0][1] / (sum(prev) / len(prev)), 2) if len(prev) >= 10 else None,
                   turnover_days=len(prev) if len(prev) >= 10 else None)                         # 平均用幾天（資料還不到 20 天時如實標出來，不假裝是 20 日）
    for k in ("up", "down", "flat", "limit_up", "limit_down"):
        pts = _vals(latest_points(conn, "twse", f"breadth.stock.{k}", t, 1))
        if pts:
            out[k] = pts[0][1]
            out["breadth_date"] = out["breadth_date"] or pts[0][0]
    return out if out["date"] or out["breadth_date"] else None


def _margin(conn: sqlite3.Connection, t: float) -> Optional[dict[str, Any]]:
    """融資融券。⚠ 今日餘額是暫定值，隔一個交易日的前日餘額才是最終（來源自己這麼說）：這裡顯示暫定值並標明。"""
    amt = _vals(latest_points(conn, "twse", "margin.financing_amt.today_balance", t, 2))
    sh = _vals(latest_points(conn, "twse", "margin.short_lots.today_balance", t, 2))
    if not amt:
        return None
    d_amt = _delta(amt[0][1], amt[1][1]) if len(amt) > 1 else None
    return {"date": amt[0][0], "financing_100m": _round(None if amt[0][1] is None else amt[0][1] / 1e5, 1),                       # 仟元 → 億元
            "financing_chg_100m": _round(None if d_amt is None else d_amt / 1e5, 1),
            "short_lots": sh[0][1] if sh else None, "short_chg": _delta(sh[0][1], sh[1][1]) if len(sh) > 1 else None, "provisional": True}


def events(conn: sqlite3.Connection, t: float, today: date, min_importance: int = 2, ahead_days: int = 14, behind_hours: int = 6) -> dict[str, Any]:
    ev_visible = "fetched_at<=:t"
    rows = conn.execute(
        f"SELECT e.* FROM events e JOIN (SELECT uid, max(revision) AS r FROM events WHERE {ev_visible} GROUP BY uid) m ON e.uid=m.uid AND e.revision=m.r "
        "WHERE e.kind='macro' AND e.status!='cancelled' AND e.importance>=:imp AND ((e.scheduled_time IS NOT NULL AND e.scheduled_time BETWEEN :lo AND :hi) "
        "OR (e.scheduled_time IS NULL AND e.scheduled_date BETWEEN :d0 AND :d1)) ORDER BY coalesce(e.scheduled_time, 0), e.scheduled_date, e.uid",
        {"t": t, "imp": min_importance, "lo": t - behind_hours * 3600, "hi": t + ahead_days * 86400,
         "d0": (today - timedelta(days=1)).isoformat(), "d1": (today + timedelta(days=ahead_days)).isoformat()}).fetchall()
    items = []
    for r in rows:
        det = json.loads(r["detail_json"]) if r["detail_json"] else {}
        when = None if r["scheduled_time"] is None else datetime.fromtimestamp(r["scheduled_time"], TAIPEI)
        items.append({"uid": r["uid"], "source": r["source"], "country": r["country"], "title": det.get("zh") or r["title"], "title_en": r["title"], "importance": r["importance"],
                      "scheduled_time": r["scheduled_time"], "taipei_time": None if when is None else when.strftime("%m/%d %H:%M"), "taipei_weekday": None if when is None else "一二三四五六日"[when.weekday()],
                      "scheduled_date": r["scheduled_date"], "local_date": r["scheduled_date"], "minutes_to": None if r["scheduled_time"] is None else round((r["scheduled_time"] - t) / 60),
                      "past": r["scheduled_time"] is not None and r["scheduled_time"] < t})
    items.sort(key=lambda x: (x["scheduled_time"] if x["scheduled_time"] is not None else datetime.fromisoformat(x["scheduled_date"]).replace(tzinfo=TAIPEI).timestamp(), -x["importance"]))
    hol = conn.execute(
        f"SELECT e.* FROM events e JOIN (SELECT uid, max(revision) AS r FROM events WHERE {ev_visible} GROUP BY uid) m ON e.uid=m.uid AND e.revision=m.r "
        "WHERE e.kind='holiday' AND e.scheduled_date>=:d0 ORDER BY e.scheduled_date LIMIT 12", {"t": t, "d0": today.isoformat()}).fetchall()
    closures = [{"date": h["scheduled_date"], "title": h["title"], "days_to": (date.fromisoformat(h["scheduled_date"]) - today).days}
                for h in hol if (json.loads(h["detail_json"]) if h["detail_json"] else {}).get("closed") and date.fromisoformat(h["scheduled_date"]).weekday() < 5][:3]      # 週末本來就不開市，不列
    return {"upcoming": items, "closures": closures}


def upcoming_events(now: Optional[float] = None, path: Optional[Path] = None, ahead_days: int = 2, behind_hours: int = 0, min_importance: int = 2) -> Optional[list[dict[str, Any]]]:
    """給「只通知」的提醒用（core/event_reminder.py）：接下來的總經事件，可見規則與面板相同（只看未來的行事曆列，不涉及事後回補）。
    **永遠不丟例外**：資料庫不在、版本比認得的新、被鎖、讀到一半出錯＝None（呼叫端當作『這次沒有資料』，不影響交易）。"""
    now = time.time() if now is None else now
    path = path or default_path()
    if not path.exists():
        return None
    try:
        with closing(connect_ro(path)) as conn:
            if int(conn.execute("SELECT value FROM schema_meta WHERE key='schema_version'").fetchone()[0]) > SUPPORTED_SCHEMA:
                return None
            return events(conn, now, datetime.fromtimestamp(now, TAIPEI).date(), min_importance, ahead_days, behind_hours)["upcoming"]
    except Exception:  # noqa: BLE001
        logger.debug("upcoming_events 讀取失敗（略過）", exc_info=True)
        return None


def news(conn: sqlite3.Connection, t: float, limit: int = 15) -> list[dict[str, Any]]:
    rows = conn.execute("SELECT * FROM news WHERE fetched_at<=:t AND dup_of IS NULL ORDER BY coalesce(published_at, fetched_at) DESC, id DESC LIMIT :n", {"t": t, "n": limit}).fetchall()
    out = []
    for r in rows:
        det = json.loads(r["detail_json"]) if r["detail_json"] else {}
        ts = r["published_at"] or r["fetched_at"]
        out.append({"title": r["title"], "url": r["url"], "source": r["source"], "label": SOURCE_LABEL.get(r["source"]) or det.get("publisher") or r["source"],
                    "time": ts, "taipei_time": datetime.fromtimestamp(ts, TAIPEI).strftime("%m/%d %H:%M"), "age_min": round((t - ts) / 60)})
    return out


def collectors(conn: sqlite3.Connection, t: float, heartbeat: Optional[float]) -> dict[str, Any]:
    names = [r[0] for r in conn.execute("SELECT DISTINCT collector FROM collector_runs WHERE collector NOT LIKE '%:backfill' ORDER BY collector")]
    out = []
    for n in names:
        runs = conn.execute("SELECT started_at, finished_at, status FROM collector_runs WHERE collector=? ORDER BY id DESC LIMIT 60", (n,)).fetchall()
        done = [r for r in runs if r["status"] is not None]
        last_ok = max((r["finished_at"] for r in done if r["status"] == "ok"), default=None)
        fails = 0
        for r in done:
            if r["status"] == "ok":
                break
            if r["status"] == "error":
                fails += 1
        out.append({"name": n, "last_ok": last_ok, "last_ok_age_sec": None if last_ok is None else round(t - last_ok), "last_status": done[0]["status"] if done else None, "fails": fails})
    age = None if heartbeat is None else round(t - heartbeat)
    return {"heartbeat_age_sec": age, "service_ok": age is not None and age < 180, "items": out,
            "problems": [c["name"] for c in out if c["fails"] >= 1]}


# ── 中長期籌碼（趨勢卡用，只描述現況）──────────────────────────────

TREND_WINDOWS = (20, 60)                                                 # 交易日
TREND_CHIPS_CACHE_SEC = 600.0
_trend_cache: dict[str, Any] = {"key": None, "at": 0.0, "data": None}


def _history(conn: sqlite3.Connection, source: str, series: str, t: float) -> dict[str, float]:
    return {d: v for d, v in _vals(latest_points(conn, source, series, t, 100_000)) if v is not None}


def _rank(values: list[float], x: float) -> float:
    """x 在 values 裡的百分位（小於等於 x 的比例）。"""
    return round(sum(v <= x for v in values) / len(values), 3)


def _foreign_trend(conn: sqlite3.Connection, t: float) -> Optional[dict[str, Any]]:
    """外資台指期淨部位（大台當量＝大台＋小台/4＋微台/20）。微台開始有資料之後缺任何一種的日子整天略過，不補 0。"""
    tx, mtx, tmf = (_history(conn, "taifex", f"futinst.{c}.foreign.net_oi_lots", t) for c in ("TX", "MTX", "TMF"))
    tmf_from = min(tmf) if tmf else None
    net = {}
    for d in sorted(set(tx) & set(mtx)):
        micro = tmf_from is not None and d >= tmf_from
        if micro and d not in tmf:
            continue
        net[d] = tx[d] + mtx[d] / 4 + (tmf[d] / 20 if micro else 0)
    if not net:
        return None
    days, v = list(net), list(net.values())
    out: dict[str, Any] = {"date": days[-1], "since": days[0], "net_lots": round(v[-1]), "rank": _rank(v, v[-1])}
    for n in TREND_WINDOWS:
        out[f"chg{n}"] = round(v[-1] - v[-1 - n]) if len(v) > n else None
    return out


def _margin_trend(conn: sqlite3.Connection, t: float) -> Optional[dict[str, Any]]:
    """融資金額餘額的 20／60 日變化（和同一段加權指數的漲跌並列），以及這個變化在歷史上的百分位。"""
    bal = _history(conn, "twse", "margin.financing_amt.today_balance", t)
    idx = _history(conn, "twse", "taiex.close", t)
    if not bal:
        return None
    days, v = list(sorted(bal)), [bal[d] for d in sorted(bal)]
    out: dict[str, Any] = {"date": days[-1], "since": days[0], "balance_100m": round(v[-1] / 1e5, 1)}           # 仟元 → 億元
    for n in TREND_WINDOWS:
        if len(v) <= n or not v[-1 - n]:
            out[f"chg{n}"] = out[f"rank{n}"] = out[f"index{n}"] = None
            continue
        history = [v[i] / v[i - n] - 1 for i in range(n, len(v)) if v[i - n]]
        a, b = idx.get(days[-1]), idx.get(days[-1 - n])
        out[f"chg{n}"], out[f"rank{n}"], out[f"index{n}"] = v[-1] / v[-1 - n] - 1, _rank(history, history[-1]), a / b - 1 if a and b else None
    return out


def trend_chips(now: Optional[float] = None, path: Optional[Path] = None) -> dict[str, Any]:
    """趨勢卡的中長期籌碼。和面板同樣的可見規則（顯示「現在已知」的），**永遠不丟例外**；10 分鐘快取（資料一天才變一次）。"""
    now = time.time() if now is None else now
    path = path or default_path()
    if _trend_cache["key"] == str(path) and now - _trend_cache["at"] < TREND_CHIPS_CACHE_SEC:
        return _trend_cache["data"]
    if not path.exists():
        return {"available": False, "reason": f"找不到資料庫 {path}"}
    try:
        with closing(connect_ro(path)) as conn:
            if int(conn.execute("SELECT value FROM schema_meta WHERE key='schema_version'").fetchone()[0]) > SUPPORTED_SCHEMA:
                return {"available": False, "reason": "intel.db 的版本比這邊認得的新"}
            data = {"available": True, "foreign": _foreign_trend(conn, now), "margin": _margin_trend(conn, now)}
    except Exception as e:  # noqa: BLE001
        logger.warning("中長期籌碼讀取失敗", exc_info=True)
        return {"available": False, "reason": f"{type(e).__name__}: {e}"}
    _trend_cache.update(key=str(path), at=now, data=data)
    return data


# ── 組起來 ───────────────────────────────────────────────────────

def _heartbeat(path: Path) -> Optional[float]:
    try:
        return float((path.parent / "heartbeat").read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None


def build_summary(conn: sqlite3.Connection, path: Path, now: float) -> dict[str, Any]:
    ver = int(conn.execute("SELECT value FROM schema_meta WHERE key='schema_version'").fetchone()[0])
    if ver > SUPPORTED_SCHEMA:
        return {"available": False, "reason": f"intel.db 的 schema_version={ver} 比這邊認得的（{SUPPORTED_SCHEMA}）新，請先更新交易系統的讀取模組", "as_of": now}
    today = datetime.fromtimestamp(now, TAIPEI).date()
    return {"available": True, "as_of": now, "schema_version": ver, "db": path.name, "events": events(conn, now, today), "chips": chips(conn, now, today),
            "markets": markets(conn, now, today), "news": news(conn, now), "collectors": collectors(conn, now, _heartbeat(path))}


def summary(now: Optional[float] = None, path: Optional[Path] = None) -> dict[str, Any]:
    """面板要的全部資料。**永遠不丟例外**：資料庫不在、被鎖太久、版本不對、讀到一半出錯＝available False＋原因。10 秒快取（多個畫面同時開不會重複查）。"""
    now = time.time() if now is None else now
    path = path or default_path()
    key = f"{path}"
    if _cache["key"] == key and now - _cache["at"] < CACHE_SEC and _cache["data"] is not None and _cache["data"].get("available"):
        return _cache["data"]
    if not path.exists():
        return {"available": False, "reason": f"找不到資料庫 {path}（lh-intel 沒裝？INTEL_DB 設錯？）", "as_of": now}
    try:
        with closing(connect_ro(path)) as conn:
            data = build_summary(conn, path, now)
    except sqlite3.Error as e:
        return {"available": False, "reason": f"讀取 intel.db 失敗：{type(e).__name__}: {e}", "as_of": now}
    except Exception as e:  # noqa: BLE001
        logger.warning("資訊面板資料組裝失敗", exc_info=True)
        return {"available": False, "reason": f"資訊面板資料組裝失敗：{type(e).__name__}: {e}", "as_of": now}
    _cache.update(key=key, at=now, data=data)
    return data


def collector_status(now: Optional[float] = None, path: Optional[Path] = None) -> dict[str, Any]:
    """系統健康面板用（update.md 發現 66）：只讀各收集器的最後成功／連續失敗與服務心跳。永遠不丟例外。"""
    now = time.time() if now is None else now
    path = path or default_path()
    if not path.exists():
        return {"available": False, "reason": f"找不到 {path}"}
    try:
        with closing(connect_ro(path)) as conn:
            out = collectors(conn, now, _heartbeat(path))
        return {"available": True, **out}
    except Exception as e:  # noqa: BLE001
        return {"available": False, "reason": f"{type(e).__name__}: {e}"}
