import csv
import json
import math
from bisect import bisect_right
from pathlib import Path

from src.hca_backtest.binance import nearest_funding_at_or_before
from src.hca_backtest.models import Candle, FundingRate, PolymarketMarket, PricePoint
from src.hca_backtest.pricing import binary_fair_probability, compute_basis_bps
from src.hca_backtest.signals import SOURCE2_CONFIRM_THRESHOLD, SOURCE2_WEIGHTS, signal_a, signal_b, signal_c, signal_d


DEFAULT_FEE_SCHEDULE = {
    "polymarket": {
        "market_category": "crypto",
        "maker_fee_rate": 0.0,
        "taker_fee_rate": 0.07,
        "fee_formula": "shares * fee_rate * price * (1 - price)",
        "charged_side": "taker",
        "source_url": "https://docs.polymarket.com/polymarket-learn/trading/fees",
        "notes": (
            "Polymarket crypto markets use a taker-only fee curve. "
            "Fee parameters are market-specific and should be verified with "
            "getClobMarketInfo(conditionID) before live trading."
        ),
    },
    "binance_usdm_futures": {
        "symbol": "BTCUSDT",
        "maker_fee_rate": 0.0002,
        "taker_fee_rate": 0.0005,
        "funding_interval_hours": 8,
        "fee_formula": "notional * commission_rate",
        "source_url": "https://www.binance.com/en/fee/futureFee",
        "commission_api_url": (
            "https://developers.binance.com/docs/derivatives/usds-margined-futures/account/rest-api/User-Commission-Rate"
        ),
        "notes": (
            "Defaults are VIP-0 style USD-M futures assumptions used for backtests. "
            "Actual account fees can differ by VIP tier, BNB discount, referral, "
            "symbol, and promotion; query User Commission Rate for live trading."
        ),
    },
}


MARKET_CSV_COLUMNS = [
    "timestamp_utc",
    "spot_open",
    "spot_high",
    "spot_low",
    "spot_close",
    "futures_open",
    "futures_high",
    "futures_low",
    "futures_close",
    "mark_open",
    "mark_high",
    "mark_low",
    "mark_close",
    "funding_rate",
    "poly_up_price",
    "poly_down_price",
    "poly_sum",
    "basis_bps",
    "minutes_to_resolution",
    "funding_adjusted_forward",
    "years_to_resolution",
    "fair_up_price",
    "fair_down_price",
    "up_edge",
    "down_edge",
    "sigma_remaining",
    "model_expected_max_abs_log_move",
    "model_95_max_abs_log_move",
    "model_99_max_abs_log_move",
    "displacement_log",
    "displacement_pct",
    "intended_direction",
    "insurance_side",
    "insurance_market_price",
    "source1_edge",
    "rsi_14_5m",
    "sig_a",
    "funding_mean_30",
    "funding_std_30",
    "funding_z",
    "sig_b",
    "flow_buy_volume",
    "flow_sell_volume",
    "flow_imbalance",
    "sig_c",
    "elapsed_minutes",
    "elapsed_hours",
    "stretch",
    "sig_d",
    "source2_confirm_count",
    "source2_score",
    "maintenance_margin_rate",
    "leverage_buffer",
    "strategy_max_leverage",
    "max_leverage_expected",
    "max_leverage_95",
    "max_leverage_99",
    "recommended_leverage",
    "approx_liquidation_move",
    "liq_safety_ratio_expected",
    "liq_safety_ratio_95",
    "liq_safety_ratio_99",
]


def _index_candles(candles: list[Candle]) -> dict:
    return {candle.open_time: candle for candle in candles}


def _price_by_minute(points: list[PricePoint]) -> dict:
    by_minute = {}
    for point in sorted(points, key=lambda item: item.timestamp):
        minute = point.timestamp.replace(second=0, microsecond=0)
        by_minute[minute] = point.price
    return by_minute


def _candle_fields(prefix: str, candle: Candle) -> dict:
    return {
        f"{prefix}_open": candle.open,
        f"{prefix}_high": candle.high,
        f"{prefix}_low": candle.low,
        f"{prefix}_close": candle.close,
    }


def _empty_strategy_fields() -> dict:
    return {
        "displacement_log": "",
        "displacement_pct": "",
        "intended_direction": "",
        "insurance_side": "",
        "insurance_market_price": "",
        "source1_edge": "",
        "rsi_14_5m": "",
        "sig_a": "",
        "funding_mean_30": "",
        "funding_std_30": "",
        "funding_z": "",
        "sig_b": "",
        "flow_buy_volume": "",
        "flow_sell_volume": "",
        "flow_imbalance": "",
        "sig_c": "",
        "elapsed_minutes": "",
        "elapsed_hours": "",
        "stretch": "",
        "sig_d": "",
        "source2_confirm_count": "",
        "source2_score": "",
    }


