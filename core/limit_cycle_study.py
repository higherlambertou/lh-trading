"""趨勢裡「價外限價進場＋帶停利」比市價進場好嗎（update.md 發現 87）。

判定標準在 update.md、看結果之前寫死，**只跑一次**：`python -m core.limit_cycle_study`（結果存在就拒絕重跑）。
資料：期交所〈期貨每日交易行情〉TX 日盤開高低收（2003 起）；方向＝三取二（發現 85，只用 ≤ 前一日收盤的資料）。
離線分析，策略／風控／下單不得引用（`tests/test_limit_cycle_study.py` 靜態檢查）。

規則（每天重新評估、一次只持一口）：偏多且空手 → 前一日收盤掛限價買單（收盤 −d×σ，只有當天有效）；成交後停利 +t×σ、停損 −2σ；
出場＝停利、停損、訊號翻空（隔天開盤）。對照 M＝同訊號隔天開盤市價進、停利停損一樣。成交假設見 `bracket_exit`／`simulate`（日線看不出盤中先後，一律保守）。"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any, Optional

import numpy as np

from core import trend_study as ts
from core.oi_study import TX_HEADER, _iso, _num, _rows
from core.trend_combo_study import combo_signal

DEPTHS = (0.5, 1.0)          # 進場價離前一日收盤多遠（σ）
TAKES = (1.0, 2.0)           # 停利離成交價多遠（σ）
STOP = 2.0                   # 停損離成交價多遠（σ，固定不調）
SIGMA_WINDOW = 20
TICK = 1.0                   # 一點：要穿過限價 1 點才算成交
SIDE_COST = ts.SIDE_COST_PTS
HAC_LAG = 20
Z_CLAIM = 2.50               # Bonferroni 4 個檢定
OUT = ts.DEFAULT_DIR.parent / "limit_cycle_result.json"


# ── 資料 ──────────────────────────────────────────────────────────

def load_ohlc(directory: Path) -> dict[str, dict[str, tuple[float, float, float, float]]]:
    """日期 → {到期月份: (開, 高, 低, 收)}：一般交易時段、有成交、價差單不算。"""
    out: dict[str, dict[str, tuple[float, float, float, float]]] = {}
    for f in sorted(directory.glob("*.csv")):
        for r in _rows(f, TX_HEADER):
            exp = r.get("到期月份(週別)", "").strip()
            if r.get("交易時段", "一般").strip() not in ("一般", "") or not (exp.isdigit() and len(exp) == 6):
                continue
            o, h, l, c, v = (_num(r.get(k, "")) for k in ("開盤價", "最高價", "最低價", "收盤價", "成交量"))
            if not (o and h and l and c and v and v > 0):
                continue
            out.setdefault(_iso(r["交易日期"]), {})[exp] = (o, max(h, o, c), min(l, o, c), c)
    return dict(sorted(out.items()))


def build(contracts: dict) -> dict[str, Any]:
    """連續的日 K：第 i 日的開高低收用「第 i−1、i 日都有成交的最近月合約」並乘上縮放，使收盤＝發現 85 的串接收盤指數。
    這樣第 i−1 日收盤 → 第 i 日開盤沒有展期造成的假跳空；點數水準＝第一天的真實點數 × 串接指數（之後因展期基差會和真實價位有些微差，成本的比例影響可忽略）。資料缺一段的日子為 NaN。"""
    two = {d: {e: (v[0], v[3]) for e, v in m.items()} for d, m in contracts.items()}
    s = ts.build_series(two)
    dates = s["dates"]
    n = len(dates)
    first = contracts[dates[0]]
    ci = np.asarray(s["close_index"], float) * first[sorted(first)[0]][3]      # 串接指數從 1.0 起算；乘上第一天的真實點數，成本（點）才換得成正確的比例
    O, H, L = (np.full(n, np.nan) for _ in range(3))
    hold: list[Optional[str]] = [None] * n
    for i in range(1, n):
        if not s["keep"][i - 1]:
            continue
        a, b = contracts[dates[i - 1]], contracts[dates[i]]
        c = sorted(set(a) & set(b))[0]
        k = ci[i - 1] / a[c][3]
        O[i], H[i], L[i] = b[c][0] * k, b[c][1] * k, b[c][2] * k
        hold[i] = c
    roll = np.array([hold[i] is not None and hold[i - 1] is not None and hold[i] != hold[i - 1] for i in range(n)], bool)
    return {"dates": dates, "O": O, "H": H, "L": L, "C": ci, "valid": ~np.isnan(O), "roll": roll}


def sigmas(C: np.ndarray) -> np.ndarray:
    """σ[i]＝到第 i 日收盤為止最近 SIGMA_WINDOW 個日報酬的標準差（只用 ≤ i 的資料）。"""
    r = np.full(len(C), np.nan)
    r[1:] = C[1:] / C[:-1] - 1
    out = np.full(len(C), np.nan)
    for i in range(SIGMA_WINDOW, len(C)):
        w = r[i - SIGMA_WINDOW + 1:i + 1]
        if not np.isnan(w).any():
            out[i] = float(np.std(w, ddof=1))
    return out


# ── 模擬 ──────────────────────────────────────────────────────────

def bracket_exit(side: int, o: float, h: float, l: float, tp: float, sl: float, allow_tp: bool, gap_check: bool) -> Optional[float]:
    """持有中的一天：回傳出場價（沒出場＝None）。保守：同一天停利停損都碰到算停損；停利要穿過 1 點；跳空越過以開盤價成交。"""
    if gap_check:
        if side * (o - tp) >= 0:
            return o                                  # 開盤就越過停利：賣單以開盤價成交（比停利好）
        if side * (o - sl) <= 0:
            return o                                  # 開盤就越過停損：以開盤價出（比停損差）
    stop_hit = l <= sl if side > 0 else h >= sl
    take_hit = h >= tp + TICK if side > 0 else l <= tp - TICK
    if stop_hit:
        return sl
    if take_hit and allow_tp:
        return tp
    return None


def simulate(S: dict[str, Any], sig: np.ndarray, sg: np.ndarray, side: int, mode: str, depth: float, take: float,
             stop: float = STOP, cheat: bool = False) -> dict[str, Any]:
    """逐日模擬；回傳每日報酬 r（NaN＝沒評估的日子）與交易明細。第 i 日只用 sig[i−1]、sg[i−1]（前一日收盤已知）與第 i 日的 K 棒。
    cheat（只給測試的金絲雀）：限價改掛當天的最低價（偷看），應該被檢定抓到「限價大幅較好」。"""
    O, H, L, C, roll, valid = S["O"], S["H"], S["L"], S["C"], S["roll"], S["valid"]
    n = len(C)
    r = np.full(n, np.nan)
    first = int(np.argmax(~np.isnan(sig))) if (~np.isnan(sig)).any() else n
    i0 = max(first, SIGMA_WINDOW) + 1
    in_pos, entry, tp, sl, entry_i = False, 0.0, 0.0, 0.0, 0
    trades: list[dict[str, Any]] = []
    orders = fills = 0
    exposure = 0
    for i in range(i0, n):
        if not valid[i]:
            if in_pos:                                # 資料缺一段：在前一日收盤平掉、不計當天
                in_pos = False
                trades.append({"ret": side * (C[i - 1] - entry) / entry, "days": i - entry_i, "why": "資料缺"})
            continue
        prev = C[i - 1]
        held_at_open = in_pos
        day, cost, exited, entered = 0.0, 0.0, False, False
        if in_pos:
            if roll[i]:
                cost += 2 * SIDE_COST / prev
            if sig[i - 1] != side:
                px, why = O[i], "翻向"
            else:
                px, why = bracket_exit(side, O[i], H[i], L[i], tp, sl, True, True), None
                if px is not None:
                    why = "停利" if side * (px - entry) > 0 else "停損"
            if px is not None:
                day = side * (px - prev) / prev
                cost += SIDE_COST / px
                in_pos, exited = False, True
                trades.append({"ret": side * (px - entry) / entry - 2 * SIDE_COST / entry, "days": i - entry_i + 1, "why": why})
            else:
                day = side * (C[i] - prev) / prev
        if (not held_at_open) and sig[i - 1] == side and not np.isnan(sg[i - 1]):
            sd = sg[i - 1] * prev                      # 價格單位的 σ
            fill: Optional[float] = None
            at_open = True
            if mode == "market":
                fill = O[i]
            else:
                orders += 1
                lv = prev - side * depth * sd
                if cheat:
                    lv = L[i] + TICK if side > 0 else H[i] - TICK
                gap = O[i] < lv if side > 0 else O[i] > lv
                touch = L[i] <= lv - TICK if side > 0 else H[i] >= lv + TICK
                if gap:
                    fill = O[i]
                elif touch:
                    fill, at_open = lv, False
            if fill is not None:
                entered = True
                fills += 1
                entry, entry_i = fill, i
                tp, sl = fill + side * take * sd, fill - side * stop * sd
                cost += SIDE_COST / fill
                # 盤中才成交的那天看不出先後：停利只在「收盤已經越過它」時才算（價格從成交價走到收盤，一定穿過停利價）；停損碰到就算（最低點一定在成交之後）
                take_ok = at_open or (C[i] >= tp + TICK if side > 0 else C[i] <= tp - TICK)
                px = bracket_exit(side, O[i], H[i], L[i], tp, sl, take_ok, False)
                if px is not None:
                    day = side * (px - fill) / fill
                    cost += SIDE_COST / px
                    trades.append({"ret": side * (px - fill) / fill - 2 * SIDE_COST / fill, "days": 1,
                                   "why": "停利" if side * (px - fill) > 0 else "停損"})
                else:
                    day = side * (C[i] - fill) / fill
                    in_pos = True
        r[i] = day - cost
        exposure += 1 if (held_at_open or entered) else 0
    return {"r": r, "trades": trades, "orders": orders, "fills": fills, "exposure_days": exposure}


def hold_returns(S: dict[str, Any], sig: np.ndarray, sg: np.ndarray, side: int) -> np.ndarray:
    """描述用的對照：偏多（空）的日子直接持有（收盤到收盤），換向與展期照付成本。"""
    C, roll, valid = S["C"], S["roll"], S["valid"]
    n = len(C)
    r = np.full(n, np.nan)
    first = int(np.argmax(~np.isnan(sig))) if (~np.isnan(sig)).any() else n
    for i in range(max(first, SIGMA_WINDOW) + 1, n):
        if not valid[i]:
            continue
        on, was = sig[i - 1] == side, sig[i - 2] == side
        day = side * (C[i] / C[i - 1] - 1) if on else 0.0
        cost = SIDE_COST / C[i - 1] * (1 if on != was else 0) + (2 * SIDE_COST / C[i - 1] if (on and was and roll[i]) else 0.0)
        r[i] = day - cost
    return r


# ── 統計 ──────────────────────────────────────────────────────────

def hac_mean(x: np.ndarray, lag: int = HAC_LAG) -> tuple[float, float, float]:
    n = len(x)
    m = float(np.mean(x))
    e = x - m
    s = float(e @ e) / n
    for k in range(1, min(lag, n - 1) + 1):
        s += 2 * (1 - k / (lag + 1)) * float(e[k:] @ e[:-k]) / n
    se = math.sqrt(max(s, 0.0) / n)
    return m, se, (m / se if se > 0 else 0.0)


def judge(mean: float, t: float, first: float, second: float) -> str:
    if mean > 0 and t >= Z_CLAIM and first > 0 and second > 0:
        return "限價較好"
    if mean < 0 and t <= -Z_CLAIM and first < 0 and second < 0:
        return "市價較好"
    return "沒有"


def _drawdown(r: np.ndarray) -> float:
    curve = np.concatenate([[1.0], np.cumprod(1 + r)])
    return float(np.min(curve / np.maximum.accumulate(curve) - 1))


def _desc(r: np.ndarray, idx: np.ndarray, sim: Optional[dict[str, Any]]) -> dict[str, Any]:
    x = r[idx]
    out = {"pct_per_year": float(np.mean(x)) * ts.TRADING_DAYS * 100, "sharpe": ts.sharpe(x), "max_drawdown": _drawdown(x)}
    if sim is not None:
        tr = sim["trades"]
        out.update({"trades": len(tr), "win_rate": float(np.mean([t["ret"] > 0 for t in tr])) if tr else 0.0,
                    "avg_days": float(np.mean([t["days"] for t in tr])) if tr else 0.0,
                    "exit_share": {w: float(np.mean([t["why"] == w for t in tr])) for w in ("停利", "停損", "翻向", "資料缺")} if tr else {},
                    "in_market_share": sim["exposure_days"] / max(len(idx), 1)})
        if sim["orders"]:
            out["fill_rate"] = sim["fills"] / sim["orders"]
    return out


def study(contracts: dict, cheat: bool = False) -> dict[str, Any]:
    S = build(contracts)
    sig = combo_signal(S["C"])
    sg = sigmas(S["C"])
    dates = S["dates"]
    result: dict[str, Any] = {"first": None, "last": None, "years": 0.0, "sides": {}}
    for side, label in ((1, "偏多"), (-1, "偏空（描述）")):
        hold = hold_returns(S, sig, sg, side)
        block: dict[str, Any] = {}
        for depth in DEPTHS:
            for take in TAKES:
                lim = simulate(S, sig, sg, side, "limit", depth, take, cheat=cheat and side > 0)
                mkt = simulate(S, sig, sg, side, "market", depth, take)
                ok = ~np.isnan(lim["r"]) & ~np.isnan(mkt["r"]) & ~np.isnan(hold)
                idx = np.flatnonzero(ok)
                diff = lim["r"][idx] - mkt["r"][idx]
                m, se, t = hac_mean(diff)
                half = len(idx) // 2
                h1, h2 = float(np.mean(diff[:half])), float(np.mean(diff[half:]))
                ann = ts.TRADING_DAYS * 100
                block[f"d{depth}_t{take}"] = {
                    "diff_pct_per_year": m * ann, "se_pct_per_year": se * ann, "t": t, "mde_pct_per_year": 2.8 * se * ann,
                    "first_half": h1 * ann, "second_half": h2 * ann,
                    "verdict": judge(m, t, h1, h2) if side > 0 else None,
                    "limit": _desc(lim["r"], idx, lim), "market": _desc(mkt["r"], idx, mkt), "hold": _desc(hold, idx, None)}
                if result["first"] is None:
                    result["first"], result["last"] = dates[int(idx[0])], dates[int(idx[-1])]
                    result["years"] = len(idx) / ts.TRADING_DAYS
        result["sides"][label] = block
    return result


def format_study(s: dict[str, Any]) -> str:
    L = [f"══ 價外限價進場＋停利 vs 市價進場（同樣停利停損）：{s['first']} → {s['last']}，約 {s['years']:.1f} 年 ══"]
    for label, block in s["sides"].items():
        L.append(f"\n【{label}】")
        for k, v in block.items():
            lim, mkt, hold = v["limit"], v["market"], v["hold"]
            L.append(f"  {k:<11}差 {v['diff_pct_per_year']:+.1f}%/年（標準誤 {v['se_pct_per_year']:.1f}，偵測力 ±{v['mde_pct_per_year']:.1f}）t={v['t']:+.2f} "
                     f"前半 {v['first_half']:+.1f}／後半 {v['second_half']:+.1f}  [{v['verdict'] or '描述'}]\n"
                     f"      限價 {lim['pct_per_year']:+.1f}%/年 夏普 {lim['sharpe']:+.2f} 回落 {lim['max_drawdown']:.0%} 成交率 {lim.get('fill_rate', 0):.0%} 勝率 {lim['win_rate']:.0%} 持有 {lim['avg_days']:.1f} 天 曝險 {lim['in_market_share']:.0%} 出場 {lim['exit_share']}\n"
                     f"      市價 {mkt['pct_per_year']:+.1f}%/年 夏普 {mkt['sharpe']:+.2f} 回落 {mkt['max_drawdown']:.0%} 勝率 {mkt['win_rate']:.0%} 持有 {mkt['avg_days']:.1f} 天 曝險 {mkt['in_market_share']:.0%}　｜　直接持有 {hold['pct_per_year']:+.1f}%/年 夏普 {hold['sharpe']:+.2f} 回落 {hold['max_drawdown']:.0%}")
    claims = [f"{k}＝{v['verdict']}" for k, v in s["sides"]["偏多"].items() if v["verdict"] != "沒有"]
    L.append(f"\n判定（偏多 4 個檢定，|t| ≥ {Z_CLAIM}）：" + (", ".join(claims) if claims else "4 個都是「沒有」"))
    return "\n".join(L)


def main() -> int:
    if OUT.exists():
        print(f"已經跑過一次（{OUT}），照登記不重跑。\n{OUT.read_text(encoding='utf-8')}", file=sys.stderr)
        return 1
    res = study(load_ohlc(ts.DEFAULT_DIR / "tx"))
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(format_study(res))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
