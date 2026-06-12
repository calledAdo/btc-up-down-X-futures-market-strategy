# BTC Up/Down Cross-Market Quant Research

Research-grade backtest infrastructure for testing whether Polymarket daily
Bitcoin "Up or Down" binaries can be combined with Binance BTCUSDT perpetual
futures to form hedged, path-aware strategies.

The project is written as a quant research program in code form: data ingestion,
feature engineering, volatility modeling, signal generation, sizing,
liquidation-aware path replay, and falsification-oriented diagnostics, all in
reproducible Python modules with unit tests. It does not claim "free alpha
found." It tests several distinct constructions on the same market universe and
reports each verdict honestly — including a rejected one.

## Strategy tracks

Three distinct strategy tracks were tested on the same universe — 410 daily
markets, 2025-03-16 → 2026-04-30, noon-ET → noon-ET window. They share the raw
inputs and the dataset-build pipeline but differ in signal family, exit
discipline, dataset, and outcome. **Each [`strategies/`](strategies/) subfolder
is self-contained**: it explains the idea, states the verdict, documents which
dataset it uses and how to rebuild it, and gives step-by-step reproduction.

| # | Strategy | Signal family | Hedge exit | Verdict |
|---|---|---|---|---|
| [1](strategies/s1_hedge_funded_reversal/) | **Self-funding hedge-funded reversal** | fair-value mispricing + intraday confirmation | hold to resolution | ❌ Rejected |
| [2](strategies/s2_path_aware_portfolio/) | **Path-aware 7-signal portfolio** | fixed-time displacement buckets (S1–S8) | **closed at futures-stop minute** | ✅ Positive |
| [3](strategies/s3_swing_reversal_pattern_g/) | **Pattern G★ — 60-min swing reversal** | 3-candle swing + RSI(14) | hold to resolution | 🧪 Research candidate |

See [`strategies/README.md`](strategies/README.md) for the cross-strategy index
and the strategy → dataset map.

## Market and instrument definition

The target market is Polymarket's daily **Bitcoin Up or Down** binary. Each daily
contract resolves on whether BTC finishes above or below the market's opening
reference price. The daily window is noon New York time to noon New York time;
the code normalizes this to UTC in `src/hca_backtest/time_utils.py` (noon ET is
16:00 UTC in DST months, otherwise 17:00 UTC).

Let:

- `K` = Polymarket opening reference price, observed at the daily market open.
- `S_t` = Binance BTCUSDT spot price at minute `t`.
- `F_t` = Binance BTCUSDT perpetual/futures price at minute `t`.
- `M_t` = Binance mark price used for liquidation checks.
- `P_up(t)`, `P_down(t)` = Polymarket Up/Down share prices at minute `t`.
- `T` = time remaining to the Polymarket daily resolution.

The central displacement feature, shared by every strategy, is:

```text
displacement_t = (S_t - K) / K
```

If `displacement_t > 0` the market is above the opening strike (a reversal trade
shorts futures and hedges with the **Up** share). If `displacement_t < 0` it is
below the strike (long futures, hedge with the **Down** share). The hedge is
always the side that pays if the futures mean-reversion is wrong at settlement.

## Repository layout

```text
.
├── hca_backtest.py                    # CLI entry point (also exposed as `hca-backtest`)
├── src/hca_backtest/                  # Shared engine: data parsing, HAR vol, pricing,
│                                      #   signals, sizing, risk envelope, path simulator, lockbox
├── scripts/                           # Shared data + volatility pipeline
│   ├── fit_har_betas.py               #   freeze HAR-RV betas
│   ├── fit_intraday_variance_curve.py #   empirical intraday variance curve
│   ├── study_reversal_days.py         #   fakeout/reversal day classification
│   └── download_*.py / convert_*.py   #   Binance/Polymarket downloaders + converters
├── strategies/                        # One self-contained folder per strategy
│   ├── README.md                      #   cross-strategy index + dataset map
│   ├── s1_hedge_funded_reversal/      #   scripts/ + tests/ + README (full write-up + results)
│   ├── s2_path_aware_portfolio/       #   scripts/ + tests/ + README (full write-up + results)
│   └── s3_swing_reversal_pattern_g/   #   scripts/ + tests/ + README (full write-up + results)
├── tests/                             # Shared engine unit tests
├── docs/                              # Supporting notes (e.g. polymarket price fidelity)
└── data/                              # Raw inputs + generated datasets (see data/README.md)
```

The `src/hca_backtest/` module list above is summarized; browse the folder for
the full set. Strategy-specific drivers live under each strategy's `scripts/`.

## Data

