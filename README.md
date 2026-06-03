# BTC Up/Down Cross-Market Quant Research

Research-grade backtest infrastructure for testing whether Polymarket daily
Bitcoin Up/Down binaries can be combined with Binance BTCUSDT perpetual futures
to form a hedged, path-aware mean-reversion strategy.

The project is intentionally written as a quant research notebook in code form:
data ingestion, feature engineering, volatility modeling, signal generation,
sizing, liquidation-aware path replay, and failed-strategy diagnostics all live
in reproducible Python modules with unit tests. The final conclusion is not
"free alpha found." The strongest version of the hedge-funded thesis was tested
and rejected under realistic path constraints, which is the kind of negative
result a good research pipeline should be able to produce.

> **Three strategy tracks live in this repo.** This README documents Strategy 1
> (the self-funding hedge-funded reversal, which was rejected). Two further
> tracks were tested on the same universe — a path-aware 7-signal hedged
> portfolio (positive) and Pattern G★, a 60-minute swing-reversal strategy
> (research candidate). See **[`strategies/`](strategies/)** for a self-contained
> write-up of each strategy → its dataset → step-by-step reproduction → verdict.

## Executive Summary

The original hypothesis was:

> Daily BTC Up/Down prediction markets may temporarily misprice one side of the
> binary contract while the Binance perpetual market exhibits intraday
> overextension. Buy the binary hedge on the side that protects the futures leg,
> enter a leveraged futures reversal, and size the position so liquidation is
> avoided while the futures profit can cover the hedge cost.

The research found three distinct facts:

1. **Intraday fakeout/reversal behavior exists.** At a 0.15% fakeout threshold,
   358 out of 410 observed daily markets, or 87.3%, moved through one side of
   the daily opening strike and later resolved on the other side.
2. **Retrace entries are path-stable to the opening strike.** Entering after a
   fakeout and partial retrace often reaches the strike `K` with low liquidation
   risk at moderate leverage.
3. **The self-funding hedge structure is not economically exploitable in this
   sample.** When the futures leg must earn back the binary hedge cost, the
   required beyond-strike continuation is usually too large. Higher leverage
   improves hedge-cost coverage but sharply increases liquidation risk.

