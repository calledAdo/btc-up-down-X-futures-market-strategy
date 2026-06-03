"""
Final summary: filter to viable signals (drop S7 anti-momentum), report per-month
PnL, OOS robustness, and produce a clean executive table.
"""
from __future__ import annotations
from pathlib import Path
import numpy as np
import pandas as pd

ROOT = Path("/home/destiny/strategies/btc-up-down-X -futures-market-strategy")
OUT = ROOT / "scripts/analysis_2026q2/out"

res = pd.read_csv(OUT / "path_aware_sim.csv", parse_dates=["open_utc"])
viable = res[res["signal"] != "S7_fade_240up"].copy()
print(f"Viable trades (S1-S6, S8): {len(viable)}")
print()

# Monthly PnL using PATH-AWARE total
viable["ym"] = viable["open_utc"].dt.strftime("%Y-%m")
month = viable.groupby("ym").agg(
    n=("total_stopout","size"),
    mean=("total_stopout","mean"),
    sum=("total_stopout","sum"),
    win=("total_stopout", lambda s: (s>0).mean()),
    worst=("total_stopout","min"),
    best=("total_stopout","max"),
)
print("MONTHLY PORTFOLIO PnL (PATH-AWARE, S7 dropped, $1/trade):")
m = month.copy()
m[["mean","sum","worst","best","win"]] *= 100
print(m.to_string(float_format=lambda x: f"{x:+.2f}"))

# OOS slice: last 25% of dates
viable_sorted = viable.sort_values("open_utc")
n_total_days = viable_sorted["open_utc"].dt.date.nunique()
all_dates = sorted(viable_sorted["open_utc"].dt.date.unique())
oos_start = all_dates[int(len(all_dates)*0.75)]
viable_sorted["sample"] = np.where(viable_sorted["open_utc"].dt.date < oos_start, "IS", "OOS")
print(f"\nIS/OOS split at {oos_start}")
for label, g in viable_sorted.groupby("sample"):
    s = g["total_stopout"]
    print(f"  {label}: n={len(s)}  mean={s.mean()*100:+.3f}%  std={s.std()*100:.3f}%  sharpe={s.mean()/s.std():+.3f}  total={s.sum()*100:+.1f}%  worst={s.min()*100:+.2f}%")

# Per-signal summary
print()
print("FINAL PER-SIGNAL STATS (PATH-AWARE, all 14 months):")
print(f"{'signal':>18}  {'n':>3}  {'mean':>7}  {'std':>6}  {'min':>7}  {'max':>7}  {'win%':>5}  {'sharpe':>7}  description")
desc = {
    "S1_late_down":      "1080m | fut -30..-5 bps → SHORT fut + UP hedge (late mild down continues)",
    "S2_quiet_240":      "240m  | fut  -5..+5  bps → SHORT fut + UP hedge (quiet 4h → drift down)",
    "S3_modest_up_240":  "240m  | fut  +5..+30 bps → LONG  fut + DOWN hedge (early modest up)",
    "S4_modest_up_540":  "540m  | fut  +5..+30 bps → LONG  fut + DOWN hedge (mid-day modest up)",
    "S5_morning_dump":    "60m  | fut -80..-30 bps → SHORT fut + UP hedge (morning dump continues)",
    "S6_mid_dump_540":   "540m  | fut -150..-80 bps → SHORT fut + UP hedge (mid dump continues)",
    "S8_late_dump_1080": "1080m | fut -150..-80 bps → SHORT fut + UP hedge (late dump continues)",
}
for sig in ["S1_late_down","S2_quiet_240","S3_modest_up_240","S4_modest_up_540","S5_morning_dump","S6_mid_dump_540","S8_late_dump_1080"]:
    sub = viable[viable["signal"]==sig]["total_stopout"]
    print(f"{sig:>18}  {len(sub):>3}  {sub.mean()*100:+6.2f}%  {sub.std()*100:5.2f}%  {sub.min()*100:+6.2f}%  {sub.max()*100:+6.2f}%  {(sub>0).mean()*100:>4.1f}  {sub.mean()/sub.std():+6.2f}  {desc.get(sig,'')}")

# Overall portfolio numbers
s = viable["total_stopout"]
print("\nALL VIABLE SIGNALS:")
print(f"  n={len(s)}  mean={s.mean()*100:+.3f}%  std={s.std()*100:.3f}%  sharpe={s.mean()/s.std():+.3f}")
print(f"  cumulative sum (per $1 per trade): {s.sum()*100:+.1f}%")
print(f"  worst trade: {s.min()*100:+.2f}%  best trade: {s.max()*100:+.2f}%")
print(f"  trades/month avg: {len(s)/14:.1f}")

# Average MTM hedge cost vs futures edge
print("\nDIAGNOSTIC: hedge size vs futures size per trade")
diag = viable[["signal","p_h","Q","fut_pos","fut_pnl_usd","hedge_pnl_stopout_usd"]].groupby("signal").mean()
print(diag.to_string(float_format=lambda x: f"{x:+.3f}"))
