"""先看中長期趨勢、再決定日盤與留倉怎麼做（update.md 發現 89）。

判定標準在跑之前寫在 update.md 發現 89；只跑一次（結果存 data/trend_session_result.json；--rerun 才重跑）。
3 個檢定：H1 偏多時日盤做多、H2 偏空時日盤做空、H3 趨勢對留倉過夜有沒有加分；另外只描述幾個「系統」與留倉的執行時點。
資料：期交所 TX 日行情（同發現 72 的同合約日盤／過夜報酬）＋三取二趨勢（發現 85）；執行時點用券商 1 分 K（日盤 bars_1m、夜盤 night_bars.db）。
純離線研究：策略／風控／下單模組不得引用（tests/test_trend_session_study.py 靜態檢查）。
用法：python -m core.trend_session_study [--rerun]"""
from __future__ import annotations

import json
import math
import sqlite3
import sys
from contextlib import closing
from datetime import date
from typing import Any, Optional, Sequence

import numpy as np

from core import drift_timing_study as dt
from core import trend_combo_study as tc
from core import trend_study as ts
from core.weekly_straddle_study import mean_test, slope_test

RESULT_PATH = ts.DEFAULT_DIR.parent / "trend_session_result.json"
NIGHT_DB = ts.DEFAULT_DIR.parent / "night_bars.db"
NW_LAG = 10
Z = 2.69                                   # 單尾 α 0.05、Bonferroni 14（台指日線先前約 11 個檢定＋這次 3 個）
PTS = 47000.0                              # 換算成現在的點數
COST = 4.0 / PTS                           # 微台來回 4 點
VOL_WIN = 60                               # S4 的 σ̂：前 60 天過夜報酬的標準差
NT_PER_PT = 10.0                           # 微台每點 10 元
WORST_SHARE = 0.10                         # 「最差一晚不超過權益 10%」
ENTRIES = (1340, 1345, 1500)               # 留倉進場：日盤 13:40 收、13:45 收（日盤收盤）、夜盤第一根開盤
EXITS = (500, 845, 900)                    # 出場：夜盤最後一根收（05:00）、日盤第一根開盤（08:45）、09:00 收


# ── 資料對齊 ────────────────────────────────────────────────────────

def align(days: dict[str, dt.Day], contracts: dict[str, dict[str, tuple[float, float]]]) -> dict[str, np.ndarray]:
    """發現 72 的 O／D 加上兩個趨勢欄：s1＝第 i−1 天收盤的三取二（日盤用）、s2＝第 i−2 天收盤的（過夜用，收盤前就要決定）。"""
    b = dt.build(days)
    S = ts.build_series(contracts)
    sig = tc.combo_signal(S["close_index"])
    idx = {d: k for k, d in enumerate(S["dates"])}

    def lag(d: str, j: int) -> float:
        k = idx.get(d)
        return float(sig[k - j]) if k is not None and k - j >= 0 else math.nan
    b["s1"] = np.array([lag(d, 1) for d in b["date"]], dtype=float)
    b["s2"] = np.array([lag(d, 2) for d in b["date"]], dtype=float)
    b["front"] = np.array([days[d].front for d in b["date"]], dtype=object)
    return b


# ── 檢定 ──────────────────────────────────────────────────────────

def check_mean(x: np.ndarray) -> dict[str, Any]:
    out = mean_test(x, NW_LAG)
    out["first"], out["second"] = dt._halves_ok(x, lambda s: float(np.mean(x[s])))
    out["pass"] = bool(out["t"] is not None and out["t"] >= Z and (out["first"] or 0) > 0 and (out["second"] or 0) > 0)
    return out


def check_h3(O: np.ndarray, s2: np.ndarray) -> dict[str, Any]:
    m = np.isfinite(s2)
    y, g = O[m], (s2[m] > 0).astype(float)
    out = slope_test(y, g, NW_LAG)

    def diff(s: slice) -> Optional[float]:
        yy, gg = y[s], g[s] > 0
        return float(yy[gg].mean() - yy[~gg].mean()) if gg.any() and (~gg).any() else None
    out["first"], out["second"] = dt._halves_ok(y, diff)
    out["n_long"], out["n_short"] = int(g.sum()), int((1 - g).sum())
    out["pass"] = bool(out["t"] is not None and out["t"] >= Z and (out["first"] or 0) > 0 and (out["second"] or 0) > 0)
    return out


def tests(b: dict[str, np.ndarray]) -> dict[str, Any]:
    long1, short1 = b["s1"] == 1, b["s1"] == -1
    return {"H1": check_mean(b["D"][long1] - COST), "H2": check_mean(-b["D"][short1] - COST), "H3": check_h3(b["O"], b["s2"])}


# ── 系統（只描述）──────────────────────────────────────────────────

