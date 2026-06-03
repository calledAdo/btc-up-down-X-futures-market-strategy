# Hedged Pattern Mining Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a reproducible miner for BTC futures patterns hedged by Polymarket daily Up/Down binaries.

**Architecture:** Add one self-contained script under `scripts/` with pure helpers for loading market files, aggregating candles, detecting 3-candle swing patterns, replaying futures outcomes, valuing the Polymarket hedge, and ranking parameter variants. Add focused unit tests that verify the core mechanics before running the full dataset.

**Tech Stack:** Python standard library, existing CSV market files, `unittest`.

---

### Task 1: Core Mechanics Tests

**Files:**
- Create: `tests/test_mine_hedged_patterns.py`
- Create: `scripts/mine_hedged_patterns.py`

- [ ] Write tests for candle aggregation, short/long signal detection, adverse-first path replay, hedge accounting, and split labeling.
- [ ] Run `python3 -m unittest tests.test_mine_hedged_patterns -v` and verify the tests fail because the script does not exist yet.

### Task 2: Core Implementation

**Files:**
- Modify: `scripts/mine_hedged_patterns.py`

- [ ] Implement dataclasses for market rows, aggregate candles, pattern variants, trades, and split stats.
- [ ] Implement CSV loading with resolution-date filtering from market metadata.
- [ ] Implement timeframe aggregation from one-minute market rows.
- [ ] Implement RSI, 3-candle swing-reversal detection, stop/target replay, and hedge valuation.
- [ ] Run `python3 -m unittest tests.test_mine_hedged_patterns -v` and verify the tests pass.

### Task 3: Mining And Reporting

**Files:**
- Modify: `scripts/mine_hedged_patterns.py`

- [ ] Add CLI arguments for data root, date range, output directory, timeframes, R multiples, body ratios, RSI thresholds, hedge caps, Source1 edge filters, displacement filters, and top pattern count.
- [ ] Enumerate pattern variants and evaluate split performance.
- [ ] Write `pattern_summary.csv` and `top_trades.csv`.
- [ ] Print a concise top-pattern report.
- [ ] Run `python3 scripts/mine_hedged_patterns.py <dataset> --start-date 2025-04-01 --end-date 2026-04-30 --output-dir data/processed-plain-har-intraday-curve/hedged_pattern_mining/20260527Tapr2025-apr2026 --top-patterns 20`.

### Task 4: Verification

**Files:**
- Existing test suite and generated output files.

- [ ] Run `python3 -m unittest tests.test_mine_hedged_patterns -v`.
- [ ] Run a focused existing script test such as `python3 -m unittest tests.test_simulate_retrace_entries tests.test_study_reversal_days -v`.
- [ ] Inspect the generated summary CSV and report the best patterns with research, validation, and holdout statistics.
