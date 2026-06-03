# Hedge-Funded Path Check Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a path-check scanner that measures whether accepted hedge-funded entries hit the strike before liquidation.

**Architecture:** Keep the path outcome math in a pure module. Add a read-only script that groups generated market CSV rows by file, applies the existing hedge-funded entry rule, then replays subsequent rows to classify outcomes.

**Tech Stack:** Python standard library, `unittest`, existing CSV artifacts.

---

## File Structure

- Create `src/hca_backtest/hedge_path.py`: pure path outcome model.
- Create `tests/test_hedge_path.py`: unit tests for target/liquidation ordering.
- Create `scripts/path_check_hedge_funded_entries.py`: CSV path-check scanner.
- Create `tests/test_path_check_hedge_funded_entries.py`: aggregation tests with temporary CSVs.

## Tasks

### Task 1: Path Outcome Math

**Files:**
- Create: `src/hca_backtest/hedge_path.py`
- Create: `tests/test_hedge_path.py`

- [ ] **Step 1: Write failing tests for short/long target and liquidation**
- [ ] **Step 2: Run `python3 -m unittest tests.test_hedge_path -v` and confirm failure**
- [ ] **Step 3: Implement minimal path outcome functions**
- [ ] **Step 4: Run the test and confirm pass**

### Task 2: CSV Path Scanner

**Files:**
- Create: `scripts/path_check_hedge_funded_entries.py`
- Create: `tests/test_path_check_hedge_funded_entries.py`

- [ ] **Step 1: Write failing tests for per-file replay and bucket summary**
- [ ] **Step 2: Run `python3 -m unittest tests.test_path_check_hedge_funded_entries -v` and confirm failure**
- [ ] **Step 3: Implement the script**
- [ ] **Step 4: Run the test and confirm pass**

### Task 3: Real Data Verification

**Files:**
- No production changes expected.

- [ ] **Step 1: Run targeted tests**

Run:

```bash
python3 -m unittest tests.test_hedge_path tests.test_path_check_hedge_funded_entries -v
```

- [ ] **Step 2: Run real path-check scan**

Run:

```bash
python3 scripts/path_check_hedge_funded_entries.py \
  data/processed-plain-har-intraday-curve/binance_polymarket/20260522Tmarket-files-z025-plain-har-intraday-curve-signals-leverage-fees \
  --hedge-price-caps 0.65 0.70 0.80 \
  --leverage-caps 100 150 200 \
  --safety-markups 1.0 1.15 1.25
```
