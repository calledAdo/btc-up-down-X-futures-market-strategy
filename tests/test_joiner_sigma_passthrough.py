"""When a pre-computed sigma_by_day is supplied, the joiner must use it
verbatim and not recompute. This is the perf fix the reviewer requested."""

import unittest
from datetime import datetime, timedelta, timezone

from src.hca_backtest.har_rv import HARModel
from src.hca_backtest.joiner import build_joined_snapshots
from src.hca_backtest.models import Candle, FundingRate, PolymarketMarket, PricePoint


def _candle(ts, close=100.0):
    return Candle(open_time=ts, open=close, high=close, low=close, close=close,
                  volume=0.0, close_time=ts, taker_buy_volume=None)


def _market_window():
    open_ts = datetime(2025, 9, 1, 16, 0, tzinfo=timezone.utc)
    return PolymarketMarket(
        market_id="m", market_slug="m",
        open_time_utc=open_ts, close_time_utc=open_ts + timedelta(hours=24),
        up_token_id="u", down_token_id="d",
        resolved=True, resolution="up",
    )


class JoinerSigmaPassthroughTest(unittest.TestCase):
    def test_uses_provided_sigma_by_day_table(self):
        market = _market_window()
        # Build candles spanning the market window.
        pre_open = market.open_time_utc - timedelta(minutes=30)
        candles = [_candle(pre_open + timedelta(minutes=i)) for i in range(24 * 60 + 60)]

        sentinel_sigma = 99.0
        sigma_by_day = {market.open_time_utc.date(): sentinel_sigma,
                        (market.open_time_utc + timedelta(days=1)).date(): sentinel_sigma}

        # Pass a model whose betas would normally produce a tiny σ — if the
        # passthrough works, every row must show the sentinel instead.
        toy_model = HARModel(
            intercept=1e-8, beta_daily=0.0, beta_weekly=0.0, beta_monthly=0.0,
            beta_downside=0.0, residual_rmse=0.0,
        )
        snapshots = build_joined_snapshots(
            market=market, spot_candles=candles, futures_candles=candles,
            funding_rates=[FundingRate(funding_time=market.open_time_utc, rate=0.0)],
            up_prices=[PricePoint(market.open_time_utc + timedelta(minutes=1), 0.5)],
            down_prices=[PricePoint(market.open_time_utc + timedelta(minutes=1), 0.5)],
            har_model=toy_model, snapshot_minutes=60,
            sigma_by_day=sigma_by_day,
        )

        self.assertGreater(len(snapshots), 0)
        for s in snapshots:
            self.assertAlmostEqual(s.sigma_har, sentinel_sigma, places=9)


if __name__ == "__main__":
    unittest.main()
