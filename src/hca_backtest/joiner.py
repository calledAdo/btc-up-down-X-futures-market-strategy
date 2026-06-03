from dataclasses import asdict
from datetime import datetime
import bisect
import csv

from src.hca_backtest.binance import nearest_funding_at_or_before
from src.hca_backtest.har_forecast import forecast_sigma_by_day
from src.hca_backtest.har_rv import HARModel, aggregate_5min_closes, daily_realized_variance, sigma_final
from src.hca_backtest.models import (
    Candle,
    FundingRate,
    JoinedSnapshot,
    PolymarketMarket,
    PricePoint,
)
from src.hca_backtest.pricing import compute_basis_bps


# Index candles by open timestamp for exact joins. Binance spot and futures
# klines are expected to share the same 1-minute timestamp grid.
def _index_candles(candles: list[Candle]) -> dict[datetime, Candle]:
    return {candle.open_time: candle for candle in candles}


def _sorted_prices(points: list[PricePoint]) -> list[PricePoint]:
    return sorted(points, key=lambda point: point.timestamp)


def _price_as_of(points: list[PricePoint], timestamps: list[datetime], timestamp: datetime) -> PricePoint | None:
    index = bisect.bisect_right(timestamps, timestamp) - 1
    if index < 0:
        return None
    return points[index]


# Resolve a required Binance close price. We fail loudly when reference candles
# are missing because using the wrong K or resolution price invalidates the
# entire market backtest.
def _close_at_or_raise(index: dict[datetime, Candle], timestamp: datetime, label: str) -> float:
    candle = index.get(timestamp)
    if candle is None:
        raise ValueError(f"missing {label} candle at {timestamp.isoformat()}")
    return candle.close


