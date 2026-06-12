"""Score Pattern G* over the full research/validation/holdout sample.

Pattern G* params (frozen — see strategies/s3_swing_reversal_pattern_g/README.md):
  60m, body 1.25x, RSI(60/40), hedge cap 0.65, R=2.5
  Funding skip: LONG if fr > +5e-5, SHORT if fr < -5e-5  (8h period)

Date range is sourced from src/hca_backtest/lockbox.V41_SPLIT so the script
follows the lockbox without per-month carve-outs.
"""
from __future__ import annotations
import sys
import csv
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.hca_backtest.lockbox import V41_SPLIT
from strategies.s3_swing_reversal_pattern_g.scripts.mine_hedged_patterns import (
    load_markets, aggregate_rows, compute_rsi_values, detect_pattern_signals,
    build_trade_record, PatternVariant,
)

DATA = REPO_ROOT / 'data/processed-plain-har-intraday-curve/binance_polymarket/20260522Tmarket-files-z025-plain-har-intraday-curve-signals-leverage-fees'
START = V41_SPLIT.start
END = V41_SPLIT.holdout_end
MONTHS = ((END.year - START.year) * 12 + (END.month - START.month) + 1)

print(f'loading markets {START} -> {END} ({MONTHS} months)...')
markets = load_markets(DATA, start_date=START, end_date=END)
print(f'  {len(markets)} markets loaded')

# Cache funding_rate per market (needed at entry minute for the filter).
funding_by_market = {}
for fp in DATA.rglob('*.csv'):
    rows = list(csv.DictReader(fp.open()))
    funding_by_market[fp.stem] = [
        float(r['funding_rate']) if r.get('funding_rate', '') not in ('', 'None') else 0.0
        for r in rows
    ]
print(f'  funding cache: {len(funding_by_market)} markets')

VARIANT = PatternVariant(
    timeframe_minutes=60,
    reward_r=2.5,
    body_ratio=1.25,
    rsi_long_threshold=60,
    rsi_short_threshold=40,
    hedge_price_cap=0.65,
    min_source1_edge=-1.0,
    min_abs_displacement=0.0,
)
FUNDING_TH = 0.00005


def passes_funding(direction: str, fr: float) -> bool:
    if direction == 'long' and fr > FUNDING_TH:
        return False
    if direction == 'short' and fr < -FUNDING_TH:
        return False
    return True


def run() -> list:
    trades = []
    for m in markets:
        candles = aggregate_rows(m.rows, VARIANT.timeframe_minutes)
        rsi = compute_rsi_values(candles)
        fr_series = funding_by_market.get(m.market_slug, [])
        for sig in detect_pattern_signals(candles, VARIANT, rsi_values=rsi):
            fr = fr_series[sig.entry_minute] if 0 <= sig.entry_minute < len(fr_series) else 0.0
            if not passes_funding(sig.direction, fr):
                continue
            trades.append(build_trade_record(m, sig, candles, risk_dollars=1.0))
    return trades


def stat_block(trades: list, label: str) -> dict:
    if not trades:
        return {'label': label, 'n': 0}
    wins = sum(1 for t in trades if t.combined_pnl > 0)
    gains = sum(t.combined_pnl for t in trades if t.combined_pnl > 0)
    losses = -sum(t.combined_pnl for t in trades if t.combined_pnl < 0)
    pf = gains / losses if losses > 0 else float('inf')
    fut_losers = [t for t in trades if t.futures_pnl < 0]
    hedge_off = sum(t.hedge_pnl for t in fut_losers)
    total = sum(t.combined_pnl for t in trades)
    futures_total = sum(t.futures_pnl for t in trades)
    hedge_total = sum(t.hedge_pnl for t in trades)
    return {
        'label': label,
        'n': len(trades),
        'win_rate': wins / len(trades),
        'expectancy': total / len(trades),
        'total': total,
        'futures_total': futures_total,
        'hedge_total': hedge_total,
        'pf': pf,
        'hedge_off_on_losers': hedge_off,
    }


def fmt(s: dict) -> str:
    if s['n'] == 0:
        return f'  {s["label"]:<28}  NO TRADES'
    pf_str = f"{s['pf']:.2f}" if s['pf'] != float('inf') else 'inf'
    return (f'  {s["label"]:<28}  n={s["n"]:>3}  '
            f'win={s["win_rate"]:.3f}  E={s["expectancy"]:+.3f}R  '
            f'tot={s["total"]:+6.2f}R  PF={pf_str}  '
            f'fut={s["futures_total"]:+6.2f}R  hedge={s["hedge_total"]:+6.2f}R  '
            f'hedge_off={s["hedge_off_on_losers"]:+.2f}R')


print()
print(f'running Pattern G* over {START} -> {END}...')
trades = run()
print(f'  {len(trades)} trades fired')

research = [t for t in trades if t.split == 'research']
validation = [t for t in trades if t.split == 'validation']
holdout = [t for t in trades if t.split == 'holdout']

print()
print('=' * 100)
print('Pattern G* per split (V41 lockbox)')
print('=' * 100)
print(fmt(stat_block(research, 'Research')))
print(fmt(stat_block(validation, 'Validation')))
print(fmt(stat_block(holdout, 'Holdout')))
print('-' * 100)
print(fmt(stat_block(trades, 'POOLED total')))
print()
print(f'cadence: {len(trades) / MONTHS:.2f} trades / month  ({MONTHS} months)')

from collections import Counter
months = Counter()
for t in trades:
    months[t.market_date.strftime('%Y-%m')] += 1
print()
print('per-month trade count:')
for k in sorted(months):
    print(f'  {k}  {months[k]:>3}')