The full dataset is **~2.8 GB and is not committed to git**. Everything is
reproducible from public Binance/Polymarket sources, and nothing in the codebase
depends on a committed copy (tests use synthetic fixtures).
**See [`data/README.md`](data/README.md)** for sources, raw/processed layout, the
volatility/fair-value modeling math, and the rebuild commands.

| Build | Used by | Contents |
|---|---|---|
| `processed-plain-har-intraday-curve/…/…-signals-leverage-fees/` | Strategy 1 & 3 | rich: full signal stack + leverage geometry + fees |
| `processed/binance_polymarket/20260521T…-plain-har-fair/` | Strategy 2 | lean: OHLC + poly prices + HAR fair-value overlay |

Headline coverage: **410 daily markets**, **590,400 minute rows**, market-date
coverage 2025-03-16 → 2026-04-30. March 2025 starts on the 16th because earlier
public Polymarket price history was not consistently available; this is
documented in [`docs/data/polymarket_price_fidelity.md`](docs/data/polymarket_price_fidelity.md).

## Research / validation / holdout discipline

The project uses an explicit split discipline so strategies are not tuned on the
sample being reported. The split is encoded in `src/hca_backtest/lockbox.py`:

| Split | Date range |
|---|---|
| Research | 2025-04-01 → 2025-11-30 |
| Validation | 2025-12-01 → 2026-02-21 |
| Holdout | 2026-02-22 → 2026-04-30 |

The holdout is protected by a single-use lockbox: the code requires an explicit
unlock token and writes a receipt on first access. The goal is to prevent the
common quant failure mode of repeatedly modifying a strategy after seeing
out-of-sample results.

The HAR-RV volatility model is fit *before* this window (2021-11-01 → 2025-03-31)
and frozen to disk; see [`data/README.md`](data/README.md) for the fit and the
fitted coefficients.

## Shared infrastructure

All three strategies sit on the same pipeline:

- **Volatility:** frozen HAR-RV betas (`scripts/fit_har_betas.py`) + empirical
  intraday variance curve (`src/hca_backtest/intraday_curve.py`).
- **Fair pricing:** digital-option fair probability via Black–Scholes `d2`
  (`src/hca_backtest/pricing.py`, no SciPy — `math.erf`).
- **Path replay:** mark-price liquidation checks, adverse-event-first intrabar
  ordering (`src/hca_backtest/simulator.py`).
- **Split discipline:** research / validation / holdout lockbox
  (`src/hca_backtest/lockbox.py`).

How each strategy *uses* this pipeline differs (e.g. the 60-min Pattern G strategy
does not size off the volatility forecast at all), so the modeling math lives in
[`data/README.md`](data/README.md) and the per-strategy usage lives in each
strategy README.

## Reproducibility

```bash
# Set up the environment once (from the repo root)
make setup && source .venv/bin/activate

# Run the full test suite (shared engine + all three strategies)
python3 -m unittest discover -v
```

At the time of writing the suites contained **307 passing tests** (284 shared
engine + 11 / 3 / 9 for strategies 1 / 2 / 3).

To rebuild the datasets, see [`data/README.md`](data/README.md). To reproduce a
specific strategy's results, follow the step-by-step section in that strategy's
README under [`strategies/`](strategies/).

## Engineering notes

Several design choices were intentional and repo-wide:

- **No SciPy dependency for the core probability model.** The standard normal CDF
  uses `math.erf`, keeping the research code portable.
- **Adverse-first path replay.** If a 1-minute bar touches both a favorable target
  and a liquidation/stop threshold, the adverse event wins — avoiding optimistic
  intrabar ordering.
- **Mark-price liquidation checks.** Liquidation uses Binance mark-price candles,
  not last trade price.
- **Frozen model artifacts.** HAR betas and intraday variance curves are generated
  once and consumed downstream.
- **Explicit lockbox split.** Holdout access is intentionally inconvenient.
- **Unit-tested research scripts.** The scripts behind the empirical claims have
  focused tests with synthetic CSV fixtures.

## What this project demonstrates

- Building a multi-venue crypto market dataset from raw exchange and prediction
  market data.
- Translating a prediction-market binary into a digital-option fair probability.
- Using HAR-RV volatility forecasting with empirical intraday variance scaling.
- Designing entry signals from microstructure, funding, flow, and volatility
  stretch.
- Modeling leveraged liquidation as a path-dependent event rather than a terminal
  payoff.
- Running falsification-oriented research: one construction was tested and
  rejected (Strategy 1), one is a positive bounded-loss edge (Strategy 2), and one
  is a promising research candidate (Strategy 3). The infrastructure is reusable
  for other cross-market questions where binary prediction markets, options-style
  pricing, and perpetual futures interact.
```
