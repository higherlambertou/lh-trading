"""高低點一覽（frontend/lib/levels.ts、components/KeyLevelsTable.tsx；update.md 發現 91）：node 腳本測純函式與渲染，加靜態檢查（只顯示、接在走勢圖下面）。"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
FRONT = ROOT / "frontend"
SCRIPT = ROOT / "tests" / "frontend" / "levels_check.js"
READY = shutil.which("node") is not None and (FRONT / "node_modules" / "react-dom").exists()


@pytest.mark.skipif(not READY, reason="需要 node 與 frontend/node_modules（npm install）")
def test_levels_pure_functions_and_table():
    env = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "TEMP")}
    r = subprocess.run(["node", str(SCRIPT)], capture_output=True, text=True, timeout=120, env=env)
    assert r.returncode == 0 and "FAIL:" not in r.stdout, r.stdout + r.stderr
    assert " PASS" in r.stdout and ", 0 FAIL" in r.stdout


def test_display_only_and_wired_into_the_chart():
    for f in (FRONT / "lib" / "levels.ts", FRONT / "components" / "KeyLevelsTable.tsx"):
        src = f.read_text(encoding="utf-8")
        for bad in ("placeOrder", 'method: "POST"', 'method: "DELETE"', "api.order", "api.strategy", "fetch(", "api."):
            assert bad not in src, (f.name, bad)
    chart = (FRONT / "components" / "PriceChart.tsx").read_text(encoding="utf-8")
    assert "<KeyLevelsTable " in chart and "keyLevelLines(levels, lvPrefs.sel)" in chart and "api.market.levels()" in chart
    assert 'levels: () => req<LevelsData>("/market/levels")' in (FRONT / "lib" / "api.ts").read_text(encoding="utf-8")


def test_clicking_a_level_only_fills_the_limit_price():
    """點高低點的價位：下單面板只換成限價（ROD）並填價，方向、口數、停損停利都不動，也不送單（發現 91 之後的改善第 5 項）。"""
    panel = (FRONT / "components" / "OrderPanel.tsx").read_text(encoding="utf-8")
    start = panel.index("const onFill = (ev: Event) => {")
    block = panel[start:panel.index("window.addEventListener(FILL_PRICE_EVENT, onFill);")]
    for must in ('setPriceType("LMT");', 'setOrderType("ROD");', "setLimitPrice(String(req.price));", 'setMode("future");'):
        assert must in block, must
    for bad in ("setAction(", "setQuantity(", "setStopLoss(", "setTakeProfit(", "submit", "api.", "setArmedFor(", "setDayTrade("):
        assert bad not in block, bad
    assert "return () => window.removeEventListener(FILL_PRICE_EVENT, onFill);" in panel
    fill = (FRONT / "lib" / "fillPrice.ts").read_text(encoding="utf-8")
    for bad in ("api.", "fetch(", "placeOrder", 'method: "POST"'):
        assert bad not in fill, bad
    chart = (FRONT / "components" / "PriceChart.tsx").read_text(encoding="utf-8")
    assert "onPick={(p, l) => requestFillPrice(p, l)}" in chart
