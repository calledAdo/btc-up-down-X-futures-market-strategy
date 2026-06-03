"""
Robustness + PnL simulation for the strongest checkpoint-bucket edges.

For each (cp_min, bucket) we:
  1. Compute realized PnL of "BUY poly DOWN @ checkpoint" and "BUY poly UP @ checkpoint",
     PER UNIT staked.
  2. Split into first-half vs second-half of the dataset (calendar-wise) to detect overfit.
  3. Rank by combined realized PnL (out-of-bag-ish) and stability.

Then for the best edges we add a FUTURES leg with stop loss to maximize asymmetric upside,
and report the COMBINED hedged trade PnL.
"""
from __future__ import annotations
from pathlib import Path
import numpy as np
import pandas as pd

ROOT = Path("/home/destiny/strategies/btc-up-down-X -futures-market-strategy")
OUT = ROOT / "scripts/analysis_2026q2/out"
MERGED = ROOT / "data/processed/binance_polymarket/20260521Tmarket-files-z025-plain-har-fair"

cps = pd.read_csv(OUT / "checkpoints.csv", parse_dates=["open_utc"])

# realized poly payoffs per $1 staked
cps["pnl_buy_up"] = np.where(cps["resolved_up"], 1.0 - cps["poly_up"], -cps["poly_up"])
cps["pnl_buy_dn"] = np.where(~cps["resolved_up"], 1.0 - cps["poly_down"], -cps["poly_down"])

# split: first 70% calendar-wise = in-sample (IS), last 30% = OOS
cps_sorted = cps.sort_values("open_utc").reset_index(drop=True)
n_total = cps_sorted["open_utc"].nunique()
unique_days = sorted(cps_sorted["open_utc"].unique())
split_day = unique_days[int(len(unique_days)*0.7)]
cps_sorted["sample"] = np.where(cps_sorted["open_utc"] < split_day, "IS", "OOS")

print("="*120)
print("TOP EDGES (n>=20, |IS_mean|>=2%): IS vs OOS PnL  (poly only, $1 stake per trigger)")
print("="*120)
print(f"split at {split_day}  ({(cps_sorted['sample']=='IS').sum()} IS rows / {(cps_sorted['sample']=='OOS').sum()} OOS rows)")
print()

def grouped(side: str):
    col = "pnl_buy_up" if side == "UP" else "pnl_buy_dn"
    grp = (cps_sorted.groupby(["cp_min", "bucket", "sample"])
           .agg(n=(col, "size"), mean=(col, "mean"), median=(col, "median"),
                std=(col, "std"), sumret=(col, "sum"),
                win=(col, lambda x: (x>0).mean())))
    return grp.unstack("sample").fillna(0.0)

for side in ["UP", "DN"]:
    print(f"\n=== BUY poly {side} (per $1) ===")
    g = grouped(side)
    g = g.reset_index()
    # require IS n>=20 and IS mean >= 2%
    is_n = g[("n","IS")]; is_mean = g[("mean","IS")]
    oos_n = g[("n","OOS")]; oos_mean = g[("mean","OOS")]
    mask = (is_n >= 20) & (is_mean.abs() >= 0.02)
    g2 = g[mask].copy()
    g2["sign_match"] = np.sign(g2[("mean","IS")]) == np.sign(g2[("mean","OOS")])
    g2 = g2.sort_values(by=("mean","IS"), key=lambda s: s.abs(), ascending=False)
    cols_to_show = [("cp_min",""),("bucket","")] + [(c, s) for c in ["n","mean","median","sumret","win"] for s in ["IS","OOS"]] + [("sign_match","")]
    g2 = g2[cols_to_show]
    print(g2.to_string(index=False, float_format=lambda x: f"{x:+.4f}" if isinstance(x,(int,float)) and abs(x)<1 else f"{x:+.2f}"))
