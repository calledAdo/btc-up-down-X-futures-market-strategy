# z Calibration Note

This note records the current decision on the HAR-RV conservative band
multiplier `z`.

## Current Implementation

The code does not implement:

```text
sigma_band = sigma_annual + z * sigma_residual
```

It implements the band in daily variance units:

```text
RV_band = max(RV_forecast, 0) + z * RMSE_RV
sigma_final = sqrt(RV_band) * sqrt(365) * ai_multiplier
```

This is deliberate unless changed by a later spec. The HAR regression target is
daily realized variance, so the fitted residual RMSE is naturally in daily
variance units.

## Why z Needs Calibration

With the current fitted betas, `RMSE_RV` is large relative to the median
`RV_forecast`. At `z = 1` and `ai_multiplier = 1`, the RMSE cushion contributes
most of the typical `RV_band`, so `sigma_final` behaves more like a conservative
volatility floor than a high-resolution daily forecast.

That can be acceptable for survival-first sizing, but it should be an explicit
tradeoff rather than an accidental default.

## Calibration Rule

`z` should be calibrated once on the research split using coverage, not P&L.
Do not tune it on validation or holdout.

Recommended grid:

```text
z in {0.00, 0.25, 0.50, 0.75, 1.00, 1.25, 1.50}
```

For each `z`, compute:

```text
terminal 95% breach rate
terminal 99% breach rate
intraday max 95% breach rate
intraday max 99% breach rate
worst overshoot ratio
median model_expected_max / actual_max_abs
```

Selection rule:

```text
Pick the smallest z that satisfies the predeclared survival coverage target,
then freeze it before validation.
```

A reasonable starting target is:

```text
intraday max 99% breach rate <= 1.0% to 1.5%
intraday max 95% breach rate <= 5.0% to 6.0%
no obvious cluster of large underpredictions
```

Among passing values, prefer the smallest `z` to avoid unnecessary capital
inefficiency.

## Formula Change Warning

Switching to the analyst's volatility-space formula:

```text
sigma_band = sqrt(RV_forecast) * sqrt(365)
           + z * sqrt(RMSE_RV) * sqrt(365)
```

would be more conservative than the current variance-space formula and would
invalidate prior volatility-audit conclusions. Do not change formulas without
rerunning the full research-period coverage table and updating the spec.
