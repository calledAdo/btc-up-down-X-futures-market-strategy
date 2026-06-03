import bisect
import csv
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path

from src.hca_backtest.models import Candle, FundingRate, JoinedSnapshot
from src.hca_backtest.pricing import binary_fair_probability
from src.hca_backtest.signals import signal_a, signal_b, signal_c, signal_d, source2_score


@dataclass(frozen=True)
class EntryCandidate:
    market_id: str
    market_slug: str
    timestamp_utc: datetime
    resolution_time_utc: datetime
    intended_direction: str
    polymarket_side: str
    futures_entry_price: float
    spot_price: float
    reference_price: float            # K = noon-ET spot close on the open day
    sigma_final: float                # banded/AI-multiplier-applied σ feeding gate/sizing
    hedge_market_price: float         # Polymarket mid on the insurance side
    time_remaining_hours: float
    source1_edge: float
    sig_a: float
    sig_b: float
    sig_c: float
    sig_d: float
    source2_score: float


def _index_futures_candles(candles: list[Candle]) -> dict[datetime, Candle]:
    return {candle.open_time: candle for candle in candles}


def _trailing_futures_window(
    futures_by_time: dict[datetime, Candle],
    timestamp: datetime,
    window: int,
) -> list[Candle] | None:
    rows = []
    for offset in range(window - 1, -1, -1):
        candle = futures_by_time.get(timestamp - timedelta(minutes=offset))
        if candle is None:
            return None
        rows.append(candle)
    return rows


def _fair_up_probability(row: JoinedSnapshot) -> float:
    years_to_expiry = row.t_remaining_hours / (24 * 365)
    return binary_fair_probability(
        forward=row.btc_futures,
        strike=row.k_spot,
        sigma=row.sigma_har,
        years_to_expiry=years_to_expiry,
    )


def _candidate_side_and_edge(row: JoinedSnapshot) -> tuple[str, str, float] | None:
    """Pick the futures direction and the *hedge* side that insures against it.

    Spec §2.2: insurance must pay when the main bet loses. Long futures lose
    when BTC stays/finishes low, so the hedge is "Down"; short futures lose
    when BTC stays/finishes high, so the hedge is "Up". Source-1 edge is the
    mispricing of the *hedge* side, comparing its model-fair probability to
    its market mid.

    Returns ``(intended_direction, hedge_side, source1_edge)``.
    """
    if row.displacement_pct < 0:
        # Long futures — hedge with "Down".
        if row.poly_down_mid is None:
            return None
        fair_down = 1.0 - _fair_up_probability(row)
        return "long", "down", fair_down - row.poly_down_mid

    if row.displacement_pct > 0:
        # Short futures — hedge with "Up".
        if row.poly_up_mid is None:
            return None
        fair_up = _fair_up_probability(row)
        return "short", "up", fair_up - row.poly_up_mid

    return None


