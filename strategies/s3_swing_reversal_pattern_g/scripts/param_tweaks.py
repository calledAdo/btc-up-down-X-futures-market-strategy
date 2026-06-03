"""
Tweak Pattern G's filters individually and in combinations.

Baseline (Pattern G):
  60m candles, body>1.25x, rsiL>60, rsiS<40, hedge<=0.80, R=2.5, BOTH dirs

Tweaks to test:
  1) body_ratio: 1.00, 1.05, 1.10, 1.15, 1.20, 1.25, 1.50
  2) RSI thresholds (long/short): (40,60), (45,55), (50,50), (55,45), (60,40), (65,35), (70,30)
  3) hedge_price_cap: 0.35, 0.50, 0.65, 0.80, 0.95, 1.00
  4) Reward R: 1.0, 1.5, 2.0, 2.5, 3.0
  5) Funding-rate filter (NEW — was NOT in Codex's grid). Uses the funding_rate
     column from the merged CSV at the entry minute. Test:
       - skip LONG entries when funding > +0.0003 (longs already crowded)
       - skip SHORT entries when funding < -0.0003 (shorts already crowded)
       - skip entries when |funding| > 0.0005 (any extreme)
  6) Smart combos chosen after looking at the individual sweep.

For each variant, report: n trades, win rate (pooled and per-split),
expectancy (pooled and per-split), total combined PnL, profit factor,
trades/month, hedge offset on losers.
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

print('loading markets...', flush=True)
markets = load_markets(DATA, start_date=date(2025,4,1), end_date=date(2026,4,30))
print(f'loaded {len(markets)} markets')

# Re-read each CSV once to pull funding_rate per minute (the loaded MarketRow doesn't carry funding)
funding_by_market = {}
for fp in DATA.rglob('*.csv'):
    rows = list(csv.DictReader(fp.open()))
    funding_by_market[fp.stem] = [float(r['funding_rate']) if r.get('funding_rate','') not in ('','None') else 0.0 for r in rows]
print(f'cached funding for {len(funding_by_market)} markets', flush=True)


def run_variant(body, rsiL, rsiS, hcap, R, *, funding_rule=None, side_filter=None):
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
            # Funding rule check — sig.entry_minute = minute index of C4 open in the per-market frame
            if funding_rule is not None:
                fr_series = funding_by_market.get(m.market_slug, [])
                if 0 <= sig.entry_minute < len(fr_series):
                    fr_at_entry = fr_series[sig.entry_minute]
                else:
                    fr_at_entry = 0.0
                if not funding_rule(sig.direction, fr_at_entry):
                    continue
            t = build_trade_record(m, sig, candles, risk_dollars=1.0)
            if side_filter and t.direction != side_filter:
                continue
            trades.append(t)
    return trades


def stats(trades):
    if not trades:
        return None
    sR = [t for t in trades if t.split=='research']
    sV = [t for t in trades if t.split=='validation']
    sH = [t for t in trades if t.split=='holdout']
    def wr(s): return sum(1 for t in s if t.combined_pnl > 0)/len(s) if s else 0
    def ex(s): return sum(t.combined_pnl for t in s)/len(s) if s else 0
    gains  = sum(t.combined_pnl for t in trades if t.combined_pnl > 0)
    losses = -sum(t.combined_pnl for t in trades if t.combined_pnl < 0)
    pf = gains/losses if losses>0 else 999
    fut_losers = [t for t in trades if t.futures_pnl < 0]
    hedge_offset = sum(t.hedge_pnl for t in fut_losers)
    return {
        'n': len(trades),
        'per_mo': len(trades)/13.0,
        'wR': wr(sR), 'wV': wr(sV), 'wH': wr(sH),
        'eR': ex(sR), 'eV': ex(sV), 'eH': ex(sH),
        'w_pool': sum(1 for t in trades if t.combined_pnl>0)/len(trades),
        'e_pool': sum(t.combined_pnl for t in trades)/len(trades),
        'total': sum(t.combined_pnl for t in trades),
        'pf': pf,
        'hedge_off_fut_losers': hedge_offset,
        'n_fut_losers': len(fut_losers),
    }

def line(label, s):
    if s is None:
        return f'  {label:<60}  NO TRADES'
    return (f'  {label:<60}  n={s["n"]:>4}  ({s["per_mo"]:>5.1f}/mo)  '
            f'w_pool={s["w_pool"]:.2f}  e_pool={s["e_pool"]:+.2f}  '
            f'tot={s["total"]:+7.1f}  PF={s["pf"]:.2f}  '
            f'wR/V/H={s["wR"]:.2f}/{s["wV"]:.2f}/{s["wH"]:.2f}  '
            f'eR/V/H={s["eR"]:+.2f}/{s["eV"]:+.2f}/{s["eH"]:+.2f}  '
            f'hedge_off={s["hedge_off_fut_losers"]:+.1f}')

print()
print('='*230)
print('BASELINE — Pattern G (60m, body>1.25x, rsiL>60, rsiS<40, hedge<=0.80, R=2.5, BOTH dirs)')
print('='*230)
baseline = stats(run_variant(1.25, 60, 40, 0.80, 2.5))
print(line('baseline G', baseline))

print()
print('='*230)
print('TWEAK 1 — Body ratio (everything else baseline)')
print('='*230)
for body in [1.00, 1.05, 1.10, 1.15, 1.20, 1.25, 1.50]:
    s = stats(run_variant(body, 60, 40, 0.80, 2.5))
    print(line(f'body>{body:.2f}x', s))

print()
print('='*230)
print('TWEAK 2 — RSI thresholds (long_th, short_th)  — everything else baseline')
print('='*230)
for rL, rS in [(40,60),(45,55),(50,50),(55,45),(60,40),(65,35),(70,30)]:
    s = stats(run_variant(1.25, rL, rS, 0.80, 2.5))
    print(line(f'rsiL>{rL} & rsiS<{rS}', s))

print()
print('='*230)
print('TWEAK 3 — Hedge price cap (everything else baseline)')
print('='*230)
for hcap in [0.35, 0.50, 0.65, 0.80, 0.95, 1.00]:
    s = stats(run_variant(1.25, 60, 40, hcap, 2.5))
    print(line(f'hedge<={hcap:.2f}', s))

print()
print('='*230)
print('TWEAK 4 — Reward R multiple (everything else baseline)')
print('='*230)
for R in [1.0, 1.5, 2.0, 2.5, 3.0]:
    s = stats(run_variant(1.25, 60, 40, 0.80, R))
    print(line(f'R={R}', s))

print()
print('='*230)
print('TWEAK 5 — Funding-rate filter (NEW — not in Codex grid).')
print('  Funding rate at entry minute (per-minute, expressed as fraction; Binance funds every 8h)')
print('  Note: minute-level funding_rate is the 8h rate spread, but you only PAY at the funding event.')
print('='*230)

# Probe distribution of funding rates first
all_fr = []
for v in funding_by_market.values(): all_fr.extend(v)
all_fr = [x for x in all_fr if x != 0]
print(f'  funding_rate distribution (non-zero, n={len(all_fr)}):')
sorted_fr = sorted(all_fr)
for p in [0.01, 0.05, 0.5, 0.95, 0.99]:
    print(f'    p{int(p*100):>2}: {sorted_fr[int(p*len(sorted_fr))]:.6f}')
print()

# Apply funding rules
def fr_skip_crowded_long(direction, fr): return not (direction=='long' and fr > 0.0003)
def fr_skip_crowded_short(direction, fr): return not (direction=='short' and fr < -0.0003)
def fr_skip_either_crowded(direction, fr):
    if direction=='long' and fr > 0.0003: return False
    if direction=='short' and fr < -0.0003: return False
    return True
def fr_skip_any_extreme(direction, fr): return abs(fr) < 0.0005

s = stats(run_variant(1.25, 60, 40, 0.80, 2.5, funding_rule=fr_skip_crowded_long))
print(line('skip LONG when fr>+30bps', s))
s = stats(run_variant(1.25, 60, 40, 0.80, 2.5, funding_rule=fr_skip_crowded_short))
print(line('skip SHORT when fr<-30bps', s))
s = stats(run_variant(1.25, 60, 40, 0.80, 2.5, funding_rule=fr_skip_either_crowded))
print(line('skip both crowded sides (>|30bps|)', s))
s = stats(run_variant(1.25, 60, 40, 0.80, 2.5, funding_rule=fr_skip_any_extreme))
print(line('skip any entry when |fr|>50bps', s))

print()
print('='*230)
print('SMART COMBOS — based on individual sweep results')
print('='*230)

# Combo A: relax body to 1.0 + keep R=2.5
sA = stats(run_variant(1.00, 60, 40, 0.80, 2.5))
print(line('A: body>=1.0x (relaxed) + R=2.5', sA))

# Combo B: relax RSI to 55/45 + body 1.0 + R=2.5
sB = stats(run_variant(1.00, 55, 45, 0.80, 2.5))
print(line('B: body>=1.0x + rsi(55/45) + R=2.5', sB))

# Combo C: same as B but with funding crowded filter
sC = stats(run_variant(1.00, 55, 45, 0.80, 2.5, funding_rule=fr_skip_either_crowded))
print(line('C: B + skip crowded funding', sC))

# Combo D: hedge cap relaxed to 0.95 + body 1.0 + rsi (55/45) + R=2.5
sD = stats(run_variant(1.00, 55, 45, 0.95, 2.5))
print(line('D: body>=1.0x + rsi(55/45) + hedge<=0.95 + R=2.5', sD))

# Combo E: rsi(50/50) — barely any RSI filter
sE = stats(run_variant(1.00, 50, 50, 0.80, 2.5))
print(line('E: body>=1.0x + rsi(50/50) + R=2.5', sE))

# Combo F: highest-frequency lazy approach
sF = stats(run_variant(1.00, 50, 50, 1.00, 2.5))
print(line('F: body>=1.0x + rsi(50/50) + hedge<=1.0 + R=2.5', sF))

# Combo G: tight body + loose RSI to keep momentum criterion
sG = stats(run_variant(1.25, 50, 50, 0.80, 2.5))
print(line('G: body>=1.25x + rsi(50/50) + R=2.5', sG))

# Combo H: SHORT-only with relaxed everything
sH = stats(run_variant(1.00, 55, 45, 0.80, 2.5, side_filter='short'))
print(line('H: SHORT-only + body>=1.0x + rsi(55/45) + R=2.5', sH))

# Combo I: drop R to 2 with the relaxed setup (more wins)
sI = stats(run_variant(1.00, 55, 45, 0.80, 2.0))
print(line('I: body>=1.0x + rsi(55/45) + hedge<=0.80 + R=2.0', sI))

# Combo J: drop R to 1.5 with relaxed setup
sJ = stats(run_variant(1.00, 55, 45, 0.80, 1.5))
print(line('J: body>=1.0x + rsi(55/45) + hedge<=0.80 + R=1.5', sJ))
