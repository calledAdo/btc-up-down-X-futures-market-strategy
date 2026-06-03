# Strategy 1 — Self-Funding "Hedge-Funded" Leveraged Reversal

**Status:** ❌ Rejected under realistic path constraints.
**Code home:** `src/hca_backtest/` (engine) + `strategies/s1_hedge_funded_reversal/scripts/` (drivers).
**Dataset:** `data/processed-plain-har-intraday-curve/binance_polymarket/20260522Tmarket-files-z025-plain-har-intraday-curve-signals-leverage-fees/`

---

## 1. The idea

> Buy the Polymarket binary on the protective side, use the *potential hedge
> profit* as futures margin, enter a leveraged reversal back toward the daily
> strike `K`, and size it so the futures profit repays the hedge cost.

For a market displaced above `K`: short futures + hold the **Up** share.
For a market displaced below `K`: long futures + hold the **Down** share. The
hedge is always the side that pays if the futures mean-reversion is wrong at
settlement. The trade is "self-funding" only if

```
(1 - P) * leverage * d  >=  P          # futures profit to K covers hedge cost P
```

where `P` is the hedge price and `d` is the entry-to-`K` distance.

## 2. Verdict

**The construction does not produce a robust exploitable edge in this sample.**

- The directional pattern is real: at a 0.15% threshold, **358 / 410 (87.3%)**
  markets cross `K` then resolve the other way.
- But safer (deeper-retrace) entries sit close to `K`, so the futures move to `K`
  is too small to repay the hedge — median hedge-cost cover ratios were **0.03–0.26**
  across 25×–100× leverage.
- Pushing leverage to chase cover drives **liquidation to 40%+** (path-dependent,
  checked against mark price). Cover and survival trade off against each other and
  never both clear.

This is a deliberate negative result: a directional pattern that fails to clear
hedge cost, leverage, liquidation, fees, and timing simultaneously.

## 3. Data this strategy uses

It consumes the **rich** processed build (62 columns): minute OHLC for
spot/futures/mark, funding, `poly_up_price`/`poly_down_price`, the HAR fair-value
overlay (`fair_up_price`, `up_edge`, …), the full signal stack (`source1_edge`,
`sig_a..sig_d`, `source2_score`), and precomputed leverage/liquidation geometry
(`recommended_leverage`, `approx_liquidation_move`, `liq_safety_ratio_*`).

- **How the data is built:** see [`../../data/README.md`](../../data/README.md).
- **How it is used:** the engine reads each market-day file minute-by-minute,
  selects entries from the signal columns, derives stop/leverage from the adverse
  excursion geometry, then replays every minute (adverse-event-first, mark-price
  liquidation) to settlement.

## 4. Reproduce — step by step

Set up the environment once (from the repo root):

```bash
make setup && source .venv/bin/activate
```

Point a shell variable at the dataset:

```bash
DATA=data/processed-plain-har-intraday-curve/binance_polymarket/20260522Tmarket-files-z025-plain-har-intraday-curve-signals-leverage-fees
```

**Step 1 — Confirm the reversal base rate (the 87.3% claim).**
```bash
python scripts/study_reversal_days.py "$DATA" --thresholds 0.0015 0.002
```

**Step 2 — Test the hedge-funded leverage economics** (required leverage to
repay hedge cost, geometry validity):
```bash
python strategies/s1_hedge_funded_reversal/scripts/analyze_hedge_funded_entries.py "$DATA"
```

**Step 3 — Path-check those entries** (does the path actually reach the cover
target before stop/liquidation?):
```bash
python strategies/s1_hedge_funded_reversal/scripts/path_check_hedge_funded_entries.py "$DATA"
```

**Step 4 — Simulate early-fakeout + retrace entries to `K`** (shows retrace makes
the path to `K` safer):
```bash
python strategies/s1_hedge_funded_reversal/scripts/simulate_retrace_entries.py "$DATA" \
  --fakeout-threshold 0.0015 --fakeout-window 300 \
  --retrace-fractions 0.25 0.5 0.75 --leverages 25 50 75 100
```

**Step 5 — Simulate whether beyond-`K` continuation covers the hedge cost** (the
decisive test — this is where the economics fail):
```bash
python strategies/s1_hedge_funded_reversal/scripts/simulate_retrace_cover_targets.py "$DATA" \
  --fakeout-threshold 0.0015 --fakeout-window 300 --entry-window 300 \
  --retrace-fractions 0.25 0.5 0.75 --leverages 25 50 75 100
```

Read Step 5's cover-vs-liquidation table against the headline tables in the
top-level [`README.md`](../../README.md) §Empirical Results — that frontier is
the conclusion.

## 5. Key files

| File | Role |
|---|---|
| `src/hca_backtest/hedge_funded.py` | Hedge-funded leverage economics |
| `src/hca_backtest/cover_target.py` | Hedge-cost cover-target math |
| `src/hca_backtest/retrace_entry.py` | Early fakeout + retrace detection |
| `src/hca_backtest/excursion.py` | Monte-Carlo adverse-excursion model |
| `src/hca_backtest/risk_envelope.py` | Leverage / stop / liquidation geometry |
| `src/hca_backtest/simulator.py` | Minute path replay with liquidation checks |
| `src/hca_backtest/sizing.py` | Two-layer hedge + insured-loss sizing |
