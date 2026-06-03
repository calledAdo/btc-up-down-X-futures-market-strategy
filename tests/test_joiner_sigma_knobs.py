"""The σ knobs spec §4.4 plumbs into joiner: sigma_z and ai_multiplier.

Defaults are (z=1.0, ai_multiplier=1.0) — the spec's "normal trading day"
regime, which is what every historical backtest assumes since we can't call
the live AI gate. These tests pin both the defaults and the inflation
behavior on non-default values.
"""

import unittest
from datetime import datetime, timedelta, timezone

from src.hca_backtest.har_rv import HARModel
from src.hca_backtest.joiner import build_joined_snapshots
from src.hca_backtest.models import Candle, FundingRate, PolymarketMarket, PricePoint


def _candle(ts: datetime, close: float) -> Candle:
    return Candle(open_time=ts, open=close, high=close, low=close, close=close,
                  volume=0.0, close_time=ts, taker_buy_volume=None)


def _market_with_one_day_window() -> PolymarketMarket:
    open_ts = datetime(2025, 9, 1, 16, 0, tzinfo=timezone.utc)
    return PolymarketMarket(
        market_id="m", market_slug="m",
        open_time_utc=open_ts, close_time_utc=open_ts + timedelta(hours=24),
        up_token_id="up", down_token_id="down",
        resolved=True, resolution="Up",
    )


def _series(start: datetime, n_minutes: int, base: float = 100.0) -> list[Candle]:
    return [_candle(start + timedelta(minutes=i), base + 0.01 * i) for i in range(n_minutes)]


def _build_with(*, sigma_z: float, ai_multiplier: float) -> float:
    """Build snapshots with the given σ knobs and return the σ on the first row."""
    market = _market_with_one_day_window()
    pre_open_start = market.open_time_utc - timedelta(minutes=30)
    candles = _series(pre_open_start, n_minutes=24 * 60 + 60)
    model = HARModel(
        intercept=0.0004,
        beta_daily=0.2, beta_weekly=0.1, beta_monthly=0.05, beta_downside=-0.1,
        residual_rmse=0.0006,
    )
    poly = [
        PricePoint(timestamp=market.open_time_utc + timedelta(minutes=1), price=0.50),
        PricePoint(timestamp=market.close_time_utc - timedelta(minutes=1), price=0.50),
    ]
    snapshots = build_joined_snapshots(
        market=market,
        spot_candles=candles,
        futures_candles=candles,
        funding_rates=[FundingRate(funding_time=market.open_time_utc, rate=0.0)],
        up_prices=poly,
        down_prices=poly,
        har_model=model,
        snapshot_minutes=60,
        sigma_z=sigma_z,
        ai_multiplier=ai_multiplier,
    )
    return snapshots[0].sigma_har


class SigmaKnobsTest(unittest.TestCase):
    def test_default_z_and_ai_multiplier_match_spec_normal_day(self):
        # Sanity: the function runs end-to-end with the defaults the CLI uses.
        sigma = _build_with(sigma_z=1.0, ai_multiplier=1.0)
        self.assertGreater(sigma, 0.0)

    def test_higher_ai_multiplier_inflates_sigma_proportionally(self):
        baseline = _build_with(sigma_z=1.0, ai_multiplier=1.0)
        crisis = _build_with(sigma_z=1.0, ai_multiplier=3.0)
        # σ_final = σ_band × ai_multiplier ⇒ exactly 3× under the same z.
        self.assertAlmostEqual(crisis, baseline * 3.0, places=6)

    def test_higher_z_inflates_sigma_via_band(self):
        baseline = _build_with(sigma_z=1.0, ai_multiplier=1.0)
        wider = _build_with(sigma_z=3.0, ai_multiplier=1.0)
        # Band adds z·σ_residual inside the sqrt, so wider z > baseline.
        self.assertGreater(wider, baseline)


if __name__ == "__main__":
    unittest.main()
