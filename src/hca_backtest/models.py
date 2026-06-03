from dataclasses import dataclass
from datetime import datetime


# A Polymarket daily BTC market is defined by one opening candle and one
# resolution candle. Both timestamps are stored in UTC so joins with Binance
# data do not depend on the local timezone of the machine running the code.
@dataclass(frozen=True)
class DailyWindow:
    open_time_utc: datetime
    close_time_utc: datetime


# Normalized Binance kline/candlestick record. We keep both open_time and
# close_time because Polymarket resolution refers to the Binance 1-minute
# candle close, while most time-series joins are keyed by candle open_time.
@dataclass(frozen=True)
class Candle:
    open_time: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float
    close_time: datetime
    taker_buy_volume: float | None = None


# Binance perpetual futures funding is published every 8 hours. For any
# snapshot in between funding timestamps, the backtester uses the most recent
# known funding rate at or before that snapshot.
@dataclass(frozen=True)
class FundingRate:
    funding_time: datetime
    rate: float


# Normalized Polymarket market metadata. The two token IDs identify the actual
# tradable CLOB outcomes, while market_id is used by our local file layout.
@dataclass(frozen=True)
class PolymarketMarket:
    market_id: str
    market_slug: str
    open_time_utc: datetime
    close_time_utc: datetime
    up_token_id: str
    down_token_id: str
    resolved: bool
    resolution: str | None


# A timestamped Polymarket midpoint or sampled price for one outcome token.
# Price is stored as decimal dollars, e.g. 0.42 means 42 cents per share.
@dataclass(frozen=True)
class PricePoint:
    timestamp: datetime
    price: float


# One row in the research dataset. This is the key artifact for early analysis:
# it combines Binance spot, Binance futures, funding, volatility, and
# Polymarket prices at one timestamp inside one daily market.
@dataclass(frozen=True)
class JoinedSnapshot:
    market_id: str
    market_slug: str
    open_time_utc: datetime
    close_time_utc: datetime
    k_spot: float
    resolution_price_spot: float
    resolution: str | None
    timestamp_utc: datetime
    t_remaining_hours: float
    btc_spot: float
    btc_futures: float
    basis_bps: float
    poly_up_mid: float | None
    poly_down_mid: float | None
    poly_sum: float | None
    funding_rate: float | None
    sigma_har: float
    displacement_pct: float