def _build_five_min_close_index(candles: list[Candle]) -> tuple[list, list[float]]:
    sorted_candles = sorted(candles, key=lambda candle: candle.open_time)
    times = [candle.open_time for candle in sorted_candles if candle.open_time.minute % 5 == 4]
    closes = [candle.close for candle in sorted_candles if candle.open_time.minute % 5 == 4]
    return times, closes


def _rsi_at(five_min_times: list, five_min_closes: list[float], timestamp, period: int) -> float | None:
    idx = bisect_right(five_min_times, timestamp)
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


def _trailing_candles(futures_by_time: dict, timestamp, window: int) -> list[Candle] | None:
    rows = []
    from datetime import timedelta

    for offset in range(window - 1, -1, -1):
        candle = futures_by_time.get(timestamp - timedelta(minutes=offset))
        if candle is None:
            return None
        rows.append(candle)
    return rows


def _funding_window_and_stats(
    funding_rates: list[FundingRate], timestamp, window: int
) -> tuple[list[float], float, float, float] | None:
    eligible = [rate.rate for rate in funding_rates if rate.funding_time <= timestamp]
    if len(eligible) < window:
        return None
    trailing = eligible[-window:]
    current = trailing[-1]
    mean = sum(trailing) / len(trailing)
    variance = sum((value - mean) ** 2 for value in trailing) / len(trailing)
    std = variance ** 0.5
    z = 0.0 if std == 0 else (current - mean) / std
    return trailing, mean, std, z


def _flow_fields(window: list[Candle] | None) -> tuple[float, float, float] | None:
    if window is None:
        return None
    buy_volume = 0.0
    sell_volume = 0.0
    for candle in window:
        if candle.taker_buy_volume is None:
            return None
        buy_volume += candle.taker_buy_volume
        sell_volume += candle.volume - candle.taker_buy_volume
    denom = buy_volume + sell_volume
    imbalance = 0.0 if denom == 0 else (buy_volume - sell_volume) / denom
    return buy_volume, sell_volume, imbalance


