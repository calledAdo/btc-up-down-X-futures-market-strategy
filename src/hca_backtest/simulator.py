"""Path-dependent 1-minute trade simulator (spec §11.1).

For each trade we replay every minute from entry to resolution and ask three
questions, in this order:

1. Has the mark-price violated our liquidation barrier? (adverse-first)
2. Has the futures price violated our stop?
3. Did we just cross a funding-rate boundary?

If neither (1) nor (2) fires before resolution, the trade exits at the
resolution-minute close. The Polymarket leg settles independently against the
opening reference K and the Binance BTC/USDT spot close at the resolution
minute (per spec §3.1).

The spec is explicit that the headline metric is the stop-out / liquidation
rate, not total P&L (§11.1, §13). The simulator therefore records survival
diagnostics on every trade: MAE, MFE, minimum distance to liquidation, time
underwater, and the exit reason.

Intra-minute resolution: the spec mandates an *adverse-first* assumption when
a single minute touches both a stop and a take-profit — we cannot know the
order from 1-minute bars, so we resolve toward the stop. In this strategy
there is no take-profit, only a stop and a liquidation; we still apply the
adverse-first rule to liquidation vs stop within the same minute by
evaluating liquidation first (mark-price moves are typically more adverse
than last-price moves).
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from src.hca_backtest.models import Candle, FundingRate
from src.hca_backtest.sizing import TradePlan


EXIT_STOP_LOSS = "stop_loss"
EXIT_LIQUIDATION = "liquidation"
EXIT_RESOLUTION = "resolution"


@dataclass(frozen=True)
class SimConfig:
    futures_slippage: float = 0.0003
    futures_taker_fee: float = 0.0005
    poly_winner_fee: float = 0.02


@dataclass(frozen=True)
class TradeResult:
    exit_reason: str
    exit_time: datetime
    exit_price: float

    futures_gross_pnl: float          # before fees and funding
    futures_funding_cost: float       # positive = we paid funding
    futures_fees: float               # taker on entry + exit
    hedge_cost: float                 # what we paid for the shares
    hedge_payout_gross: float         # 1 * shares if hedge wins, else 0
    hedge_winner_fee: float           # 2% on payout, only when hedge wins
    net_pnl: float

    mae_fraction: float               # worst adverse fraction of entry seen on the path
    mfe_fraction: float               # best favorable fraction of entry seen on the path
    min_distance_to_liquidation: float  # min |mark - liq| / entry along the path
    time_underwater_minutes: int      # minute closes that finished on the adverse side
    minutes_held: int


def _funding_during(
    funding: Iterable[FundingRate],
    open_time: datetime,
    close_time: datetime,
) -> list[FundingRate]:
    return [f for f in funding if open_time < f.funding_time <= close_time]


def _apply_exit_slippage(price: float, direction: str, slippage: float) -> float:
    """Exit fills always cross the spread against us."""
    if direction == "long":
        return price * (1.0 - slippage)
    return price * (1.0 + slippage)


def simulate_trade(
    plan: TradePlan,
    *,
    entry_time: datetime,
    resolution_time: datetime,
    futures_candles: list[Candle],
    mark_candles: list[Candle],
    funding: list[FundingRate],
    resolution_spot_price: float,
    config: SimConfig = SimConfig(),
) -> TradeResult:
    """Replay one trade minute by minute and return its TradeResult."""
    if not futures_candles or not mark_candles:
        raise ValueError("futures_candles and mark_candles must be non-empty")

    direction = plan.intended_direction
    entry = plan.futures_entry_price
    stop = plan.stop_price
    liq = plan.liquidation_price
    notional = plan.futures_notional
    units = notional / entry  # BTC-equivalent units of the perp

    mark_by_time = {candle.open_time: candle for candle in mark_candles}

    mae_fraction = 0.0
    mfe_fraction = 0.0
    min_dist_to_liq = float("inf")
    time_underwater = 0
    minutes_held = 0

    exit_reason = EXIT_RESOLUTION
    exit_time = resolution_time
    exit_price_raw = futures_candles[-1].close

    for candle in futures_candles:
        if candle.open_time < entry_time or candle.open_time >= resolution_time:
            continue
        minutes_held += 1
        mark = mark_by_time.get(candle.open_time)

        # Survival diagnostics on this minute's extremes.
        if direction == "long":
            adverse_extreme = candle.low
            favorable_extreme = candle.high
            mae_fraction = max(mae_fraction, (entry - adverse_extreme) / entry)
            mfe_fraction = max(mfe_fraction, (favorable_extreme - entry) / entry)
            if mark is not None:
                buffer = (mark.low - liq) / entry  # liq is below entry for long
                if buffer < min_dist_to_liq:
                    min_dist_to_liq = buffer
        else:
            adverse_extreme = candle.high
            favorable_extreme = candle.low
            mae_fraction = max(mae_fraction, (adverse_extreme - entry) / entry)
            mfe_fraction = max(mfe_fraction, (entry - favorable_extreme) / entry)
            if mark is not None:
                buffer = (liq - mark.high) / entry  # liq is above entry for short
                if buffer < min_dist_to_liq:
                    min_dist_to_liq = buffer

        # Minute close adverse from entry?
        if direction == "long" and candle.close < entry:
            time_underwater += 1
        elif direction == "short" and candle.close > entry:
            time_underwater += 1

        # (1) Liquidation check — mark-price, adverse-first.
        if mark is not None:
            if direction == "long" and mark.low <= liq:
                exit_reason = EXIT_LIQUIDATION
                exit_time = candle.open_time
                exit_price_raw = liq
                break
            if direction == "short" and mark.high >= liq:
                exit_reason = EXIT_LIQUIDATION
                exit_time = candle.open_time
                exit_price_raw = liq
                break

        # (2) Stop check — futures price, adverse-first.
        if direction == "long" and candle.low <= stop:
            exit_reason = EXIT_STOP_LOSS
            exit_time = candle.open_time
            exit_price_raw = stop
            break
        if direction == "short" and candle.high >= stop:
            exit_reason = EXIT_STOP_LOSS
            exit_time = candle.open_time
            exit_price_raw = stop
            break

    if min_dist_to_liq == float("inf"):
        min_dist_to_liq = 0.0

    # Exit fill. Liquidations don't get slippage applied — the exchange takes
    # the position at the maintenance margin, the fill price is essentially
    # the liquidation price itself.
    if exit_reason == EXIT_LIQUIDATION:
        exit_price = exit_price_raw
    else:
        exit_price = _apply_exit_slippage(exit_price_raw, direction, config.futures_slippage)

    if direction == "long":
        futures_gross_pnl = (exit_price - entry) * units
    else:
        futures_gross_pnl = (entry - exit_price) * units

    # Funding accrual on intervals that closed while we were open.
    funding_cost = 0.0
    sign = 1.0 if direction == "long" else -1.0
    for tick in _funding_during(funding, entry_time, exit_time):
        funding_cost += sign * tick.rate * notional

    # Taker fees on both legs.
    futures_fees = config.futures_taker_fee * (notional + abs(exit_price * units))

    # Hedge leg: payout only if our side wins.
    hedge_cost = plan.hedge_shares * plan.hedge_price_effective
    hedge_won = (
        plan.hedge_side == "down" and resolution_spot_price < plan.reference_price
    ) or (
        plan.hedge_side == "up" and resolution_spot_price > plan.reference_price
    )
    if hedge_won:
        hedge_payout_gross = plan.hedge_shares * 1.0
        hedge_winner_fee = hedge_payout_gross * config.poly_winner_fee
    else:
        hedge_payout_gross = 0.0
        hedge_winner_fee = 0.0
    hedge_net = hedge_payout_gross - hedge_winner_fee - hedge_cost

    net_pnl = futures_gross_pnl - funding_cost - futures_fees + hedge_net

    return TradeResult(
        exit_reason=exit_reason,
        exit_time=exit_time,
        exit_price=exit_price,
        futures_gross_pnl=futures_gross_pnl,
        futures_funding_cost=funding_cost,
        futures_fees=futures_fees,
        hedge_cost=hedge_cost,
        hedge_payout_gross=hedge_payout_gross,
        hedge_winner_fee=hedge_winner_fee,
        net_pnl=net_pnl,
        mae_fraction=mae_fraction,
        mfe_fraction=mfe_fraction,
        min_distance_to_liquidation=min_dist_to_liq,
        time_underwater_minutes=time_underwater,
        minutes_held=minutes_held,
    )
