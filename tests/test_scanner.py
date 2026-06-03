import unittest
from datetime import datetime, timedelta, timezone
from math import isclose
from pathlib import Path
from tempfile import TemporaryDirectory

from src.hca_backtest.models import Candle, FundingRate, JoinedSnapshot
from src.hca_backtest.scanner import scan_entry_candidates, write_entry_candidates_csv


def snapshot(
    timestamp: datetime,
    displacement_pct: float,
    up_mid: float | None = 0.10,
    down_mid: float | None = 0.60,
) -> JoinedSnapshot:
    return JoinedSnapshot(
        market_id="m1",
        market_slug="bitcoin-up-or-down",
        open_time_utc=timestamp - timedelta(hours=1),
        close_time_utc=timestamp + timedelta(hours=23),
        k_spot=100.0,
        resolution_price_spot=101.0,
        resolution=None,
        timestamp_utc=timestamp,
        t_remaining_hours=23.0,
        btc_spot=98.0 if displacement_pct < 0 else 102.0,
        btc_futures=98.2 if displacement_pct < 0 else 102.2,
        basis_bps=20.0,
        poly_up_mid=up_mid,
        poly_down_mid=down_mid,
        poly_sum=(up_mid + down_mid) if up_mid is not None and down_mid is not None else None,
        funding_rate=0.0001,
        sigma_har=0.50,
        displacement_pct=displacement_pct,
    )


def futures_candle(timestamp: datetime, volume: float, taker_buy_volume: float) -> Candle:
    return Candle(
        open_time=timestamp,
        open=100.0,
        high=101.0,
        low=99.0,
        close=100.5,
        volume=volume,
        close_time=timestamp + timedelta(minutes=1) - timedelta(milliseconds=1),
        taker_buy_volume=taker_buy_volume,
    )


class ScannerTest(unittest.TestCase):
    def test_scan_entry_candidates_emits_long_reversal_candidate_when_gates_pass(self):
        ts = datetime(2025, 9, 1, 12, 20, tzinfo=timezone.utc)
        rows = [snapshot(ts, displacement_pct=-0.02)]
        futures = [
            futures_candle(ts - timedelta(minutes=minute), 100.0, 30.0)
            for minute in range(79, -1, -1)
        ]
        funding = [FundingRate(ts - timedelta(hours=8 * i), 0.0001 + i * 0.00001) for i in range(30, -1, -1)]

        candidates = scan_entry_candidates(
            rows,
            futures,
            funding_rates=funding,
            source1_edge_threshold=0.10,
            excursion_threshold_pct=0.01,
            signal_c_window=20,
        )

        self.assertEqual(len(candidates), 1)
        candidate = candidates[0]
        self.assertEqual(candidate.intended_direction, "long")
        # Long futures hedge with "Down" (spec §2.2). The candidate's
        # polymarket_side now reflects the *insurance* side, not the
        # N(d2) denominator side as in the pre-fix code.
        self.assertEqual(candidate.polymarket_side, "down")
        self.assertTrue(isclose(candidate.sig_c, -0.4))
        self.assertGreater(candidate.source1_edge, 0.10)
        self.assertGreater(candidate.source2_score, 0.0)

    def test_entry_candidate_has_no_placeholder_ev_field(self):
        ts = datetime(2025, 9, 1, 12, 20, tzinfo=timezone.utc)
        rows = [snapshot(ts, displacement_pct=-0.02)]
        futures = [
            futures_candle(ts - timedelta(minutes=minute), 100.0, 30.0)
            for minute in range(79, -1, -1)
        ]
        funding = [FundingRate(ts - timedelta(hours=8 * i), 0.0001 + i * 0.00001) for i in range(30, -1, -1)]

        candidates = scan_entry_candidates(
            rows,
            futures,
            funding_rates=funding,
            source1_edge_threshold=0.10,
            excursion_threshold_pct=0.01,
            signal_c_window=20,
        )

        self.assertEqual(len(candidates), 1)
        self.assertFalse(hasattr(candidates[0], "expected_value"))

    def test_scan_entry_candidates_emits_short_reversal_candidate_when_price_displaced_up(self):
        ts = datetime(2025, 9, 1, 12, 20, tzinfo=timezone.utc)
        rows = [snapshot(ts, displacement_pct=0.02, up_mid=0.65, down_mid=0.05)]
        futures = [
            futures_candle(ts - timedelta(minutes=minute), 100.0, 70.0)
            for minute in range(79, -1, -1)
        ]
        funding = [FundingRate(ts - timedelta(hours=8 * i), -0.0001 - i * 0.00001) for i in range(30, -1, -1)]

        candidates = scan_entry_candidates(
            rows,
            futures,
            funding_rates=funding,
            source1_edge_threshold=0.10,
            excursion_threshold_pct=0.01,
            signal_c_window=20,
        )

        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0].intended_direction, "short")
        # Short futures hedge with "Up" (spec §2.2).
        self.assertEqual(candidates[0].polymarket_side, "up")
        self.assertTrue(isclose(candidates[0].sig_c, -0.4))

    def test_scan_entry_candidates_skips_rows_without_enough_signal_c_history(self):
        ts = datetime(2025, 9, 1, 12, 20, tzinfo=timezone.utc)
        rows = [snapshot(ts, displacement_pct=-0.02)]
        futures = [futures_candle(ts, 100.0, 70.0)]
        funding = [FundingRate(ts - timedelta(hours=8 * i), 0.0001 + i * 0.00001) for i in range(30, -1, -1)]

        candidates = scan_entry_candidates(
            rows,
            futures,
            funding_rates=funding,
            source1_edge_threshold=0.10,
            excursion_threshold_pct=0.01,
            signal_c_window=20,
        )

        self.assertEqual(candidates, [])

    def test_scan_entry_candidates_skips_when_signal_c_history_has_gap(self):
        ts = datetime(2025, 9, 1, 12, 20, tzinfo=timezone.utc)
        rows = [snapshot(ts, displacement_pct=-0.02)]
        futures = [
            futures_candle(ts - timedelta(minutes=2), 100.0, 70.0),
            futures_candle(ts, 100.0, 70.0),
        ]
        funding = [FundingRate(ts - timedelta(hours=8 * i), 0.0001 + i * 0.00001) for i in range(30, -1, -1)]

        candidates = scan_entry_candidates(
            rows,
            futures,
            funding_rates=funding,
            source1_edge_threshold=0.10,
            excursion_threshold_pct=0.01,
            signal_c_window=2,
        )

        self.assertEqual(candidates, [])

    def test_scan_entry_candidates_skips_when_confirmation_gate_fails(self):
        ts = datetime(2025, 9, 1, 12, 20, tzinfo=timezone.utc)
        rows = [snapshot(ts, displacement_pct=-0.02)]
        futures = [futures_candle(ts - timedelta(minutes=minute), 100.0, 50.0) for minute in range(79, -1, -1)]
        funding = [FundingRate(ts - timedelta(hours=8 * i), 0.0001) for i in range(30, -1, -1)]

        candidates = scan_entry_candidates(
            rows,
            futures,
            funding_rates=funding,
            source1_edge_threshold=0.10,
            excursion_threshold_pct=0.01,
            signal_c_window=20,
        )

        self.assertEqual(candidates, [])

    def test_write_entry_candidates_csv_writes_header_and_rows(self):
        ts = datetime(2025, 9, 1, 12, 20, tzinfo=timezone.utc)
        rows = [snapshot(ts, displacement_pct=-0.02)]
        futures = [
            futures_candle(ts - timedelta(minutes=minute), 100.0, 30.0)
            for minute in range(79, -1, -1)
        ]
        funding = [FundingRate(ts - timedelta(hours=8 * i), 0.0001 + i * 0.00001) for i in range(30, -1, -1)]
        candidates = scan_entry_candidates(
            rows,
            futures,
            funding_rates=funding,
            source1_edge_threshold=0.10,
            excursion_threshold_pct=0.01,
            signal_c_window=20,
        )

        with TemporaryDirectory() as tmp:
            output = Path(tmp) / "entry_candidates.csv"
            write_entry_candidates_csv(output, candidates)

            text = output.read_text(encoding="utf-8")
            self.assertIn("market_id,market_slug,timestamp_utc", text)
            self.assertIn("m1,bitcoin-up-or-down", text)


