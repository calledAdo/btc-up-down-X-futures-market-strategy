#!/usr/bin/env python3
"""Audit empirical intraday variance-curve scaling against remaining max moves."""

import argparse
import bisect
import csv
import json
import math
import sys
from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.fit_har_betas import load_one_min_candles
from src.hca_backtest.har_rv import (
    MONTHLY_LOOKBACK,
    aggregate_5min_closes,
    build_feature_context,
    polymarket_window_realized_variance,
)
from src.hca_backtest.intraday_curve import (
    load_intraday_remaining_variance_share,
    remaining_variance_share_for_minutes,
)
from src.hca_backtest.time_utils import ET
from src.hca_backtest.z_audit import load_z_audit_model_json


@dataclass(frozen=True)
class IntradayAuditRow:
    market_day: date
    checkpoint_utc: datetime
    minutes_to_resolution: int
    current_futures_price: float
    rv_forecast: float
    residual_rmse_variance_units: float
    z: float
    sigma_daily: float
    uniform_remaining_variance_share: float
    curve_remaining_variance_share: float
    sigma_remaining_uniform: float
    sigma_remaining_curve: float
    model_expected_max_uniform: float
    model_expected_max_curve: float
    model_95_max_uniform: float
    model_95_max_curve: float
    model_99_max_uniform: float
    model_99_max_curve: float
    actual_max_abs_log_move: float
    actual_to_expected_uniform: float
    actual_to_expected_curve: float
    actual_to_95_uniform: float
    actual_to_95_curve: float
    actual_to_99_uniform: float
    actual_to_99_curve: float


def _market_window(day: date) -> tuple[datetime, datetime]:
    close_local = datetime.combine(day, time(12, 0), tzinfo=ET)
    open_local = close_local - timedelta(days=1)
    return open_local.astimezone(timezone.utc), close_local.astimezone(timezone.utc)


def _ratio(a: float, b: float) -> float:
    return a / b if b > 0 else math.inf


def _forecast(model, context) -> float:
    args = (context.rv_daily, context.rv_weekly, context.rv_monthly, context.rv_minus_daily)
    try:
        return max(
            model.forecast(
                *args,
                context.realized_quarticity_daily,
                context.continuous_variance_daily,
                context.jump_variance_daily,
            ),
            0.0,
        )
    except TypeError:
        try:
            return max(model.forecast(*args, context.realized_quarticity_daily), 0.0)
        except TypeError:
            return max(model.forecast(*args), 0.0)


def build_rows(
    *,
    futures_candles,
    har_betas: Path,
    intraday_curve: Path,
    start: date,
    end: date,
    z: float,
    checkpoint_minutes_to_resolution: list[int],
) -> list[IntradayAuditRow]:
    model = load_z_audit_model_json(har_betas)
    curve = load_intraday_remaining_variance_share(intraday_curve)
    sorted_futures = sorted(futures_candles, key=lambda candle: candle.open_time)
    futures_times = [candle.open_time for candle in sorted_futures]
    daily_rv = polymarket_window_realized_variance(aggregate_5min_closes(sorted_futures))
    ordered_rv = sorted(daily_rv, key=lambda row: row.day)
    rv_index = {row.day: index for index, row in enumerate(ordered_rv)}

    rows = []
    current = start
    while current <= end:
        index = rv_index.get(current)
        if index is None or index < MONTHLY_LOOKBACK:
            current += timedelta(days=1)
            continue
        _, close_time = _market_window(current)
        context = build_feature_context(ordered_rv, index)
        rv_forecast = _forecast(model, context)
        sigma_daily = math.sqrt(max(rv_forecast + z * model.residual_rmse, 0.0))

        for minutes in checkpoint_minutes_to_resolution:
            checkpoint_time = close_time - timedelta(minutes=minutes)
            lo = bisect.bisect_left(futures_times, checkpoint_time)
            hi = bisect.bisect_left(futures_times, close_time)
            if lo >= len(sorted_futures) or sorted_futures[lo].open_time != checkpoint_time or hi <= lo:
                continue
            future_window = sorted_futures[lo:hi]
            current_price = future_window[0].open
            max_high = max(candle.high for candle in future_window)
            min_low = min(candle.low for candle in future_window)
            actual = max(math.log(max_high / current_price), math.log(current_price / min_low))

            uniform_share = max(minutes, 0) / 1440.0
            curve_share = remaining_variance_share_for_minutes(curve, minutes)
            sigma_uniform = sigma_daily * math.sqrt(max(uniform_share, 0.0))
            sigma_curve = sigma_daily * math.sqrt(max(curve_share, 0.0))
            expected_uniform = math.sqrt(math.pi / 2.0) * sigma_uniform
            expected_curve = math.sqrt(math.pi / 2.0) * sigma_curve
            max95_uniform = 1.96 * expected_uniform
            max95_curve = 1.96 * expected_curve
            max99_uniform = 2.576 * expected_uniform
            max99_curve = 2.576 * expected_curve

            rows.append(
                IntradayAuditRow(
                    market_day=current,
                    checkpoint_utc=checkpoint_time,
                    minutes_to_resolution=minutes,
                    current_futures_price=current_price,
                    rv_forecast=rv_forecast,
                    residual_rmse_variance_units=model.residual_rmse,
                    z=z,
                    sigma_daily=sigma_daily,
                    uniform_remaining_variance_share=uniform_share,
                    curve_remaining_variance_share=curve_share,
                    sigma_remaining_uniform=sigma_uniform,
                    sigma_remaining_curve=sigma_curve,
                    model_expected_max_uniform=expected_uniform,
                    model_expected_max_curve=expected_curve,
                    model_95_max_uniform=max95_uniform,
                    model_95_max_curve=max95_curve,
                    model_99_max_uniform=max99_uniform,
                    model_99_max_curve=max99_curve,
                    actual_max_abs_log_move=actual,
                    actual_to_expected_uniform=_ratio(actual, expected_uniform),
                    actual_to_expected_curve=_ratio(actual, expected_curve),
                    actual_to_95_uniform=_ratio(actual, max95_uniform),
                    actual_to_95_curve=_ratio(actual, max95_curve),
                    actual_to_99_uniform=_ratio(actual, max99_uniform),
                    actual_to_99_curve=_ratio(actual, max99_curve),
                )
            )
        current += timedelta(days=1)
    return rows


