# Hedge-Funded Path Check Design

## Goal

Measure whether hedge-funded entries that pass the leverage-cover equation would hit the strike target before liquidation on the observed 1-minute path.

## Rule

For each generated market CSV row:

1. Reconstruct the strike from `spot_close / (1 + displacement_pct)`.
2. Apply hedge-funded math:
   `actual_leverage = required_leverage * safety_markup`.
3. Accept only rows whose hedge price is below the selected cap and whose actual leverage is below the selected leverage cap.
4. Replay subsequent rows from the same market CSV until resolution.

For a short:

- Target succeeds when `futures_low <= strike`.
- Liquidation fails when `mark_high >= entry * (1 + liquidation_distance)`.

For a long:

- Target succeeds when `futures_high >= strike`.
- Liquidation fails when `mark_low <= entry * (1 - liquidation_distance)`.

Approximate liquidation distance:

```text
liquidation_distance = max(0, 1 / actual_leverage - maintenance_margin_rate)
```

If target and liquidation are both touched in the same minute, liquidation wins by adverse-first convention.

## Output

The script reports, by `(hedge_price_cap, leverage_cap, safety_markup)`:

- Accepted entries.
- Target-hit rate.
- Liquidation rate.
- Resolution-without-target rate.
- Median minutes to target for target hits.

## Non-Goals

This is not yet full P&L accounting. It does not model funding, fees, partial fills, or hedge settlement. It is a survival and target-reach diagnostic to decide which leverage caps deserve full simulator integration.
