# Reversal-Day Study Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a tested scanner that measures up-then-down and down-then-up reversal patterns across all generated daily market CSV files.

**Architecture:** Keep reversal classification in a pure module. Add a read-only script that loads each market CSV, reconstructs the starting price, classifies reversals at one or more thresholds, and prints timing distributions.

**Tech Stack:** Python standard library, `unittest`, existing generated CSV files.

---

## File Structure

- Create `src/hca_backtest/reversal_days.py`: pure data structures and reversal classifier.
- Create `tests/test_reversal_days.py`: unit tests for up-then-down, down-then-up, settled time, and non-reversal.
- Create `scripts/study_reversal_days.py`: CSV scanner and formatter.
- Create `tests/test_study_reversal_days.py`: script-level tests with temporary CSVs.

## Tasks

### Task 1: Reversal Classifier

**Files:**
- Create: `src/hca_backtest/reversal_days.py`
- Create: `tests/test_reversal_days.py`

- [ ] **Step 1: Write failing tests for reversal classification**
- [ ] **Step 2: Run `python3 -m unittest tests.test_reversal_days -v` and confirm failure**
- [ ] **Step 3: Implement classifier**
- [ ] **Step 4: Run tests and confirm pass**

### Task 2: Reversal Study Script

**Files:**
- Create: `scripts/study_reversal_days.py`
- Create: `tests/test_study_reversal_days.py`

- [ ] **Step 1: Write failing tests for CSV loading and summary counts**
- [ ] **Step 2: Run `python3 -m unittest tests.test_study_reversal_days -v` and confirm failure**
- [ ] **Step 3: Implement script**
- [ ] **Step 4: Run tests and confirm pass**

### Task 3: Real Data Scan

**Files:**
- No production changes expected.

- [ ] **Step 1: Run targeted tests**

```bash
python3 -m unittest tests.test_reversal_days tests.test_study_reversal_days -v
```

- [ ] **Step 2: Run real scan**

```bash
python3 scripts/study_reversal_days.py \
  data/processed-plain-har-intraday-curve/binance_polymarket/20260522Tmarket-files-z025-plain-har-intraday-curve-signals-leverage-fees \
  --thresholds 0.0015 0.002
```