def pnl(b: dict[str, np.ndarray], pos_o: np.ndarray, pos_d: np.ndarray) -> np.ndarray:
    """每天的損益（比例，1 口）：過夜段部位 pos_o、日盤段部位 pos_d。部位每變動 1 口扣半個來回成本；
    抱著部位跨過換月（今天的主力合約和昨天不同）時，帶過去的那部分扣一個來回。"""
    n = len(b["O"])
    out = np.zeros(n)
    prev_d = 0.0
    for i in range(n):
        po, pd = float(pos_o[i]), float(pos_d[i])
        cost = abs(po - prev_d) * COST / 2 + abs(pd - po) * COST / 2
        if i > 0 and b["front"][i] != b["front"][i - 1]:
            cost += min(po, prev_d) * COST
        out[i] = po * b["O"][i] + pd * b["D"][i] - cost
        prev_d = pd
    return out


def trailing_sd(O: np.ndarray, window: int = VOL_WIN) -> np.ndarray:
    """σ̂_i＝第 i−window～i−1 天過夜報酬的標準差（第 i−1 天收盤時都已知）；前 window 天是 NaN。"""
    n = len(O)
    sig = np.full(n, np.nan)
    for i in range(window, n):
        sig[i] = float(np.std(O[i - window:i], ddof=1))
    return sig


def vol_weights(O: np.ndarray, window: int = VOL_WIN) -> np.ndarray:
    """第 i 天的口數權重＝min(1, 目標 ÷ σ̂_i)；目標＝全期 σ̂ 的中位數（登記的定義，只影響點數的大小、不影響夏普）。σ̂ 還沒有的日子權重 0。"""
    sig = trailing_sd(O, window)
    target = float(np.nanmedian(sig)) if np.isfinite(sig).any() else math.nan
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(np.isfinite(sig) & (sig > 0), np.minimum(1.0, target / sig), 0.0)


