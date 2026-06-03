import bisect
import csv
import json
import math
from dataclasses import asdict, dataclass, fields
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from statistics import median

from src.hca_backtest.har_rv import DailyRV, HARModel, MONTHLY_LOOKBACK, build_feature_context
from src.hca_backtest.models import Candle
from src.hca_backtest.time_utils import ET


@dataclass(frozen=True)
class DailyZAuditRow:
    market_day: date
    window_open_utc: datetime
    window_close_utc: datetime
    start_futures_price: float
    end_futures_price: float
    rv_daily_lag1: float
    rv_weekly_lag5_avg: float
    rv_monthly_lag22_avg: float
    rv_downside_lag1: float
    rv_forecast: float
    residual_rmse_variance_units: float
    z: float
    sigma_annual: float
    sigma_daily: float
    model_1sigma_terminal_log_move: float
    model_95_terminal_log_move: float
    model_99_terminal_log_move: float
    model_expected_max_abs_log_move: float
    model_95_max_abs_log_move: float
    model_99_max_abs_log_move: float
    actual_close_log_move: float
    actual_high_log_move: float
    actual_low_log_move: float
    actual_max_abs_log_move: float
    actual_max_abs_to_1sigma: float
    actual_max_abs_to_95_terminal: float
    actual_max_abs_to_99_terminal: float
    actual_max_abs_to_expected_max: float
    actual_max_abs_to_95_max: float
    actual_max_abs_to_99_max: float
    model_expected_max_to_actual_max: float
    model_95_max_to_actual_max: float
    model_99_max_to_actual_max: float


DAILY_Z_AUDIT_COLUMNS = [field.name for field in fields(DailyZAuditRow)]


@dataclass(frozen=True)
class CheckpointZAuditRow:
    market_day: date
    window_open_utc: datetime
    window_close_utc: datetime
    checkpoint_utc: datetime
    minutes_to_resolution: int
    current_futures_price: float
    rv_forecast: float
    residual_rmse_variance_units: float
    z: float
    sigma_daily: float
    sigma_remaining: float
    model_expected_max_abs_log_move: float
    model_95_max_abs_log_move: float
    model_99_max_abs_log_move: float
    actual_close_log_move: float
    actual_high_log_move: float
    actual_low_log_move: float
    actual_max_abs_log_move: float
    actual_max_abs_to_expected_max: float
    actual_max_abs_to_95_max: float
    actual_max_abs_to_99_max: float
    model_expected_max_to_actual_max: float
    model_95_max_to_actual_max: float
    model_99_max_to_actual_max: float


CHECKPOINT_Z_AUDIT_COLUMNS = [field.name for field in fields(CheckpointZAuditRow)]


def load_z_audit_model_json(path: str | Path):
    with Path(path).open(encoding="utf-8") as handle:
        payload = json.load(handle)
    if payload.get("schema_version") != 1:
        raise ValueError("unsupported HAR beta schema_version")
    model_name = payload.get("model")
    betas = payload["betas"]
    residual_rmse = float(payload["residual_rmse_variance_units"])
    if model_name == "asymmetric_har_rv_v1" or model_name == "asymmetric_downside":
        return HARModel(
            intercept=float(betas["intercept"]),
            beta_daily=float(betas["beta_daily"]),
            beta_weekly=float(betas["beta_weekly"]),
            beta_monthly=float(betas["beta_monthly"]),
            beta_downside=float(betas["beta_downside"]),
            residual_rmse=residual_rmse,
            fit_rows=int(payload.get("fit_on", {}).get("fit_rows", 0)),
        )
    if model_name == "plain_har":
        class PlainHARAdapter:
            def __init__(self, residual_rmse):
                self.residual_rmse = residual_rmse
                self.model_name = "plain_har"

            def forecast(self, rv_daily, rv_weekly, rv_monthly, rv_downside):
                return max(
                    float(betas["intercept"])
                    + float(betas["beta_daily"]) * rv_daily
                    + float(betas["beta_weekly"]) * rv_weekly
                    + float(betas["beta_monthly"]) * rv_monthly,
                    0.0,
                )

        return PlainHARAdapter(residual_rmse)
    if model_name == "harq":
        class HARQAdapter:
            def __init__(self, residual_rmse):
                self.residual_rmse = residual_rmse
                self.model_name = "harq"

            def forecast(self, rv_daily, rv_weekly, rv_monthly, rv_downside, realized_quarticity_daily=0.0):
                return max(
                    float(betas["intercept"])
                    + float(betas["beta_daily"]) * rv_daily
                    + float(betas["beta_daily_quarticity"]) * rv_daily * math.sqrt(max(realized_quarticity_daily, 0.0))
                    + float(betas["beta_weekly"]) * rv_weekly
                    + float(betas["beta_monthly"]) * rv_monthly,
                    0.0,
                )

        return HARQAdapter(residual_rmse)
    if model_name == "har_j":
        class HARJAdapter:
            def __init__(self, residual_rmse):
                self.residual_rmse = residual_rmse
                self.model_name = "har_j"

            def forecast(
                self,
                rv_daily,
                rv_weekly,
                rv_monthly,
                rv_downside,
                realized_quarticity_daily=0.0,
                continuous_variance_daily=None,
                jump_variance_daily=None,
            ):
                continuous = rv_daily if continuous_variance_daily is None else continuous_variance_daily
                jump = 0.0 if jump_variance_daily is None else jump_variance_daily
                return max(
                    float(betas["intercept"])
                    + float(betas["beta_continuous_daily"]) * continuous
                    + float(betas["beta_jump_daily"]) * jump
                    + float(betas["beta_weekly"]) * rv_weekly
                    + float(betas["beta_monthly"]) * rv_monthly,
                    0.0,
                )

        return HARJAdapter(residual_rmse)
    if model_name == "split_semivariance":
        class SplitSemivarianceAdapter:
            def __init__(self, residual_rmse):
                self.residual_rmse = residual_rmse
                self.model_name = "split_semivariance"

            def forecast(self, rv_daily, rv_weekly, rv_monthly, rv_downside):
                rv_upside = max(rv_daily - rv_downside, 0.0)
                return max(
                    float(betas["intercept"])
                    + float(betas["beta_upside"]) * rv_upside
                    + float(betas["beta_downside"]) * rv_downside
                    + float(betas["beta_weekly"]) * rv_weekly
                    + float(betas["beta_monthly"]) * rv_monthly,
                    0.0,
                )

        return SplitSemivarianceAdapter(residual_rmse)
    raise ValueError(f"unsupported HAR model: {model_name}")