def write_rows(path: Path, rows: list[IntradayAuditRow]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = list(IntradayAuditRow.__dataclass_fields__)
    with path.open("w", newline="", encoding="utf-8") as fp:
        writer = csv.DictWriter(fp, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow(asdict(row))


def write_summary(path: Path, rows: list[IntradayAuditRow]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    buckets = sorted({row.minutes_to_resolution for row in rows})
    with path.open("w", newline="", encoding="utf-8") as fp:
        fields = [
            "minutes_to_resolution",
            "rows",
            "curve_breach_95_rate",
            "uniform_breach_95_rate",
            "curve_breach_99_rate",
            "uniform_breach_99_rate",
            "median_curve_expected_to_actual",
            "median_uniform_expected_to_actual",
        ]
        writer = csv.DictWriter(fp, fieldnames=fields)
        writer.writeheader()
        for bucket in buckets:
            subset = [row for row in rows if row.minutes_to_resolution == bucket]
            curve95 = sum(row.actual_to_95_curve > 1 for row in subset) / len(subset)
            uniform95 = sum(row.actual_to_95_uniform > 1 for row in subset) / len(subset)
            curve99 = sum(row.actual_to_99_curve > 1 for row in subset) / len(subset)
            uniform99 = sum(row.actual_to_99_uniform > 1 for row in subset) / len(subset)
            curve_ratios = sorted(_ratio(row.model_expected_max_curve, row.actual_max_abs_log_move) for row in subset)
            uniform_ratios = sorted(_ratio(row.model_expected_max_uniform, row.actual_max_abs_log_move) for row in subset)
            mid = len(subset) // 2
            writer.writerow(
                {
                    "minutes_to_resolution": bucket,
                    "rows": len(subset),
                    "curve_breach_95_rate": curve95,
                    "uniform_breach_95_rate": uniform95,
                    "curve_breach_99_rate": curve99,
                    "uniform_breach_99_rate": uniform99,
                    "median_curve_expected_to_actual": curve_ratios[mid],
                    "median_uniform_expected_to_actual": uniform_ratios[mid],
                }
            )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit intraday variance-curve scaling.")
    parser.add_argument("--futures-dir", default="data/raw/binance/futures_um")
    parser.add_argument("--har-betas", default="data/processed-plain-har/har_betas.json")
    parser.add_argument("--intraday-curve", required=True)
    parser.add_argument("--output-dir", default="data/processed-plain-har-intraday-curve/intraday_audit")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--start", required=True)
    parser.add_argument("--end", required=True)
    parser.add_argument("--z", type=float, default=0.25)
    parser.add_argument("--checkpoint-minutes-to-resolution", default="1200,600,360,180,60,30,10")
    args = parser.parse_args(argv)

    futures = []
    for path in sorted(Path(args.futures_dir).glob("BTCUSDT-1m-*.csv")):
        futures.extend(load_one_min_candles(path))
    checkpoints = [int(value) for value in args.checkpoint_minutes_to_resolution.split(",") if value]
    rows = build_rows(
        futures_candles=futures,
        har_betas=Path(args.har_betas),
        intraday_curve=Path(args.intraday_curve),
        start=date.fromisoformat(args.start),
        end=date.fromisoformat(args.end),
        z=args.z,
        checkpoint_minutes_to_resolution=checkpoints,
    )
    output_root = Path(args.output_dir) / args.run_id
    write_rows(output_root / "rows.csv", rows)
    write_summary(output_root / "summary.csv", rows)
    (output_root / "config.json").write_text(json.dumps(vars(args), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote intraday audit under {output_root}; rows={len(rows)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
