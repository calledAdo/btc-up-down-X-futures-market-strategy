import json
import unittest
from datetime import date
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts import fit_har_betas as script


def _closes(start: datetime, step_minutes: int, n: int) -> list:
    return [(start + timedelta(minutes=i * step_minutes), 100.0 + i) for i in range(n)]


class CountFiveMinGapsTest(unittest.TestCase):
    def test_regular_5min_grid_has_no_gaps(self):
        base = datetime(2025, 9, 1, tzinfo=timezone.utc)
        closes = _closes(base, step_minutes=5, n=10)
        self.assertEqual(script.count_5min_gaps(closes), 0)

    def test_15min_jump_is_one_gap(self):
        base = datetime(2025, 9, 1, tzinfo=timezone.utc)
        regular = _closes(base, step_minutes=5, n=3)
        jump = [(regular[-1][0] + timedelta(minutes=15), 200.0)]
        regular.extend(jump)
        self.assertEqual(script.count_5min_gaps(regular, tolerance_minutes=10), 1)

    def test_single_missing_boundary_is_caught_at_default(self):
        # A single skipped 5-min boundary makes the next spacing exactly
        # 10 minutes. With the new default tolerance of 5, that must trip.
        base = datetime(2025, 9, 1, tzinfo=timezone.utc)
        closes = _closes(base, step_minutes=5, n=3)
        closes.append((closes[-1][0] + timedelta(minutes=10), 200.0))
        self.assertEqual(script.count_5min_gaps(closes), 1)

    def test_regular_grid_passes_default_tolerance(self):
        # Exact 5-min spacing: delta_min == 5, NOT > 5, so no gaps flagged.
        base = datetime(2025, 9, 1, tzinfo=timezone.utc)
        closes = _closes(base, step_minutes=5, n=20)
        self.assertEqual(script.count_5min_gaps(closes), 0)

    def test_tolerance_controls_what_counts_as_gap(self):
        base = datetime(2025, 9, 1, tzinfo=timezone.utc)
        closes = _closes(base, step_minutes=20, n=4)
        # 20-min steps. tolerance=10 ⇒ every step is a gap (3 of them).
        self.assertEqual(script.count_5min_gaps(closes, tolerance_minutes=10), 3)
        # tolerance=60 ⇒ none are gaps.
        self.assertEqual(script.count_5min_gaps(closes, tolerance_minutes=60), 0)


class SelectSourceCsvsTest(unittest.TestCase):
    def test_ignores_months_after_beta_fit_end(self):
        with TemporaryDirectory() as tmp:
            futures = Path(tmp)
            before = futures / "BTCUSDT-1m-2025-03.csv"
            after = futures / "BTCUSDT-1m-2025-04.csv"
            before.write_text("", encoding="utf-8")
            after.write_text("", encoding="utf-8")

            paths = script.select_source_csvs(futures, date(2025, 3, 31))

            self.assertEqual(paths, [before])


class RefuseToOverwriteTest(unittest.TestCase):
    def _existing_payload(self) -> dict:
        return {"schema_version": 1, "model": "asymmetric_har_rv_v1", "fit_on": {},
                "betas": {}, "residual_rmse_variance_units": 0.0,
                "fit_at_utc": "2026-05-19T00:00:00+00:00", "notes": [], "source_files": []}

    def test_refuses_when_output_exists_without_force(self):
        with TemporaryDirectory() as tmp:
            # Put a CSV in the futures dir so the empty-dir guard does not
            # short-circuit before the overwrite guard runs.
            futures = Path(tmp) / "futures"
            futures.mkdir()
            (futures / "BTCUSDT-1m-2025-09.csv").write_text("dummy", encoding="utf-8")
            target = Path(tmp) / "har_betas.json"
            target.write_text(json.dumps(self._existing_payload()), encoding="utf-8")
            rc = script.main([
                "--futures-dir", str(futures),
                "--output", str(target),
                "--start", "2025-09-01", "--end", "2026-04-30",
            ])
            self.assertEqual(rc, 1)
            # The on-disk payload is untouched: the guard ran before any data
            # work, so no partial overwrite is even possible.
            self.assertEqual(json.loads(target.read_text())["schema_version"], 1)

    def test_force_allows_overwrite_but_still_validates_data_pipeline(self):
        # With --force the overwrite guard is bypassed; the subsequent empty-CSV
        # parse will then trigger a different failure mode (no usable rows).
        # The point is just to prove --force bypasses the overwrite check.
        with TemporaryDirectory() as tmp:
            futures = Path(tmp) / "futures"
            futures.mkdir()
            (futures / "BTCUSDT-1m-2025-09.csv").write_text("dummy", encoding="utf-8")
            target = Path(tmp) / "har_betas.json"
            target.write_text(json.dumps(self._existing_payload()), encoding="utf-8")
            with self.assertRaises(ValueError):
                # Hits fit_har()'s "need at least 24 days of RV history" because
                # the dummy CSV produces no parseable rows. That's the desired
                # signal that the guard was bypassed.
                script.main([
                    "--futures-dir", str(futures),
                    "--output", str(target),
                    "--start", "2025-09-01", "--end", "2026-04-30",
                    "--force",
                ])


if __name__ == "__main__":
    unittest.main()
