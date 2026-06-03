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
