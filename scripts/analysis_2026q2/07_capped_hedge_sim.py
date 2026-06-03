"""
User-aligned framing: poly = HEDGE (caps loss), futures (leveraged) = PROFIT side.

For each signal trigger, we deploy capital C=$1:
  - Reserve H = capital spent on poly hedge ticket (cost = Q * p_h).
  - Remaining capital (C - H) goes into futures with leverage L.
  - Futures stop loss = SL_BPS (in bps from entry).
  - Q is sized so worst-case futures loss is exactly offset by poly hedge payoff:
       L*(C-H)*SL = Q*(1 - p_h)
    For a chosen L and SL we solve for (Q,H) given p_h.

  - If futures wins at minute t: PnL = L*(C-H)*r_t_to_close  (poly hedge loses Q*p_h cost).
    But we also collect Q*(1-p_h) IF the poly side ends in our favor.
  - If futures stops out: realized fut PnL = -L*(C-H)*SL.
    Hedge payoff at resolution is either +Q*(1-p_h) (if resolved against fut direction) or -Q*p_h.

The "loss cap" property holds ONLY when, on a stop event, the day also resolves
in the hedge direction. If stop hits but day reverses to futures side, both legs lose.

We will measure: realized PnL distribution, worst-case loss, Sharpe ratio.
"""
from __future__ import annotations
from pathlib import Path
import numpy as np
import pandas as pd

ROOT = Path("/home/destiny/strategies/btc-up-down-X -futures-market-strategy")
OUT = ROOT / "scripts/analysis_2026q2/out"
MERGED = ROOT / "data/processed/binance_polymarket/20260521Tmarket-files-z025-plain-har-fair"

LEVERAGE = 5
SL_BPS = 80     # 0.8% stop on raw price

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


def sim_one_trade(m: pd.DataFrame, cp: int, side: str, L: int, sl_bps: int) -> dict:
    if cp >= len(m): return None
    entry = float(m.iloc[cp]["futures_close"])
    rest = m.iloc[cp + 1 :].reset_index(drop=True)
    if side == "LONG":
        stop_px = entry * (1 - sl_bps / 10000)
        hedge_side = "DOWN"
        p_h = float(m.iloc[cp]["poly_down_price"])
    else:
        stop_px = entry * (1 + sl_bps / 10000)
        hedge_side = "UP"
        p_h = float(m.iloc[cp]["poly_up_price"])
    # Resolve fut leg
    exit_reason = "eod"
    exit_px = float(rest.iloc[-1]["futures_close"])
    for _, b in rest.iterrows():
        if side == "LONG" and b["futures_low"] <= stop_px:
            exit_px = stop_px; exit_reason = "stop"; break
        if side == "SHORT" and b["futures_high"] >= stop_px:
            exit_px = stop_px; exit_reason = "stop"; break
    if side == "LONG":
        fut_ret = (exit_px / entry) - 1
    else:
        fut_ret = -((exit_px / entry) - 1)
    # Resolution
    resolved_up = float(m.iloc[-1]["futures_close"]) > float(m.iloc[0]["futures_close"])
    hedge_wins = (hedge_side == "DOWN" and not resolved_up) or (hedge_side == "UP" and resolved_up)
    return {
        "entry": entry, "exit_px": exit_px, "exit_reason": exit_reason,
        "fut_ret": fut_ret,
        "p_h": p_h, "hedge_wins": hedge_wins, "hedge_side": hedge_side,
        "resolved_up": resolved_up,
    }


