# Early Fakeout Retrace Simulation Design

## Goal

Test a simplified reversal strategy:

1. Price fakes out one side of the daily start price in the first 0-5 hours.
2. Enter futures when price retraces partway back toward the start price.
3. Target the daily start price.
4. Use the fakeout side as the hedge side.

## Definitions

Let `K` be the daily start price.

For an upward fakeout:

- Fakeout is valid when high reaches `K * (1 + fakeout_threshold)` within `fakeout_window`.
- Extreme is the highest high in that window.
- Futures direction is `short`.
- Hedge side is `up`.
- Entry trigger at 50% retrace:

```text
entry_trigger = extreme_price - retrace_fraction * (extreme_price - K)
```

For a downward fakeout:

- Fakeout is valid when low reaches `K * (1 - fakeout_threshold)` within `fakeout_window`.
- Extreme is the lowest low in that window.
- Futures direction is `long`.
- Hedge side is `down`.
- Entry trigger at 50% retrace:

```text
entry_trigger = extreme_price + retrace_fraction * (K - extreme_price)
```

After the entry trigger, replay the path to `K` using mark-price liquidation checks.

## Defaults

- `fakeout_threshold = 0.0015` (`0.15%`)
- `fakeout_window = 300` minutes (`0-5h`)
- `retrace_fraction = 0.50`
- Leverage caps tested: `25x`, `50x`, `75x`, `100x`

## Output

The script reports counts by direction and leverage:

- setup count
- entered count
- target hit rate
- liquidation rate
- no target rate
- median minutes from fakeout extreme to entry
- median minutes from entry to target

## Non-Goals

This pass does not price hedge P&L. It tests whether the simplified timing rule materially reduces liquidation while still reaching the start-price target often enough to deserve full P&L integration.
