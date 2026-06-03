"""
Re-test the funding-rate filter at REALISTIC thresholds + add time-in-window
and source1_edge sweeps.

Distribution of 8h funding events in this dataset (n=1638):
  p1 = -0.000084   p5 = -0.000044   median = +0.000046
  p95 = +0.000100  p99 = +0.000256  max = +0.000724
  4% of events have |fr| > 0.0001;  1.8% have |fr| > 0.0002.

So "crowded" thresholds should be ~±0.00005 (p5/p95) or ±0.00010 (extreme tail).
"""
from __future__ import annotations
import sys
from datetime import date
from pathlib import Path
import csv

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from strategies.s3_swing_reversal_pattern_g.scripts.mine_hedged_patterns import (
    load_markets, aggregate_rows, compute_rsi_values, detect_pattern_signals,
    build_trade_record, PatternVariant
)

DATA = REPO_ROOT / 'data/processed-plain-har-intraday-curve/binance_polymarket/20260522Tmarket-files-z025-plain-har-intraday-curve-signals-leverage-fees'
markets = load_markets(DATA, start_date=date(2025,4,1), end_date=date(2026,4,30))
print(f'loaded {len(markets)} markets')

# Cache funding rate and source1_edge per minute per market
funding_by_market = {}
source1_by_market = {}
for fp in DATA.rglob('*.csv'):
    rows = list(csv.DictReader(fp.open()))
    funding_by_market[fp.stem] = [float(r['funding_rate']) if r.get('funding_rate','') not in ('','None') else 0.0 for r in rows]
    source1_by_market[fp.stem] = [float(r['source1_edge']) if r.get('source1_edge','') not in ('','None') else 0.0 for r in rows]
print('caches ready')


def run_variant(*, body=1.25, rsiL=60, rsiS=40, hcap=0.80, R=2.5,
                funding_rule=None, signal_index_rule=None,
                min_source1_at_entry=None):
    variant = PatternVariant(
        timeframe_minutes=60, reward_r=R, body_ratio=body,
        rsi_long_threshold=rsiL, rsi_short_threshold=rsiS,
        hedge_price_cap=hcap, min_source1_edge=-1.0, min_abs_displacement=0.0,
    )
    trades = []
    for m in markets:
        candles = aggregate_rows(m.rows, 60)
        rsi = compute_rsi_values(candles)
        for sig in detect_pattern_signals(candles, variant, rsi_values=rsi):
            # Time-in-window filter: sig.signal_index is the C3 candle index (0..23)
            if signal_index_rule is not None:
                lo, hi = signal_index_rule
                if not (lo <= sig.signal_index < hi):
                    continue
            # Source1 edge at the entry minute (overrides Codex's min_source1_edge default)
            if min_source1_at_entry is not None:
                s1_series = source1_by_market.get(m.market_slug, [])
                if 0 <= sig.entry_minute < len(s1_series):
                    s1 = s1_series[sig.entry_minute]
                else:
                    s1 = 0.0
                if s1 < min_source1_at_entry:
                    continue
            # Funding filter
            if funding_rule is not None:
                fr_series = funding_by_market.get(m.market_slug, [])
                fr = fr_series[sig.entry_minute] if 0 <= sig.entry_minute < len(fr_series) else 0.0
                if not funding_rule(sig.direction, fr):
                    continue
            trades.append(build_trade_record(m, sig, candles, risk_dollars=1.0))
    return trades


def stats(trades):
    if not trades: return None
    sR=[t for t in trades if t.split=='research']
    sV=[t for t in trades if t.split=='validation']
    sH=[t for t in trades if t.split=='holdout']
    def wr(s): return sum(1 for t in s if t.combined_pnl>0)/len(s) if s else 0
    def ex(s): return sum(t.combined_pnl for t in s)/len(s) if s else 0
    gains=sum(t.combined_pnl for t in trades if t.combined_pnl>0)
    losses=-sum(t.combined_pnl for t in trades if t.combined_pnl<0)
    pf=gains/losses if losses>0 else 999
    fut_losers=[t for t in trades if t.futures_pnl<0]
    return {'n':len(trades),'per_mo':len(trades)/13.0,
            'wR':wr(sR),'wV':wr(sV),'wH':wr(sH),
            'eR':ex(sR),'eV':ex(sV),'eH':ex(sH),
            'w_pool':sum(1 for t in trades if t.combined_pnl>0)/len(trades),
            'e_pool':sum(t.combined_pnl for t in trades)/len(trades),
            'total':sum(t.combined_pnl for t in trades),'pf':pf,
            'hedge_off':sum(t.hedge_pnl for t in fut_losers)}

def line(label, s):
    if s is None: return f'  {label:<55}  NO TRADES'
    return (f'  {label:<55}  n={s["n"]:>3} ({s["per_mo"]:>4.1f}/mo)  '
            f'w_pool={s["w_pool"]:.2f}  e_pool={s["e_pool"]:+.2f}  tot={s["total"]:+6.1f}  PF={s["pf"]:.2f}  '
            f'wR/V/H={s["wR"]:.2f}/{s["wV"]:.2f}/{s["wH"]:.2f}  hedge_off={s["hedge_off"]:+.1f}')

baseline = stats(run_variant())
print()
print('BASELINE Pattern G:')
print(line('Pattern G (60m body>1.25 rsi(60/40) hedge<=.8 R=2.5)', baseline))

