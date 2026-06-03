"""Asymmetric HAR-RV volatility forecaster (spec §4).

One forecast feeds N(d2), the excursion gate, and Signal D — never recomputed
differently in different places. The asymmetry comes from an extra downside-
semivariance term, letting the fit estimate whether recent downside moves carry
incremental information beyond total realized variance.

Betas are fit once on the research split (lockbox) and then frozen.
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from math import log, pi, sqrt

from src.hca_backtest.models import Candle
from src.hca_backtest.time_utils import ET

# Number of 5-minute bars per day on a 24/7 venue.
BARS_PER_DAY = 24 * 12

# Standard HAR lookback windows in days.
WEEKLY_LOOKBACK = 5
MONTHLY_LOOKBACK = 22
MIN_HISTORY_FOR_FIT = MONTHLY_LOOKBACK + 1


@dataclass(frozen=True)
class DailyRV:
    day: date
    rv: float          # sum of squared 5-min log returns
    rv_minus: float    # same restricted to negative returns
    realized_quarticity: float = 0.0
    bipower_variation: float = 0.0

    @property
    def rv_plus(self) -> float:
        """Upside semivariance: total RV minus downside semivariance."""
        return max(self.rv - self.rv_minus, 0.0)

    @property
    def jump_variance(self) -> float:
        return max(self.rv - self.bipower_variation, 0.0)

    @property
    def continuous_variance(self) -> float:
        return min(self.rv, self.bipower_variation) if self.bipower_variation > 0 else self.rv


@dataclass(frozen=True)
class HARModel:
    intercept: float
    beta_daily: float
    beta_weekly: float
    beta_monthly: float
    beta_downside: float
    residual_rmse: float  # in RV (variance) units
    fit_rows: int = 0

    def forecast(
        self,
        rv_daily: float,
        rv_weekly: float,
        rv_monthly: float,
        rv_minus_daily: float,
    ) -> float:
        return (
            self.intercept
            + self.beta_daily * rv_daily
            + self.beta_weekly * rv_weekly
            + self.beta_monthly * rv_monthly
            + self.beta_downside * rv_minus_daily
        )


@dataclass(frozen=True)
class HARFeatureContext:
    rv_daily: float
    rv_weekly: float
    rv_monthly: float
    rv_minus_daily: float
    realized_quarticity_daily: float
    continuous_variance_daily: float
    jump_variance_daily: float


def aggregate_5min_closes(one_min_candles: list[Candle]) -> list[tuple[datetime, float]]:
    """Pick the close of each 5-minute boundary from 1-min candles."""
    out: list[tuple[datetime, float]] = []
    for candle in sorted(one_min_candles, key=lambda item: item.open_time):
        minute = candle.open_time.minute
        if minute % 5 == 4:  # close of the 5-min bucket starting at minute 0/5/10/...
            out.append((candle.open_time, candle.close))
    return out


def daily_realized_variance(closes_5m: list[tuple[datetime, float]]) -> list[DailyRV]:
    """Compute daily RV from globally ordered 5-min closes.

    Each return is assigned to the UTC day where the return ends. That preserves
    the cross-midnight return from the prior day's final close into the new
    day's first 5-minute close.
    """
    by_day: dict[date, tuple[float, float, float, float, int]] = {}
    sorted_closes = sorted(closes_5m, key=lambda item: item[0])
    previous_return_by_day: dict[date, float] = {}
    mu1_squared_inverse = pi / 2.0
    for (prev_ts, prev), (curr_ts, curr) in zip(sorted_closes, sorted_closes[1:]):
        day = curr_ts.astimezone(timezone.utc).date() if curr_ts.tzinfo else curr_ts.date()
        if prev <= 0 or curr <= 0:
            raise ValueError(f"non-positive price on {day}")
        r = log(curr / prev)
        rv, rv_minus, sum_r4, bpv_sum, count = by_day.get(day, (0.0, 0.0, 0.0, 0.0, 0))
        rv += r * r
        sum_r4 += r ** 4
        previous_return = previous_return_by_day.get(day)
        if previous_return is not None:
            bpv_sum += abs(r) * abs(previous_return)
        previous_return_by_day[day] = r
        if r < 0:
            rv_minus += r * r
        by_day[day] = (rv, rv_minus, sum_r4, bpv_sum, count + 1)

    return [
        DailyRV(
            day=day,
            rv=rv,
            rv_minus=rv_minus,
            realized_quarticity=(count / 3.0) * sum_r4,
            bipower_variation=mu1_squared_inverse * bpv_sum,
        )
        for day, (rv, rv_minus, sum_r4, bpv_sum, count) in sorted(by_day.items())
    ]


def _polymarket_window_label(timestamp: datetime) -> date:
    """Return the ET-noon close date for a return ending at ``timestamp``."""
    aware = timestamp if timestamp.tzinfo else timestamp.replace(tzinfo=timezone.utc)
    local = aware.astimezone(ET)
    label = local.date()
    if local.timetz() >= time(12, 0, tzinfo=ET):
        label = label + timedelta(days=1)
    return label


def polymarket_window_realized_variance(
    closes_5m: list[tuple[datetime, float]],
    *,
    min_returns_per_window: int = BARS_PER_DAY,
) -> list[DailyRV]:
    """Compute RV on Polymarket BTC daily windows: P-1 12:00 ET -> P 12:00 ET.

    The label ``P`` is the title/resolution date. The first partial window is
    dropped unless it has the full 288 five-minute returns expected in 24/7 BTC
    data. That prevents a raw-data start at 2021-11-01 from becoming a bogus
    complete ``2021-11-01`` RV observation, which would require 2021-10-31
    noon-ET data.
    """
    by_day: dict[date, tuple[float, float, float, float, int]] = {}
    sorted_closes = sorted(closes_5m, key=lambda item: item[0])
    previous_return_by_day: dict[date, float] = {}
    mu1_squared_inverse = pi / 2.0
    for (prev_ts, prev), (curr_ts, curr) in zip(sorted_closes, sorted_closes[1:]):
        if prev <= 0 or curr <= 0:
            raise ValueError("non-positive price")
        label = _polymarket_window_label(curr_ts)
        r = log(curr / prev)
        rv, rv_minus, sum_r4, bpv_sum, count = by_day.get(label, (0.0, 0.0, 0.0, 0.0, 0))
        rv += r * r
        sum_r4 += r ** 4
        previous_return = previous_return_by_day.get(label)
        if previous_return is not None:
            bpv_sum += abs(r) * abs(previous_return)
        previous_return_by_day[label] = r
        if r < 0:
            rv_minus += r * r
        by_day[label] = (rv, rv_minus, sum_r4, bpv_sum, count + 1)

    rows = [
        DailyRV(
            day=day,
            rv=rv,
            rv_minus=rv_minus,
            realized_quarticity=(count / 3.0) * sum_r4,
            bipower_variation=mu1_squared_inverse * bpv_sum,
        )
        for day, (rv, rv_minus, sum_r4, bpv_sum, count) in sorted(by_day.items())
        if count >= min_returns_per_window
    ]
    return rows


def _build_design_matrix(
    history: list[DailyRV],
    *,
    target_start: date | None = None,
    target_end: date | None = None,
) -> tuple[list[list[float]], list[float]]:
    """Build (X, y) for the HAR regression.

    Row t uses information from days t-1 (daily, downside), t-5..t-1 (weekly),
    and t-22..t-1 (monthly) to predict RV on day t.
    """
    X: list[list[float]] = []
    y: list[float] = []
    for t in range(MONTHLY_LOOKBACK, len(history)):
        target_day = history[t].day
        if target_start is not None and target_day < target_start:
            continue
        if target_end is not None and target_day > target_end:
            continue
        rv_daily = history[t - 1].rv
        rv_weekly = sum(history[t - k].rv for k in range(1, WEEKLY_LOOKBACK + 1)) / WEEKLY_LOOKBACK
        rv_monthly = sum(history[t - k].rv for k in range(1, MONTHLY_LOOKBACK + 1)) / MONTHLY_LOOKBACK
        rv_minus_daily = history[t - 1].rv_minus
        X.append([1.0, rv_daily, rv_weekly, rv_monthly, rv_minus_daily])
        y.append(history[t].rv)
    return X, y


def _solve_symmetric_system(matrix: list[list[float]], rhs: list[float]) -> list[float]:
    """Gauss-Jordan with partial pivoting on a 5x5 symmetric positive-definite system."""
    n = len(rhs)
    augmented = [row[:] + [rhs[i]] for i, row in enumerate(matrix)]
    for col in range(n):
        pivot_row = max(range(col, n), key=lambda r: abs(augmented[r][col]))
        if abs(augmented[pivot_row][col]) < 1e-18:
            raise ValueError("singular normal-equations matrix")
        augmented[col], augmented[pivot_row] = augmented[pivot_row], augmented[col]
        pivot = augmented[col][col]
        for j in range(col, n + 1):
            augmented[col][j] /= pivot
        for r in range(n):
            if r == col:
                continue
            factor = augmented[r][col]
            for j in range(col, n + 1):
                augmented[r][j] -= factor * augmented[col][j]
    return [augmented[i][n] for i in range(n)]


def fit_har(
    history: list[DailyRV],
    *,
    target_start: date | None = None,
    target_end: date | None = None,
) -> HARModel:
    """OLS fit of the asymmetric HAR-RV model. **Fit once on research split.**"""
    if len(history) < MIN_HISTORY_FOR_FIT + 1:
        raise ValueError(
            f"need at least {MIN_HISTORY_FOR_FIT + 1} days of RV history, got {len(history)}"
        )
    ordered_history = sorted(history, key=lambda row: row.day)
    X, y = _build_design_matrix(
        ordered_history,
        target_start=target_start,
        target_end=target_end,
    )
    if len(X) < 6:
        raise ValueError("not enough HAR rows to fit (need >= 6)")

    # Normal equations: (X^T X) beta = X^T y, solved by Gauss-Jordan.
    p = len(X[0])
    xtx = [[0.0] * p for _ in range(p)]
    xty = [0.0] * p
    for row, target in zip(X, y):
        for i in range(p):
            xty[i] += row[i] * target
            for j in range(p):
                xtx[i][j] += row[i] * row[j]
    beta = _solve_symmetric_system(xtx, xty)

    # Residual RMSE in variance units.
    sse = 0.0
    for row, target in zip(X, y):
        pred = sum(b * x for b, x in zip(beta, row))
        sse += (target - pred) ** 2
    rmse = sqrt(sse / len(X))

    return HARModel(
        intercept=beta[0],
        beta_daily=beta[1],
        beta_weekly=beta[2],
        beta_monthly=beta[3],
        beta_downside=beta[4],
        residual_rmse=rmse,
        fit_rows=len(X),
    )


def build_features(history: list[DailyRV], as_of_index: int) -> tuple[float, float, float, float]:
    """Return (rv_daily, rv_weekly, rv_monthly, rv_minus_daily) for forecasting day t.

    `as_of_index` is the index of the day being forecast; features look only at
    strictly earlier days, so no leakage.
    """
    context = build_feature_context(history, as_of_index)
    return context.rv_daily, context.rv_weekly, context.rv_monthly, context.rv_minus_daily


def build_feature_context(history: list[DailyRV], as_of_index: int) -> HARFeatureContext:
    """Return HAR features plus realized quarticity for variants like HARQ."""
    if as_of_index < MONTHLY_LOOKBACK:
        raise ValueError(f"need at least {MONTHLY_LOOKBACK} prior days, have {as_of_index}")
    lag1 = history[as_of_index - 1]
    rv_daily = lag1.rv
    rv_weekly = sum(history[as_of_index - k].rv for k in range(1, WEEKLY_LOOKBACK + 1)) / WEEKLY_LOOKBACK
    rv_monthly = sum(history[as_of_index - k].rv for k in range(1, MONTHLY_LOOKBACK + 1)) / MONTHLY_LOOKBACK
    rv_minus_daily = lag1.rv_minus
    return HARFeatureContext(
        rv_daily=rv_daily,
        rv_weekly=rv_weekly,
        rv_monthly=rv_monthly,
        rv_minus_daily=rv_minus_daily,
        realized_quarticity_daily=lag1.realized_quarticity,
        continuous_variance_daily=lag1.continuous_variance,
        jump_variance_daily=lag1.jump_variance,
    )


def sigma_final(
    rv_forecast: float,
    residual_rmse: float,
    *,
    z: float = 1.0,
    ai_multiplier: float = 1.0,
) -> float:
    """Annualize, upper-band, then apply the AI regime multiplier (§4.4).

    rv_forecast and residual_rmse are in *daily-variance* units. We add the band
    in variance space (conservative), then annualize the result.
    """
    if rv_forecast < 0:
        rv_forecast = 0.0
    banded_variance = rv_forecast + z * residual_rmse
    sigma_annual = sqrt(max(banded_variance, 0.0)) * sqrt(365.0)
    return sigma_annual * ai_multiplier