def systems(b: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    n = len(b["O"])
    one, zero = np.ones(n), np.zeros(n)
    longo, longd = (b["s2"] == 1).astype(float), (b["s1"] == 1).astype(float)
    return {"S0 一直抱": pnl(b, one, one), "S1 每晚留倉": pnl(b, one, zero), "S2 偏多才抱": pnl(b, longo, longd),
            "S3 偏多才留倉過夜": pnl(b, longo, zero), "S4 S3＋依風險調口數": pnl(b, longo * vol_weights(b["O"]), zero)}


def metrics(x: np.ndarray, dates: Sequence[str]) -> dict[str, Any]:
    p = np.asarray(x, dtype=float) * PTS
    cum = np.cumsum(p)
    peak = np.maximum.accumulate(np.concatenate([[0.0], cum]))[1:]
    years = np.array([d[:4] for d in dates])
    by_year = {y: float(p[years == y].sum()) for y in sorted(set(years))}
    wy = min(by_year, key=by_year.get) if by_year else None
    worst = float(p.min()) if len(p) else 0.0
    return {"pts_year": float(p.mean() * ts.TRADING_DAYS), "sharpe": ts.sharpe(np.asarray(x, dtype=float)), "max_dd": float((cum - peak).min()) if len(p) else 0.0,
            "worst_day": worst, "worst_year": [wy, by_year.get(wy)] if wy else None, "exposure": float(np.mean(np.abs(x) > 0)),
            "equity_for_worst": -worst * NT_PER_PT / WORST_SHARE if worst < 0 else 0.0, "by_year": by_year}


# ── 執行時點（只描述）──────────────────────────────────────────────

def settlement_day(d: str) -> bool:
    x = date.fromisoformat(d)
    return x.weekday() == 2 and 15 <= x.day <= 21


def execution(day_rows: Sequence[dict[str, Any]], night_rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """每個日盤 d（月結算日略過，因為夜盤已經換成下個月合約）：進場 13:40／13:45 收或夜盤第一根開盤，出場夜盤最後一根收（05:00）、
    下一個日盤第一根開盤（08:45）或 09:00 收。九種組合都用同一批日子（六個價格都有的），點數換算成 47,000 的比例。"""
    day: dict[str, dict[int, tuple[float, float]]] = {}
    for r in day_rows:
        day.setdefault(str(r["date"]), {})[int(r["hhmm"])] = (float(r["open"]), float(r["close"]))
    night: dict[str, list[tuple[int, int, float, float]]] = {}
    for r in night_rows:
        night.setdefault(str(r["date"]), []).append((int(r["seq"]), int(r["hhmm"]), float(r["open"]), float(r["close"])))
    ds = sorted(day)
    res: dict[tuple[int, int], list[float]] = {(e, x): [] for e in ENTRIES for x in EXITS}
    used = 0
    for d, nd in zip(ds, ds[1:]):
        nb = sorted(night.get(d, []))
        if settlement_day(d) or not nb or nb[0][1] != 1501 or nb[-1][1] != 500:
            continue
        a, z = day[d], day[nd]
        if 1340 not in a or 1345 not in a or 846 not in z or 900 not in z:
            continue
        ent = {1340: a[1340][1], 1345: a[1345][1], 1500: nb[0][2]}
        ext = {500: nb[-1][3], 845: z[846][0], 900: z[900][1]}
        used += 1
        for e in ENTRIES:
            for x in EXITS:
                res[(e, x)].append((ext[x] / ent[e] - 1) * PTS)
    out: dict[str, Any] = {"days": used, "first": None, "combos": {}}
    for (e, x), v in res.items():
        a = np.array(v)
        out["combos"][f"{e:04d}->{x:04d}"] = {"n": len(a), "mean": float(a.mean()) if len(a) else None, "sd": float(a.std(ddof=1)) if len(a) > 1 else None,
                                              "net": float(a.mean() - COST * PTS) if len(a) else None, "t": mean_test(a / PTS, 0)["t"] if len(a) > 3 else None}
    return out


# ── 全部 ──────────────────────────────────────────────────────────

def run(days: dict[str, dt.Day], contracts: dict[str, dict[str, tuple[float, float]]], day_rows: Sequence[dict[str, Any]] = (),
        night_rows: Sequence[dict[str, Any]] = ()) -> dict[str, Any]:
    b = align(days, contracts)
    h = tests(b)
    sy = {k: metrics(v, list(b["date"])) for k, v in systems(b).items()}
    return {"n": len(b["O"]), "first": b["date"][0] if len(b["O"]) else None, "last": b["date"][-1] if len(b["O"]) else None, "z": Z,
            "states": {"long": int((b["s1"] == 1).sum()), "short": int((b["s1"] == -1).sum()), "unknown": int(np.isnan(b["s1"]).sum())},
            **h, "verdict": {k: "過關" if h[k]["pass"] else "沒過" for k in ("H1", "H2", "H3")}, "systems": sy,
            "execution": execution(day_rows, night_rows) if day_rows and night_rows else None}


def _f(x: Optional[float], spec: str = "+.1f") -> str:
    return "—" if x is None else format(x, spec)


def format_report(r: dict[str, Any]) -> str:
    L = [f"先看中長期趨勢、再決定日盤與留倉怎麼做（發現 89）：{r['first']} ～ {r['last']}，{r['n']} 天；偏多 {r['states']['long']}／偏空 {r['states']['short']}／未定 {r['states']['unknown']}",
         f"過關：t ≥ {r['z']}、前後兩半都 > 0（點數換到 47,000，成本 4 點）", ""]
    names = {"H1": "H1 偏多時日盤做多（淨）", "H2": "H2 偏空時日盤做空（淨）", "H3": "H3 過夜：偏多日 − 偏空日"}
    for k in ("H1", "H2", "H3"):
        h = r[k]
        m = h.get("mean") if k != "H3" else h.get("b")
        L.append(f"{names[k]}：n={h['n']}  平均 {_f(None if m is None else m * PTS)} 點  t={_f(h['t'], '+.2f')}  "
                 f"前半 {_f(None if h['first'] is None else h['first'] * PTS)}／後半 {_f(None if h['second'] is None else h['second'] * PTS)}  → {r['verdict'][k]}")
    L += ["", "系統（1 口微台，只描述）：年化點數、夏普、最大回落、最差一天、最差一年、在場比例、最差一天 ≤ 權益 10% 要的權益"]
    for k, s in r["systems"].items():
        wy = s["worst_year"]
        L.append(f"  {k}：{s['pts_year']:+8.0f} 點/年  夏普 {s['sharpe']:+.2f}  回落 {s['max_dd']:+.0f}  最差一天 {s['worst_day']:+.0f}  "
                 f"最差一年 {wy[0]} {wy[1]:+.0f}  在場 {s['exposure']:.0%}  權益 {s['equity_for_worst']:,.0f} 元" if wy else f"  {k}：沒有資料")
    ex = r.get("execution")
    if ex:
        L += ["", f"留倉的執行時點（1 分 K，{ex['days']} 晚，毛點數；淨＝扣 4 點）"]
        for k, c in ex["combos"].items():
            L.append(f"  {k}：平均 {_f(c['mean'])}  標準差 {_f(c['sd'], '.0f')}  淨 {_f(c['net'])}  t={_f(c['t'], '+.2f')}")
    return "\n".join(L)


def _night_rows() -> list[dict[str, Any]]:  # pragma: no cover
    with closing(sqlite3.connect(f"file:{NIGHT_DB}?mode=ro", uri=True)) as c:
        c.row_factory = sqlite3.Row
        return [dict(x) for x in c.execute("SELECT date, seq, hhmm, open, close FROM bars_night_1m WHERE code='TXF' ORDER BY date, seq")]


def main(argv: Optional[list[str]] = None) -> int:  # pragma: no cover
    a = list(sys.argv[1:] if argv is None else argv)
    if RESULT_PATH.exists() and "--rerun" not in a:
        print(f"（已經跑過，登記的規則只跑一次；以下是 {RESULT_PATH} 存的結果。要重跑請加 --rerun 並在 update.md 說明原因）\n")
        print(format_report(json.loads(RESULT_PATH.read_text(encoding="utf-8"))))
        return 0
    from core.market_store import MarketStore
    res = run(dt.load_tx(), ts.load_tx_contracts(ts.DEFAULT_DIR / "tx"), MarketStore().bars_1m("TXF"), _night_rows())
    RESULT_PATH.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(format_report(res))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
