# Hedged Pattern Mining Design

## Goal

Mine the April 2025 through April 2026 BTC Up/Down dataset for futures-led
patterns where a Polymarket binary position acts as loss insurance rather than
the main profit engine.

## Dataset

Use the generated per-market CSV files under:

```text
data/processed-plain-har-intraday-curve/binance_polymarket/20260522Tmarket-files-z025-plain-har-intraday-curve-signals-leverage-fees/
```

Each file already represents one Polymarket daily market from `P-1 12:00 ET`
to `P 12:00 ET`, with Binance spot, futures, mark price, funding, Polymarket
prices, fair-value fields, and strategy signal columns joined by timestamp.
Filter by market resolution date from `2025-04-01` through `2026-04-30`,
inclusive.

## Trade Model

The futures leg is the primary profit engine:

- Long futures buys a Polymarket `Down` hedge.
- Short futures buys a Polymarket `Up` hedge.

The hedge is evaluated at resolution. If the hedge side wins, the payout is
`1 - winner_fee` per share. If it loses, the hedge loss is the entry hedge
price. The first implementation reports one hedge share per trade so pattern
ranking is comparable across candidates without introducing a capital-allocation
optimizer.

Futures execution uses the next aggregated candle open. Stop and target are
checked with adverse-first ordering: if both can happen in the same candle, the
stop wins.

## Pattern Families

Start with the user-provided 3-candle swing reversal pattern:

- Short: C2 swing high, C3 bearish, C3 body larger than C2 body, RSI below a
  threshold, entry at C4 open, stop at C2 high, target at an R multiple below
  entry.
- Long: C2 swing low, C3 bullish, C3 body larger than C2 body, RSI above a
  threshold, entry at C4 open, stop at C2 low, target at an R multiple above
  entry.

Mine controlled variants only:

- Candle timeframes: 5, 15, 30, and 60 minutes.
- R multiples: 1, 2, 3, and 4.
- RSI thresholds around momentum: 45/55, 50/50, and 55/45 pairs.
- Body ratio filters: 1.0, 1.25, and 1.5.
- Optional hedge price caps.
- Optional Source1 edge filters.
- Optional displacement-from-K filters.
- Optional entry time buckets inside the Polymarket day.

## Ranking And Validation

Use the existing split discipline:

- Research: `2025-04-01` through `2025-11-30`.
- Validation: `2025-12-01` through `2026-02-21`.
- Holdout: `2026-02-22` through `2026-04-30`.

The miner may enumerate patterns across the full file set, but the report must
separate split performance. Ranking should prefer patterns with enough research
trades, positive research and validation expectancy, and tolerable holdout
degradation. Avoid selecting patterns solely because they look good on holdout.

## Outputs

The script writes:

- A ranked pattern summary CSV.
- A trade-level CSV for the top-ranked patterns.
- A concise terminal report with the best candidates and split performance.

The summary must include trade count, target/stop/resolution rates, futures-only
PnL, hedge PnL, combined PnL, combined expectancy, profit factor, and maximum
trade-level drawdown proxy.

## Implementation Notes

Use only the Python standard library and the repo's existing modules. Keep the
analysis script self-contained under `scripts/`, with unit tests under `tests/`.
Follow the style of existing research scripts: dataclasses for records, pure
functions for testable logic, CSV output through `csv.DictWriter`, and no
network access.
