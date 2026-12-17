"""三取二趨勢合成（趨勢卡上的偏多／偏空）有沒有用（update.md 發現 85）。

判定標準在 update.md、看結果之前寫死，**只跑一次**：`python -m core.trend_combo_study`（結果存在就拒絕重跑）。
資料、部位對齊、成本與 α 迴歸全部沿用發現 27 ⑤ 的 `core/trend_study.py`。離線分析，策略／風控／下單不得引用。"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import numpy as np

from core import trend_study as ts

Z_PASS, Z_HINT = 2.50, 2.0
OUT = ts.DEFAULT_DIR.parent / "trend_combo_result.json"


def combo_signal(c: np.ndarray) -> np.ndarray:
    """三個訊號（各是 ±1）取多數；任一個還不能判斷就是 NaN。"""
    return np.sign(np.sum([fn(c) for fn in ts.SIGNALS.values()], axis=0))


def judge(alpha: float, t: float, first: float, second: float) -> str:
    if alpha > 0 and t >= Z_PASS and first > 0 and second > 0:
        return "過關"
    return "線索" if alpha > 0 and t >= Z_HINT else "沒有"


def max_drawdown(r: np.ndarray) -> float:
    curve = np.concatenate([[1.0], np.cumprod(1 + r)])
    return float(np.min(curve / np.maximum.accumulate(curve) - 1))


def study(contracts: dict) -> dict[str, Any]:
    series = ts.build_series(contracts)
    pos = ts.positions_from_signal(combo_signal(series["close_index"]))
    ok = series["keep"].copy()
    ok[:int(np.argmax(~np.isnan(pos)))] = False
    p = np.nan_to_num(pos, nan=0.0)
    mkt = ts.strategy_returns(series, np.ones(len(p)))
    net = ts.strategy_returns(series, p)
    idx = np.flatnonzero(ok & ~np.isnan(net) & ~np.isnan(mkt))
    years = len(idx) / ts.TRADING_DAYS
    reg = ts.newey_west_alpha(net[idx], mkt[idx])
    halves = [ts.newey_west_alpha(net[h], mkt[h])["alpha"] for h in np.array_split(idx, 2)]
    ann = ts.TRADING_DAYS * 100
    return {"first": series["dates"][int(idx[0])], "last": series["dates"][int(idx[-1])], "years": years,
            "alpha_pct_per_year": reg["alpha"] * ann, "se_pct_per_year": reg["se"] * ann, "beta": reg["beta"], "t": reg["t"],
            "first_half_alpha": halves[0] * ann, "second_half_alpha": halves[1] * ann,
            "verdict": judge(reg["alpha"], reg["t"], *halves),
            "sharpe": ts.sharpe(net[idx]), "hold_sharpe": ts.sharpe(mkt[idx]),
            "flips_per_year": float(np.sum(np.diff(p[idx]) != 0)) / years,
            "max_drawdown": max_drawdown(net[idx]), "hold_max_drawdown": max_drawdown(mkt[idx]),
            "long_pct_per_year": float(np.sum(net[idx][p[idx] > 0])) / years * 100,
            "short_pct_per_year": float(np.sum(net[idx][p[idx] < 0])) / years * 100,
            "long_share": float(np.mean(p[idx] > 0))}


def main() -> int:
    if OUT.exists():
        print(f"已經跑過一次（{OUT}），照登記不重跑。\n{OUT.read_text(encoding='utf-8')}", file=sys.stderr)
        return 1
    res = study(ts.load_tx_contracts(ts.DEFAULT_DIR / "tx"))
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
