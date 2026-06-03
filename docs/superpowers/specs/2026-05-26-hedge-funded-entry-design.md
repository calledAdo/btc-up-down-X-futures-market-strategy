# Hedge-Funded Entry Design

## Goal

Evaluate daily BTC Up/Down entries where the Polymarket hedge's potential profit funds the futures margin, and the futures reversal back to the strike must cover the hedge cost.

## Strategy Rule

For a short futures trade above the strike, the hedge is UP. For a long futures trade below the strike, the hedge is DOWN. The hedge wins if the futures thesis is wrong at resolution.

Let:

- `p` be the hedge price.
- `distance_to_strike = abs(entry_price - strike_price) / entry_price`.
- `hedge_cost = shares * p`.
- `hedge_profit = shares * (1 - p)`.
- `futures_margin = hedge_profit`.

The entry is break-even to the strike only if:

```text
hedge_profit * leverage * distance_to_strike >= hedge_cost
```

After cancelling hedge shares:

```text
required_leverage = p / ((1 - p) * distance_to_strike)
```

The scanner should report `required_leverage`, `actual_leverage = required_leverage * safety_markup`, and `cover_ratio = leverage * distance_to_strike * (1 - p) / p`.

## Data Source

The first implementation reads the existing generated CSV rows under:

```text
data/processed-plain-har-intraday-curve/binance_polymarket/20260522Tmarket-files-z025-plain-har-intraday-curve-signals-leverage-fees
```

The CSV rows already include entry side, hedge price, futures price, displacement, minutes to resolution, and existing volatility leverage columns. The strike is reconstructed from:

```text
strike = spot_close / (1 + displacement_pct)
```

## Outputs

The analysis prints:

- Total geometry-valid rows.
- Acceptance counts by leverage cap and safety markup.
- Required leverage distribution by hedge-price bucket.
- Top accepted rows for inspection.

## Non-Goals

This first pass does not alter the path-dependent simulator or existing sizing module. It creates a research scanner that tells us which leverage caps are worth simulating next.