This matters because it separates a real market microstructure pattern
("daily fakeouts often reverse") from a tradeable edge ("can the pattern pay
for the hedge and survive leverage?"). The answer to the second question, for
the tested construction, is no.

## Repository Layout

```text
.
+-- hca_backtest.py                         # CLI entry point
+-- src/hca_backtest/
|   +-- binance.py                          # Binance archive/funding parsing
|   +-- polymarket.py                       # Polymarket market normalization
|   +-- joiner.py                           # Minute-aligned Binance/Polymarket snapshots
|   +-- har_rv.py                           # HAR-RV volatility estimation
|   +-- har_variants.py                     # HAR, HARQ, HAR-J, semivariance variants
|   +-- intraday_curve.py                   # Empirical noon-to-noon variance curve
|   +-- pricing.py                          # Digital-option fair probability model
|   +-- signals.py                          # RSI/funding/flow/stretch signals
|   +-- scanner.py                          # Candidate generation
|   +-- entry_timing.py                     # Entry selection and risk envelope construction
|   +-- excursion.py                        # Monte Carlo adverse-excursion model
|   +-- risk_envelope.py                    # Leverage/stop/liquidation geometry
|   +-- sizing.py                           # Two-layer hedge and insured-loss sizing
|   +-- simulator.py                        # Minute path replay with liquidation checks
|   +-- hedge_funded.py                     # Hedge-funded leverage economics
|   +-- hedge_path.py                       # Target/liquidation path checks
|   +-- reversal_days.py                    # Fakeout/reversal day classification
|   +-- retrace_entry.py                    # Early fakeout + retrace entry detection
|   +-- cover_target.py                     # Hedge-cost cover target math
+-- scripts/                                # Shared data + volatility pipeline
|   +-- fit_har_betas.py
|   +-- fit_intraday_variance_curve.py
|   +-- study_reversal_days.py
|   +-- download_*.py                        # Binance/Polymarket downloaders
+-- strategies/                             # One self-contained folder per strategy
|   +-- s1_hedge_funded_reversal/           #   scripts/ + tests/ + README
|   +-- s2_path_aware_portfolio/
|   +-- s3_swing_reversal_pattern_g/
+-- tests/                                  # Shared engine unit tests
+-- data/
    +-- raw/                                # Raw Binance and Polymarket inputs
    +-- processed-plain-har-intraday-curve/ # Main generated research dataset
```

## Market And Instrument Definition

The target market is Polymarket's daily **Bitcoin Up or Down** binary contract.
Each daily contract resolves according to whether BTC finishes above or below
the market's opening reference price.

Let:

- `K` = Polymarket opening reference price, observed at the daily market open.
- `S_t` = Binance BTCUSDT spot price at minute `t`.
- `F_t` = Binance BTCUSDT perpetual/futures price at minute `t`.
- `M_t` = Binance mark price used for liquidation checks.
- `P_up(t)` = Polymarket price of the Up share at minute `t`.
- `P_down(t)` = Polymarket price of the Down share at minute `t`.
- `T` = time remaining to the Polymarket daily resolution.

The daily market window is noon New York time to noon New York time. The code
normalizes this into UTC using `src/hca_backtest/time_utils.py`. In daylight
saving months, noon ET is 16:00 UTC; otherwise it is 17:00 UTC.

The central displacement feature is:

```text
displacement_t = (S_t - K) / K
```

If `displacement_t > 0`, the market is above the opening strike. A reversal
trade would short futures and hedge with the Polymarket Up share. If
`displacement_t < 0`, the market is below the strike. A reversal trade would
long futures and hedge with the Polymarket Down share.

## Data Used

### Raw Sources

The project uses minute-level historical data from two venues:

1. **Binance BTCUSDT**
   - Spot 1-minute candles.
   - USD-M perpetual/futures 1-minute candles.
   - Mark-price 1-minute candles for liquidation path replay.
   - Funding history for futures carry.

2. **Polymarket BTC Up/Down**
   - Daily BTC Up/Down market metadata.
   - Up and Down token price histories.
   - Market open and close windows inferred from market rules where needed.

The expected raw layout is:

```text
data/raw/binance/spot/BTCUSDT-1m-YYYY-MM.csv
data/raw/binance/futures_um/BTCUSDT-1m-YYYY-MM.csv
data/raw/binance/mark_price/BTCUSDT-1m-YYYY-MM.csv
data/raw/binance/funding/BTCUSDT-funding-YYYY-MM-to-YYYY-MM.json
data/raw/polymarket/monthly/markets-YYYY-MM.json
data/raw/polymarket/prices/YYYY-MM/<market_id>-up.json
data/raw/polymarket/prices/YYYY-MM/<market_id>-down.json
```

### Main Research Dataset

The main minute-level market files used for the final research pass are under:

```text
data/processed-plain-har-intraday-curve/binance_polymarket/
20260522Tmarket-files-z025-plain-har-intraday-curve-signals-leverage-fees/
```

Dataset summary:

| Item | Value |
|---|---:|
| Daily markets | 410 |
| Minute rows | 590,400 |
| Market-date coverage | 2025-03-16 through 2026-04-30 |
| Timestamp coverage | 2025-03-15 16:00 UTC through 2026-04-30 15:59 UTC |
| Median rows per market | 1,440 |
| Primary model variant | Plain HAR-RV with empirical intraday variance curve |

March 2025 Polymarket coverage starts at March 16 because earlier public price
history was not consistently available in the collected source data. This is
documented separately in `docs/data/polymarket_price_fidelity.md`.

## Research And Validation Windows

The project uses an explicit split discipline to avoid tuning on the same
sample being reported.

### Volatility Fit Window

The HAR-RV volatility model is fit before the backtest/research market window:

| Purpose | Window |
|---|---|
| HAR beta-fit | 2021-11-01 through 2025-03-31 |
| Fit rows | 1,220 |
| Target days available | 1,242 |
| Source | Binance BTCUSDT 1-minute futures data aggregated to 5-minute returns |

The fitted betas are frozen in:

```text
data/processed-plain-har-intraday-curve/har_betas.json
```

The plain HAR-RV model used in the main dataset is:

```text
RV_t = beta_0
     + beta_d * RV_{t-1}
     + beta_w * mean(RV_{t-1} ... RV_{t-5})
     + beta_m * mean(RV_{t-1} ... RV_{t-22})
     + epsilon_t
```

Fitted coefficients:

| Coefficient | Value |
|---|---:|
| `beta_0` | 0.0003149389 |
| `beta_d` | 0.4156530956 |
| `beta_w` | 0.1777804570 |
| `beta_m` | 0.0448873565 |
| Residual RMSE, variance units | 0.0010408964 |

The code also supports additional HAR variants:

- `plain_har`: daily, weekly, and monthly realized variance.
- `asymmetric_downside`: adds downside semivariance.
- `split_semivariance`: separates upside and downside semivariance.
- `harq`: adds realized-quarticity interaction.
- `har_j`: separates continuous and jump variance.

### Backtest Split

The strategy research split is encoded in `src/hca_backtest/lockbox.py`:

| Split | Date Range |
|---|---|
| Research | 2025-04-01 through 2025-11-30 |
| Validation | 2025-12-01 through 2026-02-21 |
| Holdout | 2026-02-22 through 2026-04-30 |

The holdout is protected by a single-use lockbox mechanism. The code requires
an explicit unlock token and writes a receipt on first access. This is not just
ceremony: the goal is to prevent the common quant failure mode of repeatedly
modifying a strategy after seeing out-of-sample results.

## Volatility And Probability Model

### Realized Variance

Minute futures data are aggregated to 5-minute closes. The project computes
log returns:

```text
r_i = log(C_i / C_{i-1})
```

Daily realized variance on the Polymarket noon-to-noon window is:

```text
RV_t = sum_i r_i^2
```

Downside semivariance is:

```text
RV^-_t = sum_i r_i^2 * 1{r_i < 0}
```

The infrastructure also computes realized quarticity, bipower variation,
continuous variance, and jump variance for model comparison.

### Final Volatility Band

The raw HAR forecast is converted into an annualized conservative volatility:

```text
sigma_final = sqrt(max(RV_forecast + z * RMSE_residual, 0)) * sqrt(365) * AI_multiplier
```

The main generated dataset used `z = 0.25` and an empirical intraday variance
curve. The intraday curve estimates how much of the daily variance remains at
each minute of the Polymarket day instead of assuming variance decays uniformly
with clock time.

### Binary Fair Probability

The project treats the Polymarket Up share as a digital option payoff and
computes a risk-neutral fair probability using the Black-Scholes `d2` term:

```text
d2 = [log(F / K) - 0.5 * sigma^2 * tau] / [sigma * sqrt(tau)]

FairUp = N(d2)
FairDown = 1 - FairUp
```

Where:

- `F` is the Binance futures price.
- `K` is the Polymarket reference price.
- `sigma` is `sigma_final`.
- `tau` is time to resolution in years.
- `N(.)` is the standard normal CDF.

This fair probability becomes **Source 1**, the relative-value signal:

```text
edge_up   = FairUp - P_up
edge_down = FairDown - P_down
```

For a short-futures reversal, the hedge side is Up. For a long-futures reversal,
the hedge side is Down. The hedge is deliberately the side that pays if the
futures mean-reversion trade is wrong at final settlement.

## Signal Stack

Candidate trades require both cross-market value and intraday confirmation.

### Source 1: Polymarket Mispricing

Source 1 compares the digital-option fair probability against the Polymarket
mid on the hedge side:

```text
source1_edge = fair_probability_hedge_side - polymarket_hedge_mid
```

### Source 2: Intraday Reversal Confirmation

Source 2 combines four signals:

| Signal | Description |
|---|---|
| `sig_a` | RSI reversal pressure. Oversold helps long; overbought helps short. |
| `sig_b` | Funding-rate z-score. Extreme positive funding helps short; extreme negative funding helps long. |
| `sig_c` | Futures taker-flow imbalance. Buy/sell pressure is direction-adjusted. |
| `sig_d` | Volatility-normalized stretch away from `K`. |

The stretch signal is:

```text
expected_move = sigma_final * sqrt(elapsed_hours / 8760)
stretch       = abs(displacement_t) / expected_move

sig_d = 0,                                  if stretch <= 1
sig_d = clamp(1 - exp(-(stretch - 1) / k)), otherwise
```

Source 2 only activates when at least two component signals exceed the
confirmation threshold. Its weighted score is:

```text
source2 = clamp(
    0.25 * sig_a +
    0.20 * sig_b +
    0.15 * sig_c +
    0.40 * sig_d,
    0,
    1
)
```

## Risk Model

The key risk question is not just terminal direction. Leveraged futures can be
right at settlement and still be liquidated intraday. This project models that
path dependency directly.

### Adverse Excursion

For a candidate entry, the code simulates log-price Brownian paths over the
remaining time to resolution using the forecast annualized volatility. It
estimates the `q`-quantile entry-adverse excursion:

```text
E_max = Quantile_q(entry-adverse excursion | sigma_final, T)
```

For a long, adverse excursion is the largest drop from entry. For a short, it
is the largest rise from entry. The default research quantile is 95%.

### Leverage, Stop, And Liquidation Geometry

Given an estimated `E_max`, the strategy derives a stop and leverage such that:

```text
E_max < stop_distance < liquidation_distance
```

With buffers:

```text
stop_distance       = stop_buffer * E_max
minimum_liq_distance = liq_buffer * E_max
```

Approximate liquidation distance is:

```text
liq_distance = 1 / leverage - maintenance_margin_rate
```

The implementation chooses the highest integer leverage, capped by the
configuration, whose liquidation distance remains outside the buffered adverse
excursion. If no leverage satisfies the geometry, the candidate is rejected.

## Hedge And Sizing Model

The production-style sizing module uses a two-layer hedge:

1. **Floor hedge:** the part of the Polymarket payout allowed to support the
   futures stop-loss.
2. **Adaptive hedge:** additional hedge exposure based on signal danger, but
   not load-bearing for survival.

Let:

- `B` = account budget.
- `P` = effective hedge price after Polymarket slippage.
- `alpha_floor` = base hedge budget fraction.
- `alpha` = total hedge budget fraction.
- `L` = futures leverage.
- `D_stop` = futures stop distance from entry.
- `fee_win` = Polymarket winner fee.
- `safety_discount` = conservative haircut for path/fill/fee uncertainty.

Hedge shares:

```text
hedge_dollars = alpha * B
hedge_shares  = hedge_dollars / P
floor_shares  = (alpha_floor * B) / P
```

Floor payout available to insure the futures stop:

```text
per_share_net_payout = (1 - P) * (1 - fee_win)
floor_payout         = floor_shares * per_share_net_payout
max_futures_loss     = floor_payout * safety_discount
```

Futures notional is capped by both hedge coverage and available margin:

```text
notional_from_coverage = max_futures_loss / D_stop
notional_from_cash     = (B - hedge_dollars) * L

futures_notional = min(notional_from_coverage, notional_from_cash)
futures_margin   = futures_notional / L
```

The simulator then replays every minute from entry to resolution. Liquidation
is checked first against mark price, then stop-loss against futures price, then
funding and settlement are applied.

## Hedge-Funded Variant Tested And Rejected

The most aggressive research question was:

> Can the potential profit from buying the Polymarket hedge be used as the
> futures margin, such that the futures reversal pays back the cost of the
> hedge?

Per one binary share:

- Hedge cost = `P`.
- Hedge net win before winner fee simplification = `1 - P`.
- Futures margin = `1 - P`.

If the futures entry price is `E`, and the target is the Polymarket strike `K`,
the entry-to-strike distance is:

```text
d = abs(E - K) / E
```

The futures profit to the strike is:

```text
futures_profit_to_K = (1 - P) * leverage * d
```

To fully pay back the hedge cost:

```text
(1 - P) * leverage * d >= P
```

So the required leverage is:

```text
required_leverage = P / ((1 - P) * d)
```

Equivalently, for a fixed leverage, the required total favorable move from
entry is:

```text
required_distance = P / ((1 - P) * leverage)
```

For a short entered above `K`, the hedge-cost cover target is:

```text
target_cover = E * (1 - required_distance)
```

For a long entered below `K`:

```text
target_cover = E * (1 + required_distance)
```

The research result was clear:

- Geometry-valid rows had very high median required leverage.
- The candidates that passed raw leverage filters were very liquidation-heavy.
- Waiting for safer retrace entries greatly improved the probability of hitting
  `K`, but reduced the distance from entry to `K`, which made full hedge-cost
  recovery even harder.

## Empirical Results

### 1. Reversal-Day Study

Definition:

- `up_then_down`: the market trades at least a threshold above `K`, then ends
  below `K`.
- `down_then_up`: the market trades at least a threshold below `K`, then ends
  above `K`.

At a 0.15% fakeout threshold:

| Metric | Result |
|---|---:|
| Total market days | 410 |
| Reversal days | 358 |
| Reversal-day share | 87.3% |
| Up-then-down | 172 |
| Down-then-up | 186 |

Timing:

| Reversal Type | Median Extreme Time | Median First Cross To Final Side | Median Settled Time |
|---|---:|---:|---:|
| Up then down | 304 min | 478 min | 1,014 min |
| Down then up | 186 min | 300 min | 853 min |

The fakeout pattern is statistically meaningful. The problem is not that BTC
never reverses around the daily strike. The problem is whether the reversal can
be monetized after paying hedge costs and surviving leverage.

### 2. Early Fakeout + Retrace Entries

Strategy:

- Fakeout threshold: 0.15%.
- Fakeout window: first 5 hours.
- Entry after partial retrace from fakeout extreme back toward `K`.
- Upward fakeout -> short futures, buy Up hedge.
- Downward fakeout -> long futures, buy Down hedge.
- Target: return to `K`.

Results:

| Retrace | Leverage | Entries | K Target Hit | Liquidation |
|---:|---:|---:|---:|---:|
| 25% | 25x | 683 | 86.4% | 2.3% |
| 25% | 50x | 683 | 85.8% | 7.8% |
| 25% | 75x | 683 | 84.2% | 12.4% |
| 25% | 100x | 683 | 81.7% | 16.4% |
| 50% | 25x | 664 | 89.0% | 1.8% |
| 50% | 50x | 664 | 87.8% | 7.7% |
| 50% | 75x | 664 | 85.2% | 12.0% |
| 50% | 100x | 664 | 81.9% | 16.4% |
| 75% | 25x | 634 | 93.2% | 1.3% |
| 75% | 50x | 634 | 92.0% | 5.5% |
| 75% | 75x | 634 | 90.4% | 8.0% |
| 75% | 100x | 634 | 86.6% | 12.8% |

This is the strongest behavioral result in the project: waiting for retrace
made the path to `K` much safer. However, this was not enough to make the
hedge-funded economics work.

### 3. Futures Profit To K Versus Hedge Cost

When the futures target is only `K`, the futures leg did **not** fully pay for
the hedge in the 25x to 100x leverage range. Median cover ratios were far below
1.0:

| Retrace | 25x Median Cover | 50x Median Cover | 75x Median Cover | 100x Median Cover |
|---:|---:|---:|---:|---:|
| 25% | 0.07 | 0.13 | 0.20 | 0.26 |
| 50% | 0.05 | 0.10 | 0.14 | 0.19 |
| 75% | 0.03 | 0.05 | 0.08 | 0.10 |

Interpretation: safer retrace entries are close to `K`, so even when they win
directionally, the futures move to `K` is too small to repay the binary hedge.

### 4. Beyond-K Continuation Required To Cover Hedge Cost

The next test asked: after crossing `K`, how often does price continue far
enough beyond `K` to cover the hedge cost?

Using fakeout threshold 0.15%, fakeout window 5 hours, and entry window 5 hours:

| Retrace | Leverage | Entries | K Hit | Hedge-Cost Cover | Liquidation |
|---:|---:|---:|---:|---:|---:|
| 25% | 25x | 386 | 87.3% | 2.1% | 2.6% |
| 25% | 50x | 386 | 87.0% | 18.9% | 19.4% |
| 25% | 75x | 386 | 85.8% | 33.7% | 33.2% |
| 25% | 100x | 386 | 83.7% | 40.9% | 39.1% |
| 50% | 25x | 329 | 93.9% | 2.7% | 1.8% |
| 50% | 50x | 329 | 93.3% | 22.5% | 21.0% |
| 50% | 75x | 329 | 91.8% | 37.7% | 34.7% |
| 50% | 100x | 329 | 89.7% | 44.7% | 42.6% |
| 75% | 25x | 298 | 97.3% | 3.4% | 2.7% |
| 75% | 50x | 298 | 97.0% | 25.5% | 23.8% |
| 75% | 75x | 298 | 95.6% | 40.3% | 35.2% |
| 75% | 100x | 298 | 92.3% | 48.0% | 42.3% |

The tradeoff is severe: at 100x, hedge-cost cover approaches 48% for the 75%
retrace entry, but liquidation rises to 42.3%.

### 5. Near-Perfect Retrace Entry

The user also proposed buying the hedge and entering futures at the same time
just before perfect retracement within the first 3 to 5 hours.

For a 5-hour fakeout and 5-hour entry window:

| Retrace | Leverage | Entries | K Hit | Hedge-Cost Cover | Liquidation |
|---:|---:|---:|---:|---:|---:|
| 85% | 25x | 283 | 98.2% | 3.5% | 3.2% |
| 85% | 50x | 283 | 98.2% | 26.9% | 26.1% |
| 85% | 75x | 283 | 97.5% | 41.7% | 36.0% |
| 85% | 100x | 283 | 94.7% | 49.1% | 42.4% |
| 90% | 25x | 276 | 98.9% | 4.0% | 2.9% |
| 90% | 50x | 276 | 98.9% | 28.3% | 27.2% |
| 90% | 75x | 276 | 97.1% | 41.7% | 36.6% |
| 90% | 100x | 276 | 95.3% | 48.2% | 43.5% |
| 95% | 25x | 267 | 99.3% | 4.1% | 3.0% |
| 95% | 50x | 267 | 98.9% | 28.1% | 27.0% |
| 95% | 75x | 267 | 98.1% | 43.1% | 36.0% |
| 95% | 100x | 267 | 95.9% | 47.2% | 44.9% |
| 100% | 25x | 262 | 99.2% | 4.2% | 3.1% |
| 100% | 50x | 262 | 99.2% | 29.4% | 26.7% |
| 100% | 75x | 262 | 98.9% | 43.9% | 35.9% |
| 100% | 100x | 262 | 97.7% | 46.9% | 45.0% |

Near-perfect retrace almost guarantees touching `K`, but this is exactly why
it struggles to cover hedge cost. Entry is so close to `K` that most of the
needed profit must come from a continuation beyond `K`.

## Final Research Conclusion

The project falsified the strongest self-funding version of the idea:

```text
Buy binary hedge -> use potential hedge profit as futures margin ->
enter leveraged reversal -> require futures profit to repay hedge cost.
```

The data supports the reversal pattern but not the complete trade structure.

The most important lesson is that a directional pattern is not enough. A
tradeable strategy must also clear:

- hedge cost,
- leverage constraints,
- liquidation path risk,
- stop placement,
- fees,
- funding,
- and timing uncertainty.

This pipeline makes those constraints explicit. That is the value of the
project: it converts an intuitively attractive cross-market idea into a
formal, testable research program, then accepts the evidence when the final
economics do not hold.

## Reproducibility

Run the CLI help:

```bash
python3 hca_backtest.py --help
```

Core pipeline commands:

```bash
# Fit frozen HAR-RV betas
python3 scripts/fit_har_betas.py \
  data/raw/binance/futures_um \
  data/processed-plain-har-intraday-curve/har_betas.json \
  --start 2021-11-01 \
  --end 2025-03-31 \
  --variant plain_har

# Build per-minute market files after raw data and Polymarket histories exist
python3 hca_backtest.py build-market-files --help

# Study fakeout/reversal behavior
python3 scripts/study_reversal_days.py \
  data/processed-plain-har-intraday-curve/binance_polymarket/20260522Tmarket-files-z025-plain-har-intraday-curve-signals-leverage-fees \
  --thresholds 0.0015 0.002

# Test hedge-funded leverage economics
python3 strategies/s1_hedge_funded_reversal/scripts/analyze_hedge_funded_entries.py \
  data/processed-plain-har-intraday-curve/binance_polymarket/20260522Tmarket-files-z025-plain-har-intraday-curve-signals-leverage-fees

# Path-check hedge-funded entries
python3 strategies/s1_hedge_funded_reversal/scripts/path_check_hedge_funded_entries.py \
  data/processed-plain-har-intraday-curve/binance_polymarket/20260522Tmarket-files-z025-plain-har-intraday-curve-signals-leverage-fees

# Simulate early fakeout + retrace entries to K
python3 strategies/s1_hedge_funded_reversal/scripts/simulate_retrace_entries.py \
  data/processed-plain-har-intraday-curve/binance_polymarket/20260522Tmarket-files-z025-plain-har-intraday-curve-signals-leverage-fees \
  --fakeout-threshold 0.0015 \
  --fakeout-window 300 \
  --retrace-fractions 0.25 0.5 0.75 \
  --leverages 25 50 75 100

# Simulate whether beyond-K continuation covers hedge cost
python3 strategies/s1_hedge_funded_reversal/scripts/simulate_retrace_cover_targets.py \
  data/processed-plain-har-intraday-curve/binance_polymarket/20260522Tmarket-files-z025-plain-har-intraday-curve-signals-leverage-fees \
  --fakeout-threshold 0.0015 \
  --fakeout-window 300 \
  --entry-window 300 \
  --retrace-fractions 0.25 0.5 0.75 \
  --leverages 25 50 75 100
```

Run the test suite:

```bash
python3 -m unittest discover -v
```

At the time this README was written, the suite contained 307 passing tests.

## Engineering Notes

Several design choices were intentional:

- **No SciPy dependency for the core probability model.** The standard normal
  CDF uses `math.erf`, keeping the research code portable.
- **Adverse-first path replay.** If a 1-minute bar touches both a favorable
  target and a liquidation/stop threshold, the adverse event wins. This avoids
  optimistic intrabar ordering.
- **Mark-price liquidation checks.** Liquidation uses Binance mark-price
  candles, not last trade price.
- **Frozen model artifacts.** HAR betas and intraday variance curves are
  generated once and consumed downstream.
- **Explicit lockbox split.** Holdout access is intentionally inconvenient.
- **Unit-tested research scripts.** The scripts used for the final empirical
  claims have focused tests with synthetic CSV fixtures.

## Suggested Figures For A Portfolio Version

The current README is text-first. For a GitHub portfolio presentation, these
figures would make it much stronger:

1. **Pipeline diagram:** raw Binance/Polymarket data -> joined minute dataset
   -> HAR volatility -> fair binary price -> signals -> sizing -> path replay.
2. **Intraday fakeout timing histogram:** when the day's maximum fakeout occurs,
   split by up-then-down and down-then-up.
3. **Reversal path examples:** 3 to 5 representative daily price paths around
   the strike `K`.
4. **Cover probability vs liquidation tradeoff:** leverage on the x-axis,
   hedge-cost cover and liquidation rates on the y-axis.
5. **Required beyond-K move distribution:** how far beyond `K` price must move
   to repay hedge cost at 25x, 50x, 75x, and 100x.
6. **HAR volatility calibration plot:** forecasted daily sigma bands against
   realized noon-to-noon BTC moves.

These plots are worth adding before publishing the project broadly. The most
important one is the cover-vs-liquidation frontier because it communicates the
core research conclusion in one picture.

## What This Project Demonstrates

This project demonstrates:

- Building a multi-venue crypto market dataset from raw exchange and prediction
  market data.
- Translating a prediction market binary into a digital-option fair probability.
- Using HAR-RV volatility forecasting and empirical intraday variance scaling.
- Designing entry signals from microstructure, funding, flow, and volatility
  stretch.
- Modeling leveraged liquidation as a path-dependent event rather than a
  terminal payoff.
- Running falsification-oriented research instead of overfitting toward a
  desired result.

The final answer is deliberately sober: the tested hedge-funded construction
does not produce a robust exploitable edge. The research infrastructure,
however, is reusable for other cross-market questions where binary prediction
markets, options-style pricing, and perpetual futures interact.
