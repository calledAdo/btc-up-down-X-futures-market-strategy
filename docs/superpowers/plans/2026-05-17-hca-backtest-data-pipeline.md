# HCA Backtest Data Pipeline Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the first usable slice of the HCA backtesting engine: historical data models, Binance data loading, Polymarket market/price normalization, and joined research snapshots.

**Architecture:** Keep the MVP data-first. Fetchers return typed records, normalizers convert external API shapes into internal rows, and a joiner creates one snapshot stream keyed by market and timestamp. The full path-dependent simulator comes after this dataset is correct.

**Tech Stack:** Python 3.12 standard library for the MVP, `unittest` for tests, CSV/JSON for raw fixtures, and optional Parquet support later when pandas/pyarrow are installed.

---

### Task 1: Core Time And Market Models

**Files:**
- Create: `src/hca_backtest/models.py`
- Create: `src/hca_backtest/time_utils.py`
- Test: `tests/test_time_utils.py`

- [ ] Write tests for ET/WAT/UTC conversion and daily market windows.
- [ ] Implement timezone-aware conversion using `zoneinfo.ZoneInfo("America/New_York")`.
- [ ] Verify May noon ET converts to 16:00 UTC / 17:00 WAT.
- [ ] Verify January noon ET converts to 17:00 UTC / 18:00 WAT.

### Task 2: Binance Kline And Funding Normalization

**Files:**
- Create: `src/hca_backtest/binance.py`
- Test: `tests/test_binance.py`

- [ ] Write tests for parsing Binance kline CSV rows into typed candle records.
- [ ] Write tests for joining nearest funding rate at or before a snapshot timestamp.
- [ ] Implement CSV row parser, monthly archive URL builder, and funding lookup.

### Task 3: Polymarket Normalization

**Files:**
- Create: `src/hca_backtest/polymarket.py`
- Test: `tests/test_polymarket.py`

- [ ] Write tests for identifying BTC daily Up/Down markets from Gamma-style metadata.
- [ ] Write tests for extracting Up and Down token IDs.
- [ ] Write tests for parsing CLOB price history points into timestamped mid prices.
- [ ] Implement metadata and price normalizers.

### Task 4: Volatility And Digital Price Baseline

**Files:**
- Create: `src/hca_backtest/volatility.py`
- Create: `src/hca_backtest/pricing.py`
- Test: `tests/test_pricing.py`

- [ ] Write tests for EWMA volatility on simple price paths.
- [ ] Write tests for binary fair price behavior: if forward equals strike with tiny drift, Up is near 50%.
- [ ] Implement EWMA annualized volatility and `N(d2)` fair probability.

### Task 5: Joined Snapshot Builder

**Files:**
- Create: `src/hca_backtest/joiner.py`
- Test: `tests/test_joiner.py`

- [ ] Write tests that join one synthetic market, spot candles, futures candles, funding, and Polymarket prices.
- [ ] Implement joined rows with the agreed schema: market metadata, spot/futures prices, basis, Polymarket mids, funding, sigma, and displacement.
- [ ] Export joined snapshots to CSV for the MVP.

### Task 6: CLI Entry Point

**Files:**
- Create: `src/hca_backtest/cli.py`
- Create: `hca_backtest.py`
- Test: `tests/test_cli.py`

- [ ] Write a smoke test for the CLI help command.
- [ ] Implement `python hca_backtest.py build-snapshots --help`.
- [ ] Document where raw Binance and Polymarket files should be placed.

### Deferred Until Data Pipeline Is Verified

- Full path-dependent simulator with MAE/MFE/liquidation tracking.
- Polymarket L2 depth recorder.
- Monte Carlo stress harness.
- Parameter sweeps and validation/holdout evaluation.
