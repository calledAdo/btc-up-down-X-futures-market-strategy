# Hedge-Funded Entry Analysis Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a tested hedge-funded futures entry analysis that computes required leverage, cover ratio, and cap acceptance from existing market CSV rows.

**Architecture:** Add a small pure math module for hedge-funded entry calculations. Add a read-only script that parses existing generated CSV rows, reconstructs strike, applies the math module, and prints cap summaries. Keep this separate from the existing simulator until the rule is validated.

**Tech Stack:** Python standard library, `unittest`, existing `src.hca_backtest` package layout.

---

## File Structure

- Create `src/hca_backtest/hedge_funded.py`: pure dataclass and functions for geometry, distance, required leverage, actual leverage, and cover ratio.
- Create `tests/test_hedge_funded.py`: unit tests for the pure math.
- Create `scripts/analyze_hedge_funded_entries.py`: reads generated CSV files and prints summaries.
- Create `tests/test_analyze_hedge_funded_entries.py`: tests script parsing and aggregation with temporary CSV files.

## Tasks

### Task 1: Hedge-Funded Math

**Files:**
- Create: `src/hca_backtest/hedge_funded.py`
- Create: `tests/test_hedge_funded.py`

- [ ] **Step 1: Write failing tests**

```python
import unittest

from src.hca_backtest.hedge_funded import (
    HedgeFundedEntry,
    distance_to_strike,
    evaluate_hedge_funded_entry,
    required_leverage_to_cover_hedge,
)


class HedgeFundedMathTest(unittest.TestCase):
    def test_required_leverage_cancels_share_count(self):
        self.assertAlmostEqual(
            required_leverage_to_cover_hedge(hedge_price=0.65, distance_to_strike=0.02),
            92.85714285714286,
        )

    def test_cover_ratio_reaches_one_at_required_leverage(self):
        result = evaluate_hedge_funded_entry(
            hedge_price=0.65,
            entry_price=102.0,
            strike_price=100.0,
            intended_direction="short",
            safety_markup=1.15,
            leverage_cap=110.0,
        )
        self.assertTrue(result.geometry_valid)
        self.assertAlmostEqual(result.distance_to_strike, 2.0 / 102.0)
        self.assertAlmostEqual(result.cover_ratio_at_required, 1.0)
        self.assertAlmostEqual(result.actual_leverage, result.required_leverage * 1.15)
        self.assertTrue(result.accepted_by_cap)

    def test_rejects_wrong_geometry(self):
        result = evaluate_hedge_funded_entry(
            hedge_price=0.65,
            entry_price=99.0,
            strike_price=100.0,
            intended_direction="short",
            safety_markup=1.15,
            leverage_cap=200.0,
        )
        self.assertFalse(result.geometry_valid)
        self.assertFalse(result.accepted_by_cap)

    def test_distance_requires_distinct_prices(self):
        with self.assertRaises(ValueError):
            distance_to_strike(entry_price=100.0, strike_price=100.0)
```

- [ ] **Step 2: Run tests to verify failure**

Run: `python3 -m unittest tests.test_hedge_funded -v`

Expected: FAIL with `ModuleNotFoundError` for `src.hca_backtest.hedge_funded`.

- [ ] **Step 3: Implement math module**

Implement `HedgeFundedEntry`, `distance_to_strike`, `required_leverage_to_cover_hedge`, and `evaluate_hedge_funded_entry`.

- [ ] **Step 4: Run tests to verify pass**

Run: `python3 -m unittest tests.test_hedge_funded -v`

Expected: PASS.

### Task 2: CSV Analysis Script

**Files:**
- Create: `scripts/analyze_hedge_funded_entries.py`
- Create: `tests/test_analyze_hedge_funded_entries.py`

- [ ] **Step 1: Write failing script tests**

Test temporary CSV parsing, strike reconstruction from `spot_close / (1 + displacement_pct)`, cap acceptance, and summary counts.

- [ ] **Step 2: Run tests to verify failure**

Run: `python3 -m unittest tests.test_analyze_hedge_funded_entries -v`

Expected: FAIL because script module does not exist.

- [ ] **Step 3: Implement script**

Implement `iter_csv_rows`, `entry_from_row`, `summarize_entries`, and CLI `main`.

- [ ] **Step 4: Run tests to verify pass**

Run: `python3 -m unittest tests.test_analyze_hedge_funded_entries -v`

Expected: PASS.

### Task 3: Dataset Verification

**Files:**
- No production changes expected.

- [ ] **Step 1: Run targeted tests**

Run: `python3 -m unittest tests.test_hedge_funded tests.test_analyze_hedge_funded_entries -v`

Expected: PASS.

- [ ] **Step 2: Run the real scanner**

Run:

```bash
python3 scripts/analyze_hedge_funded_entries.py \
  data/processed-plain-har-intraday-curve/binance_polymarket/20260522Tmarket-files-z025-plain-har-intraday-curve-signals-leverage-fees \
  --hedge-price-caps 0.5 0.65 0.7 0.8 \
  --leverage-caps 50 75 100 150 200 \
  --safety-markups 1.0 1.15 1.25 \
  --top 20
```

Expected: prints required leverage distributions, acceptance counts, and top accepted examples.
