"""
Compute base rates / distributions for the 410 noon-ET market-days.
Answers:
 - Up/Down resolution rate
 - Magnitude distribution
 - Fakeout / reversal rate at multiple thresholds
 - Poly opening price calibration (how often is the favorite right?)
 - Days where poly_sum != 1 (potential static arb)
 - Funding sign vs resolution
"""
from __future__ import annotations
from pathlib import Path
import pandas as pd

ROOT = Path("/home/destiny/strategies/btc-up-down-X -futures-market-strategy")
OUT = ROOT / "scripts/analysis_2026q2/out"
df = pd.read_csv(OUT / "daily.csv", parse_dates=["open_utc", "close_utc"])

def pct(x): return f"{100*x:.2f}%"

print("="*70)
print("BASIC RESOLUTION STATS  (n=", len(df), ")", sep="")
print("="*70)
up_rate = df["resolved_up"].mean()
print(f"Up resolutions:        {df['resolved_up'].sum():>4} ({pct(up_rate)})")
print(f"Down resolutions:      {(~df['resolved_up']).sum():>4} ({pct(1-up_rate)})")
print()

print("MAGNITUDE OF |ret_fut|:")
mag = df["ret_fut"].abs()
for q in [0.10, 0.25, 0.5, 0.75, 0.9, 0.95, 0.99]:
    print(f"  q{int(q*100):>2}: {pct(mag.quantile(q))}")
print(f"  mean = {pct(mag.mean())},  std = {pct(mag.std())}")
print()

print("="*70)
print("FAKEOUT / REVERSAL RATE  (price crosses K by Xbps but resolves opposite)")
print("="*70)
for th in [0.0005, 0.001, 0.0015, 0.002, 0.003, 0.005]:
    upper = df["K_fut"] * (1 + th)
    lower = df["K_fut"] * (1 - th)
    breach_up = df["fut_high"] >= upper
    breach_dn = df["fut_low"] <= lower
    fake_up = breach_up & (~df["resolved_up"])  # went up then down
    fake_dn = breach_dn & df["resolved_up"]      # went down then up
    fake_either = fake_up | fake_dn
    print(f"  ±{int(th*1e4):>2}bps  breach_up={breach_up.sum():>3}  breach_dn={breach_dn.sum():>3}  fake_up={fake_up.sum():>3}  fake_dn={fake_dn.sum():>3}  fakeout_either={pct(fake_either.mean())}")
print()

print("="*70)
print("POLY OPEN CALIBRATION  (does poly_up_open predict resolved_up?)")
print("="*70)
for lo, hi in [(0.0, 0.30), (0.30, 0.45), (0.45, 0.55), (0.55, 0.70), (0.70, 1.01)]:
    m = (df["poly_up_open"] >= lo) & (df["poly_up_open"] < hi)
    if m.sum() == 0: continue
    rate = df.loc[m, "resolved_up"].mean()
    # Brier: P(up) implied — if we bought UP at midpoint, EV per dollar = rate*1 - mid
    mid = df.loc[m, "poly_up_open"].mean()
    ev_buy_up = rate - mid     # per $1 of UP share bought at "mid" price -> payoff is 1 if up else 0
    ev_buy_dn = (1-rate) - (1-mid)
    print(f"  P_up_open in [{lo:.2f},{hi:.2f}): n={m.sum():>3}  resolved_up={pct(rate)}  mean_p_up_open={mid:.3f}  EV(buy UP @ open)={ev_buy_up:+.4f}  EV(buy DN @ open)={ev_buy_dn:+.4f}")
print()

print("="*70)
print("STATIC ARB OPPORTUNITIES (poly_sum_open != 1)")
print("="*70)
sum_open = df["poly_sum_open"].dropna()
print(f"  mean poly_sum_open = {sum_open.mean():.4f}")
print(f"  days with sum < 0.99:  {(sum_open < 0.99).sum()}")
print(f"  days with sum < 0.98:  {(sum_open < 0.98).sum()}")
print(f"  days with sum < 0.95:  {(sum_open < 0.95).sum()}")
print(f"  days with sum > 1.01:  {(sum_open > 1.01).sum()}")
print(f"  min sum_open = {sum_open.min():.4f}")
print(f"  max sum_open = {sum_open.max():.4f}")
print()

print("="*70)
print("FUNDING-SIGN VS RESOLUTION")
print("="*70)
# fund_rate_sum is sum of funding bar values; positive => longs paid shorts (longs bullish/crowded)
for lo, hi, label in [(-1, -0.001, "fund<<0 (shorts crowded)"),
                       (-0.001, 0.001, "fund≈0"),
                       (0.001, 1, "fund>>0 (longs crowded)")]:
    m = (df["fund_rate_sum"] >= lo) & (df["fund_rate_sum"] < hi)
    if m.sum() == 0: continue
    rate = df.loc[m, "resolved_up"].mean()
    print(f"  {label:>26}: n={m.sum():>3}  resolved_up={pct(rate)}  mean_ret_fut={pct(df.loc[m,'ret_fut'].mean())}")
print()

print("="*70)
print("MAX UP EXCURSION vs RESOLUTION  (does big intraday up still resolve down?)")
print("="*70)
for lo, hi in [(0.0, 0.005),(0.005, 0.01),(0.01,0.02),(0.02,0.05),(0.05,1)]:
    m = (df["max_up_excursion"] >= lo) & (df["max_up_excursion"] < hi)
    if m.sum() == 0: continue
    rate = df.loc[m, "resolved_up"].mean()
    print(f"  max_up_excursion in [{lo:.3f},{hi:.3f}): n={m.sum():>3}  resolved_up={pct(rate)}")
print()
print("MAX DN EXCURSION vs RESOLUTION:")
for lo, hi in [(-1.0,-0.05),(-0.05,-0.02),(-0.02,-0.01),(-0.01,-0.005),(-0.005,0)]:
    m = (df["max_dn_excursion"] >= lo) & (df["max_dn_excursion"] < hi)
    if m.sum() == 0: continue
    rate = df.loc[m, "resolved_up"].mean()
    print(f"  max_dn_excursion in [{lo:.3f},{hi:.3f}): n={m.sum():>3}  resolved_up={pct(rate)}")
