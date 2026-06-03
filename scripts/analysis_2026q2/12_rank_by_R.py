"""
For each R multiple in Codex's grid (R=1,2,3,4), find the best variant by:
 (a) pooled win rate (with min trade-count gate)
 (b) pooled expectancy
 (c) Sharpe-like: expectancy / sqrt(p*(1-p)+R^2*p*(1-p))  -- approximate

Then express the trade-off so we can recommend an R:R band.
"""
from __future__ import annotations
from pathlib import Path
import csv

ROOT = Path("/home/destiny/strategies/btc-up-down-X -futures-market-strategy")
SUMMARY = ROOT / "data/processed-plain-har-intraday-curve/hedged_pattern_mining/20260527Tapr2025-apr2026/pattern_summary.csv"

rows = list(csv.DictReader(SUMMARY.open()))

def f_(r,k):
    v = r.get(k,"")
    if v in ("","None"): return float("nan")
    return float(v)
def i_(r,k):
    v=r.get(k,"")
    if v in ("","None"): return 0
    return int(float(v))

# Tag R
for r in rows:
    parts = r["variant"].split("|")
    tf = next((p for p in parts if p.startswith("tf=")), "tf=?")
    R = next((p for p in parts if p.startswith("R=")), "R=?")
    r["tf"] = tf
    r["R"] = R

# Pool
for r in rows:
    nR, nV, nH = i_(r,"research_trades"), i_(r,"validation_trades"), i_(r,"holdout_trades")
    r["n_total"] = nR+nV+nH
    if r["n_total"]==0:
        r["w_all"]=0; r["e_all"]=0; r["w_min"]=0
        continue
    wR = f_(r,"research_win_rate") if nR else 0
    wV = f_(r,"validation_win_rate") if nV else 0
    wH = f_(r,"holdout_win_rate") if nH else 0
    r["w_all"] = (wR*nR + wV*nV + wH*nH)/r["n_total"]
    eR = f_(r,"research_expectancy") if nR else 0
    eV = f_(r,"validation_expectancy") if nV else 0
    eH = f_(r,"holdout_expectancy") if nH else 0
    r["e_all"] = (eR*nR + eV*nV + eH*nH)/r["n_total"]
    ws=[]; es=[]
    if nR: ws.append(wR); es.append(eR)
    if nV: ws.append(wV); es.append(eV)
    if nH: ws.append(wH); es.append(eH)
    r["w_min"] = min(ws) if ws else 0
    r["e_min"] = min(es) if es else 0

eligible = [r for r in rows if i_(r,"research_trades")>=30 and i_(r,"validation_trades")>=10 and i_(r,"holdout_trades")>=5]
print(f"eligible variants: {len(eligible)} of {len(rows)}")

# By R:
print()
print("="*180)
print("TOP-3 BY POOLED WIN RATE, GROUPED BY R MULTIPLE  (and TIMEFRAME)")
print("="*180)
for tf_v in ["tf=5m","tf=15m","tf=30m","tf=60m"]:
    for R_v in ["R=1","R=2","R=3","R=4"]:
        sub = [r for r in eligible if r["tf"]==tf_v and r["R"]==R_v]
        if not sub: continue
        sub.sort(key=lambda r: (r["w_min"], r["w_all"]), reverse=True)
        top = sub[:3]
        print(f"\n--- {tf_v} {R_v}  ({len(sub)} variants eligible) ---")
        for r in top:
            print(f"  w_all={r['w_all']:.3f} w_min={r['w_min']:.3f} e_all={r['e_all']:+.2f} e_min={r['e_min']:+.2f}  pf_R={f_(r,'research_profit_factor'):.2f}  "
                  f"R(n,w,e)=({r['research_trades']},{f_(r,'research_win_rate'):.2f},{f_(r,'research_expectancy'):+.2f})  "
                  f"V(n,w,e)=({r['validation_trades']},{f_(r,'validation_win_rate'):.2f},{f_(r,'validation_expectancy'):+.2f})  "
                  f"H(n,w,e)=({r['holdout_trades']},{f_(r,'holdout_win_rate'):.2f},{f_(r,'holdout_expectancy'):+.2f})  | {r['variant'].split('|',2)[-1]}")

# Distribution table: win rate vs R
print()
print("="*100)
print("DISTRIBUTION OF WIN RATE BY R MULTIPLE (median across all eligible variants per R)")
print("="*100)
import statistics as stat
for R_v in ["R=1","R=2","R=3","R=4"]:
    sub = [r for r in eligible if r["R"]==R_v]
    if not sub: continue
    ws = [r["w_all"] for r in sub]
    es = [r["e_all"] for r in sub]
    print(f"  {R_v}:  n_variants={len(sub):>4}  median_w={stat.median(ws):.3f}  min_w={min(ws):.3f}  max_w={max(ws):.3f}  median_e={stat.median(es):+.2f}  median_e_min={stat.median([r['e_min'] for r in sub]):+.2f}")
