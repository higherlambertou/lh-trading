"""參考進場訊號（update.md 發現 83）：即時偵測、通知、記錄結果。只顯示與通知，**不下單**，策略／風控／下單不得引用。

規則在 core/ref_rules.py（和歷史成績同一份）。資料只讀本機 flow_1m（TMF 1 分 K，只有收完的分鐘）；記錄在 data/signals.db 的 ref_signals 表。
每個通知都附這個訊號的歷史成績（data/ref_signal_history.json）與上線後的累積成績，並列「隨機方向」對照。
REF_SIGNALS=false 整個關閉；REF_SIGNAL_NOTIFY＝off 或逗號分隔的 orb,vwap,ma（預設全部）。"""
from __future__ import annotations

import asyncio
import logging
import os
import sqlite3
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

import numpy as np

from core import ref_history
from core import ref_rules as rr
from core import signal_shadow as sh
from core.daytrade import TAIPEI
from core.notify import notify

logger = logging.getLogger(__name__)

POLL_SEC = 15.0
FRESH_SEC = 180.0                 # 訊號那根收完超過這麼久才偵測到（例如剛重啟）：只記錄、不通知
DONE_GRACE_SEC = 120.0
MAX_MISSING = 2                   # 持有期間缺超過這麼多分鐘的資料（後端沒開）就不計成績，不用「價格沒動」去補

SCHEMA = """
CREATE TABLE IF NOT EXISTS ref_signals(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  rule TEXT NOT NULL,                 -- orb／vwap／ma
  ts INTEGER NOT NULL,                -- 訊號那一分鐘的起點（epoch 秒）
  m INTEGER NOT NULL,                 -- 日盤第幾分鐘（08:45＝0）
  direction INTEGER NOT NULL,
  price REAL NOT NULL,                -- 訊號那一分鐘的收盤
  sigma REAL, tp REAL, sl REAL,       -- σ 不夠就是 null：只顯示訊號、不給停損停利、不計成績
  net REAL, win REAL, rand_net REAL, rand_win REAL, reason TEXT,
  done INTEGER NOT NULL DEFAULT 0,
  created_at REAL NOT NULL,
  UNIQUE(rule, ts)
);
"""


def enabled() -> bool:
    return os.getenv("REF_SIGNALS", "true").lower() != "false"


def notify_rules() -> set[str]:
    raw = os.getenv("REF_SIGNAL_NOTIFY", ",".join(rr.RULES)).strip().lower()
    return {x.strip() for x in raw.split(",") if x.strip() in rr.RULES}


