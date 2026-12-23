"""夜盤順風單卡（frontend/lib/nightCarry.ts、components/NightCarryCard.tsx；update.md 發現 90）：node 腳本測純函式與渲染，加靜態檢查（只顯示、接在趨勢卡下面）。"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
FRONT = ROOT / "frontend"
SCRIPT = ROOT / "tests" / "frontend" / "night_carry_check.js"
READY = shutil.which("node") is not None and (FRONT / "node_modules" / "react-dom").exists()


@pytest.mark.skipif(not READY, reason="需要 node 與 frontend/node_modules（npm install）")
def test_night_carry_pure_functions_and_card():
    env = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "TEMP")}
    r = subprocess.run(["node", str(SCRIPT)], capture_output=True, text=True, timeout=120, env=env)
    assert r.returncode == 0 and "FAIL:" not in r.stdout, r.stdout + r.stderr
    assert " PASS" in r.stdout and ", 0 FAIL" in r.stdout


def test_card_is_display_only_and_under_the_trend_card():
    for f in (FRONT / "lib" / "nightCarry.ts", FRONT / "components" / "NightCarryCard.tsx"):
        src = f.read_text(encoding="utf-8")
        for bad in ("placeOrder", 'method: "POST"', 'method: "DELETE"', "api.order", "api.strategy", "fetch("):
            assert bad not in src, (f.name, bad)
    tabs = (FRONT / "components" / "DashboardTabs.tsx").read_text(encoding="utf-8")
    assert "<TrendCard />\n                <NightCarryCard />" in tabs
    assert 'nightCarry: () => req<NightCarryData>("/market/night-carry")' in (FRONT / "lib" / "api.ts").read_text(encoding="utf-8")
