"""參考進場訊號的歷史成績（update.md 發現 83）：TXF 日盤 1 分 K 上跑一次，存 data/ref_signal_history.json。描述性，不是過關檢定。

    python -m core.ref_history          # 已經跑過（結果檔在）就拒絕再跑
只讀本機 market_state.db，不連券商、不碰下單。"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

import numpy as np

from core import ref_rules as rr
from core import signal_rules as sr

RESULT_PATH = Path(__file__).resolve().parent.parent / "data" / "ref_signal_history.json"
RECENT_SESSIONS = 60


def to_arrays(bars: list[tuple]) -> dict[str, np.ndarray]:
    """[(起始時間, 開, 高, 低, 收, 量)] → 以 08:45 為 0 的 300 格。"""
    a = {k: np.full(rr.N_DAY, np.nan) for k in ("o", "h", "l", "c", "v")}
    for ts, o, h, lo, c, v in bars:
        t = datetime.fromtimestamp(ts)
        i = t.hour * 60 + t.minute - (8 * 60 + 45)
        if 0 <= i < rr.N_DAY:
            a["o"][i], a["h"][i], a["l"][i], a["c"][i], a["v"][i] = o, h, lo, c, v
    return a


def compute(days: dict[str, list[tuple]]) -> dict[str, Any]:
    rows: dict[str, list[dict]] = {k: [] for k in rr.RULES}
    keys = sorted(days)
    prev: Optional[np.ndarray] = None
    for d in keys:
        a = to_arrays(days[d])
        for s in rr.signals(a):
            sig = rr.sigma(prev, a["c"], s.m)
            if sig is None:
                continue
            r = rr.scored(a, s, sig, int(d.replace("-", "")[:8]))
            if r:
                rows[s.rule].append(r)
        prev = a["c"]
    recent = {int(d.replace("-", "")[:8]) for d in keys[-RECENT_SESSIONS:]}
    out: dict[str, Any] = {"sessions": len(keys), "first": keys[0] if keys else None, "last": keys[-1] if keys else None,
                           "cost_pts": sr.cost_pts(), "rules": {}}
    for k, v in rows.items():
        years: dict[str, list[dict]] = {}
        for r in v:
            years.setdefault(str(r["day"])[:4], []).append(r)
        out["rules"][k] = {**rr.stats(v), "per_session": len(v) / len(keys) if keys else 0.0,
                           "recent": rr.stats([r for r in v if r["day"] in recent]),
                           "years": {y: rr.stats(x) for y, x in sorted(years.items())}}
    return out


def load(path: Optional[Path] = None) -> Optional[dict[str, Any]]:
    try:
        d = json.loads((path or RESULT_PATH).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) and isinstance(d.get("rules"), dict) else None
    except (OSError, ValueError):
        return None


def main() -> int:  # pragma: no cover
    if RESULT_PATH.exists():
        print(f"已經跑過了：{RESULT_PATH}（只跑一次）")
        return 2
    from core.backtest import load_days
    res = compute(load_days(source="bars"))
    res["ran_at"] = datetime.now().isoformat(timespec="seconds")
    RESULT_PATH.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{res['first']}～{res['last']}，{res['sessions']} 個日盤")
    for k, x in res["rules"].items():
        print(f"{rr.RULES[k]}：{x['n']} 次（每天 {x['per_session']:.1f}）勝率 {x['win']:.1%}（亂猜 {x['rand_win']:.1%}）"
              f"平均 {x['net']:+.2f}（亂猜 {x['rand_net']:+.2f}）t={x['t']:+.2f}｜近 {RECENT_SESSIONS} 天 {x['recent'].get('n', 0)} 次 {x['recent'].get('net', 0):+.2f}")
        print("    各年：" + "　".join(f"{y} {v['net']:+.1f}" for y, v in x["years"].items()))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
