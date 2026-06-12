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

```text
(1 - P) * leverage * d  >=  P          # futures profit to K covers hedge cost P
```

where `P` is the hedge price and `d` is the entry-to-`K` distance.

## 2. Verdict

**The construction does not produce a robust exploitable edge in this sample.**
The research separated a real market microstructure pattern ("daily fakeouts
often reverse") from a tradeable edge ("can the pattern pay for the hedge and
survive leverage?"). The answer to the second question, for this construction,
is no.

1. **Intraday fakeout/reversal behavior exists.** At a 0.15% fakeout threshold,
   **385 / 440 (87.5%)** observed daily markets moved through one side of the
   opening strike and later resolved on the other side.
2. **Retrace entries are path-stable to the strike.** Entering after a fakeout and
   partial retrace often reaches `K` with low liquidation risk at moderate leverage.
3. **The self-funding structure is not economically exploitable here.** Safer
   (deeper-retrace) entries sit close to `K`, so the futures move to `K` is too
   small to repay the hedge — median hedge-cost cover ratios were **0.03–0.26**
   across 25×–100×. Pushing leverage to chase cover drives **liquidation to 40%+**
   (path-dependent, mark-price checked). Cover and survival trade off and never
   both clear.

This is a deliberate negative result: a directional pattern that fails to clear
hedge cost, leverage, liquidation, fees, and timing simultaneously.

## 3. Data this strategy uses

It consumes the **rich** processed build (62 columns): minute OHLC for
spot/futures/mark, funding, `poly_up_price`/`poly_down_price`, the HAR fair-value
overlay (`fair_up_price`, `up_edge`, …), the full signal stack (`source1_edge`,
`sig_a..sig_d`, `source2_score`), and precomputed leverage/liquidation geometry
(`recommended_leverage`, `approx_liquidation_move`, `liq_safety_ratio_*`).

- **How the data is built:** see [`../../data/README.md`](../../data/README.md),
  including the HAR-RV volatility model and the digital-option fair-value math
  behind the `fair_*` / `*_edge` columns.
- **How it is used:** the engine reads each market-day file minute-by-minute,
  selects entries from the signal columns, derives stop/leverage from the adverse
  excursion geometry, then replays every minute (adverse-event-first, mark-price
  liquidation) to settlement.

## 4. Signal stack

Candidate trades require both cross-market value and intraday confirmation.

**Source 1 — Polymarket mispricing.** Compares the digital-option fair probability
(see [`../../data/README.md`](../../data/README.md)) against the Polymarket mid on
the hedge side:

```text
source1_edge = fair_probability_hedge_side - polymarket_hedge_mid
```

**Source 2 — intraday reversal confirmation.** Combines four signals:

| Signal | Description |
|---|---|
| `sig_a` | RSI reversal pressure. Oversold helps long; overbought helps short. |
| `sig_b` | Funding-rate z-score. Extreme positive funding helps short; extreme negative helps long. |
| `sig_c` | Futures taker-flow imbalance, direction-adjusted. |
| `sig_d` | Volatility-normalized stretch away from `K`. |

The stretch signal:

```text
expected_move = sigma_final * sqrt(elapsed_hours / 8760)
stretch       = abs(displacement_t) / expected_move

sig_d = 0,                                  if stretch <= 1
sig_d = clamp(1 - exp(-(stretch - 1) / k)), otherwise
```

Source 2 only activates when at least two component signals exceed the
confirmation threshold. Its weighted score:

```text
source2 = clamp(0.25*sig_a + 0.20*sig_b + 0.15*sig_c + 0.40*sig_d, 0, 1)
```

## 5. Risk model

The key risk question is not just terminal direction — leveraged futures can be
right at settlement and still be liquidated intraday. This is modeled directly.

**Adverse excursion.** For a candidate entry, the code simulates log-price
Brownian paths over the remaining time to resolution using the forecast
annualized volatility, and estimates the `q`-quantile entry-adverse excursion:

```text
E_max = Quantile_q(entry-adverse excursion | sigma_final, T)
```

For a long, adverse excursion is the largest drop from entry; for a short, the
largest rise. The default research quantile is 95%.

**Leverage / stop / liquidation geometry.** Given `E_max`, the strategy derives a
stop and leverage such that `E_max < stop_distance < liquidation_distance`:

```text
stop_distance        = stop_buffer * E_max
minimum_liq_distance = liq_buffer  * E_max
liq_distance         = 1 / leverage - maintenance_margin_rate
```

The implementation chooses the highest integer leverage (capped by config) whose
liquidation distance remains outside the buffered adverse excursion. If no
leverage satisfies the geometry, the candidate is rejected.

## 6. Hedge and sizing model

The production-style sizing module uses a two-layer hedge:

1. **Floor hedge** — the part of the Polymarket payout allowed to support the
   futures stop-loss.
2. **Adaptive hedge** — additional hedge exposure based on signal danger, but not
   load-bearing for survival.

With `B` = budget, `P` = effective hedge price after slippage, `alpha_floor` /
`alpha` = floor / total hedge budget fractions, `L` = leverage, `D_stop` = stop
distance, `fee_win` = Polymarket winner fee, `safety_discount` = conservative
haircut:

```text
hedge_dollars = alpha * B
hedge_shares  = hedge_dollars / P
floor_shares  = (alpha_floor * B) / P

per_share_net_payout = (1 - P) * (1 - fee_win)
floor_payout         = floor_shares * per_share_net_payout
max_futures_loss     = floor_payout * safety_discount

notional_from_coverage = max_futures_loss / D_stop
notional_from_cash     = (B - hedge_dollars) * L
futures_notional       = min(notional_from_coverage, notional_from_cash)
futures_margin         = futures_notional / L
```

The simulator then replays every minute from entry to resolution: liquidation is
checked first against mark price, then stop-loss against futures price, then
funding and settlement are applied.

## 7. Hedge-funded economics (the rejected core)

The most aggressive question: can the *potential* hedge profit be used as the
futures margin, such that the reversal pays back the hedge cost? Per binary share,
hedge cost = `P`, hedge net win ≈ `1 - P`, futures margin = `1 - P`. With entry
price `E`, target strike `K`, entry-to-strike distance `d = |E - K| / E`:

```text
futures_profit_to_K = (1 - P) * leverage * d

required_leverage = P / ((1 - P) * d)             # to fully repay hedge cost
required_distance = P / ((1 - P) * leverage)       # favorable move needed at fixed L
```

Hedge-cost cover targets: short entered above `K` → `target_cover = E * (1 - required_distance)`;
long entered below `K` → `target_cover = E * (1 + required_distance)`.

The result: geometry-valid rows had very high median required leverage; rows that
passed raw leverage filters were very liquidation-heavy; and waiting for safer
retrace entries improved the probability of hitting `K` but shrank the entry-to-`K`
distance, making full hedge-cost recovery *even harder*.

## 8. Reproduce — step by step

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

**Step 2 — Test the hedge-funded leverage economics** (required leverage to repay
hedge cost, geometry validity):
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

Step 5's cover-vs-liquidation table is the conclusion — read it against §9 below.

## 9. Empirical results

### 9.1 Reversal-day study

`up_then_down`: trades ≥ threshold above `K`, ends below. `down_then_up`: the
mirror. At a 0.15% fakeout threshold:

| Metric | Result |
|---|---:|
| Total market days | 440 |
| Reversal days | 385 |
| Reversal-day share | 87.5% |
| Up-then-down | 186 |
| Down-then-up | 199 |

| Reversal Type | Median Extreme Time | Median First Cross To Final Side | Median Settled Time |
|---|---:|---:|---:|
| Up then down | 304 min | 478 min | 1,002 min |
| Down then up | 186 min | 315 min | 866 min |

The fakeout pattern is statistically meaningful. The open question is whether it
can be monetized after hedge costs and surviving leverage.

### 9.2 Early fakeout + retrace entries (target = `K`)

Fakeout threshold 0.15%, fakeout window first 5 hours, entry after partial retrace
from the fakeout extreme back toward `K`. Upward fakeout → short + buy Up;
downward → long + buy Down.

| Retrace | Leverage | Entries | K Target Hit | Liquidation |
|---:|---:|---:|---:|---:|
| 25% | 25x | 733 | 86.8% | 2.2% |
| 25% | 50x | 733 | 86.2% | 7.5% |
| 25% | 75x | 733 | 84.6% | 12.1% |
| 25% | 100x | 733 | 82.1% | 16.0% |
| 50% | 25x | 713 | 89.3% | 1.7% |
| 50% | 50x | 713 | 88.2% | 7.4% |
| 50% | 75x | 713 | 85.7% | 11.6% |
| 50% | 100x | 713 | 82.2% | 16.1% |
| 75% | 25x | 682 | 93.4% | 1.2% |
| 75% | 50x | 682 | 92.2% | 5.3% |
| 75% | 75x | 682 | 90.3% | 8.1% |
| 75% | 100x | 682 | 86.7% | 12.6% |

Waiting for retrace made the path to `K` much safer — the strongest behavioral
result in the project. But it was not enough to make the hedge-funded economics
work.

### 9.3 Futures profit to `K` vs hedge cost

When the futures target is only `K`, the futures leg did **not** fully pay for the
hedge in the 25×–100× range. Median cover ratios — the fraction of hedge cost
the futures profit repays at the median entry geometry — sit in the **0.03–0.26**
band across all (retrace, leverage) cells. Safer retrace entries are close to
`K`, so even when they win directionally, the move to `K` is too small to repay
the binary hedge. The §9.4 table below quantifies the same point on a
path-realistic basis (does the entry actually reach the cover target before
liquidation?).

### 9.4 Beyond-`K` continuation needed to cover hedge cost

Fakeout threshold 0.15%, fakeout window 5h, entry window 5h:

| Retrace | Leverage | Entries | K Hit | Hedge-Cost Cover | Liquidation |
|---:|---:|---:|---:|---:|---:|
| 25% | 25x | 416 | 88.0% | 1.9% | 2.4% |
| 25% | 50x | 416 | 87.7% | 18.3% | 19.0% |
| 25% | 75x | 416 | 86.3% | 32.9% | 32.9% |
| 25% | 100x | 416 | 84.1% | 40.4% | 38.2% |
| 50% | 25x | 354 | 94.4% | 2.5% | 1.7% |
| 50% | 50x | 354 | 93.8% | 22.0% | 20.9% |
| 50% | 75x | 354 | 92.4% | 37.3% | 34.2% |
| 50% | 100x | 354 | 90.4% | 44.1% | 42.1% |
| 75% | 25x | 320 | 97.5% | 3.1% | 2.5% |
| 75% | 50x | 320 | 97.2% | 24.7% | 23.4% |
| 75% | 75x | 320 | 95.9% | 39.4% | 34.4% |
| 75% | 100x | 320 | 92.5% | 47.2% | 41.9% |

The tradeoff is severe: at 100×, hedge-cost cover approaches 47% for the 75%
retrace entry, but liquidation rises to 41.9%.

### 9.5 Near-perfect retrace entry

Buy hedge and enter futures together just before near-perfect retracement within
the first 3–5 hours (5h fakeout, 5h entry window):

| Retrace | Leverage | Entries | K Hit | Hedge-Cost Cover | Liquidation |
|---:|---:|---:|---:|---:|---:|
| 85% | 25x | 305 | 98.4% | 3.3% | 3.0% |
| 85% | 100x | 305 | 94.8% | 48.2% | 42.3% |
| 90% | 25x | 297 | 99.0% | 3.7% | 3.0% |
| 90% | 100x | 297 | 95.6% | 47.1% | 43.8% |
| 95% | 25x | 288 | 99.3% | 3.8% | 3.1% |
| 95% | 100x | 288 | 96.2% | 46.2% | 45.1% |
| 100% | 25x | 283 | 99.3% | 3.9% | 3.2% |
| 100% | 100x | 283 | 97.9% | 45.9% | 45.6% |

Near-perfect retrace almost guarantees touching `K` — which is exactly why it
struggles to cover hedge cost. Entry is so close to `K` that most of the needed
profit must come from continuation beyond `K`.

## 10. Conclusion

The project falsified the strongest self-funding version of the idea:

```text
Buy binary hedge -> use potential hedge profit as futures margin ->
enter leveraged reversal -> require futures profit to repay hedge cost.
```

The data supports the reversal pattern but not the complete trade structure. The
lesson: a directional pattern is not enough — a tradeable strategy must clear
hedge cost, leverage constraints, liquidation path risk, stop placement, fees,
funding, and timing uncertainty simultaneously. This pipeline makes those
constraints explicit and accepts the evidence when the economics do not hold.

## 11. Key files

| File | Role |
|---|---|
| `src/hca_backtest/hedge_funded.py` | Hedge-funded leverage economics |
| `src/hca_backtest/cover_target.py` | Hedge-cost cover-target math |
| `src/hca_backtest/retrace_entry.py` | Early fakeout + retrace detection |
| `src/hca_backtest/excursion.py` | Monte-Carlo adverse-excursion model |
| `src/hca_backtest/risk_envelope.py` | Leverage / stop / liquidation geometry |
| `src/hca_backtest/simulator.py` | Minute path replay with liquidation checks |
| `src/hca_backtest/sizing.py` | Two-layer hedge + insured-loss sizing |