# Build the joined research dataset for one Polymarket daily market. The output
# is one row every snapshot_minutes containing all inputs needed for gap
# measurement and later path-dependent simulation.
def build_joined_snapshots(
    market: PolymarketMarket,
    spot_candles: list[Candle],
    futures_candles: list[Candle],
    funding_rates: list[FundingRate],
    up_prices: list[PricePoint],
    down_prices: list[PricePoint],
    har_model: HARModel | None = None,
    snapshot_minutes: int = 15,
    volatility_lookback: int | None = None,
    sigma_z: float = 1.0,
    ai_multiplier: float = 1.0,
    sigma_by_day: dict | None = None,
) -> list[JoinedSnapshot]:
    """Produce one row per snapshot timestamp inside a daily market window.

    ``sigma_z`` and ``ai_multiplier`` shape the σ stored on every row, per spec
    §4.4. The actual computation done inside ``sigma_final`` is

        σ_final = sqrt(rv_forecast + z * residual_rmse) * sqrt(365) * ai_multiplier

    i.e. the band is added in *variance* units before annualization. Defaults
    ``z=1.0, ai_multiplier=1.0`` are the spec's "normal trading day" regime —
    appropriate for a historical backtest where the live AI gate cannot be
    queried. Pass higher values to stress-test event-driven (1.5–2.0) or
    crisis (3.0–4.0) σ assumptions without changing any other component.

    If ``sigma_by_day`` is provided (a ``dict[date, sigma_annual]``), the
    joiner uses it directly and does NOT recompute. The caller is responsible
    for matching the (z, ai_multiplier) used to build the table. This is the
    pre-computed-once path used by ``cli.build_snapshots``.
    """
    # Spot is used for K and Polymarket resolution. Futures is used for the
    # leveraged leg, so it is intentionally kept as a separate price series.
    spot_index = _index_candles(spot_candles)
    futures_index = _index_candles(futures_candles)

    # Polymarket prices arrive at irregular seconds. Use the latest known price
    # at or before the snapshot, which avoids look-ahead while keeping the feeds
    # aligned to Binance's minute grid.
    sorted_up_prices = _sorted_prices(up_prices)
    sorted_down_prices = _sorted_prices(down_prices)
    up_timestamps = [point.timestamp for point in sorted_up_prices]
    down_timestamps = [point.timestamp for point in sorted_down_prices]

    # K is the opening Binance spot close. The resolution price is the closing
    # Binance spot close at the market's close timestamp.
    k_spot = _close_at_or_raise(spot_index, market.open_time_utc, "spot open")
    resolution_price = _close_at_or_raise(spot_index, market.close_time_utc, "spot close")
    if har_model is None:
        har_model = HARModel(
            intercept=0.0004,
            beta_daily=0.0,
            beta_weekly=0.0,
            beta_monthly=0.0,
            beta_downside=0.0,
            residual_rmse=0.0,
        )
    if sigma_by_day is None:
        # Backward-compatible single-call path: tests and any caller without
        # the pre-computed table can still hand us a HARModel and we'll do
        # the σ pass internally.
        daily_rv = daily_realized_variance(aggregate_5min_closes(futures_candles))
        sigma_by_day = forecast_sigma_by_day(
            daily_rv, har_model, z=sigma_z, ai_multiplier=ai_multiplier,
        )
    fallback_sigma = sigma_final(
        har_model.intercept, har_model.residual_rmse,
        z=sigma_z, ai_multiplier=ai_multiplier,
    )

    rows = []
    sorted_spot = sorted(spot_candles, key=lambda candle: candle.open_time)
    for candle in sorted_spot:
        # Only produce rows inside this Polymarket market window.
        if candle.open_time < market.open_time_utc or candle.open_time >= market.close_time_utc:
            continue

        minutes_from_open = int((candle.open_time - market.open_time_utc).total_seconds() / 60)

        # Skip the opening candle itself and keep only the configured snapshot
        # cadence, e.g. every 15 minutes.
        if minutes_from_open <= 0 or minutes_from_open % snapshot_minutes != 0:
            continue

        # If futures data is missing for this exact minute, skip the snapshot.
        # We do not substitute spot because that would hide basis risk.
        futures = futures_index.get(candle.open_time)
        if futures is None:
            continue

        # Polymarket mids may be absent at a timestamp, especially in sparse
        # history. The downstream analysis can decide whether to drop those rows.
        up = _price_as_of(sorted_up_prices, up_timestamps, candle.open_time)
        down = _price_as_of(sorted_down_prices, down_timestamps, candle.open_time)

        # Funding is stepwise: use the most recent published rate that existed
        # before this snapshot.
        funding = nearest_funding_at_or_before(funding_rates, candle.open_time)
        sigma = sigma_by_day.get(candle.open_time.date(), fallback_sigma)

        # Store all fields needed by the first analysis notebook: reference
        # price, live prices, basis, hedge prices, funding, sigma, and displacement.
        rows.append(
            JoinedSnapshot(
                market_id=market.market_id,
                market_slug=market.market_slug,
                open_time_utc=market.open_time_utc,
                close_time_utc=market.close_time_utc,
                k_spot=k_spot,
                resolution_price_spot=resolution_price,
                resolution=market.resolution,
                timestamp_utc=candle.open_time,
                t_remaining_hours=(market.close_time_utc - candle.open_time).total_seconds() / 3600,
                btc_spot=candle.close,
                btc_futures=futures.close,
                basis_bps=compute_basis_bps(futures.close, candle.close),
                poly_up_mid=up.price if up else None,
                poly_down_mid=down.price if down else None,
                poly_sum=(up.price + down.price) if up and down else None,
                funding_rate=funding.rate if funding else None,
                sigma_har=sigma,
                displacement_pct=(candle.close - k_spot) / k_spot,
            )
        )

    return rows


# Write snapshots as CSV for easy inspection in spreadsheets and notebooks.
# Parquet can be added later once pandas/pyarrow are part of the environment.
def write_snapshots_csv(path: str, snapshots: list[JoinedSnapshot]) -> None:
    fieldnames = list(asdict(snapshots[0]).keys()) if snapshots else []
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for snapshot in snapshots:
            writer.writerow(asdict(snapshot))