def scan_entry_candidates(
    snapshots: list[JoinedSnapshot],
    futures_candles: list[Candle],
    *,
    funding_rates: list[FundingRate],
    source1_edge_threshold: float,
    excursion_threshold_pct: float,
    signal_c_window: int,
    rsi_period: int = 14,
    funding_window: int = 30,
    signal_d_k: float = 1.5,
) -> list[EntryCandidate]:
    futures_by_time = _index_futures_candles(futures_candles)
    five_min_times, five_min_closes = _build_five_min_close_index(futures_candles)
    funding_times, funding_values = _build_funding_index(funding_rates)
    candidates = []

    for row in snapshots:
        if abs(row.displacement_pct) < excursion_threshold_pct:
            continue

        side = _candidate_side_and_edge(row)
        if side is None:
            continue
        intended_direction, polymarket_side, source1_edge = side
        if source1_edge <= source1_edge_threshold:
            continue

        window = _trailing_futures_window(
            futures_by_time,
            row.timestamp_utc,
            signal_c_window,
        )
        if window is None:
            continue

        rsi = _rsi_at(five_min_times, five_min_closes, row.timestamp_utc, rsi_period)
        if rsi is None:
            continue
        funding_window_values = _funding_window_at(
            funding_times, funding_values, row.timestamp_utc, funding_window,
        )
        if funding_window_values is None:
            continue

        sig_a = signal_a(rsi, intended_direction)
        current_funding = funding_window_values[-1]
        sig_b = signal_b(current_funding, funding_window_values, intended_direction)
        sig_c = signal_c(window, intended_direction)
        elapsed_hours = (row.timestamp_utc - row.open_time_utc).total_seconds() / 3600
        sig_d = signal_d(row.displacement_pct, row.sigma_har, elapsed_hours, k=signal_d_k)
        s2 = source2_score(
            sig_a=sig_a,
            sig_b=sig_b,
            sig_c=sig_c,
            sig_d=sig_d,
        )
        if s2 <= 0:
            continue

        hedge_mid = row.poly_down_mid if polymarket_side == "down" else row.poly_up_mid
        candidates.append(
            EntryCandidate(
                market_id=row.market_id,
                market_slug=row.market_slug,
                timestamp_utc=row.timestamp_utc,
                resolution_time_utc=row.close_time_utc,
                intended_direction=intended_direction,
                polymarket_side=polymarket_side,
                futures_entry_price=row.btc_futures,
                spot_price=row.btc_spot,
                reference_price=row.k_spot,
                sigma_final=row.sigma_har,
                hedge_market_price=hedge_mid,
                time_remaining_hours=row.t_remaining_hours,
                source1_edge=source1_edge,
                sig_a=sig_a,
                sig_b=sig_b,
                sig_c=sig_c,
                sig_d=sig_d,
                source2_score=s2,
            )
        )

    return candidates


def write_entry_candidates_csv(path: str | Path, candidates: list[EntryCandidate]) -> None:
    fieldnames = list(asdict(candidates[0]).keys()) if candidates else list(EntryCandidate.__dataclass_fields__)
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for candidate in candidates:
            writer.writerow(asdict(candidate))


def _funding_window_at(
    sorted_funding_times: list[datetime],
    sorted_funding_rates: list[float],
    timestamp: datetime,
    window: int,
) -> list[float] | None:
    """O(log n) per call. The two parallel lists are precomputed once per scan."""
    idx = bisect.bisect_right(sorted_funding_times, timestamp)
    if idx < window:
        return None
    return sorted_funding_rates[idx - window:idx]


def _rsi_at(
    five_min_close_times: list[datetime],
    five_min_closes: list[float],
    timestamp: datetime,
    period: int,
) -> float | None:
    """O(log n) per call once the 5-min close array is precomputed."""
    idx = bisect.bisect_right(five_min_close_times, timestamp)
    if idx < period + 1:
        return None
    closes = five_min_closes[idx - (period + 1):idx]

    avg_gain = 0.0
    avg_loss = 0.0
    for previous, current in zip(closes, closes[1:]):
        change = current - previous
        if change > 0:
            avg_gain += change
        elif change < 0:
            avg_loss += -change
    avg_gain /= period
    avg_loss /= period

    if avg_loss == 0 and avg_gain == 0:
        return 50.0
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return 100.0 - (100.0 / (1.0 + rs))


def _build_five_min_close_index(futures_candles: list[Candle]) -> tuple[list[datetime], list[float]]:
    """Extract the 5-min boundary closes once, sorted by open_time."""
    sorted_candles = sorted(futures_candles, key=lambda c: c.open_time)
    times = [c.open_time for c in sorted_candles if c.open_time.minute % 5 == 4]
    closes = [c.close for c in sorted_candles if c.open_time.minute % 5 == 4]
    return times, closes


def _build_funding_index(funding_rates: list[FundingRate]) -> tuple[list[datetime], list[float]]:
    sorted_rates = sorted(funding_rates, key=lambda r: r.funding_time)
    return [r.funding_time for r in sorted_rates], [r.rate for r in sorted_rates]
