"""後端「停了一段時間」的恢復通知（update.md 發現 86）：機器重開、睡眠、斷電或當機之後，後端起來時告訴你它停了多久。

為什麼：2026-12-17 機器重開，後端停了約 30 分鐘（10:06～10:37），那段時間報價與停損監控都沒在跑；因為當時空手、啟動後的持倉保護報告
（core/startup_protection.py）沒有持倉就不說話，所以沒有任何通知——是事後問起才發現。
做法：每 30 秒把心跳（時間戳＋有沒有正常關閉）寫進 data/heartbeat_<live|sim>.json；正常關閉（lifespan 結束）時多記 clean=true。
啟動時看上一份心跳：**不是正常關閉**、而且停了 GAP_NOTIFY_SEC（10 分鐘）以上才通知——
有計畫的重啟（每天換證、換月、手動停止再啟動）都是正常關閉，watchdog 凍結後 kill -9 的重啟只停 1 分鐘上下，都不會吵你。
只通知、不動委託、不下單；訊息不放帳號與權益；模擬盤的通知本來就不送（core/notify.py）。OUTAGE_NOTICE=false 關閉。"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional

from core.notify import notify

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
BEAT_SEC = 30.0
GAP_NOTIFY_SEC = 10 * 60.0
MAX_AGE_SEC = 30 * 86400.0           # 心跳舊過一個月就當作沒有（早就不是這一次的事）


def enabled() -> bool:
    return os.getenv("OUTAGE_NOTICE", "true").lower() != "false"


def heartbeat_path() -> Path:
    mode = "sim" if os.getenv("SIMULATION", "true").lower() == "true" else "live"
    return ROOT / "data" / f"heartbeat_{mode}.json"


def read(path: Path) -> Optional[dict[str, Any]]:
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        return {"ts": float(d["ts"]), "clean": bool(d.get("clean", False))}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def beat(path: Path, now: float, clean: bool = False) -> None:
    """寫心跳；寫不進去只記 WARNING，不影響任何事。"""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"ts": round(now, 1), "clean": clean, "pid": os.getpid()}), encoding="utf-8")
        tmp.replace(path)
    except OSError as e:
        logger.warning("心跳寫不進去：%r", e)


def _hm(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%H:%M")


def gap_message(last: Optional[dict[str, Any]], now: float) -> Optional[tuple[str, str]]:
    """上一份心跳 → 要不要通知、通知什麼。沒有心跳、正常關閉、停得不久、時鐘倒退（gap<0）、太舊都回 None。"""
    if not last or last["clean"]:
        return None
    gap = now - last["ts"]
    if gap < GAP_NOTIFY_SEC or gap > MAX_AGE_SEC:
        return None
    minutes = round(gap / 60)
    span = f"{_hm(last['ts'])}～{_hm(now)}" if gap < 86400 else f"{datetime.fromtimestamp(last['ts']):%m/%d %H:%M}～{datetime.fromtimestamp(now):%m/%d %H:%M}"
    return (f"🟢 後端已恢復運作：停了約 {minutes} 分鐘",
            f"{span} 這段時間報價與手動停損監控都沒有在跑（機器重開、睡眠、斷電或當機）。"
            "重啟後已和券商對帳；若有持倉，保護狀態的報告會另外送。請看一下儀表板有沒有異常。")


def check_recovery(path: Optional[Path] = None, now: Optional[float] = None) -> bool:
    """啟動時呼叫一次。回傳有沒有通知。永不丟例外。"""
    try:
        path = path or heartbeat_path()
        now = time.time() if now is None else now
        last = read(path)
        msg = gap_message(last, now)
        if not msg or not last:
            return False
        notify(msg[0], msg[1], key=f"outage:{int(last['ts'])}", cooldown=3600.0, priority="high")
        logger.info("後端停了一段時間後恢復：%s", msg[0])
        return True
    except Exception:  # noqa: BLE001
        logger.exception("恢復通知失敗（已忽略）")
        return False


def mark_clean(path: Optional[Path] = None) -> None:
    """正常關閉時呼叫：下次啟動就知道這次是有計畫的停止。"""
    beat(path or heartbeat_path(), time.time(), clean=True)


async def heartbeat_loop(path: Optional[Path] = None, clock: Callable[[], float] = time.time) -> None:
    if not enabled():
        logger.info("後端恢復通知已關閉（OUTAGE_NOTICE=false）")
        return
    path = path or heartbeat_path()
    await asyncio.to_thread(check_recovery, path, clock())          # 先看上一份、再覆蓋它
    prev = clock()
    while True:
        now = clock()
        if now - prev >= GAP_NOTIFY_SEC:                             # 行程沒死、但這個迴圈停了很久（機器睡眠、整個行程被凍住）：同樣說一聲
            msg = gap_message({"ts": prev, "clean": False}, now)
            if msg:
                notify(msg[0], msg[1], key=f"outage:{int(prev)}", cooldown=3600.0, priority="high")
        beat(path, now)
        prev = now
        await asyncio.sleep(BEAT_SEC)
