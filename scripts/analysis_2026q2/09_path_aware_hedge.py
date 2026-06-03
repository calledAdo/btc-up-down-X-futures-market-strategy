"""
Path-aware hedge close-out simulator.

When the futures leg stops out, we also CLOSE the poly hedge ticket at the
minute-level poly price observed at the stop minute (since price has moved
against the futures direction, the hedge ticket has typically appreciated).

If futures runs to EOD (close), the hedge resolves at $1 (if our hedge side wins)
or $0 (if it loses) — same as before.

Compare three policies:
  P_RESOLVE : hold hedge to resolution (baseline)
  P_STOPOUT : close hedge at the minute when fut stops out (or at EOD)
  P_OPTIMAL : at each minute, MTM of hedge = poly price observed; we exit at
              stop OR at EOD; report MAX over both choices for robustness check

We also report  P_STOPOUT  PnL split by stop vs eod.
"""
from __future__ import annotations
from pathlib import Path
import numpy as np
import pandas as pd

ROOT = Path("/home/destiny/strategies/btc-up-down-X -futures-market-strategy")
OUT = ROOT / "scripts/analysis_2026q2/out"
MERGED = ROOT / "data/processed/binance_polymarket/20260521Tmarket-files-z025-plain-har-fair"

LEVERAGE = 5
SL_BPS = 80

SIGNALS = [
    ("S1_late_down",     1080, -30,   -5,  "SHORT"),
    ("S2_quiet_240",      240,  -5,    5,  "SHORT"),
    ("S3_modest_up_240",  240,   5,   30,  "LONG"),
    ("S4_modest_up_540",  540,   5,   30,  "LONG"),
    ("S5_morning_dump",    60, -80,  -30,  "SHORT"),
    ("S6_mid_dump_540",   540,-150,  -80,  "SHORT"),
    ("S7_fade_240up",     240,  80,  150,  "SHORT"),
    ("S8_late_dump_1080",1080,-150,  -80,  "SHORT"),
]

HEDGE_OF = {"LONG": "DOWN", "SHORT": "UP"}


def sim_one(m: pd.DataFrame, cp: int, side: str, L: int, sl_bps: int):
    if cp >= len(m):
        return None
    entry = float(m.iloc[cp]["futures_close"])
    rest = m.iloc[cp + 1 :].reset_index(drop=True)
    hedge_side = HEDGE_OF[side]
    if hedge_side == "DOWN":
        p_h = float(m.iloc[cp]["poly_down_price"])
    else:
        p_h = float(m.iloc[cp]["poly_up_price"])
    # Sizing
    SL = sl_bps / 10000
    Q = L * SL / (1 - p_h + L * SL * p_h)
    H = Q * p_h
    fut_pos = L * (1 - H)
    # Path replay
    stop_px = entry * (1 - SL) if side == "LONG" else entry * (1 + SL)
    fut_exit = "eod"
    exit_px = float(rest.iloc[-1]["futures_close"])
    exit_idx_in_rest = len(rest) - 1
    for i, b in rest.iterrows():
        if side == "LONG" and b["futures_low"] <= stop_px:
            exit_px = stop_px; fut_exit = "stop"; exit_idx_in_rest = i; break
        if side == "SHORT" and b["futures_high"] >= stop_px:
            exit_px = stop_px; fut_exit = "stop"; exit_idx_in_rest = i; break
    fut_ret = ((exit_px / entry) - 1) if side == "LONG" else (-((exit_px / entry) - 1))
    fut_pnl = fut_pos * fut_ret
    # Hedge at resolution
    resolved_up = float(m.iloc[-1]["futures_close"]) > float(m.iloc[0]["futures_close"])
    hedge_wins_resolve = (hedge_side == "DOWN" and not resolved_up) or (hedge_side == "UP" and resolved_up)
    hedge_pnl_resolve = Q * ((1 - p_h) if hedge_wins_resolve else -p_h)
    # Hedge at stop minute (path-aware): use poly_{hedge_side}_price at that minute
    if fut_exit == "stop":
        stop_minute_row = rest.iloc[exit_idx_in_rest]
        if hedge_side == "UP":
            p_h_now = float(stop_minute_row["poly_up_price"])
        else:
            p_h_now = float(stop_minute_row["poly_down_price"])
        # PnL of closing hedge here = Q * (p_h_now - p_h)
        hedge_pnl_stopout = Q * (p_h_now - p_h)
        # If NaN (sparse poly fills), fall back to resolution
        if np.isnan(p_h_now):
            hedge_pnl_stopout = hedge_pnl_resolve
    else:
        hedge_pnl_stopout = hedge_pnl_resolve  # ride to resolution if no stop

    return {
        "entry": entry, "exit_px": exit_px, "fut_exit": fut_exit,
        "p_h": p_h, "Q": Q, "fut_pos": fut_pos,
        "fut_pnl_usd": fut_pnl,
        "hedge_pnl_resolve_usd": hedge_pnl_resolve,
        "hedge_pnl_stopout_usd": hedge_pnl_stopout,
        "resolved_up": resolved_up,
        "hedge_side": hedge_side,
    }


