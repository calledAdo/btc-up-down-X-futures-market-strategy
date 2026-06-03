"""
Read Codex's full pattern_summary.csv (6,480 variants) and rank by win rate,
with secondary criteria for robustness (research+validation+holdout consistency).

The user asked specifically to rank candidates by WIN RATE.
"""
from __future__ import annotations
from pathlib import Path
import csv
import math

ROOT = Path("/home/destiny/strategies/btc-up-down-X -futures-market-strategy")
SUMMARY = ROOT / "data/processed-plain-har-intraday-curve/hedged_pattern_mining/20260527Tapr2025-apr2026/pattern_summary.csv"

with SUMMARY.open() as f:
    rows = list(csv.DictReader(f))
print(f"loaded {len(rows)} variants")

def f_(r, k):
    v = r.get(k, "")
    if v in ("", "None"): return float("nan")
    return float(v)
def i_(r, k):
    v = r.get(k, "")
    if v in ("", "None"): return 0
    return int(float(v))

def is_finite(x): return isinstance(x, float) and math.isfinite(x)

# Compute combined metrics
for r in rows:
    r["n_total"] = i_(r,"research_trades") + i_(r,"validation_trades") + i_(r,"holdout_trades")
    nR = i_(r,"research_trades"); nV = i_(r,"validation_trades"); nH = i_(r,"holdout_trades")
    wR = f_(r,"research_win_rate") if nR else 0
    wV = f_(r,"validation_win_rate") if nV else 0
    wH = f_(r,"holdout_win_rate") if nH else 0
    w_all = ((wR*nR + wV*nV + wH*nH) / r["n_total"]) if r["n_total"] else 0
    r["w_all"] = w_all
    eR = f_(r,"research_expectancy"); eV = f_(r,"validation_expectancy"); eH = f_(r,"holdout_expectancy")
    r["e_all"] = ((eR*nR + eV*nV + eH*nH) / r["n_total"]) if r["n_total"] else 0
    r["e_min"] = min((x for x in (eR,eV,eH) if is_finite(x)), default=float("-inf"))

def fmt(r):
    return (f"R:n={r['research_trades']:>3} w={f_(r,'research_win_rate'):.3f} e={f_(r,'research_expectancy'):+.2f} pf={f_(r,'research_profit_factor'):.2f} | "
            f"V:n={r['validation_trades']:>3} w={f_(r,'validation_win_rate'):.3f} e={f_(r,'validation_expectancy'):+.2f} | "
            f"H:n={r['holdout_trades']:>3} w={f_(r,'holdout_win_rate'):.3f} e={f_(r,'holdout_expectancy'):+.2f} | "
            f"all_w={r['w_all']:.3f} e={r['e_all']:+.2f}")

print()
print("="*180)
print("TOP 30 BY POOLED WIN RATE (filter: research>=30 AND validation>=10 AND holdout>=5)")
print("="*180)
eligible = [r for r in rows if i_(r,"research_trades") >= 30 and i_(r,"validation_trades") >= 10 and i_(r,"holdout_trades") >= 5]
print(f"  {len(eligible)} eligible of {len(rows)} variants")
top_win = sorted(eligible, key=lambda r: (r["w_all"], r["n_total"]), reverse=True)[:30]
for i, r in enumerate(top_win, 1):
    print(f"{i:>2}. [n_total={r['n_total']:>3}] {r['variant'][:90]:<90}  {fmt(r)}")

print()
print("="*180)
print("TOP 30 BY MIN-SPLIT WIN RATE  (worst of research/val/holdout win rate)")
print("="*180)
def min_w(r):
    nR=i_(r,'research_trades'); nV=i_(r,'validation_trades'); nH=i_(r,'holdout_trades')
    ws = []
    if nR: ws.append(f_(r,'research_win_rate'))
    if nV: ws.append(f_(r,'validation_win_rate'))
    if nH: ws.append(f_(r,'holdout_win_rate'))
    return min(ws) if ws else 0
for r in eligible: r["min_w"] = min_w(r)
top_minw = sorted(eligible, key=lambda r: (r["min_w"], r["w_all"]), reverse=True)[:30]
for i, r in enumerate(top_minw, 1):
    print(f"{i:>2}. [min_w={r['min_w']:.3f} all_w={r['w_all']:.3f}] {r['variant'][:90]:<90}  {fmt(r)}")

print()
print("="*180)
print("TOP 20 BY POOLED EXPECTANCY (must be positive on all 3 splits)")
print("="*180)
ev_consistent = [r for r in eligible
                 if f_(r,"research_expectancy") > 0 and f_(r,"validation_expectancy") > 0 and f_(r,"holdout_expectancy") > 0]
print(f"  {len(ev_consistent)} positive-EV-on-all-splits variants of {len(eligible)} eligible")
top_ev = sorted(ev_consistent, key=lambda r: r["e_min"], reverse=True)[:20]
for i, r in enumerate(top_ev, 1):
    print(f"{i:>2}. [e_min={r['e_min']:+.2f} e_all={r['e_all']:+.2f}] {r['variant'][:90]:<90}  {fmt(r)}")
