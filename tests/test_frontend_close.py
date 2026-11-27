"""下單面板兩段確認、選擇權帶入價、持倉列「平倉」、成交結果、委託卡失敗訊息：tests/frontend/close_check.js。

前端判斷會讀的監控與委託欄位，由這裡用真的後端程式產生（ManualOrderMonitor.list_watches、routes_order._format_trades），
後端改了欄位名稱、前端沒跟著改，這個測試會抓到。沒有 node 或 frontend/node_modules 就略過。"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from api.routes_order import _format_trades
from core.manual_monitor import ManualOrderMonitor

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "tests" / "frontend" / "close_check.js"
READY = shutil.which("node") is not None and (ROOT / "frontend" / "node_modules" / "typescript").exists()


def make_fixtures(d: Path) -> dict:
    mon = ManualOrderMonitor()                  # state_path 預設 None：不落地
    wid = mon.add(contract="TMF", direction=1, quantity=2, entry_price=38800.0, stop_loss_pts=50, take_profit_pts=0, order_id="x")
    idle = mon.list_watches()[0]
    mon._watches[wid].close_attempts = 1
    closing = mon.list_watches()[0]
    mon._watches[wid].close_gave_up = True
    gave_up = mon.list_watches()[0]

    def trade(tid: str, status: str, qty: int = 1, filled: int = 0, price: float = 0.0, msg: str = "") -> dict:
        raw = {"id": tid, "action": "Sell", "price": 0.0, "quantity": qty, "status": status, "deal_quantity": filled,
               "avg_deal_price": price, "order_datetime": "", "deal_ts": 0.0, "msg": msg}
        return _format_trades([raw])[0]

    out = {"watch_idle": idle, "watch_closing": closing, "watch_gave_up": gave_up, "trades": {
        "Filled": trade("Filled", "Filled", 1, 1, 38905.0),
        "Cancelled": trade("Cancelled", "Cancelled"),
        "Failed": trade("Failed", "Failed", msg="保證金不足"),
        "Submitted": trade("Submitted", "Submitted"),
        "PendingSubmit": trade("PendingSubmit", "PendingSubmit"),
        "PartFilled": trade("PartFilled", "PartFilled", 2, 1, 38905.0),
        "IocPartial": trade("IocPartial", "Cancelled", 2, 1, 38905.0),
    }}
    (d / "fixtures.json").write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    return out


@pytest.mark.skipif(not READY, reason="需要 node 與 frontend/node_modules（npm install）")
def test_order_flow_close_button_and_results(tmp_path):
    make_fixtures(tmp_path)
    env = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "TEMP")}
    env["CLOSE_FIXTURES"] = str(tmp_path)
    r = subprocess.run(["node", str(SCRIPT)], capture_output=True, text=True, timeout=180, env=env)
    assert r.returncode == 0 and "\nFAIL " not in "\n" + r.stdout, r.stdout + r.stderr
    assert "全部通過" in r.stdout


def test_close_and_result_helpers_only_prefill_and_never_place_orders():
    """平倉鈕只帶入：持倉面板與兩個判斷模組裡不能出現下單呼叫。"""
    front = ROOT / "frontend"
    for rel in ("components/PositionPanel.tsx", "components/OrderResult.tsx", "lib/closeOrder.ts", "lib/orderResult.ts"):
        src = (front / rel).read_text(encoding="utf-8")
        for bad in ("api.order.place", "placeOption", 'method: "POST"', "fetch("):
            assert bad not in src, (rel, bad)
    panel = (front / "components" / "OrderPanel.tsx").read_text(encoding="utf-8")
    assert panel.count("api.order.place(") == 1 and panel.count("api.order.placeOption(") == 1      # 下單入口沒有變多