def _strategy_fields(
    *,
    market: PolymarketMarket,
    futures: Candle,
    funding_rates: list[FundingRate],
    futures_by_time: dict,
    five_min_times: list,
    five_min_closes: list[float],
    poly_up_price: float | None,
    poly_down_price: float | None,
    fair_fields: dict,
    start_reference_price: float | None,
    volatility_forecast: dict | None,
    signal_c_window: int,
    rsi_period: int,
    funding_window: int,
    signal_d_k: float,
) -> dict:
    fields = _empty_strategy_fields()
    if start_reference_price is None or start_reference_price <= 0:
        return fields

    displacement_log = math.log(futures.close / start_reference_price)
    displacement_pct = (futures.close - start_reference_price) / start_reference_price
    if displacement_pct < 0:
        intended_direction = "long"
        insurance_side = "down"
        insurance_market_price = poly_down_price
        source1_edge = fair_fields["down_edge"]
    elif displacement_pct > 0:
        intended_direction = "short"
        insurance_side = "up"
        insurance_market_price = poly_up_price
        source1_edge = fair_fields["up_edge"]
    else:
        return {
            **fields,
            "displacement_log": displacement_log,
            "displacement_pct": displacement_pct,
            "elapsed_minutes": (futures.open_time - market.open_time_utc).total_seconds() / 60.0,
            "elapsed_hours": (futures.open_time - market.open_time_utc).total_seconds() / 3600.0,
        }

    elapsed_minutes = (futures.open_time - market.open_time_utc).total_seconds() / 60.0
    elapsed_hours = elapsed_minutes / 60.0
    rsi = _rsi_at(five_min_times, five_min_closes, futures.open_time, rsi_period)
    sig_a = signal_a(rsi, intended_direction) if rsi is not None else ""

    funding = _funding_window_and_stats(funding_rates, futures.open_time, funding_window)
    if funding is None:
        funding_mean = funding_std = funding_z = sig_b = ""
    else:
        trailing_funding, funding_mean, funding_std, funding_z = funding
        sig_b = signal_b(trailing_funding[-1], trailing_funding, intended_direction)

    trailing = _trailing_candles(futures_by_time, futures.open_time, signal_c_window)
    flow = _flow_fields(trailing)
    if flow is None:
        flow_buy = flow_sell = flow_imbalance = sig_c = ""
    else:
        flow_buy, flow_sell, flow_imbalance = flow
        sig_c = signal_c(trailing, intended_direction)

    if not volatility_forecast:
        stretch = sig_d = ""
    else:
        sigma_daily = float(volatility_forecast["sigma_daily"])
        expected_elapsed_move = sigma_daily * math.sqrt(max(elapsed_minutes, 0.0) / 1440.0)
        stretch = "" if expected_elapsed_move <= 0 else abs(displacement_pct) / expected_elapsed_move
        sig_d = signal_d(
            displacement_pct,
            sigma_daily * math.sqrt(365.0),
            elapsed_hours,
            k=signal_d_k,
        )

    numeric_signals = [value for value in (sig_a, sig_b, sig_c, sig_d) if value != ""]
    signal_map = {"sig_a": sig_a, "sig_b": sig_b, "sig_c": sig_c, "sig_d": sig_d}
    confirm_count = sum(1 for value in numeric_signals if value > SOURCE2_CONFIRM_THRESHOLD)
    if len(numeric_signals) == 4 and confirm_count >= 2:
        raw_score = sum(SOURCE2_WEIGHTS[name] * signal_map[name] for name in SOURCE2_WEIGHTS)
        source2 = min(max(raw_score, 0.0), 1.0)
    else:
        source2 = 0.0 if len(numeric_signals) == 4 else ""

    return {
        "displacement_log": displacement_log,
        "displacement_pct": displacement_pct,
        "intended_direction": intended_direction,
        "insurance_side": insurance_side,
        "insurance_market_price": insurance_market_price if insurance_market_price is not None else "",
        "source1_edge": source1_edge,
        "rsi_14_5m": rsi if rsi is not None else "",
        "sig_a": sig_a,
        "funding_mean_30": funding_mean,
        "funding_std_30": funding_std,
        "funding_z": funding_z,
        "sig_b": sig_b,
        "flow_buy_volume": flow_buy,
        "flow_sell_volume": flow_sell,
        "flow_imbalance": flow_imbalance,
        "sig_c": sig_c,
        "elapsed_minutes": elapsed_minutes,
        "elapsed_hours": elapsed_hours,
        "stretch": stretch,
        "sig_d": sig_d,
        "source2_confirm_count": confirm_count if len(numeric_signals) == 4 else "",
        "source2_score": source2,
    }


def _volatility_fields(volatility_forecast: dict | None, minutes_to_resolution: float) -> dict:
    if not volatility_forecast:
        return {
            "sigma_remaining": "",
            "model_expected_max_abs_log_move": "",
            "model_95_max_abs_log_move": "",
            "model_99_max_abs_log_move": "",
        }
    sigma_daily = float(volatility_forecast["sigma_daily"])
    curve = volatility_forecast.get("intraday_curve_shares")
    if curve:
        curve_row = curve.get(int(round(minutes_to_resolution)))
        if curve_row is not None:
            share = curve_row["remaining"]
        else:
            share = max(minutes_to_resolution, 0.0) / 1440.0
    else:
        share = max(minutes_to_resolution, 0.0) / 1440.0
    sigma_remaining = sigma_daily * math.sqrt(max(float(share), 0.0))
    expected_max = math.sqrt(math.pi / 2.0) * sigma_remaining
    return {
        "sigma_remaining": sigma_remaining,
        "model_expected_max_abs_log_move": expected_max,
        "model_95_max_abs_log_move": 1.96 * expected_max,
        "model_99_max_abs_log_move": 2.576 * expected_max,
    }


def _ratio(numerator: float, denominator: float) -> float | str:
    return numerator / denominator if denominator > 0 else ""


def _max_safe_leverage(
    projected_move: float,
    *,
    maintenance_margin_rate: float,
    leverage_buffer: float,
    strategy_max_leverage: float,
) -> float | str:
    if projected_move <= 0:
        return strategy_max_leverage
    denominator = leverage_buffer * projected_move + maintenance_margin_rate
    if denominator <= 0:
        return strategy_max_leverage
    return min(strategy_max_leverage, 1.0 / denominator)