print()
print('='*180)
print('FUNDING RATE — REALISTIC THRESHOLDS (from raw funding event distribution)')
print('='*180)
print('Filter SEMANTICS: skip when LONG and funding > +TH (longs paying fee = crowded long)')
print('                  skip when SHORT and funding < -TH (shorts paying fee = crowded short)')
print()

# Count fired triggers for each threshold to verify the filter actually does something
def rejects(fn):
    """Return how many baseline triggers this filter rejects."""
    base_var = PatternVariant(60, 2.5, 1.25, 60, 40, 0.80, -1, 0)
    rejected = 0
    total = 0
    for m in markets:
        candles = aggregate_rows(m.rows, 60)
        rsi = compute_rsi_values(candles)
        for sig in detect_pattern_signals(candles, base_var, rsi_values=rsi):
            total += 1
            fr_series = funding_by_market.get(m.market_slug, [])
            fr = fr_series[sig.entry_minute] if 0 <= sig.entry_minute < len(fr_series) else 0.0
            if not fn(sig.direction, fr):
                rejected += 1
    return rejected, total

for TH in [0.000020, 0.000030, 0.000050, 0.000080, 0.000100]:
    def mk_rule(th):
        return lambda d, fr: not (d=='long' and fr>th) and not (d=='short' and fr<-th)
    rule = mk_rule(TH)
    rej, tot = rejects(rule)
    s = stats(run_variant(funding_rule=rule))
    print(f'  TH=±{TH:.6f}  rejects {rej}/{tot} triggers ({rej/tot*100:.0f}%)')
    print(line(f'   skip crowded sides @ ±{TH*1e6:.0f}e-6', s))

print()
print('  ALT: skip ALL signals when |fr| > TH (regardless of direction)')
for TH in [0.000050, 0.000080, 0.000100, 0.000200]:
    def mk_rule_abs(th): return lambda d, fr: abs(fr) < th
    rule = mk_rule_abs(TH)
    rej, tot = rejects(rule)
    s = stats(run_variant(funding_rule=rule))
    print(f'  TH=±{TH:.6f}  rejects {rej}/{tot} triggers ({rej/tot*100:.0f}%)')
    print(line(f'   skip any |fr|>{TH*1e6:.0f}e-6', s))

print()
print('='*180)
print('TIME-IN-WINDOW FILTER  (C3 candle index inside the 24-candle noon-ET window)')
print('='*180)
for lo, hi in [(0,24), (3,24), (5,24), (8,24), (5,22), (8,20), (10,18)]:
    s = stats(run_variant(signal_index_rule=(lo,hi)))
    print(line(f'C3 in [{lo},{hi})', s))

print()
print('='*180)
print('SOURCE1 EDGE FILTER (HAR fair-value vs poly price spread at entry)')
print('='*180)
for th in [0.00, 0.005, 0.01, 0.015, 0.02, 0.03, 0.05]:
    s = stats(run_variant(min_source1_at_entry=th))
    print(line(f'source1_edge >= {th:.3f}', s))

print()
print('='*180)
print('FINAL COMBOS')
print('='*180)
combos = [
    ('K1: hedge<=0.65 (else baseline)',          dict(hcap=0.65)),
    ('K2: body>1.0 + hedge<=0.65',               dict(body=1.0, hcap=0.65)),
    ('K3: body>1.0 + rsi(55/45) + hedge<=0.65',  dict(body=1.0, rsiL=55, rsiS=45, hcap=0.65)),
    ('K4: K1 + time C3 in [5,22)',               dict(hcap=0.65, signal_index_rule=(5,22))),
    ('K5: K1 + source1>=0.02',                   dict(hcap=0.65, min_source1_at_entry=0.02)),
    ('K6: K1 + source1>=0.01',                   dict(hcap=0.65, min_source1_at_entry=0.01)),
    ('K7: K1 + R=2.0',                           dict(hcap=0.65, R=2.0)),
    ('K8: K1 + R=3.0',                           dict(hcap=0.65, R=3.0)),
    ('K9: body>1.0 + hedge<=0.65 + C3 in [5,22)',dict(body=1.0, hcap=0.65, signal_index_rule=(5,22))),
    ('K10: K9 + source1>=0.01',                  dict(body=1.0, hcap=0.65, signal_index_rule=(5,22), min_source1_at_entry=0.01)),
]
for label, kw in combos:
    s = stats(run_variant(**kw))
    print(line(label, s))

# Write a single CSV of all variants for ranking
print()
print('Writing consolidated CSV...')
out = Path(__file__).resolve().parents[1] / "out" / "param_tweaks_consolidated.csv"
out.parent.mkdir(parents=True, exist_ok=True)
with out.open('w', newline='') as f:
    w = csv.writer(f)
    w.writerow(['label','n','per_mo','w_pool','e_pool','total','pf','wR','wV','wH','eR','eV','eH','hedge_off'])
    def add(label, s):
        if not s: return
        w.writerow([label, s['n'], round(s['per_mo'],2), round(s['w_pool'],4), round(s['e_pool'],4),
                    round(s['total'],4), round(s['pf'],4), round(s['wR'],4), round(s['wV'],4), round(s['wH'],4),
                    round(s['eR'],4), round(s['eV'],4), round(s['eH'],4), round(s['hedge_off'],4)])
    add('baseline_G', baseline)
    for label, kw in combos:
        add(label, stats(run_variant(**kw)))
print(f'wrote {out}')
