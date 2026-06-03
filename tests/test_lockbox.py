import json
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from src.hca_backtest.lockbox import (
    HOLDOUT_UNLOCK_TOKEN,
    V41_BETA_FIT_END,
    V41_BETA_FIT_START,
    V41_EXCLUDED_SANITY_END,
    V41_EXCLUDED_SANITY_START,
    V41_SPLIT,
    HoldoutAlreadyOpenedError,
    InvalidUnlockTokenError,
    compute_split,
    open_holdout_once,
)


class ComputeSplitTest(unittest.TestCase):
    def test_60_20_20_split_on_100_day_window(self):
        split = compute_split(date(2025, 1, 1), date(2025, 4, 10))  # 100 days
        self.assertEqual(split.research_end, date(2025, 3, 1))   # day 60
        self.assertEqual(split.validation_end, date(2025, 3, 21))  # day 80
        self.assertEqual(split.holdout_end, date(2025, 4, 10))

    def test_label_assigns_each_day_to_correct_split(self):
        split = compute_split(date(2025, 1, 1), date(2025, 4, 10))
        self.assertEqual(split.label(date(2025, 1, 1)), "research")
        self.assertEqual(split.label(date(2025, 3, 1)), "research")
        self.assertEqual(split.label(date(2025, 3, 2)), "validation")
        self.assertEqual(split.label(date(2025, 3, 21)), "validation")
        self.assertEqual(split.label(date(2025, 3, 22)), "holdout")
        self.assertEqual(split.label(date(2025, 4, 10)), "holdout")

    def test_label_rejects_dates_outside_split(self):
        split = compute_split(date(2025, 1, 1), date(2025, 4, 10))
        with self.assertRaises(ValueError):
            split.label(date(2024, 12, 31))
        with self.assertRaises(ValueError):
            split.label(date(2025, 4, 11))

    def test_rejects_degenerate_window(self):
        with self.assertRaises(ValueError):
            compute_split(date(2025, 1, 1), date(2025, 1, 3))
        with self.assertRaises(ValueError):
            compute_split(date(2025, 1, 10), date(2025, 1, 1))

    def test_full_backtest_window_split(self):
        # The actual current data window: 2025-09-01 through 2026-04-30 (242 days).
        split = compute_split(date(2025, 9, 1), date(2026, 4, 30))
        research_days = (split.research_end - split.start).days + 1
        validation_days = (split.validation_end - split.research_end).days
        holdout_days = (split.holdout_end - split.validation_end).days
        self.assertEqual(research_days + validation_days + holdout_days, 242)
        self.assertEqual(research_days, 145)
        self.assertEqual(validation_days, 48)
        self.assertEqual(holdout_days, 49)


class V41CalendarTest(unittest.TestCase):
    def test_v41_calendar_matches_analyst_prescribed_dates(self):
        self.assertEqual(V41_BETA_FIT_START, date(2021, 11, 1))
        self.assertEqual(V41_BETA_FIT_END, date(2025, 3, 31))
        self.assertEqual(V41_SPLIT.start, date(2025, 4, 1))
        self.assertEqual(V41_SPLIT.research_end, date(2025, 11, 30))
        self.assertEqual(V41_SPLIT.validation_end, date(2026, 2, 21))
        self.assertEqual(V41_SPLIT.holdout_end, date(2026, 4, 30))
        self.assertEqual(V41_EXCLUDED_SANITY_START, date(2025, 3, 16))
        self.assertEqual(V41_EXCLUDED_SANITY_END, date(2025, 3, 30))

    def test_v41_labels_fixed_calendar_boundaries(self):
        self.assertEqual(V41_SPLIT.label(date(2025, 11, 30)), "research")
        self.assertEqual(V41_SPLIT.label(date(2025, 12, 1)), "validation")
        self.assertEqual(V41_SPLIT.label(date(2026, 2, 21)), "validation")
        self.assertEqual(V41_SPLIT.label(date(2026, 2, 22)), "holdout")


class HoldoutLockboxTest(unittest.TestCase):
    def test_first_open_writes_receipt_and_returns_metadata(self):
        with TemporaryDirectory() as tmp:
            receipt_path = Path(tmp) / "holdout_receipt.json"
            receipt = open_holdout_once(
                receipt_path,
                HOLDOUT_UNLOCK_TOKEN,
                operator="destiny",
                reason="final evaluation",
            )
            self.assertEqual(receipt["operator"], "destiny")
            self.assertEqual(receipt["reason"], "final evaluation")
            self.assertTrue(receipt_path.exists())
            on_disk = json.loads(receipt_path.read_text(encoding="utf-8"))
            self.assertEqual(on_disk["operator"], "destiny")

    def test_second_open_raises_already_opened(self):
        with TemporaryDirectory() as tmp:
            receipt_path = Path(tmp) / "holdout_receipt.json"
            open_holdout_once(
                receipt_path, HOLDOUT_UNLOCK_TOKEN,
                operator="destiny", reason="first",
            )
            with self.assertRaises(HoldoutAlreadyOpenedError):
                open_holdout_once(
                    receipt_path, HOLDOUT_UNLOCK_TOKEN,
                    operator="destiny", reason="second",
                )

    def test_wrong_token_raises_and_does_not_write_receipt(self):
        with TemporaryDirectory() as tmp:
            receipt_path = Path(tmp) / "holdout_receipt.json"
            with self.assertRaises(InvalidUnlockTokenError):
                open_holdout_once(
                    receipt_path, "WRONG_TOKEN",
                    operator="destiny", reason="oops",
                )
            self.assertFalse(receipt_path.exists())


if __name__ == "__main__":
    unittest.main()