def _leverage_fields(
    volatility_fields: dict,
    *,
    maintenance_margin_rate: float,
    leverage_buffer: float,
    strategy_max_leverage: float,
) -> dict:
    expected_move = volatility_fields.get("model_expected_max_abs_log_move")
    max_95 = volatility_fields.get("model_95_max_abs_log_move")
    max_99 = volatility_fields.get("model_99_max_abs_log_move")
    if expected_move == "" or max_95 == "" or max_99 == "":
        return {
            "maintenance_margin_rate": maintenance_margin_rate,
            "leverage_buffer": leverage_buffer,
            "strategy_max_leverage": strategy_max_leverage,
            "max_leverage_expected": "",
            "max_leverage_95": "",
            "max_leverage_99": "",
            "recommended_leverage": "",
            "approx_liquidation_move": "",
            "liq_safety_ratio_expected": "",
            "liq_safety_ratio_95": "",
            "liq_safety_ratio_99": "",
        }

    max_leverage_expected = _max_safe_leverage(
        float(expected_move),
        maintenance_margin_rate=maintenance_margin_rate,
        leverage_buffer=leverage_buffer,
        strategy_max_leverage=strategy_max_leverage,
    )
    max_leverage_95 = _max_safe_leverage(
        float(max_95),
        maintenance_margin_rate=maintenance_margin_rate,
        leverage_buffer=leverage_buffer,
        strategy_max_leverage=strategy_max_leverage,
    )
    max_leverage_99 = _max_safe_leverage(
        float(max_99),
        maintenance_margin_rate=maintenance_margin_rate,
        leverage_buffer=leverage_buffer,
        strategy_max_leverage=strategy_max_leverage,
    )
    recommended = max(1, min(int(math.floor(float(max_leverage_95))), int(math.floor(strategy_max_leverage))))
    approx_liq_move = max(0.0, 1.0 / recommended - maintenance_margin_rate)
    return {
        "maintenance_margin_rate": maintenance_margin_rate,
        "leverage_buffer": leverage_buffer,
        "strategy_max_leverage": strategy_max_leverage,
        "max_leverage_expected": max_leverage_expected,
        "max_leverage_95": max_leverage_95,
        "max_leverage_99": max_leverage_99,
        "recommended_leverage": recommended,
        "approx_liquidation_move": approx_liq_move,
        "liq_safety_ratio_expected": _ratio(approx_liq_move, float(expected_move)),
        "liq_safety_ratio_95": _ratio(approx_liq_move, float(max_95)),
        "liq_safety_ratio_99": _ratio(approx_liq_move, float(max_99)),
    }


def _fair_price_fields(
    *,
    futures_close: float,
    funding_rate: float | None,
    start_reference_price: float | None,
    minutes_to_resolution: float,
    poly_up_price: float | None,
    poly_down_price: float | None,
    volatility_forecast: dict | None,
) -> dict:
    empty = {
        "funding_adjusted_forward": "",
        "years_to_resolution": "",
        "fair_up_price": "",
        "fair_down_price": "",
        "up_edge": "",
        "down_edge": "",
    }
    if (
        not volatility_forecast
        or funding_rate is None
        or start_reference_price is None
        or minutes_to_resolution <= 0
    ):
        return empty

    years_to_resolution = minutes_to_resolution / (365.0 * 24.0 * 60.0)
    hours_to_resolution = minutes_to_resolution / 60.0
    funding_adjusted_forward = futures_close * math.exp(-funding_rate * hours_to_resolution / 8.0)
    sigma_annual = float(volatility_forecast["sigma_daily"]) * math.sqrt(365.0)
    fair_up = binary_fair_probability(
        forward=funding_adjusted_forward,
        strike=start_reference_price,
        sigma=sigma_annual,
        years_to_expiry=years_to_resolution,
    )
    fair_down = 1.0 - fair_up
    return {
        "funding_adjusted_forward": funding_adjusted_forward,
        "years_to_resolution": years_to_resolution,
        "fair_up_price": fair_up,
        "fair_down_price": fair_down,
        "up_edge": fair_up - poly_up_price if poly_up_price is not None else "",
        "down_edge": fair_down - poly_down_price if poly_down_price is not None else "",
    }


