# Data

The full dataset is **~2.8 GB and is not committed to git** (see the repo
`.gitignore`). This file documents the layout and how to rebuild it from public
sources. Everything here is reproducible; nothing in the codebase depends on a
committed copy of the data (the test suite uses synthetic fixtures).

## Sources

| Venue | Series | Granularity |
|---|---|---|
| Binance BTCUSDT | spot OHLCV | 1-minute |
| Binance BTCUSDT | USD-M perpetual OHLCV | 1-minute |
| Binance BTCUSDT | mark price OHLCV (liquidation checks) | 1-minute |
| Binance BTCUSDT | funding history | 8-hour events |
| Polymarket | daily "Bitcoin Up or Down" market metadata | per market |
| Polymarket | UP / DOWN token price histories | intraday tape |

## Raw layout (`data/raw/`)

```text
data/raw/binance/spot/BTCUSDT-1m-YYYY-MM.csv
data/raw/binance/futures_um/BTCUSDT-1m-YYYY-MM.csv
data/raw/binance/mark_price/BTCUSDT-1m-YYYY-MM.csv
data/raw/binance/funding/BTCUSDT-funding-YYYY-MM-to-YYYY-MM.json
data/raw/polymarket/monthly/markets-YYYY-MM.json
data/raw/polymarket/prices/YYYY-MM/<market_id>-{up,down}.csv
```

## Processed datasets (`data/processed*/`)

Each processed build is one CSV per market-day (410 daily markets,
2025-03-16 → 2026-04-30), minute-aligned to the noon-ET → noon-ET Polymarket
window, with a `.meta.json` sidecar giving `K = start_reference_price`,
`open_time_utc`, and `close_time_utc`.

| Build | Used by |
|---|---|
| `processed-plain-har-intraday-curve/.../...-signals-leverage-fees/` | Hedge-funded reversal (Strategy 1) and the 60-min swing strategy (Strategy 3). Rich: full signal stack, leverage geometry, fees. |
| `processed/binance_polymarket/20260521T...plain-har-fair/` | Path-aware 7-signal portfolio (Strategy 2). Lean: OHLC + poly prices + HAR fair-value overlay. |

See [`../strategies/`](../strategies/) for the full strategy → dataset map.

## Rebuilding

```bash
# 1. Download raw Binance months (spot / futures / mark / funding)
python scripts/download_spot_month.py    --help
python scripts/download_futures_month.py  --help
python scripts/download_mark_price_month.py --help
python scripts/download_funding_month.py  --help

# 2. Convert Polymarket price histories to CSV
python scripts/convert_polymarket_prices_to_csv.py --help

# 3. Fit the frozen HAR-RV betas (pre-window fit, 2021-11-01 → 2025-03-31)
python scripts/fit_har_betas.py data/raw/binance/futures_um \
  data/processed-plain-har-intraday-curve/har_betas.json \
  --start 2021-11-01 --end 2025-03-31 --variant plain_har

# 4. Build the minute-aligned market files
hca-backtest build-market-files --help     # or: python hca_backtest.py build-market-files --help
```

`scripts/print_expanded_dataset_download_commands.py` prints the exact
month-by-month download commands for the full coverage window.

## Modeling: how the volatility and fair-value columns are built

The processed builds carry a HAR-RV volatility forecast and a digital-option
fair probability on top of the raw OHLC/poly columns. This section documents how
those columns are produced. (Not every strategy uses them for sizing — e.g. the
60-minute Pattern G strategy ignores the volatility forecast — but they are part
of the rich build and Strategy 1's signal stack depends on them.)

### Realized variance

Minute futures data are aggregated to 5-minute closes and log returns
`r_i = log(C_i / C_{i-1})`. Daily realized variance over the noon-to-noon window
is `RV_t = sum_i r_i^2`; downside semivariance is `RV^-_t = sum_i r_i^2 · 1{r_i < 0}`.
The infrastructure also computes realized quarticity, bipower variation, and
continuous/jump variance for model comparison.

### HAR-RV fit (frozen, pre-window)

The HAR-RV model is fit *before* the backtest window and frozen to disk so no
strategy tunes volatility on its own evaluation sample:

| Purpose | Window |
|---|---|
| HAR beta-fit | 2021-11-01 → 2025-03-31 |
| Fit rows | 1,220 |
| Source | Binance BTCUSDT 1-minute futures aggregated to 5-minute returns |

The plain HAR-RV model used in the main dataset:

```text
RV_t = beta_0
     + beta_d · RV_{t-1}
     + beta_w · mean(RV_{t-1} … RV_{t-5})
     + beta_m · mean(RV_{t-1} … RV_{t-22})
     + epsilon_t
```

Fitted coefficients (frozen in
`data/processed-plain-har-intraday-curve/har_betas.json`):

| Coefficient | Value |
|---|---:|
| `beta_0` | 0.0003149389 |
| `beta_d` | 0.4156530956 |
| `beta_w` | 0.1777804570 |
| `beta_m` | 0.0448873565 |
| Residual RMSE (variance units) | 0.0010408964 |

The code also supports `asymmetric_downside`, `split_semivariance`, `harq`, and
`har_j` variants for comparison; the main build uses `plain_har`.

### Final volatility band

The raw HAR forecast is converted to a conservative annualized volatility:

```text
sigma_final = sqrt(max(RV_forecast + z · RMSE_residual, 0)) · sqrt(365) · AI_multiplier
```

The main build used `z = 0.25` and an **empirical intraday variance curve**, which
estimates how much of the daily variance remains at each minute of the Polymarket
day instead of assuming variance decays uniformly with clock time.

### Binary fair probability

The Polymarket Up share is treated as a digital-option payoff, priced with the
Black–Scholes `d2` term (no SciPy — `math.erf`):

```text
d2 = [log(F / K) - 0.5 · sigma^2 · tau] / [sigma · sqrt(tau)]

FairUp   = N(d2)
FairDown = 1 - FairUp
```

where `F` is the futures price, `K` the Polymarket reference, `sigma` is
`sigma_final`, `tau` is time to resolution in years, and `N(·)` the standard
normal CDF. This becomes the relative-value signal consumed by Strategy 1:

```text
edge_up   = FairUp   - P_up
edge_down = FairDown - P_down
```