class ScannerHedgeSideRegressionTest(unittest.TestCase):
    """Regression for the hedge-side inversion bug: the candidate's
    ``hedge_market_price`` and ``source1_edge`` must reference the *insurance*
    side (opposite of futures direction), not the directional side."""

    def test_long_candidate_uses_down_mid_for_hedge_and_edge(self):
        ts = datetime(2025, 9, 1, 12, 20, tzinfo=timezone.utc)
        rows = [snapshot(ts, displacement_pct=-0.02, up_mid=0.10, down_mid=0.60)]
        futures = [
            futures_candle(ts - timedelta(minutes=minute), 100.0, 30.0)
            for minute in range(79, -1, -1)
        ]
        funding = [FundingRate(ts - timedelta(hours=8 * i), 0.0001 + i * 0.00001)
                   for i in range(30, -1, -1)]

        [candidate] = scan_entry_candidates(
            rows, futures, funding_rates=funding,
            source1_edge_threshold=0.10, excursion_threshold_pct=0.01,
            signal_c_window=20,
        )
        # Hedge price must be poly_down_mid (0.60), not poly_up_mid (0.10).
        self.assertEqual(candidate.hedge_market_price, 0.60)
        # Source-1 edge must be fair_Down − down_mid, NOT fair_Up − up_mid.
        # fair_Up here ≈ 0.235 ⇒ fair_Down ≈ 0.765 ⇒ edge ≈ 0.165.
        self.assertGreater(candidate.source1_edge, 0.10)
        self.assertLess(candidate.source1_edge, 0.25)

    def test_short_candidate_uses_up_mid_for_hedge_and_edge(self):
        ts = datetime(2025, 9, 1, 12, 20, tzinfo=timezone.utc)
        rows = [snapshot(ts, displacement_pct=0.02, up_mid=0.65, down_mid=0.05)]
        futures = [
            futures_candle(ts - timedelta(minutes=minute), 100.0, 70.0)
            for minute in range(79, -1, -1)
        ]
        funding = [FundingRate(ts - timedelta(hours=8 * i), -0.0001 - i * 0.00001)
                   for i in range(30, -1, -1)]

        [candidate] = scan_entry_candidates(
            rows, futures, funding_rates=funding,
            source1_edge_threshold=0.10, excursion_threshold_pct=0.01,
            signal_c_window=20,
        )
        # Hedge price must be poly_up_mid (0.65), not poly_down_mid (0.05).
        self.assertEqual(candidate.hedge_market_price, 0.65)
        self.assertGreater(candidate.source1_edge, 0.10)


if __name__ == "__main__":
    unittest.main()
