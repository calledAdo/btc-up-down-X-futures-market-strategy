"""
Focus on March 2026 only. Report:
 - Daily candle table for the whole month
 - Triggers + PnL of the 8 signals, restricted to March 2026
 - Best individual day in March for each pattern
"""
from __future__ import annotations
from pathlib import Path
import pandas as pd

ROOT = Path("/home/destiny/strategies/btc-up-down-X -futures-market-strategy")
OUT = ROOT / "scripts/analysis_2026q2/out"

daily = pd.read_csv(OUT / "daily.csv", parse_dates=["open_utc","close_utc"])
mar = daily[(daily["open_utc"] >= "2026-02-28") & (daily["open_utc"] < "2026-04-01")].copy()
mar["date"] = mar["open_utc"].dt.date
print(f"March 2026 markets: {len(mar)}")
print(mar[["date","K_fut","close_fut","ret_fut","resolved_up","max_up_excursion","max_dn_excursion","poly_up_open","poly_up_close","vol_1d"]].to_string(index=False, float_format=lambda x: f"{x:.4f}"))

print("\nMarch 2026 base stats:")
print(f"  resolved_up:   {mar['resolved_up'].sum()}/{len(mar)}  ({mar['resolved_up'].mean()*100:.1f}%)")
print(f"  mean |ret|:    {mar['ret_fut'].abs().mean()*100:.2f}%")
print(f"  median |ret|:  {mar['ret_fut'].abs().median()*100:.2f}%")
print(f"  poly_sum_open mean: {mar['poly_sum_open'].mean():.4f}")
print(f"  fakeout_either rate: {mar['fakeout_either'].mean()*100:.1f}%")

# Capped-hedge PnL restricted to March
ch = pd.read_csv(OUT / "capped_hedge_sim.csv", parse_dates=["open_utc"])
ch_mar = ch[(ch["open_utc"] >= "2026-02-28") & (ch["open_utc"] < "2026-04-01")].copy()
print(f"\nMarch 2026 hedged-strategy trades: {len(ch_mar)}")
print()
print("By signal (March 2026 only):")
for sig, g in ch_mar.groupby("signal"):
    s = g["total_pnl_usd"]
    print(f"  {sig:>20}  n={len(g):>2}  mean={s.mean()*100:+5.2f}%  sum={s.sum()*100:+6.2f}%  min={s.min()*100:+5.2f}%  max={s.max()*100:+5.2f}%  win={ (s>0).mean()*100:.0f}%")
print()
print("All trades in March 2026 (sorted by date):")
ch_mar_sorted = ch_mar.sort_values("open_utc")[["open_utc","signal","side","fut_exit","resolved_up","fut_pnl_usd","hedge_pnl_usd","total_pnl_usd"]].copy()
ch_mar_sorted[["fut_pnl_usd","hedge_pnl_usd","total_pnl_usd"]] *= 100
print(ch_mar_sorted.to_string(index=False, float_format=lambda x: f"{x:+.2f}"))

print()
print("MARCH 2026 ALL-SIGNAL PORTFOLIO:")
print(f"  total trades         = {len(ch_mar)}")
print(f"  cumulative PnL       = {ch_mar['total_pnl_usd'].sum()*100:+.2f}% per $1 capital per trade")
print(f"  mean per trade       = {ch_mar['total_pnl_usd'].mean()*100:+.2f}%")
print(f"  best day PnL         = {ch_mar['total_pnl_usd'].max()*100:+.2f}%")
print(f"  worst day PnL        = {ch_mar['total_pnl_usd'].min()*100:+.2f}%")
print(f"  unique signal-days   = {ch_mar.groupby(ch_mar['open_utc'].dt.date).size().count()}")
