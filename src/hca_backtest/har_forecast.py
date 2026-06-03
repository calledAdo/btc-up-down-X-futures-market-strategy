from pathlib import Path

from src.hca_backtest.har_rv import DailyRV, MONTHLY_LOOKBACK, build_feature_context, sigma_final
from src.hca_backtest.z_audit import load_z_audit_model_json


def load_har_model_json(path: str | Path):
    return load_z_audit_model_json(path)


def forecast_sigma_by_day(
    history: list[DailyRV],
    model,
    *,
    z: float = 1.0,
    ai_multiplier: float = 1.0,
) -> dict:
    ordered = sorted(history, key=lambda row: row.day)
    forecasts = {}
    for index in range(MONTHLY_LOOKBACK, len(ordered)):
        feature_context = build_feature_context(ordered, index)
        args = (
            feature_context.rv_daily,
            feature_context.rv_weekly,
            feature_context.rv_monthly,
            feature_context.rv_minus_daily,
        )
        try:
            rv_forecast = model.forecast(
                *args,
                feature_context.realized_quarticity_daily,
                feature_context.continuous_variance_daily,
                feature_context.jump_variance_daily,
            )
        except TypeError:
            try:
                rv_forecast = model.forecast(*args, feature_context.realized_quarticity_daily)
            except TypeError:
                rv_forecast = model.forecast(*args)
        forecasts[ordered[index].day] = sigma_final(
            rv_forecast,
            model.residual_rmse,
            z=z,
            ai_multiplier=ai_multiplier,
        )
    return forecasts
