import csv
import json
import math
from dataclasses import asdict, dataclass, fields
from datetime import date
from pathlib import Path
from statistics import median

from src.hca_backtest.har_rv import DailyRV
from src.hca_backtest.har_variants import (
    HAR_VARIANTS,
    HARVariantModel,
    fit_variant,
    forecast_by_day,
    forecast_loss,
    model_to_payload,
)
from src.hca_backtest.models import Candle
from src.hca_backtest.z_audit import DailyZAuditRow, build_daily_z_audit_rows, write_daily_z_audit_csv, z_to_filename


@dataclass(frozen=True)
class VariantSummaryRow:
    variant: str
    split: str
    z: float
    forecast_rmse: float
    forecast_mae: float
    forecast_qlike: float
    days: int
    breach_95_max_rate: float
    breach_99_max_rate: float
    median_model_95_to_actual: float
    median_model_99_to_actual: float
    max_actual_to_model_99: float


SUMMARY_COLUMNS = [field.name for field in fields(VariantSummaryRow)]


def fit_variants(
    daily_rv: list[DailyRV],
    *,
    fit_start: date,
    fit_end: date,
    variants: list[str] | None = None,
) -> list[HARVariantModel]:
    return [
        fit_variant(variant, daily_rv, target_start=fit_start, target_end=fit_end)
        for variant in (variants or sorted(HAR_VARIANTS))
    ]


def variant_to_har_like_model(model: HARVariantModel):
    class Adapter:
        residual_rmse = model.residual_rmse

        def forecast(self, rv_daily, rv_weekly, rv_monthly, rv_downside):
            rv_upside = max(rv_daily - rv_downside, 0.0)
            if model.variant == "plain_har":
                return max(
                    model.betas["intercept"]
                    + model.betas["beta_daily"] * rv_daily
                    + model.betas["beta_weekly"] * rv_weekly
                    + model.betas["beta_monthly"] * rv_monthly,
                    0.0,
                )
            if model.variant == "asymmetric_downside":
                return max(
                    model.betas["intercept"]
                    + model.betas["beta_daily"] * rv_daily
                    + model.betas["beta_weekly"] * rv_weekly
                    + model.betas["beta_monthly"] * rv_monthly
                    + model.betas["beta_downside"] * rv_downside,
                    0.0,
                )
            if model.variant == "split_semivariance":
                return max(
                    model.betas["intercept"]
                    + model.betas["beta_upside"] * rv_upside
                    + model.betas["beta_downside"] * rv_downside
                    + model.betas["beta_weekly"] * rv_weekly
                    + model.betas["beta_monthly"] * rv_monthly,
                    0.0,
                )
            raise ValueError(f"unknown HAR variant: {model.variant}")

    return Adapter()


def _summarize_rows(
    *,
    variant: str,
    split: str,
    z: float,
    rows: list[DailyZAuditRow],
    loss: dict,
) -> VariantSummaryRow:
    days = len(rows)
    breach_95 = sum(row.actual_max_abs_log_move > row.model_95_max_abs_log_move for row in rows)
    breach_99 = sum(row.actual_max_abs_log_move > row.model_99_max_abs_log_move for row in rows)
    return VariantSummaryRow(
        variant=variant,
        split=split,
        z=z,
        forecast_rmse=float(loss["rmse"]),
        forecast_mae=float(loss["mae"]),
        forecast_qlike=float(loss["qlike"]),
        days=days,
        breach_95_max_rate=breach_95 / days if days else math.nan,
        breach_99_max_rate=breach_99 / days if days else math.nan,
        median_model_95_to_actual=median(row.model_95_max_to_actual_max for row in rows) if rows else math.nan,
        median_model_99_to_actual=median(row.model_99_max_to_actual_max for row in rows) if rows else math.nan,
        max_actual_to_model_99=max((row.actual_max_abs_to_99_max for row in rows), default=math.nan),
    )


def write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def write_dict_rows_csv(path: Path, rows: list[dict]) -> None:
    fieldnames = list(rows[0].keys()) if rows else []
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def write_summary_csv(path: Path, rows: list[VariantSummaryRow]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=SUMMARY_COLUMNS)
        writer.writeheader()
        for row in rows:
            writer.writerow(asdict(row))


def run_har_variant_audit(
    *,
    daily_rv: list[DailyRV],
    futures_candles: list[Candle],
    output_root: Path,
    fit_start: date,
    fit_end: date,
    research_start: date,
    research_end: date,
    validation_start: date,
    validation_end: date,
    z_values: list[float],
) -> dict[str, int | Path]:
    models = fit_variants(daily_rv, fit_start=fit_start, fit_end=fit_end)
    forecast_loss_rows: list[dict] = []
    summary_rows: list[VariantSummaryRow] = []

    write_json(
        output_root / "config.json",
        {
            "fit_start": str(fit_start),
            "fit_end": str(fit_end),
            "research_start": str(research_start),
            "research_end": str(research_end),
            "validation_start": str(validation_start),
            "validation_end": str(validation_end),
            "z_values": z_values,
            "rv_sampling": "5-minute closes aggregated from Binance BTCUSDT USD-M futures 1m klines",
            "variants": HAR_VARIANTS,
        },
    )

    for model in models:
        write_json(output_root / "betas" / f"{model.variant}.json", model_to_payload(model, fit_start=fit_start, fit_end=fit_end))
        forecasts = forecast_by_day(model, daily_rv)
        for split_name, split_start, split_end in [
            ("research", research_start, research_end),
            ("validation", validation_start, validation_end),
            ("combined", research_start, validation_end),
        ]:
            loss = forecast_loss(daily_rv, forecasts, start=split_start, end=split_end)
            forecast_loss_rows.append({"variant": model.variant, "split": split_name, **loss})

        adapter = variant_to_har_like_model(model)
        for split_name, split_start, split_end in [
            ("research", research_start, research_end),
            ("validation", validation_start, validation_end),
        ]:
            rows = build_daily_z_audit_rows(
                daily_rv,
                futures_candles,
                adapter,
                start=split_start,
                end=split_end,
                z_values=z_values,
            )
            for z in z_values:
                z_rows = [row for row in rows if row.z == z]
                write_daily_z_audit_csv(
                    output_root / "displacement_audit" / split_name / f"{model.variant}_{z_to_filename(z)}",
                    z_rows,
                )
                loss = forecast_loss(daily_rv, forecasts, start=split_start, end=split_end)
                summary_rows.append(
                    _summarize_rows(variant=model.variant, split=split_name, z=z, rows=z_rows, loss=loss)
                )

    for split_name in ["research", "validation", "combined"]:
        write_dict_rows_csv(
            output_root / "forecast_loss" / f"{split_name}.csv",
            [row for row in forecast_loss_rows if row["split"] == split_name],
        )
    write_dict_rows_csv(output_root / "forecast_loss" / "all.csv", forecast_loss_rows)
    write_summary_csv(output_root / "summary.csv", summary_rows)
    return {
        "output_root": output_root,
        "variants": len(models),
        "summary_rows": len(summary_rows),
    }
