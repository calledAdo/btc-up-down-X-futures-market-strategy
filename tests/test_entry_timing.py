import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src.hca_backtest.entry_timing import (
    EntryTimingConfig,
    select_entries,
    write_selected_entries_csv,
)
from src.hca_backtest.risk_envelope import RiskEnvelopeConfig
from src.hca_backtest.scanner import EntryCandidate


T0 = datetime(2026, 5, 15, 16, 0, tzinfo=timezone.utc)


def _candidate(
    market_id: str,
    minute: int,
    *,
    spot_price: float,
    reference_price: float = 100.0,
    sigma_final: float = 0.70,
    source2_score: float = 0.50,
    source1_edge: float = 0.05,
    hedge_market_price: float = 0.50,
) -> EntryCandidate:
    direction = "long" if spot_price < reference_price else "short"
    return EntryCandidate(
        market_id=market_id,
        market_slug=f"{market_id}-slug",
        timestamp_utc=T0 + timedelta(minutes=minute),
        resolution_time_utc=T0 + timedelta(hours=24),
        intended_direction=direction,
        polymarket_side="down" if direction == "long" else "up",
        futures_entry_price=spot_price,
        spot_price=spot_price,
        reference_price=reference_price,
        sigma_final=sigma_final,
        hedge_market_price=hedge_market_price,
        time_remaining_hours=24.0 - minute / 60,
        source1_edge=source1_edge,
        sig_a=0.2,
        sig_b=0.2,
        sig_c=0.2,
        sig_d=0.4,
        source2_score=source2_score,
    )


class EntryTimingTest(unittest.TestCase):
    def test_keeps_raw_candidates_broad_but_selects_one_entry_per_market(self):
        candidates = [
            _candidate("m1", 15, spot_price=99.8),  # too weak
            _candidate("m1", 60, spot_price=98.0),  # first valid
            _candidate("m1", 120, spot_price=96.0), # later and larger
            _candidate("m2", 60, spot_price=102.5),
        ]

        selected = select_entries(candidates, EntryTimingConfig(min_stretch=1.0))

        self.assertEqual([entry.market_id for entry in selected], ["m1", "m2"])
        self.assertEqual(selected[0].timestamp_utc, T0 + timedelta(minutes=60))

    def test_does_not_apply_a_max_stretch_cutoff(self):
        extreme = _candidate(
            "m1",
            60,
            spot_price=90.0,
            hedge_market_price=0.50,
        )

        selected = select_entries([extreme], EntryTimingConfig(min_stretch=1.0))

        self.assertEqual([entry.candidate for entry in selected], [extreme])

    def test_filters_candidates_when_hedge_is_too_expensive(self):
        expensive = _candidate("m1", 60, spot_price=98.0, hedge_market_price=0.98)
        valid = _candidate("m1", 75, spot_price=97.8, hedge_market_price=0.70)

        selected = select_entries(
            [expensive, valid],
            EntryTimingConfig(min_stretch=1.0, hedge_price_cap=0.90),
        )

        self.assertEqual([entry.candidate for entry in selected], [valid])

    def test_prefers_higher_signal_quality_in_best_mode(self):
        weaker = _candidate("m1", 60, spot_price=98.0, source2_score=0.30, source1_edge=0.01)
        stronger = _candidate("m1", 75, spot_price=98.2, source2_score=0.80, source1_edge=0.08)

        selected = select_entries(
            [weaker, stronger],
            EntryTimingConfig(min_stretch=1.0, selection_mode="best"),
        )

        self.assertEqual([entry.candidate for entry in selected], [stronger])

    def test_writes_selected_entries_csv(self):
        selected = [_candidate("m1", 60, spot_price=98.0)]

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "selected_entries.csv"
            write_selected_entries_csv(path, selected)
            text = path.read_text(encoding="utf-8")

        self.assertIn("market_id,market_slug,timestamp_utc", text)
        self.assertIn("m1,m1-slug", text)

    def test_selected_entries_include_derived_leverage_and_positive_ev(self):
        candidate = _candidate(
            "m1",
            60,
            spot_price=98.0,
            sigma_final=0.10,
            source1_edge=0.10,
            source2_score=0.50,
            hedge_market_price=0.25,
        )

        selected = select_entries(
            [candidate],
            EntryTimingConfig(
                min_stretch=1.0,
                risk_envelope_config=RiskEnvelopeConfig(max_leverage=20, min_leverage=2),
                excursion_n_paths=200,
                excursion_steps_per_hour=2,
            ),
        )

        self.assertEqual(len(selected), 1)
        self.assertGreater(selected[0].leverage, 1.0)
        self.assertLessEqual(selected[0].leverage, 20.0)
        self.assertGreater(selected[0].expected_value, 0.0)
        self.assertGreater(selected[0].futures_notional, 0.0)

    def test_filters_entries_when_reconstructed_ev_is_not_positive(self):
        candidate = _candidate(
            "m1",
            60,
            spot_price=98.0,
            sigma_final=0.10,
            source1_edge=0.0,
            source2_score=0.0,
            hedge_market_price=0.25,
        )

        selected = select_entries(
            [candidate],
            EntryTimingConfig(
                min_stretch=1.0,
                risk_envelope_config=RiskEnvelopeConfig(max_leverage=20, min_leverage=2),
                excursion_n_paths=200,
                excursion_steps_per_hour=2,
            ),
        )

        self.assertEqual(selected, [])


if __name__ == "__main__":
    unittest.main()
