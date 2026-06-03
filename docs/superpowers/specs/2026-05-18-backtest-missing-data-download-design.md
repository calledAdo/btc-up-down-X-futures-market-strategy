# Backtest Missing Data Download Design

## Goal

Create a focused downloader for the raw data still missing from the HCA v4 backtest over the existing Polymarket window: September 2025 through April 2026.

## Current Data

The workspace already contains Binance spot 1-minute klines and Binance USD-M futures 1-minute klines from August 2025 through April 2026. It also contains monthly Polymarket BTC daily Up/Down metadata and Up/Down price histories from September 2025 through April 2026.

The current funding file is not sufficient for this backtest window. It contains only a recent API slice, so the new downloader must fetch historical funding for September 2025 through April 2026.

## Missing Data

The v4 specification requires these additional raw inputs:

- Binance USD-M mark-price 1-minute klines for liquidation checks.
- Binance funding rates covering the full existing backtest window.

Aggregate trades were removed from scope after testing showed BTCUSDT monthly files are too large for the current research workflow. Signal C will be deferred or replaced by a lighter derived input later.

## Architecture

Add a dedicated script, `scripts/download_backtest_missing_data.py`, rather than expanding the one-month sample downloader. The script will orchestrate downloads across the existing monthly Polymarket window and write files into deterministic locations under `data/raw/binance`.

Extend `src/hca_backtest/binance.py` and `src/hca_backtest/downloader.py` with small reusable helpers for Binance archive URL construction, ZIP extraction, and funding-range pagination. Keep the same standard-library style used by the existing downloader.

## File Layout

The downloader writes:

```text
data/raw/binance/mark_price/BTCUSDT-1m-YYYY-MM.csv
data/raw/binance/funding/BTCUSDT-funding-2025-09-to-2026-04.json
```

Existing spot, futures, and Polymarket files are not rewritten.

## Month Selection

By default the script infers months from `data/raw/polymarket/monthly/markets-YYYY-MM.json`. With the current data this resolves to September 2025 through April 2026.

The script also accepts explicit `--start-month YYYY-MM` and `--end-month YYYY-MM` arguments for reproducible reruns.

## Download Behavior

For each month, the script downloads:

- Mark-price klines from Binance public data archives.

For funding, the script calls Binance funding history with `startTime`, `endTime`, and pagination until the requested window is complete. The JSON output is sorted by funding time and de-duplicated.

Files are skipped when present unless `--force` is passed. Download failures report the exact URL and continue to the next independent file, then exit non-zero if any required file failed.

## Validation

After download, the script prints:

- Months discovered.
- Files downloaded.
- Files skipped.
- Files failed.
- Funding rows written and first/last funding timestamps.

The implementation will add unit tests for URL builders, month inference, funding pagination, skip behavior, and script orchestration with fake HTTP clients.

## Explicit Non-Goals

This script does not download the one-year HAR runway. The user explicitly chose the existing-window scope.

This script does not implement mark-price parsing, Source 2, liquidation checks, or the path-dependent simulator. It only completes raw-data acquisition for the current backtest window.
