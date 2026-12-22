"""只做「非常明確」的爆量訊號、停利小的離線檢驗（update.md 發現 88）。

發現 43／44 的事件門檻最高 50 點、量比 2；這裡把訊號收緊（5 分鐘 ≥ 100／150 點、量比 ≥ 3／5），出場同發現 44（停利停損先到先出、滿 30 分鐘出），
停利 {20, 30}、停損 {30, 50}。規則在跑之前登記在 update.md，只跑一次（`data/signal_clear_result.json` 已存在就印出舊結果）。
離線研究：策略、風控、下單模組不得引用（tests/test_signal_clear_study.py 靜態檢查）。"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Optional, Sequence

import numpy as np

from core import signal_rules as sr
from core import signal_study as ss

ROOT = Path(__file__).resolve().parent.parent
RESULT_PATH = ROOT / "data" / "signal_clear_result.json"
POINTS = (100, 150)
VOL_RATIOS = (3.0, 5.0)
TP_GRID = (20, 30)
SL_GRID = (30, 50)
T_CRIT = 2.74                     # 單尾 α＝0.05、Bonferroni m＝16（精確 2.734 進位）
MIN_EVENTS = 100


def find_events(p: ss.Panel, ratio: np.ndarray, pts: float, vol_ratio: float) -> list[tuple[int, sr.Event]]:
    return [(d, e) for d in range(len(p.dates)) for e in sr.detect(p.c[d], ratio[d], sr.threshold_pct(pts), vol_ratio=vol_ratio)]


def stats(res: Sequence[tuple[int, sr.Bracket]]) -> dict[str, Any]:
    st = ss.bracket_stats(res)
    if st.get("n"):
        st["pass"] = bool(st["n"] >= MIN_EVENTS and st["t"] >= T_CRIT and st["half1"] > 0 and st["half2"] > 0)
    return st


def run(rows: Sequence[dict[str, Any]], start: Optional[str] = None, end: Optional[str] = None, seed: int = 7) -> dict[str, Any]:
    p = ss.build_panel(rows, start, end)
    ratio = ss.ratios(p)
    cost = sr.cost_pct()
    res: dict[str, Any] = {"version": 1, "dates": [p.dates[0], p.dates[-1]] if p.dates else [], "n_days": len(p.dates), "cost_pts": sr.cost_pts(), "t_crit": T_CRIT,
                           "min_events": MIN_EVENTS, "max_hold": sr.MAX_HOLD, "events": {}, "tests": {}, "passes": []}
    for pts in POINTS:
        for vr in VOL_RATIOS:
            ev = find_events(p, ratio, pts, vr)
            res["events"][f"{pts}/{vr:g}"] = len(ev)
            for tp in TP_GRID:
                for sl_ in SL_GRID:
                    key = f"{pts}/{vr:g}/{tp}/{sl_}"
                    st = stats(ss.bracket_outcomes(p, ev, sr.threshold_pct(tp), sr.threshold_pct(sl_), cost))
                    ctrl = ss.bracket_outcomes(p, ev, sr.threshold_pct(tp), sr.threshold_pct(sl_), cost, flip=np.random.default_rng(seed))
                    st["control_net_pts"] = float(np.mean([b.net for _, b in ctrl])) * sr.REF_PRICE if ctrl else float("nan")
                    res["tests"][key] = st
                    if st.get("pass"):
                        res["passes"].append(key)
    res["verdict"] = "有線索（至少一個檢定過關，仍需前向驗證）" if res["passes"] else "沒有任何檢定過關"
    return res


def format_report(r: dict[str, Any]) -> str:
    L = [f"非常明確的爆量訊號加小停利：{r['dates'][0]} ～ {r['dates'][1]}，{r['n_days']} 個日盤；成本 {r['cost_pts']:g} 點；最長持有 {r['max_hold']} 分鐘",
         f"判定（登記於跑之前）：16 個檢定，t ≥ {r['t_crit']}、事件數 ≥ {r['min_events']}、前後兩半的平均淨報酬都 > 0", ""]
    for pts in POINTS:
        for vr in VOL_RATIOS:
            L.append(f"門檻 {pts} 點、量比 ≥ {vr:g}（事件 {r['events'].get(f'{pts}/{vr:g}', 0)} 筆）")
            for tp in TP_GRID:
                for sl_ in SL_GRID:
                    s = r["tests"][f"{pts}/{vr:g}/{tp}/{sl_}"]
                    if not s.get("n"):
                        L.append(f"   TP{tp}/SL{sl_}：沒有事件")
                        continue
                    L.append(f"   TP{tp}/SL{sl_}：n={s['n']:4d}  淨 {s['mean_net_pts']:+6.2f} 點  t={s['t']:+5.2f}  毛 {s['mean_gross_pts']:+6.2f}  勝率 {s['win']:.0%}  "
                             f"停利 {s['share_tp']:.0%}／停損 {s['share_sl']:.0%}／時間 {s['share_time']:.0%}  對照(隨機方向) {s['control_net_pts']:+6.2f}  {'✅ 過關' if s['pass'] else '—'}")
    L += ["", f"結論：{r['verdict']}" + (f"（{', '.join(r['passes'])}）" if r["passes"] else "")]
    return "\n".join(L)


def main(argv: Optional[list[str]] = None) -> int:  # pragma: no cover
    a = list(sys.argv[1:] if argv is None else argv)
    if RESULT_PATH.exists() and "--rerun" not in a:
        print(f"（已經跑過，登記的規則只跑一次；以下是 {RESULT_PATH} 存的結果。要重跑請加 --rerun 並在 update.md 說明原因）\n")
        print(format_report(json.loads(RESULT_PATH.read_text(encoding="utf-8"))))
        return 0
    from core.market_store import MarketStore
    res = run(MarketStore().bars_1m("TXF"))
    RESULT_PATH.parent.mkdir(parents=True, exist_ok=True)
    RESULT_PATH.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(format_report(res))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
