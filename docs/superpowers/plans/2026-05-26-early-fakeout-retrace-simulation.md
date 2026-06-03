# Early Fakeout Retrace Simulation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a tested scanner for the early fakeout plus partial retrace entry rule.

**Architecture:** Add a pure module that finds a setup and entry trigger from per-minute bars. Add a read-only script that applies that entry rule to each market CSV and reuses `hedge_path.replay_to_strike` for target/liquidation outcomes.

**Tech Stack:** Python standard library, `unittest`, existing generated CSV files.

---

## File Structure

- Create `src/hca_backtest/retrace_entry.py`: pure setup and entry detection.
- Create `tests/test_retrace_entry.py`: unit tests for upward/downward fakeout entries.
- Create `scripts/simulate_retrace_entries.py`: CSV scanner and summary.
- Create `tests/test_simulate_retrace_entries.py`: script-level aggregation tests.

## Tasks

### Task 1: Retrace Entry Detection

**Files:**
- Create: `src/hca_backtest/retrace_entry.py`
- Create: `tests/test_retrace_entry.py`

- [ ] **Step 1: Write failing tests for upward and downward fakeout retrace entries**
- [ ] **Step 2: Run `python3 -m unittest tests.test_retrace_entry -v` and confirm failure**
- [ ] **Step 3: Implement entry detection**
- [ ] **Step 4: Run tests and confirm pass**

### Task 2: Simulation Script

**Files:**
- Create: `scripts/simulate_retrace_entries.py`
- Create: `tests/test_simulate_retrace_entries.py`

- [ ] **Step 1: Write failing tests for CSV loading and summary counts**
- [ ] **Step 2: Run `python3 -m unittest tests.test_simulate_retrace_entries -v` and confirm failure**
- [ ] **Step 3: Implement script**
- [ ] **Step 4: Run tests and confirm pass**

### Task 3: Real Data Scan

- [ ] **Step 1: Run focused tests**

```bash
python3 -m unittest tests.test_retrace_entry tests.test_simulate_retrace_entries -v
```

- [ ] **Step 2: Run real scan**

```bash
python3 scripts/simulate_retrace_entries.py \
  data/processed-plain-har-intraday-curve/binance_polymarket/20260522Tmarket-files-z025-plain-har-intraday-curve-signals-leverage-fees \
  --fakeout-threshold 0.0015 \
  --fakeout-window 300 \
  --retrace-fractions 0.25 0.5 0.75 \
  --leverages 25 50 75 100
```