class RefStore:
    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = Path(path) if path is not None else sh.DB_PATH
        self._ready = False

    def _conn(self) -> sqlite3.Connection:
        if not self._ready:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(self.path, timeout=10)) as c:
                c.execute("PRAGMA journal_mode=WAL")
                c.executescript(SCHEMA)
                c.commit()
            self._ready = True
        c = sqlite3.connect(self.path, timeout=10)
        c.row_factory = sqlite3.Row
        return c

    def add(self, rule: str, ts: int, m: int, direction: int, price: float, sigma: Optional[float], tp: Optional[float], sl: Optional[float]) -> bool:
        with closing(self._conn()) as c:
            cur = c.execute("INSERT OR IGNORE INTO ref_signals(rule, ts, m, direction, price, sigma, tp, sl, done, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                            (rule, ts, m, direction, price, sigma, tp, sl, 1 if sigma is None else 0, time.time()))
            c.commit()
            return cur.rowcount == 1

    def finish(self, sid: int, r: Optional[dict[str, Any]]) -> None:
        v = (r["net"], r["win"], r["rand_net"], r["rand_win"], r["reason"]) if r else (None,) * 5
        with closing(self._conn()) as c:
            c.execute("UPDATE ref_signals SET net=?, win=?, rand_net=?, rand_win=?, reason=?, done=1 WHERE id=?", (*v, sid))
            c.commit()

    def rows(self, where: str = "1", args: tuple = ()) -> list[dict[str, Any]]:
        with closing(self._conn()) as c:
            return [dict(r) for r in c.execute(f"SELECT * FROM ref_signals WHERE {where} ORDER BY ts, rule", args).fetchall()]


_default_store: Optional[RefStore] = None


def default_store() -> RefStore:
    global _default_store
    if _default_store is None:
        _default_store = RefStore()
    return _default_store


def day_start(now_ts: float) -> int:
    return sh.session_start_ts("day", datetime.fromtimestamp(now_ts, TAIPEI).strftime("%Y-%m-%d"))


def forward_stats(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """上線後累積的成績（只算有結果的）。"""
    out = {}
    for k in rr.RULES:
        got = [{**r, "day": int(datetime.fromtimestamp(r["ts"], TAIPEI).strftime("%Y%m%d"))} for r in rows if r["rule"] == k and r["net"] is not None]
        out[k] = rr.stats(got)
    return out


def _record(x: Optional[dict[str, Any]]) -> str:
    if not x or not x.get("n"):
        return "還沒有樣本"
    return f"{x['n']:,} 次、勝率 {x['win']:.0%}、平均 {x['net']:+.0f} 點（隨機方向 {x['rand_win']:.0%}、{x['rand_net']:+.0f} 點）"


def message(s: dict[str, Any], history: Optional[dict[str, Any]], forward: Optional[dict[str, Any]]) -> tuple[str, str]:
    name, side = rr.RULES[s["rule"]], "做多" if s["direction"] > 0 else "做空"
    hhmm = datetime.fromtimestamp(s["ts"] + 60, TAIPEI).strftime("%H:%M")          # 那根收完的時間
    plan = (f"停利 {s['tp']:,.0f}／停損 {s['sl']:,.0f}，{rr.HOLD} 分鐘內沒碰到就出場。" if s.get("tp") else "波動資料不足，這次不給停損停利。")
    hist = ((history or {}).get("rules") or {}).get(s["rule"])
    return (f"🔔 參考訊號：{name} {side}",
            f"{hhmm} 微台 {s['price']:,.0f}。{plan}\n成績（扣成本）：歷史 {_record(hist)}；上線後 {_record(forward)}。\n只是參考，沒有下單。")


class RefEngine:
    def __init__(self, store: Optional[RefStore] = None, history_path: Optional[Path] = None) -> None:
        self.store = store or default_store()
        self.history_path = history_path
        self._prev: Optional[tuple[int, Optional[np.ndarray]]] = None          # (今天的起點, 前一個日盤的收盤陣列)

    async def _arrays(self, start: int, mstore: Any) -> Optional[dict[str, np.ndarray]]:
        rows = await asyncio.to_thread(mstore.flow_1m, "TMF", start, start + 60 * rr.N_DAY)
        key = datetime.fromtimestamp(start, TAIPEI).strftime("%Y-%m-%d")
        bars = sh.sessions_from_flow(rows)["day"].get(key)
        return sh.to_arrays(bars, rr.N_DAY) if bars else None

    async def _prev_close(self, start: int, mstore: Any) -> Optional[np.ndarray]:
        if self._prev and self._prev[0] == start:
            return self._prev[1]
        rows = await asyncio.to_thread(mstore.flow_1m, "TMF", start - 12 * 86400, start)
        sess = sh.sessions_from_flow(rows)["day"]
        close = sh.to_arrays(sess[max(sess)], rr.N_DAY)["c"] if sess else None
        self._prev = (start, close)
        return close

    async def check(self, now_ts: float, mstore: Any) -> list[dict[str, Any]]:
        """偵測今天日盤的新訊號（記錄、通知），並結算走完的訊號；回傳這次新增的。例外一律吞掉。"""
        new: list[dict[str, Any]] = []
        try:
            new = await self._detect(now_ts, mstore)
            await self._finalize(now_ts, mstore)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            logger.exception("參考訊號檢查失敗（已忽略）")
        return new

    async def _detect(self, now_ts: float, mstore: Any) -> list[dict[str, Any]]:
        start = day_start(now_ts)
        cur = int((now_ts - start) // 60)
        if not 0 < cur <= rr.N_DAY + 10 or datetime.fromtimestamp(now_ts, TAIPEI).weekday() >= 5:
            return []
        a = await self._arrays(start, mstore)
        if a is None:
            return []
        for v in a.values():
            v[cur:] = np.nan                                            # 只用收完的分鐘
        prev = await self._prev_close(start, mstore)
        new = []
        for s in rr.signals(a):
            price, sig = float(a["c"][s.m]), rr.sigma(prev, a["c"], s.m)
            tp, sl = rr.levels(sig, price, s.direction) if sig else (None, None)
            ts = start + 60 * s.m
            if await asyncio.to_thread(self.store.add, s.rule, ts, s.m, s.direction, price, sig, tp, sl):
                new.append({"rule": s.rule, "ts": ts, "m": s.m, "direction": s.direction, "price": price, "tp": tp, "sl": sl})
        fresh = [x for x in new if x["rule"] in notify_rules() and now_ts - (x["ts"] + 60) <= FRESH_SEC]
        if fresh:
            await self._notify(fresh)
        return new

    async def _notify(self, fresh: list[dict[str, Any]]) -> None:
        try:
            history = await asyncio.to_thread(ref_history.load, self.history_path)
            forward = forward_stats(await asyncio.to_thread(self.store.rows))
            for x in fresh:
                title, body = message(x, history, forward.get(x["rule"]))
                notify(title, body, key=f"ref:{x['rule']}:{x['ts']}", cooldown=3600.0, priority="default")
        except Exception:  # noqa: BLE001
            logger.exception("參考訊號通知失敗（已忽略）")

    async def _finalize(self, now_ts: float, mstore: Any) -> None:
        for s in await asyncio.to_thread(self.store.rows, "done=0"):
            start = s["ts"] - 60 * s["m"]
            end = min(s["m"] + 1 + rr.HOLD, rr.N_DAY)
            if now_ts < start + 60 * end + DONE_GRACE_SEC:
                continue
            a = await self._arrays(start, mstore)
            r = None
            if a is not None and int(np.isnan(a["c"][s["m"] + 1:end]).sum()) <= MAX_MISSING and np.isfinite(a["c"][s["m"]]):
                day = int(datetime.fromtimestamp(s["ts"], TAIPEI).strftime("%Y%m%d"))
                r = rr.scored(a, rr.Signal(s["rule"], s["m"], s["direction"]), s["sigma"], day)
            await asyncio.to_thread(self.store.finish, s["id"], r)


ref_engine = RefEngine()


async def ref_signal_loop(mstore: Any) -> None:
    if not enabled():
        logger.info("參考訊號已關閉（REF_SIGNALS=false）")
        return
    while True:
        await asyncio.sleep(POLL_SEC)
        await ref_engine.check(time.time(), mstore)


def snapshot(now_ts: float, store: Optional[RefStore] = None, history_path: Optional[Path] = None) -> dict[str, Any]:
    """給 API 的內容（同步、只讀本機）：各規則的成績、最近一個有訊號的日盤的全部訊號。"""
    store = store or default_store()
    rows = store.rows()
    history, forward = ref_history.load(history_path), forward_stats(rows)
    rules = {k: {"name": v, "history": ((history or {}).get("rules") or {}).get(k), "forward": forward[k], "notify": k in notify_rules()}
             for k, v in rr.RULES.items()}
    day = None
    if rows:
        day = datetime.fromtimestamp(rows[-1]["ts"], TAIPEI).strftime("%Y-%m-%d")
        rows = [r for r in rows if datetime.fromtimestamp(r["ts"], TAIPEI).strftime("%Y-%m-%d") == day]
    keep = ("rule", "ts", "direction", "price", "tp", "sl", "net", "reason", "done")
    return {"enabled": enabled(), "day": day, "today": day == datetime.fromtimestamp(now_ts, TAIPEI).strftime("%Y-%m-%d"),
            "history_range": [history.get("first"), history.get("last")] if history else None,
            "rules": rules, "signals": [{k: r[k] for k in keep} for r in rows]}
