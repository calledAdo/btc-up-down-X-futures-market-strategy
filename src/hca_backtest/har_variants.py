import math
from dataclasses import dataclass
from datetime import date

from src.hca_backtest.har_rv import DailyRV, MONTHLY_LOOKBACK, WEEKLY_LOOKBACK, _solve_symmetric_system


HAR_VARIANTS = {
    "asymmetric_downside": "RV_daily + RV_weekly + RV_monthly + RV_downside",
    "har_j": "continuous_variance_daily + jump_variance_daily + RV_weekly + RV_monthly",
    "harq": "RV_daily + RV_daily*sqrt(RQ_daily) + RV_weekly + RV_monthly",
    "plain_har": "RV_daily + RV_weekly + RV_monthly",
    "split_semivariance": "RV_upside + RV_downside + RV_weekly + RV_monthly",
}


@dataclass(frozen=True)
class HARVariantModel:
    variant: str
    betas: dict[str, float]
    residual_rmse: float
    fit_rows: int

    def forecast_from_history(self, history: list[DailyRV], as_of_index: int) -> float:
        features = _features_for_variant(self.variant, history, as_of_index)
        return max(sum(self.betas[name] * value for name, value in features), 0.0)


def _features_for_variant(variant: str, history: list[DailyRV], as_of_index: int) -> list[tuple[str, float]]:
    if as_of_index < MONTHLY_LOOKBACK:
        raise ValueError(f"need at least {MONTHLY_LOOKBACK} prior days, have {as_of_index}")
    rv_daily = history[as_of_index - 1].rv
    rv_downside = history[as_of_index - 1].rv_minus
    rv_upside = history[as_of_index - 1].rv_plus
    continuous_daily = history[as_of_index - 1].continuous_variance
    jump_daily = history[as_of_index - 1].jump_variance
    rq_daily = max(history[as_of_index - 1].realized_quarticity, 0.0)
    rv_weekly = sum(history[as_of_index - k].rv for k in range(1, WEEKLY_LOOKBACK + 1)) / WEEKLY_LOOKBACK
    rv_monthly = sum(history[as_of_index - k].rv for k in range(1, MONTHLY_LOOKBACK + 1)) / MONTHLY_LOOKBACK
    if variant == "plain_har":
        return [
            ("intercept", 1.0),
            ("beta_daily", rv_daily),
            ("beta_weekly", rv_weekly),
            ("beta_monthly", rv_monthly),
        ]
    if variant == "harq":
        return [
            ("intercept", 1.0),
            ("beta_daily", rv_daily),
            ("beta_daily_quarticity", rv_daily * math.sqrt(rq_daily)),
            ("beta_weekly", rv_weekly),
            ("beta_monthly", rv_monthly),
        ]
    if variant == "har_j":
        return [
            ("intercept", 1.0),
            ("beta_continuous_daily", continuous_daily),
            ("beta_jump_daily", jump_daily),
            ("beta_weekly", rv_weekly),
            ("beta_monthly", rv_monthly),
        ]
    if variant == "asymmetric_downside":
        return [
            ("intercept", 1.0),
            ("beta_daily", rv_daily),
            ("beta_weekly", rv_weekly),
            ("beta_monthly", rv_monthly),
            ("beta_downside", rv_downside),
        ]
    if variant == "split_semivariance":
        return [
            ("intercept", 1.0),
            ("beta_upside", rv_upside),
            ("beta_downside", rv_downside),
            ("beta_weekly", rv_weekly),
            ("beta_monthly", rv_monthly),
        ]
    raise ValueError(f"unknown HAR variant: {variant}")


def _build_xy(
    variant: str,
    history: list[DailyRV],
    *,
    target_start: date | None = None,
    target_end: date | None = None,
) -> tuple[list[str], list[list[float]], list[float]]:
    names: list[str] | None = None
    X: list[list[float]] = []
    y: list[float] = []
    for index in range(MONTHLY_LOOKBACK, len(history)):
        target_day = history[index].day
        if target_start is not None and target_day < target_start:
            continue
        if target_end is not None and target_day > target_end:
            continue
        features = _features_for_variant(variant, history, index)
        if names is None:
            names = [name for name, _ in features]
        X.append([value for _, value in features])
        y.append(history[index].rv)
    return names or [], X, y


def fit_variant(
    variant: str,
    history: list[DailyRV],
    *,
    target_start: date | None = None,
    target_end: date | None = None,
) -> HARVariantModel:
    if variant not in HAR_VARIANTS:
        raise ValueError(f"unknown HAR variant: {variant}")
    ordered = sorted(history, key=lambda row: row.day)
    names, X, y = _build_xy(variant, ordered, target_start=target_start, target_end=target_end)
    if len(X) < len(names) + 1:
        raise ValueError(f"not enough rows to fit {variant}")
    p = len(names)
    xtx = [[0.0] * p for _ in range(p)]
    xty = [0.0] * p
    for row, target in zip(X, y):
        for i in range(p):
            xty[i] += row[i] * target
            for j in range(p):
                xtx[i][j] += row[i] * row[j]
    beta_values = _solve_symmetric_system(xtx, xty)
    betas = dict(zip(names, beta_values))
    sse = 0.0
    for row, target in zip(X, y):
        pred = max(sum(beta * value for beta, value in zip(beta_values, row)), 0.0)
        sse += (target - pred) ** 2
    return HARVariantModel(
        variant=variant,
        betas=betas,
        residual_rmse=math.sqrt(sse / len(X)),
        fit_rows=len(X),
    )


def forecast_by_day(model: HARVariantModel, history: list[DailyRV]) -> dict[date, float]:
    ordered = sorted(history, key=lambda row: row.day)
    forecasts = {}
    for index in range(MONTHLY_LOOKBACK, len(ordered)):
        forecasts[ordered[index].day] = model.forecast_from_history(ordered, index)
    return forecasts


def forecast_loss(
    history: list[DailyRV],
    forecasts: dict[date, float],
    *,
    start: date,
    end: date,
    floor: float = 1e-12,
) -> dict[str, float | int]:
    errors = []
    abs_errors = []
    qlikes = []
    actuals = []
    preds = []
    for row in sorted(history, key=lambda item: item.day):
        if row.day < start or row.day > end or row.day not in forecasts:
            continue
        actual = max(row.rv, floor)
        pred = max(forecasts[row.day], floor)
        error = actual - pred
        errors.append(error)
        abs_errors.append(abs(error))
        ratio = actual / pred
        qlikes.append(ratio - math.log(ratio) - 1.0)
        actuals.append(actual)
        preds.append(pred)
    count = len(errors)
    return {
        "rows": count,
        "rmse": math.sqrt(sum(error * error for error in errors) / count) if count else math.nan,
        "mae": sum(abs_errors) / count if count else math.nan,
        "qlike": sum(qlikes) / count if count else math.nan,
        "mean_rv_forecast": sum(preds) / count if count else math.nan,
        "mean_actual_rv": sum(actuals) / count if count else math.nan,
    }


def model_to_payload(model: HARVariantModel, *, fit_start: date, fit_end: date) -> dict:
    return {
        "schema_version": 1,
        "model": model.variant,
        "formula": HAR_VARIANTS[model.variant],
        "fit_on": {
            "fit_window_start": str(fit_start),
            "fit_window_end": str(fit_end),
            "fit_rows": model.fit_rows,
        },
        "betas": model.betas,
        "residual_rmse_variance_units": model.residual_rmse,
    }