def _market_window(day: date) -> tuple[datetime, datetime]:
    close_local = datetime.combine(day, time(12, 0), tzinfo=ET)
    open_local = close_local - timedelta(days=1)
    return open_local.astimezone(timezone.utc), close_local.astimezone(timezone.utc)


def _ratio(numerator: float, denominator: float) -> float:
    if denominator <= 0:
        return math.inf
    return numerator / denominator


def _daily_sigma(rv_forecast: float, residual_rmse: float, z: float) -> float:
    return math.sqrt(max(rv_forecast + z * residual_rmse, 0.0))


def _forecast_with_context(model, feature_context) -> float:
    args = (
        feature_context.rv_daily,
        feature_context.rv_weekly,
        feature_context.rv_monthly,
        feature_context.rv_minus_daily,
    )
    try:
        return max(
            model.forecast(
                *args,
                feature_context.realized_quarticity_daily,
                feature_context.continuous_variance_daily,
                feature_context.jump_variance_daily,
            ),
            0.0,
        )
    except TypeError:
        try:
            return max(model.forecast(*args, feature_context.realized_quarticity_daily), 0.0)
        except TypeError:
            return max(model.forecast(*args), 0.0)


def _window_candles(candles: list[Candle], times: list[datetime], start: datetime, end: datetime) -> list[Candle]:
    lo = bisect.bisect_left(times, start)
    hi = bisect.bisect_left(times, end)
    return candles[lo:hi]


def _resolution_candle(candles: list[Candle], times: list[datetime], close_time: datetime) -> Candle | None:
    index = bisect.bisect_left(times, close_time)
    if index < len(candles) and candles[index].open_time == close_time:
        return candles[index]
    return None


def _candle_at(candles: list[Candle], times: list[datetime], timestamp: datetime) -> Candle | None:
    index = bisect.bisect_left(times, timestamp)
    if index < len(candles) and candles[index].open_time == timestamp:
        return candles[index]
    return None