def main():
    cps = pd.read_csv(OUT / "checkpoints.csv", parse_dates=["open_utc"])
    cps["yyyymm"] = pd.to_datetime(cps["open_utc"]).dt.strftime("%Y-%m")
    rows = []
    for sig_name, cp, lo, hi, side in SIGNALS:
        sel = cps[(cps["cp_min"] == cp) & (cps["bps"] >= lo) & (cps["bps"] < hi)].copy()
        for _, r in sel.iterrows():
            fp = MERGED / r["yyyymm"] / f"{r['slug']}.csv"
            m = pd.read_csv(fp, parse_dates=["timestamp_utc"]).sort_values("timestamp_utc").reset_index(drop=True)
            sim = sim_one(m, cp, side, LEVERAGE, SL_BPS)
            if sim is None: continue
            rows.append({**sim, "signal": sig_name, "cp": cp, "side": side,
                         "open_utc": r["open_utc"], "slug": r["slug"]})
    res = pd.DataFrame(rows)
    res["total_resolve"] = res["fut_pnl_usd"] + res["hedge_pnl_resolve_usd"]
    res["total_stopout"] = res["fut_pnl_usd"] + res["hedge_pnl_stopout_usd"]
    res.to_csv(OUT / "path_aware_sim.csv", index=False)
    print(f"wrote path_aware_sim.csv ({len(res)} rows)")

    def block(s, label, n):
        s = s.astype(float) * 100
        win = (s > 0).mean()
        print(f"  {label:>40}  n={n:>3}  mean={s.mean():+6.2f}%  median={s.median():+6.2f}%  std={s.std():5.2f}%  win={win*100:5.1f}%  best={s.max():+6.2f}%  worst={s.min():+6.2f}%  sharpe={(s.mean()/s.std() if s.std()>0 else 0):+.2f}")

    print()
    print("="*128)
    print(f"PATH-AWARE HEDGE CLOSE-OUT vs RESOLVE-HOLD  (L={LEVERAGE}x, SL={SL_BPS}bps)")
    print("="*128)
    summary = []
    for sig_name, cp, lo, hi, side in SIGNALS:
        sub = res[res["signal"] == sig_name]
        if sub.empty: continue
        n = len(sub)
        print(f"\n[{sig_name}]  cp={cp}m  {side}  bps∈[{lo},{hi})")
        block(sub["total_resolve"], "RESOLVE-HOLD total", n)
        block(sub["total_stopout"], "PATH-AWARE total", n)
        # stops only vs eod
        stops = sub[sub["fut_exit"] == "stop"]
        eod   = sub[sub["fut_exit"] == "eod"]
        if not stops.empty:
            block(stops["total_resolve"], "  stops|RESOLVE", len(stops))
            block(stops["total_stopout"], "  stops|PATH-AWARE", len(stops))
        if not eod.empty:
            block(eod["total_resolve"], "  EOD  |RESOLVE", len(eod))
        summary.append((sig_name, n,
                        sub["total_resolve"].mean(), sub["total_resolve"].std(), sub["total_resolve"].min(),
                        sub["total_stopout"].mean(), sub["total_stopout"].std(), sub["total_stopout"].min()))

    print("\n" + "="*128)
    print("SUMMARY (per $1 capital, %)  — RESOLVE vs PATH-AWARE")
    print("="*128)
    s = pd.DataFrame(summary, columns=["signal","n","mean_R","std_R","min_R","mean_PA","std_PA","min_PA"])
    s["sharpe_R"] = s["mean_R"]/s["std_R"]
    s["sharpe_PA"] = s["mean_PA"]/s["std_PA"]
    s[["mean_R","std_R","min_R","mean_PA","std_PA","min_PA"]] *= 100
    print(s.to_string(index=False, float_format=lambda x: f"{x:+.2f}"))

    # Aggregate portfolio
    print()
    res_sorted = res.sort_values("open_utc").reset_index(drop=True)
    for col, label in [("total_resolve","RESOLVE-HOLD"), ("total_stopout","PATH-AWARE")]:
        s = res_sorted[col]
        print(f"ALL SIGNALS portfolio under {label}:")
        print(f"  n={len(s)}  total={s.sum()*100:+.1f}%  mean={s.mean()*100:+.3f}%  std={s.std()*100:.3f}%  sharpe={s.mean()/s.std():+.3f}  worst={s.min()*100:+.2f}%  best={s.max()*100:+.2f}%")


if __name__ == "__main__":
    main()
