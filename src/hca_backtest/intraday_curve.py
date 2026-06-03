import json
import math
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

from src.hca_backtest.models import Candle
from src.hca_backtest.time_utils import ET


def _market_day_label(timestamp: datetime) -> date:
    aware = timestamp if timestamp.tzinfo else timestamp.replace(tzinfo=timezone.utc)
    local = aware.astimezone(ET)
    label = local.date()
    if local.timetz() >= time(12, 0, tzinfo=ET):
        label = label + timedelta(days=1)
    return label


def _minute_of_market_day(timestamp: datetime) -> int:
    aware = timestamp if timestamp.tzinfo else timestamp.replace(tzinfo=timezone.utc)
    local = aware.astimezone(ET)
    noon = datetime.combine(local.date(), time(12, 0), tzinfo=ET)
    if local < noon:
        noon = noon - timedelta(days=1)
    return int((local - noon).total_seconds() // 60)


def _clock_time_et(minute_of_market_day: int) -> str:
    base = datetime(2000, 1, 1, 12, 0, tzinfo=ET)
    value = base + timedelta(minutes=minute_of_market_day)
    return value.strftime("%H:%M")


def build_intraday_variance_curve(
    one_min_candles: list[Candle],
    *,
    fit_start: date,
    fit_end: date,
    minutes_per_day: int = 1440,
    min_returns_per_day: int = 1440,
) -> dict:
    """Build an empirical minute-of-market-day variance-share curve.

    Each day is normalized by its own total 1-minute realized variance before
    averaging, so high-volatility days influence the shape but do not dominate
    the level.
    """
    by_day: dict[date, list[float]] = {}
    counts: dict[date, int] = {}
    sorted_candles = sorted(one_min_candles, key=lambda candle: candle.open_time)
    for prev, curr in zip(sorted_candles, sorted_candles[1:]):
        label = _market_day_label(curr.open_time)
        if label < fit_start or label > fit_end:
            continue
        if prev.close <= 0 or curr.close <= 0:
            raise ValueError("non-positive close in intraday curve input")
        minute = _minute_of_market_day(curr.open_time)
        if minute < 0 or minute >= minutes_per_day:
            continue
        rows = by_day.setdefault(label, [0.0] * minutes_per_day)
        ret = math.log(curr.close / prev.close)
        rows[minute] += ret * ret
        counts[label] = counts.get(label, 0) + 1

    usable_days = []
    skipped_zero_rv = 0
    skipped_incomplete = 0
    for label, minute_rv in sorted(by_day.items()):
        if counts.get(label, 0) < min_returns_per_day:
            skipped_incomplete += 1
            continue
        total = sum(minute_rv)
        if total <= 0:
            skipped_zero_rv += 1
            continue
        usable_days.append([value / total for value in minute_rv])

    if not usable_days:
        raise ValueError("no usable days for intraday variance curve")

    days_used = len(usable_days)
    mean_shares = [sum(day[minute] for day in usable_days) / days_used for minute in range(minutes_per_day)]
    curve_sum = sum(mean_shares)
    if curve_sum <= 0:
        raise ValueError("intraday variance curve has zero total share")
    mean_shares = [value / curve_sum for value in mean_shares]

    curve = []
    cumulative = 0.0
    for minute, share in enumerate(mean_shares):
        cumulative = min(1.0, cumulative + share)
        remaining = max(0.0, 1.0 - cumulative)
        curve.append(
            {
                "minute_of_market_day": minute,
                "clock_time_et": _clock_time_et(minute),
                "mean_minute_variance_share": share,
                "cumulative_variance_share": cumulative,
                "remaining_variance_share": remaining,
                "days_observed": days_used,
            }
        )
    curve[-1]["cumulative_variance_share"] = 1.0
    curve[-1]["remaining_variance_share"] = 0.0

    return {
        "schema_version": 1,
        "model": "empirical_intraday_variance_curve",
        "market_day_definition": "Polymarket BTC daily window, P-1 12:00 ET to P 12:00 ET",
        "source": {
            "instrument": "Binance BTCUSDT futures",
            "sampling": "1-minute log returns",
            "fit_window_start": str(fit_start),
            "fit_window_end": str(fit_end),
            "timezone_anchor": "America/New_York 12:00",
        },
        "minutes_per_day": minutes_per_day,
        "normalization": "Each day's minute RV is divided by that day's total RV, then averaged by minute bucket.",
        "curve": curve,
        "diagnostics": {
            "days_used": days_used,
            "empty_or_zero_rv_days_skipped": skipped_zero_rv,
            "incomplete_days_skipped": skipped_incomplete,
            "min_days_observed_per_minute": days_used,
            "max_days_observed_per_minute": days_used,
            "curve_sum": sum(row["mean_minute_variance_share"] for row in curve),
        },
    }


def write_intraday_variance_curve(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def load_intraday_remaining_variance_share(path: Path) -> dict[int, float]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("schema_version") != 1:
        raise ValueError("unsupported intraday variance curve schema_version")
    out: dict[int, float] = {}
    for row in payload["curve"]:
        minutes_to_resolution = int(payload["minutes_per_day"]) - int(row["minute_of_market_day"])
        out[minutes_to_resolution] = float(row["remaining_variance_share"])
    return out


def load_intraday_curve_shares(path: Path) -> dict[int, dict[str, float]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("schema_version") != 1:
        raise ValueError("unsupported intraday variance curve schema_version")
    minutes_per_day = int(payload["minutes_per_day"])
    out: dict[int, dict[str, float]] = {}
    for row in payload["curve"]:
        minute = int(row["minute_of_market_day"])
        minutes_to_resolution = minutes_per_day - minute
        out[minutes_to_resolution] = {
            "cumulative": float(row["cumulative_variance_share"]),
            "remaining": float(row["remaining_variance_share"]),
            "elapsed_minutes": minute,
        }
    return out


def remaining_variance_share_for_minutes(curve: dict[int, float], minutes_to_resolution: float) -> float:
    key = int(round(minutes_to_resolution))
    if key in curve:
        return curve[key]
    return max(minutes_to_resolution, 0.0) / 1440.0

