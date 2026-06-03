# Reversal-Day Study Design

## Goal

Study daily BTC Up/Down market days where price first moves meaningfully to one side of the starting price, then reverses and resolves on the opposite side.

## Definitions

Let `K` be the market starting price reconstructed from:

```text
K = spot_close / (1 + displacement_pct)
```

Final side:

- `up`: final close is above `K`.
- `down`: final close is below `K`.

Reversal types:

- `up_then_down`: the day ends below `K`, but intraday high reaches at least `K * (1 + threshold)`.
- `down_then_up`: the day ends above `K`, but intraday low reaches at most `K * (1 - threshold)`.

Default thresholds:

- Main: `0.15%`.
- Sensitivity: `0.20%`.

For each reversal day, record:

- Extreme time: high time for `up_then_down`, low time for `down_then_up`.
- Extreme move percentage from `K`.
- First cross to final side after the extreme.
- Settled time: first close on final side after which no later close crosses back over `K`.
- Minutes from open to extreme.
- Minutes from open to first cross.
- Minutes from open to settled.
- Minutes from extreme to settled.

## Output

The script reports counts and timing distributions for each threshold and reversal type. It also prints strongest examples by fakeout size.

## Non-Goals

This does not trade the pattern yet. It only measures whether a stable reversal timing pattern exists.