def main():
    cps = pd.read_csv(OUT / "checkpoints.csv", parse_dates=["open_utc"])
    cps["yyyymm"] = pd.to_datetime(cps["open_utc"]).dt.strftime("%Y-%m")
    out_rows = []
    for sig_name, cp, lo, hi, side in SIGNALS:
        sel = cps[(cps["cp_min"] == cp) & (cps["bps"] >= lo) & (cps["bps"] < hi)].copy()
        for _, r in sel.iterrows():
            yyyymm = r["yyyymm"]; slug = r["slug"]
            fp = MERGED / yyyymm / f"{slug}.csv"
            m = pd.read_csv(fp, parse_dates=["timestamp_utc"]).sort_values("timestamp_utc").reset_index(drop=True)
            t = sim_one_trade(m, cp, side, LEVERAGE, SL_BPS)
            if t is None: continue
            # Sizing: solve for Q,H given C=1, leverage L, stop fraction = SL_BPS/10000
            #   fut_pos = L*(1-H)  (this is the notional risked)
            #   fut_loss_at_stop = fut_pos * (SL_BPS/10000)
            #   hedge_payoff = Q*(1 - p_h)
            #   set fut_loss == hedge_payoff  ⇒  L*(1-H)*SL = Q*(1 - p_h)
            #   capital spent on hedge: H = Q * p_h
            # ⇒  L * (1 - Q*p_h) * SL = Q*(1 - p_h)
            # ⇒  Q = L*SL / (1 - p_h + L*SL*p_h)
            SL = SL_BPS / 10000
            p_h = t["p_h"]
            Q = LEVERAGE * SL / (1 - p_h + LEVERAGE * SL * p_h)
            H = Q * p_h
            fut_pos_notional = LEVERAGE * (1 - H)
            fut_pnl_usd = fut_pos_notional * t["fut_ret"]    # PnL in $ given $1 capital
            hedge_pnl_usd = Q * (1 - p_h) if t["hedge_wins"] else -Q * p_h
            total_pnl_usd = fut_pnl_usd + hedge_pnl_usd
            out_rows.append({
                "signal": sig_name, "cp": cp, "side": side,
                "open_utc": r["open_utc"], "slug": slug,
                "p_h": p_h, "Q": Q, "H": H,
                "fut_pos_notional": fut_pos_notional, "fut_ret": t["fut_ret"],
                "fut_exit": t["exit_reason"],
                "hedge_side": t["hedge_side"], "hedge_wins": t["hedge_wins"],
                "fut_pnl_usd": fut_pnl_usd, "hedge_pnl_usd": hedge_pnl_usd,
                "total_pnl_usd": total_pnl_usd,
                "resolved_up": t["resolved_up"],
            })
    res = pd.DataFrame(out_rows)
    res.to_csv(OUT / "capped_hedge_sim.csv", index=False)
    print(f"wrote capped_hedge_sim.csv ({len(res)} rows) ")
    print(f"LEVERAGE={LEVERAGE}x, SL={SL_BPS}bps, hedge sized to cap stop-loss")
    print()
    print("="*120)
    print("PER-SIGNAL: realized PnL on $1 capital (percent)")
    print("="*120)

    def block(s, label, n):
        s = s.astype(float) * 100  # pct
        win = (s > 0).mean()
        print(f"  {label:>30}  n={n:>3}  mean={s.mean():+6.2f}%  median={s.median():+6.2f}%  std={s.std():5.2f}%  win={win*100:5.1f}%  best={s.max():+6.2f}%  worst={s.min():+6.2f}%  sharpe={(s.mean()/s.std() if s.std()>0 else 0):+.2f}")

    summary = []
    for sig_name, cp, lo, hi, side in SIGNALS:
        sub = res[res["signal"] == sig_name]
        if sub.empty: continue
        n = len(sub)
        print(f"\n[{sig_name}]  cp={cp}m  side={side}  bps∈[{lo},{hi})")
        block(sub["fut_pnl_usd"], "futures leg", n)
        block(sub["hedge_pnl_usd"], "poly hedge leg", n)
        block(sub["total_pnl_usd"], "TOTAL (per $1)", n)
        # Bucket by (stop, resolved_up=hedge_wins)
        sub2 = sub.copy()
        sub2["scenario"] = (
            (sub2["fut_exit"].astype(str) + "_" + np.where(sub2["hedge_wins"], "H+", "H-"))
        )
        print(f"    Scenario counts: {sub2['scenario'].value_counts().to_dict()}")
        summary.append((sig_name, n, sub["total_pnl_usd"].mean(), sub["total_pnl_usd"].std(), sub["total_pnl_usd"].min(), sub["total_pnl_usd"].max(), (sub["total_pnl_usd"]>0).mean()))

    print("\n"+"="*120)
    print("SUMMARY TABLE — total PnL per $1 capital")
    print("="*120)
    sdf = pd.DataFrame(summary, columns=["signal","n","mean","std","min","max","win"])
    sdf["sharpe"] = sdf["mean"] / sdf["std"]
    sdf[["mean","std","min","max","win"]] *= 100
    print(sdf.to_string(index=False, float_format=lambda x: f"{x:+.2f}"))

    # Aggregate portfolio (one signal per trigger, sum PnL chronologically)
    res_sorted = res.sort_values("open_utc").reset_index(drop=True)
    res_sorted["cum_pnl"] = res_sorted["total_pnl_usd"].cumsum()
    print(f"\nALL SIGNALS COMBINED: n={len(res_sorted)} trades")
    print(f"  total PnL = {res_sorted['total_pnl_usd'].sum()*100:+.1f}%  (= ${res_sorted['total_pnl_usd'].sum():+.2f} per $1 per trade × n trades)")
    print(f"  mean      = {res_sorted['total_pnl_usd'].mean()*100:+.3f}% per trade")
    print(f"  std       = {res_sorted['total_pnl_usd'].std()*100:.3f}%")
    print(f"  Sharpe    = {res_sorted['total_pnl_usd'].mean()/res_sorted['total_pnl_usd'].std():+.3f}")
    print(f"  min/max   = {res_sorted['total_pnl_usd'].min()*100:+.1f}% / {res_sorted['total_pnl_usd'].max()*100:+.1f}%")


if __name__ == "__main__":
    main()
