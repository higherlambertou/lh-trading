"""中長期趨勢卡（frontend/lib/trend.ts、components/TrendCard.tsx；update.md 發現 84）：node 腳本測純函式與渲染，加靜態檢查（只顯示、接在〈市場〉分頁最上面）。"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
FRONT = ROOT / "frontend"
SCRIPT = ROOT / "tests" / "frontend" / "trend_check.js"
READY = shutil.which("node") is not None and (FRONT / "node_modules" / "react-dom").exists()


@pytest.mark.skipif(not READY, reason="需要 node 與 frontend/node_modules（npm install）")
def test_trend_pure_functions_and_card():
    env = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "TEMP")}
    r = subprocess.run(["node", str(SCRIPT)], capture_output=True, text=True, timeout=120, env=env)
    assert r.returncode == 0 and "FAIL:" not in r.stdout, r.stdout + r.stderr
    assert " PASS" in r.stdout and ", 0 FAIL" in r.stdout


def test_trend_card_is_display_only_and_on_the_market_tab():
    for f in (FRONT / "lib" / "trend.ts", FRONT / "components" / "TrendCard.tsx"):
        src = f.read_text(encoding="utf-8")
        for bad in ("placeOrder", 'method: "POST"', 'method: "DELETE"', "api.order", "api.strategy", "fetch("):
            assert bad not in src, (f.name, bad)
    tabs = (FRONT / "components" / "DashboardTabs.tsx").read_text(encoding="utf-8")
    assert "<TrendCard />\n                <NightCarryCard />\n                <MarketStatePanel />" in tabs     # 夜盤順風單接在趨勢卡下面（發現 90）