def build_market_rows(
    market: PolymarketMarket,
    *,
    spot_candles: list[Candle],
    futures_candles: list[Candle],
    mark_candles: list[Candle],
    funding_rates: list[FundingRate],
    up_prices: list[PricePoint],
    down_prices: list[PricePoint],
    volatility_forecast: dict | None = None,
    signal_c_window: int = 20,
    rsi_period: int = 14,
    funding_window: int = 30,
    signal_d_k: float = 1.5,
    maintenance_margin_rate: float = 0.004,
    leverage_buffer: float = 1.5,
    strategy_max_leverage: float = 20.0,
) -> list[dict]:
    spot_by_time = _index_candles(spot_candles)
    futures_by_time = _index_candles(futures_candles)
    mark_by_time = _index_candles(mark_candles)
    up_by_minute = _price_by_minute(up_prices)
    down_by_minute = _price_by_minute(down_prices)
    five_min_times, five_min_closes = _build_five_min_close_index(futures_candles)
    open_spot = spot_by_time.get(market.open_time_utc)
    start_reference_price = (
        volatility_forecast.get("start_reference_price")
        if volatility_forecast and volatility_forecast.get("start_reference_price") is not None
        else open_spot.close if open_spot else None
    )
    rows = []
    for spot in sorted(spot_by_time.values(), key=lambda candle: candle.open_time):
        if spot.open_time < market.open_time_utc or spot.open_time >= market.close_time_utc:
            continue
        futures = futures_by_time.get(spot.open_time)
        mark = mark_by_time.get(spot.open_time)
        if futures is None or mark is None:
            continue
        funding = nearest_funding_at_or_before(funding_rates, spot.open_time)
        up_price = up_by_minute.get(spot.open_time)
        down_price = down_by_minute.get(spot.open_time)
        minutes_to_resolution = (market.close_time_utc - spot.open_time).total_seconds() / 60.0
        funding_rate = funding.rate if funding else None
        fair_fields = _fair_price_fields(
            futures_close=futures.close,
            funding_rate=funding_rate,
            start_reference_price=start_reference_price,
            minutes_to_resolution=minutes_to_resolution,
            poly_up_price=up_price,
            poly_down_price=down_price,
            volatility_forecast=volatility_forecast,
        )
        volatility_fields = _volatility_fields(volatility_forecast, minutes_to_resolution)
        row = {
            "timestamp_utc": spot.open_time.isoformat(),
            **_candle_fields("spot", spot),
            **_candle_fields("futures", futures),
            **_candle_fields("mark", mark),
            "funding_rate": funding_rate if funding_rate is not None else "",
            "poly_up_price": up_price if up_price is not None else "",
            "poly_down_price": down_price if down_price is not None else "",
            "poly_sum": (up_price + down_price) if up_price is not None and down_price is not None else "",
            "basis_bps": compute_basis_bps(futures.close, spot.close),
            "minutes_to_resolution": minutes_to_resolution,
            **fair_fields,
            **volatility_fields,
            **_strategy_fields(
                market=market,
                futures=futures,
                funding_rates=funding_rates,
                futures_by_time=futures_by_time,
                five_min_times=five_min_times,
                five_min_closes=five_min_closes,
                poly_up_price=up_price,
                poly_down_price=down_price,
                fair_fields=fair_fields,
                start_reference_price=start_reference_price,
                volatility_forecast=volatility_forecast,
                signal_c_window=signal_c_window,
                rsi_period=rsi_period,
                funding_window=funding_window,
                signal_d_k=signal_d_k,
            ),
            **_leverage_fields(
                volatility_fields,
                maintenance_margin_rate=maintenance_margin_rate,
                leverage_buffer=leverage_buffer,
                strategy_max_leverage=strategy_max_leverage,
            ),
        }
        rows.append(row)
    return rows


def build_market_metadata(market: PolymarketMarket, volatility_forecast: dict | None = None) -> dict:
    metadata = {
        "market_id": market.market_id,
        "market_slug": market.market_slug,
        "open_time_utc": market.open_time_utc.isoformat(),
        "close_time_utc": market.close_time_utc.isoformat(),
        "resolved": market.resolved,
        "resolution": market.resolution,
        "fee_schedule": DEFAULT_FEE_SCHEDULE,
    }
    if volatility_forecast:
        metadata.update(
            {
                "rv_forecast": volatility_forecast.get("rv_forecast"),
                "residual_rmse_variance_units": volatility_forecast.get("residual_rmse_variance_units"),
                "z": volatility_forecast.get("z"),
                "sigma_daily": volatility_forecast.get("sigma_daily"),
                "har_model": volatility_forecast.get("har_model"),
                "har_betas_path": volatility_forecast.get("har_betas_path"),
                "start_reference_price": volatility_forecast.get("start_reference_price"),
                "intraday_curve_path": volatility_forecast.get("intraday_curve_path"),
            }
        )
    return metadata


def write_market_csv(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=MARKET_CSV_COLUMNS)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def write_market_metadata(path: Path, metadata: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(metadata, indent=2, sort_keys=True) + "\n", encoding="utf-8")