def build_daily_z_audit_rows(
    daily_rv: list[DailyRV],
    futures_candles: list[Candle],
    model: HARModel,
    *,
    start: date,
    end: date,
    z_values: list[float],
) -> list[DailyZAuditRow]:
    ordered_rv = sorted(daily_rv, key=lambda row: row.day)
    rv_index = {row.day: index for index, row in enumerate(ordered_rv)}
    sorted_futures = sorted(futures_candles, key=lambda candle: candle.open_time)
    futures_times = [candle.open_time for candle in sorted_futures]
    rows: list[DailyZAuditRow] = []

    current = start
    while current <= end:
        history_index = rv_index.get(current)
        if history_index is None or history_index < MONTHLY_LOOKBACK:
            current += timedelta(days=1)
            continue
        window_open, window_close = _market_window(current)
        window = _window_candles(sorted_futures, futures_times, window_open, window_close)
        if not window:
            current += timedelta(days=1)
            continue
        resolution = _resolution_candle(sorted_futures, futures_times, window_close)
        if resolution is None:
            current += timedelta(days=1)
            continue

        feature_context = build_feature_context(ordered_rv, history_index)
        rv_daily = feature_context.rv_daily
        rv_weekly = feature_context.rv_weekly
        rv_monthly = feature_context.rv_monthly
        rv_downside = feature_context.rv_minus_daily
        rv_forecast = _forecast_with_context(model, feature_context)
        start_price = window[0].open
        end_price = resolution.close
        max_high = max(candle.high for candle in window)
        min_low = min(candle.low for candle in window)
        actual_close = math.log(end_price / start_price)
        actual_high = math.log(max_high / start_price)
        actual_low = math.log(start_price / min_low)
        actual_max_abs = max(actual_high, actual_low)

        for z in z_values:
            sigma_daily = _daily_sigma(rv_forecast, model.residual_rmse, z)
            sigma_annual = sigma_daily * math.sqrt(365.0)
            one_sigma = sigma_daily
            terminal_95 = 1.96 * one_sigma
            terminal_99 = 2.576 * one_sigma
            expected_max = math.sqrt(math.pi / 2.0) * one_sigma
            max_95 = 1.96 * expected_max
            max_99 = 2.576 * expected_max

            rows.append(
                DailyZAuditRow(
                    market_day=current,
                    window_open_utc=window_open,
                    window_close_utc=window_close,
                    start_futures_price=start_price,
                    end_futures_price=end_price,
                    rv_daily_lag1=rv_daily,
                    rv_weekly_lag5_avg=rv_weekly,
                    rv_monthly_lag22_avg=rv_monthly,
                    rv_downside_lag1=rv_downside,
                    rv_forecast=rv_forecast,
                    residual_rmse_variance_units=model.residual_rmse,
                    z=z,
                    sigma_annual=sigma_annual,
                    sigma_daily=sigma_daily,
                    model_1sigma_terminal_log_move=one_sigma,
                    model_95_terminal_log_move=terminal_95,
                    model_99_terminal_log_move=terminal_99,
                    model_expected_max_abs_log_move=expected_max,
                    model_95_max_abs_log_move=max_95,
                    model_99_max_abs_log_move=max_99,
                    actual_close_log_move=actual_close,
                    actual_high_log_move=actual_high,
                    actual_low_log_move=actual_low,
                    actual_max_abs_log_move=actual_max_abs,
                    actual_max_abs_to_1sigma=_ratio(actual_max_abs, one_sigma),
                    actual_max_abs_to_95_terminal=_ratio(actual_max_abs, terminal_95),
                    actual_max_abs_to_99_terminal=_ratio(actual_max_abs, terminal_99),
                    actual_max_abs_to_expected_max=_ratio(actual_max_abs, expected_max),
                    actual_max_abs_to_95_max=_ratio(actual_max_abs, max_95),
                    actual_max_abs_to_99_max=_ratio(actual_max_abs, max_99),
                    model_expected_max_to_actual_max=_ratio(expected_max, actual_max_abs),
                    model_95_max_to_actual_max=_ratio(max_95, actual_max_abs),
                    model_99_max_to_actual_max=_ratio(max_99, actual_max_abs),
                )
            )
        current += timedelta(days=1)

    return rows


