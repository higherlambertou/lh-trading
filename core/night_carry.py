"""夜盤順風單（影子紀錄，update.md 發現 90）：把發現 89 描述的「偏多才留倉過夜」做成只記錄、不下單的前向紀錄。

規則（同發現 89 的 S3，事先固定，之後不改）：
  - 每個交易日 T 的 13:35 決定今晚留不留倉：看「T 之前最後一個收盤日」的三取二（同中長期趨勢卡，data/taifex/tx）——偏多就留倉、偏空就不留倉。
    趨勢一律只用 T 之前的收盤算（就算這一列晚一點才建立、期交所已經有 T 的收盤，也不會偷看）。
  - 月結算日不記（近月合約當天下市，隔天開盤已經是下個月的合約，兩個價格不能相減）。
  - 進場價＝T 日盤收盤（微台 flow_1m 13:30～13:45 最後一分鐘的收盤）；出場價＝下一個日盤 08:45 那一分鐘的開盤。
    下一個日盤的第一根不是 08:45（後端那時沒開）就記「缺價」，不拿別的時間湊。成本來回 4 點。
  - **每晚都記價**（偏空、資料過期的晚上也記），所以「每晚都留倉」和「偏多才留倉」可以並排比；決定只是一個標記。
只記錄與通知（留倉的日子 13:35 推播一則；NIGHT_CARRY_NOTIFY=false 關閉通知），不查券商、不碰下單；只有正式盤寫入。NIGHT_CARRY=false 整個關閉。
策略／風控／下單模組不得引用（tests/test_night_carry.py 靜態檢查）。資料在 data/signals.db 的 carry_nights 表（前向資料補不回來，跟影子訊號一起備份）。"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import sqlite3
from contextlib import closing
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any, Callable, Optional

import numpy as np

from core import trend_study as ts
from core import trend_watch as tw
from core.daytrade import TAIPEI
from core.notify import notify

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "signals.db"
TX_DIR = ROOT / "data" / "taifex" / "tx"
STUDY_PATH = ROOT / "data" / "trend_session_result.json"
FLOW_CODE = "TMF"
POLL_SEC = 30.0
DECIDE_AT = time(13, 35)                   # 決定（並通知）的時間
NOTIFY_UNTIL = time(13, 44)                # 過了這個時間才建立的列不通知（來不及照做）
CLOSE_FROM, CLOSE_TO = time(13, 30), time(13, 46)    # 進場價：這段最後一分鐘的收盤（13:45 那一分鐘是收盤競價）
OPEN_AT = time(8, 45)                      # 出場價：下一個日盤 08:45 那一分鐘的開盤
DAY_FROM, DAY_TO = time(8, 45), time(13, 45)         # 日盤的分鐘（flow_1m 的 ts＝分鐘起點）
COST_PTS = 4.0                             # 來回成本（同發現 72、89）
MAX_TREND_AGE_DAYS = 7                     # 趨勢資料比 T 舊超過這麼多天就不留倉（期交所日資料沒更新）
GIVE_UP_DAYS = 10                          # 等出場價最多等幾天
ENTRY_WAIT_SEC = 300                       # 收盤後等幾秒才讀收盤價（最後一分鐘要等 flush_stale 補送，最多約 2 分鐘）

SCHEMA = """
CREATE TABLE IF NOT EXISTS carry_nights(
  date TEXT PRIMARY KEY,            -- 進場的那個日盤（YYYY-MM-DD）
  trend_date TEXT,                  -- 判斷用的趨勢是哪一天收盤的（T 之前最後一個收盤日）
  side INTEGER,                     -- +1 偏多、−1 偏空、NULL 沒有趨勢資料
  hold INTEGER NOT NULL,            -- 1 留倉、0 不留倉（規則的決定）
  reason TEXT NOT NULL,             -- 偏多／偏空／結算日／沒有趨勢資料／趨勢資料過期…
  entry_ts INTEGER, entry_price REAL,
  exit_date TEXT, exit_ts INTEGER, exit_price REAL,
  status TEXT NOT NULL,             -- wait_entry 等收盤價｜wait_exit 等開盤價｜done｜missing 缺價｜skip 不記
  note TEXT,                        -- 缺價的原因
  decided_at REAL NOT NULL, updated_at REAL NOT NULL
);
"""


def enabled() -> bool:
    return os.getenv("NIGHT_CARRY", "true").lower() != "false"


def notify_enabled() -> bool:
    return os.getenv("NIGHT_CARRY_NOTIFY", "true").lower() != "false"


def is_live() -> bool:
    return os.getenv("SIMULATION", "false").lower() != "true"


# ── 儲存 ─────────────────────────────────────────────────────

class CarryStore:
    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = Path(path) if path else DB_PATH

    def _conn(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        c = sqlite3.connect(self.path, timeout=10)
        c.row_factory = sqlite3.Row
        c.executescript(SCHEMA)
        return c

    def get(self, d: str) -> Optional[dict[str, Any]]:
        with closing(self._conn()) as c:
            r = c.execute("SELECT * FROM carry_nights WHERE date=?", (d,)).fetchone()
            return dict(r) if r else None

    def add(self, row: dict[str, Any]) -> bool:
        cols = ("date", "trend_date", "side", "hold", "reason", "status", "decided_at", "updated_at")
        with closing(self._conn()) as c, c:
            cur = c.execute(f"INSERT OR IGNORE INTO carry_nights({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", tuple(row[k] for k in cols))
            return cur.rowcount == 1

    def update(self, d: str, **fields: Any) -> None:
        fields["updated_at"] = fields.get("updated_at", datetime.now(TAIPEI).timestamp())
        sets = ", ".join(f"{k}=?" for k in fields)
        with closing(self._conn()) as c, c:
            c.execute(f"UPDATE carry_nights SET {sets} WHERE date=?", (*fields.values(), d))

    def pending(self) -> list[dict[str, Any]]:
        with closing(self._conn()) as c:
            return [dict(r) for r in c.execute("SELECT * FROM carry_nights WHERE status IN ('wait_entry','wait_exit') ORDER BY date")]

    def rows(self, limit: Optional[int] = None) -> list[dict[str, Any]]:
        """新到舊。"""
        if not self.path.exists():
            return []
        with closing(self._conn()) as c:
            sql = "SELECT * FROM carry_nights ORDER BY date DESC" + (" LIMIT ?" if limit else "")
            return [dict(r) for r in c.execute(sql, (limit,) if limit else ())]


# ── 規則（純函式）────────────────────────────────────────────

def at(d: date, t: time) -> float:
    return datetime.combine(d, t, TAIPEI).timestamp()


def trend_asof(day: date, directory: Path = TX_DIR) -> Optional[dict[str, Any]]:
    """T 之前最後一個收盤日的三取二（同 trend_watch 的定義）。資料不夠回 None。同步、會讀檔，在 event loop 上要丟執行緒。"""
    contracts = ts.load_tx_contracts(directory)
    if len(contracts) < ts.MA_WINDOW:
        return None
    series = ts.build_series(contracts)
    v = tw.verdicts(tw.signals(series["close_index"]))
    dates = series["dates"]
    key = day.isoformat()
    k = max((i for i, d in enumerate(dates) if d < key), default=None)
    if k is None or np.isnan(v[k]):
        return None
    return {"date": dates[k], "side": int(v[k])}


def decide(day: date, trend: Optional[dict[str, Any]], settlement: bool, now_ts: float) -> dict[str, Any]:
    base = {"date": day.isoformat(), "trend_date": None, "side": None, "hold": 0, "decided_at": now_ts, "updated_at": now_ts}
    if settlement:
        return {**base, "reason": "結算日", "status": "skip"}
    if not trend:
        return {**base, "reason": "沒有趨勢資料", "status": "wait_entry"}
    base.update(trend_date=trend["date"], side=int(trend["side"]))
    if trend["date"] >= day.isoformat():                            # 防呆：趨勢只能用 T 之前的收盤
        return {**base, "side": None, "trend_date": None, "reason": "沒有趨勢資料", "status": "wait_entry"}
    if (day - date.fromisoformat(trend["date"])).days > MAX_TREND_AGE_DAYS:
        return {**base, "reason": "趨勢資料過期", "status": "wait_entry"}
    hold = trend["side"] > 0
    return {**base, "hold": int(hold), "reason": "偏多" if hold else "偏空", "status": "wait_entry"}


def local_time(ts: float) -> time:
    return datetime.fromtimestamp(ts, TAIPEI).time()


def entry_from(bars: list[dict[str, Any]]) -> Optional[tuple[int, float]]:
    """bars＝T 的 13:30～13:46 的 flow_1m（舊到新）：最後一分鐘的收盤。"""
    ok = [b for b in bars if b.get("close")]
    return (int(ok[-1]["ts"]), float(ok[-1]["close"])) if ok else None


def exit_from(bars: list[dict[str, Any]]) -> Optional[tuple[str, int, float] | str]:
    """bars＝T 隔天 00:00 起的 flow_1m（舊到新）。找到之後第一個日盤分鐘：是 08:45 就回（日期, ts, 開盤）；不是就回 "missing"；還沒有日盤的分鐘回 None（繼續等）。"""
    for b in bars:
        t = local_time(b["ts"])
        if DAY_FROM <= t <= DAY_TO and b.get("open"):
            if t == OPEN_AT:
                return datetime.fromtimestamp(b["ts"], TAIPEI).date().isoformat(), int(b["ts"]), float(b["open"])
            return "missing"
    return None


def net_pts(r: dict[str, Any]) -> Optional[float]:
    if r.get("status") != "done" or r.get("entry_price") is None or r.get("exit_price") is None:
        return None
    return float(r["exit_price"]) - float(r["entry_price"]) - COST_PTS


def _stats(x: list[float]) -> dict[str, Any]:
    if not x:
        return {"n": 0}
    a = np.array(x)
    return {"n": len(a), "mean": float(a.mean()), "sum": float(a.sum()), "win": float((a > 0).mean()), "worst": float(a.min()), "best": float(a.max()),
            "sd": float(a.std(ddof=1)) if len(a) > 1 else None}


def summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """前向成績（淨點數，1 口微台）：規則（只算留倉的晚上）、每晚都留倉、規則沒留倉的那些晚上。"""
    done = [(r, net_pts(r)) for r in rows]
    done = [(r, x) for r, x in done if x is not None]
    counts = {s: sum(1 for r in rows if r["status"] == s) for s in ("wait_entry", "wait_exit", "done", "missing", "skip")}
    return {"rule": _stats([x for r, x in done if r["hold"]]), "every_night": _stats([x for _, x in done]),
            "skipped": _stats([x for r, x in done if not r["hold"]]), "counts": counts,
            "since": min((r["date"] for r in rows), default=None)}


def message(r: dict[str, Any]) -> tuple[str, str]:
    return ("夜盤順風單：今晚留倉（影子紀錄）",
            f"中長期趨勢偏多（{r['trend_date']} 收盤）。照規則：日盤收盤前（13:40～13:45）買進 1 口微台，明天 08:45 開盤賣出。"
            f"系統只記錄、不會下單；留倉有跳空風險，要不要照做由你決定。")


def reference(path: Optional[Path] = None) -> Optional[dict[str, Any]]:
    """發現 89 的歷史描述（每晚留倉 vs 偏多才留倉；點數換算到 47,000），給畫面對照用。"""
    try:
        r = json.loads((path or STUDY_PATH).read_text(encoding="utf-8"))
        sy = r["systems"]
        pick = {"every_night": "S1 每晚留倉", "rule": "S3 偏多才留倉過夜"}
        return {"period": [r["first"], r["last"]], "scale_pts": 47000,
                **{k: {f: sy[v][f] for f in ("pts_year", "sharpe", "max_dd", "worst_day", "exposure")} for k, v in pick.items()}}
    except (OSError, ValueError, KeyError, TypeError):
        return None


# ── 引擎 ─────────────────────────────────────────────────────

class NightCarry:
    def __init__(self, store: Optional[CarryStore] = None) -> None:
        self.store = store or CarryStore()

    def step(self, now: datetime, flow: Callable[[float, float], list[dict[str, Any]]], is_open: Callable[[date], bool],
             settlement: Callable[[date], bool], trend: Callable[[date], Optional[dict[str, Any]]]) -> list[tuple[str, str]]:
        """做一輪：該決定就決定、該補價就補價。回傳要送的通知。同步（讀檔、讀 SQLite、可能查休市日曆），在 event loop 上要丟執行緒。"""
        out: list[tuple[str, str]] = []
        today, now_ts = now.date(), now.timestamp()
        if now.time() >= DECIDE_AT and today.weekday() < 5 and self.store.get(today.isoformat()) is None and is_open(today):
            settle = settlement(today)
            row = decide(today, None if settle else trend(today), settle, now_ts)
            if self.store.add(row) and row["hold"] and now.time() < NOTIFY_UNTIL:
                out.append(message(row))
        for r in self.store.pending():
            d = date.fromisoformat(r["date"])
            if r["status"] == "wait_entry":
                if now_ts < at(d, CLOSE_TO) + ENTRY_WAIT_SEC:
                    continue
                e = entry_from(flow(at(d, CLOSE_FROM), at(d, CLOSE_TO)))
                if e is None:
                    self.store.update(r["date"], status="missing", note="沒有日盤收盤價（後端那時沒開？）")
                    continue
                self.store.update(r["date"], entry_ts=e[0], entry_price=e[1], status="wait_exit")
                r = {**r, "status": "wait_exit"}
            if r["status"] == "wait_exit":
                x = exit_from(flow(at(d + timedelta(days=1), time(0, 0)), at(d + timedelta(days=GIVE_UP_DAYS), time(0, 0))))
                if x is None:
                    if now_ts >= at(d + timedelta(days=GIVE_UP_DAYS), time(0, 0)):
                        self.store.update(r["date"], status="missing", note=f"{GIVE_UP_DAYS} 天內沒有下一個日盤的資料")
                    continue
                if x == "missing":
                    self.store.update(r["date"], status="missing", note="下一個日盤沒有 08:45 那一分鐘（後端那時沒開？）")
                    continue
                self.store.update(r["date"], exit_date=x[0], exit_ts=x[1], exit_price=x[2], status="done")
        return out


def snapshot(store: Optional[CarryStore] = None, limit: int = 20) -> dict[str, Any]:
    """畫面用：今天的決定、最近幾晚、累積成績、歷史對照。同步。"""
    rows = (store or CarryStore()).rows()
    today = datetime.now(TAIPEI).date().isoformat()
    recent = [{**{k: r[k] for k in ("date", "trend_date", "side", "hold", "reason", "entry_price", "exit_date", "exit_price", "status", "note")},
               "net": net_pts(r)} for r in rows[:limit]]
    return {"enabled": enabled(), "notify": notify_enabled(), "cost_pts": COST_PTS, "today": next((x for x in recent if x["date"] == today), None),
            "recent": recent, "summary": summary(rows), "reference": reference()}


# ── 背景迴圈 ──────────────────────────────────────────────────

night_carry = NightCarry()


async def night_carry_loop(mstore: Any, is_open: Callable[[date], bool], settlement: Callable[[date], bool]) -> None:
    if not enabled():
        logger.info("夜盤順風單（影子）已關閉（NIGHT_CARRY=false）")
        return
    if not is_live():
        logger.info("夜盤順風單（影子）只在正式盤記錄")
        return

    def flow(a: float, b: float) -> list[dict[str, Any]]:
        return mstore.flow_1m(FLOW_CODE, a, b)
    while True:
        try:
            msgs = await asyncio.to_thread(night_carry.step, datetime.now(TAIPEI), flow, is_open, settlement, trend_asof)
            if notify_enabled():
                for title, body in msgs:
                    try:
                        notify(title, body, key="night_carry", cooldown=3600)
                    except Exception:  # noqa: BLE001
                        logger.exception("夜盤順風單通知失敗（已忽略）")
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            logger.exception("夜盤順風單迴圈例外（已忽略）")
        await asyncio.sleep(POLL_SEC)