def build_checkpoint_z_audit_rows(
    daily_rv: list[DailyRV],
    futures_candles: list[Candle],
    model: HARModel,
    *,
    start: date,
    end: date,
    z_values: list[float],
    checkpoint_minutes_to_resolution: list[int],
) -> list[CheckpointZAuditRow]:
    ordered_rv = sorted(daily_rv, key=lambda row: row.day)
    rv_index = {row.day: index for index, row in enumerate(ordered_rv)}
    sorted_futures = sorted(futures_candles, key=lambda candle: candle.open_time)
    futures_times = [candle.open_time for candle in sorted_futures]
    rows: list[CheckpointZAuditRow] = []

    current = start
    while current <= end:
        history_index = rv_index.get(current)
        if history_index is None or history_index < MONTHLY_LOOKBACK:
            current += timedelta(days=1)
            continue
        window_open, window_close = _market_window(current)
        resolution = _resolution_candle(sorted_futures, futures_times, window_close)
        if resolution is None:
            current += timedelta(days=1)
            continue

        feature_context = build_feature_context(ordered_rv, history_index)
        rv_forecast = _forecast_with_context(model, feature_context)

        for minutes_to_resolution in checkpoint_minutes_to_resolution:
            if minutes_to_resolution <= 0 or minutes_to_resolution > 1440:
                continue
            checkpoint_time = window_close - timedelta(minutes=minutes_to_resolution)
            checkpoint = _candle_at(sorted_futures, futures_times, checkpoint_time)
            if checkpoint is None:
                continue
            future_window = _window_candles(sorted_futures, futures_times, checkpoint_time, window_close)
            if not future_window:
                continue

            current_price = checkpoint.open
            max_high = max(candle.high for candle in future_window)
            min_low = min(candle.low for candle in future_window)
            actual_close = math.log(resolution.close / current_price)
            actual_high = math.log(max_high / current_price)
            actual_low = math.log(current_price / min_low)
            actual_max_abs = max(actual_high, actual_low)
            tau = minutes_to_resolution / 1440.0

            for z in z_values:
                sigma_daily = _daily_sigma(rv_forecast, model.residual_rmse, z)
                sigma_remaining = sigma_daily * math.sqrt(tau)
                expected_max = math.sqrt(math.pi / 2.0) * sigma_remaining
                max_95 = 1.96 * expected_max
                max_99 = 2.576 * expected_max
                rows.append(
                    CheckpointZAuditRow(
                        market_day=current,
                        window_open_utc=window_open,
                        window_close_utc=window_close,
                        checkpoint_utc=checkpoint_time,
                        minutes_to_resolution=minutes_to_resolution,
                        current_futures_price=current_price,
                        rv_forecast=rv_forecast,
                        residual_rmse_variance_units=model.residual_rmse,
                        z=z,
                        sigma_daily=sigma_daily,
                        sigma_remaining=sigma_remaining,
                        model_expected_max_abs_log_move=expected_max,
                        model_95_max_abs_log_move=max_95,
                        model_99_max_abs_log_move=max_99,
                        actual_close_log_move=actual_close,
                        actual_high_log_move=actual_high,
                        actual_low_log_move=actual_low,
                        actual_max_abs_log_move=actual_max_abs,
                        actual_max_abs_to_expected_max=_ratio(actual_max_abs, expected_max),
                        actual_max_abs_to_95_max=_ratio(actual_max_abs, max_95),
                        actual_max_abs_to_99_max=_ratio(actual_max_abs, max_99),
                        model_expected_max_to_actual_max=_ratio(expected_max, actual_max_abs),
                        model_95_max_to_actual_max=_ratio(max_95, actual_max_abs),
                        model_99_max_to_actual_max=_ratio(max_99, actual_max_abs),
                    )
                )
        current += timedelta(days=1)

    return rows


def write_daily_z_audit_csv(path: Path, rows: list[DailyZAuditRow]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=DAILY_Z_AUDIT_COLUMNS)
        writer.writeheader()
        for row in rows:
            writer.writerow(asdict(row))


def write_checkpoint_z_audit_csv(path: Path, rows: list[CheckpointZAuditRow]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CHECKPOINT_Z_AUDIT_COLUMNS)
        writer.writeheader()
        for row in rows:
            writer.writerow(asdict(row))


def _coverage(total: int, breaches: int) -> float:
    return math.nan if total == 0 else (total - breaches) / total


def summarize_daily_z_audit(rows: list[DailyZAuditRow]) -> list[dict]:
    out = []
    for z in sorted({row.z for row in rows}):
        group = [row for row in rows if row.z == z]
        days = len(group)
        breach_95 = sum(1 for row in group if row.actual_max_abs_log_move > row.model_95_max_abs_log_move)
        breach_99 = sum(1 for row in group if row.actual_max_abs_log_move > row.model_99_max_abs_log_move)
        out.append(
            {
                "z": z,
                "days": days,
                "breach_95_max": breach_95,
                "breach_99_max": breach_99,
                "breach_95_max_rate": breach_95 / days if days else math.nan,
                "breach_99_max_rate": breach_99 / days if days else math.nan,
                "coverage_95_max": _coverage(days, breach_95),
                "coverage_99_max": _coverage(days, breach_99),
                "median_model_95_to_actual": median(row.model_95_max_to_actual_max for row in group)
                if group
                else math.nan,
                "median_model_99_to_actual": median(row.model_99_max_to_actual_max for row in group)
                if group
                else math.nan,
                "max_actual_to_model_99": max((row.actual_max_abs_to_99_max for row in group), default=math.nan),
            }
        )
    return out


def write_summary_csv(path: Path, rows: list[dict]) -> None:
    fieldnames = [
        "z",
        "days",
        "breach_95_max",
        "breach_99_max",
        "breach_95_max_rate",
        "breach_99_max_rate",
        "coverage_95_max",
        "coverage_99_max",
        "median_model_95_to_actual",
        "median_model_99_to_actual",
        "max_actual_to_model_99",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def write_config_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def z_to_filename(z: float) -> str:
    return f"z_{z:.2f}".replace(".", "_") + ".csv"
