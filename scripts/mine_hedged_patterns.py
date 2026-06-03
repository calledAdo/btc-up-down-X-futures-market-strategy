#!/usr/bin/env python3
"""Mine futures patterns hedged with Polymarket BTC Up/Down binaries."""

from __future__ import annotations

import argparse
import csv
import json
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
import sys
from typing import Iterable

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.hca_backtest.lockbox import V41_SPLIT


EXIT_STOP = "stop"
EXIT_TARGET = "target"
EXIT_RESOLUTION = "resolution"


@dataclass(frozen=True)
class MarketRow:
    market_slug: str
    market_date: date
    minute_index: int
    timestamp_utc: str
    spot_close: float
    futures_open: float
    futures_high: float
    futures_low: float
    futures_close: float
    mark_high: float
    mark_low: float
    poly_up_price: float
    poly_down_price: float
    up_edge: float
    down_edge: float
    displacement_pct: float
    start_reference_price: float
    resolution_spot_price: float


@dataclass(frozen=True)
class AggregateCandle:
    index: int
    minute_index: int
    timestamp_utc: str
    open: float
    high: float
    low: float
    close: float
    mark_high: float
    mark_low: float
    poly_up_price: float
    poly_down_price: float
    up_edge: float
    down_edge: float
    displacement_pct: float


@dataclass(frozen=True)
class LoadedMarket:
    path: Path
    market_slug: str
    market_date: date
    start_reference_price: float
    resolution_spot_price: float
    rows: list[MarketRow]


@dataclass(frozen=True)
class PatternVariant:
    timeframe_minutes: int
    reward_r: float
    body_ratio: float
    rsi_long_threshold: float
    rsi_short_threshold: float
    hedge_price_cap: float
    min_source1_edge: float
    min_abs_displacement: float

    @property
    def key(self) -> str:
        return (
            f"tf={self.timeframe_minutes}m|R={self.reward_r:g}|"
            f"body>{self.body_ratio:g}x|rsiL>{self.rsi_long_threshold:g}|"
            f"rsiS<{self.rsi_short_threshold:g}|hedge<={self.hedge_price_cap:g}|"
            f"edge>={self.min_source1_edge:g}|disp>={self.min_abs_displacement:g}"
        )


@dataclass(frozen=True)
class PatternSignal:
    variant: PatternVariant
    direction: str
    hedge_side: str
    signal_index: int
    entry_index: int
    entry_minute: int
    timestamp_utc: str
    entry_price: float
    stop_price: float
    target_price: float
    risk_per_unit: float
    hedge_price: float
    source1_edge: float
    displacement_pct: float
    rsi: float


@dataclass(frozen=True)
class TradeOutcome:
    exit_reason: str
    exit_timestamp_utc: str
    exit_price: float
    r_multiple: float
    bars_held: int


@dataclass(frozen=True)
class TradeRecord:
    variant: PatternVariant
    market_slug: str
    market_date: date
    split: str
    direction: str
    hedge_side: str
    entry_timestamp_utc: str
    exit_reason: str
    entry_price: float
    stop_price: float
    target_price: float
    hedge_price: float
    futures_r: float
    futures_pnl: float
    hedge_pnl: float
    combined_pnl: float
    bars_held: int
    source1_edge: float
    displacement_pct: float
    rsi: float


@dataclass(frozen=True)
class SplitStats:
    trades: int
    target_hits: int
    stops: int
    resolutions: int
    futures_pnl: float
    hedge_pnl_total: float
    combined_pnl: float
    expectancy: float
    win_rate: float
    profit_factor: float
    max_drawdown: float
    futures_losers: int
    futures_loss_total: float
    combined_loss_total: float
    hedge_offset_on_futures_losers: float


def _float(row: dict[str, str], key: str, default: float = 0.0) -> float:
    value = row.get(key, "")
    if value == "":
        return default
    return float(value)


def _date_from_meta(path: Path) -> date | None:
    meta_path = path.with_suffix(".meta.json")
    if not meta_path.exists():
        return None
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    close_time = datetime.fromisoformat(meta["close_time_utc"])
    return close_time.date()


def _start_price(row: dict[str, str]) -> float:
    denominator = 1.0 + _float(row, "displacement_pct")
    if denominator <= 0:
        raise ValueError("1 + displacement_pct must be positive")
    return _float(row, "spot_close") / denominator


def load_market(path: Path, *, start_date: date, end_date: date) -> LoadedMarket | None:
    market_date = _date_from_meta(path)
    if market_date is None or market_date < start_date or market_date > end_date:
        return None
    with path.open(newline="", encoding="utf-8") as handle:
        raw_rows = list(csv.DictReader(handle))
    if not raw_rows:
        return None

    start_reference_price = _start_price(raw_rows[0])
    resolution_spot_price = _float(raw_rows[-1], "spot_close")
    rows = []
    for index, row in enumerate(raw_rows):
        try:
            poly_up = _float(row, "poly_up_price")
            poly_down = _float(row, "poly_down_price")
            futures_open = _float(row, "futures_open")
            futures_high = _float(row, "futures_high")
            futures_low = _float(row, "futures_low")
            futures_close = _float(row, "futures_close")
        except (KeyError, ValueError):
            return None
        if min(futures_open, futures_high, futures_low, futures_close) <= 0:
            return None
        rows.append(
            MarketRow(
                market_slug=path.stem,
                market_date=market_date,
                minute_index=index,
                timestamp_utc=row["timestamp_utc"],
                spot_close=_float(row, "spot_close"),
                futures_open=futures_open,
                futures_high=futures_high,
                futures_low=futures_low,
                futures_close=futures_close,
                mark_high=_float(row, "mark_high", futures_high),
                mark_low=_float(row, "mark_low", futures_low),
                poly_up_price=poly_up,
                poly_down_price=poly_down,
                up_edge=_float(row, "up_edge"),
                down_edge=_float(row, "down_edge"),
                displacement_pct=_float(row, "displacement_pct"),
                start_reference_price=start_reference_price,
                resolution_spot_price=resolution_spot_price,
            )
        )
    return LoadedMarket(
        path=path,
        market_slug=path.stem,
        market_date=market_date,
        start_reference_price=start_reference_price,
        resolution_spot_price=resolution_spot_price,
        rows=rows,
    )


def load_markets(root: Path, *, start_date: date, end_date: date) -> list[LoadedMarket]:
    markets = []
    for path in sorted(root.glob("*/*.csv")):
        market = load_market(path, start_date=start_date, end_date=end_date)
        if market is not None:
            markets.append(market)
    return markets


def aggregate_rows(rows: list[MarketRow], timeframe_minutes: int) -> list[AggregateCandle]:
    if timeframe_minutes <= 0:
        raise ValueError("timeframe_minutes must be positive")
    candles = []
    for start in range(0, len(rows), timeframe_minutes):
        chunk = rows[start:start + timeframe_minutes]
        if not chunk:
            continue
        first = chunk[0]
        last = chunk[-1]
        candles.append(
            AggregateCandle(
                index=len(candles),
                minute_index=first.minute_index,
                timestamp_utc=first.timestamp_utc,
                open=first.futures_open,
                high=max(row.futures_high for row in chunk),
                low=min(row.futures_low for row in chunk),
                close=last.futures_close,
                mark_high=max(row.mark_high for row in chunk),
                mark_low=min(row.mark_low for row in chunk),
                poly_up_price=first.poly_up_price,
                poly_down_price=first.poly_down_price,
                up_edge=first.up_edge,
                down_edge=first.down_edge,
                displacement_pct=first.displacement_pct,
            )
        )
    return candles


def _body(candle: AggregateCandle) -> float:
    return abs(candle.close - candle.open)


def compute_rsi_values(candles: list[AggregateCandle], period: int = 14) -> dict[int, float]:
    values = {}
    closes = [candle.close for candle in candles]
    for index in range(period, len(closes)):
        window = closes[index - period:index + 1]
        gains = 0.0
        losses = 0.0
        for previous, current in zip(window, window[1:]):
            change = current - previous
            if change > 0:
                gains += change
            elif change < 0:
                losses += -change
        gains /= period
        losses /= period
        if gains == 0 and losses == 0:
            values[index] = 50.0
        elif losses == 0:
            values[index] = 100.0
        else:
            rs = gains / losses
            values[index] = 100.0 - (100.0 / (1.0 + rs))
    return values


def _passes_entry_filters(entry: AggregateCandle, hedge_side: str, variant: PatternVariant) -> tuple[bool, float, float]:
    if hedge_side == "up":
        hedge_price = entry.poly_up_price
        source1_edge = entry.up_edge
    else:
        hedge_price = entry.poly_down_price
        source1_edge = entry.down_edge
    if hedge_price <= 0:
        return False, hedge_price, source1_edge
    if hedge_price > variant.hedge_price_cap:
        return False, hedge_price, source1_edge
    if source1_edge < variant.min_source1_edge:
        return False, hedge_price, source1_edge
    if abs(entry.displacement_pct) < variant.min_abs_displacement:
        return False, hedge_price, source1_edge
    return True, hedge_price, source1_edge


def detect_pattern_signals(
    candles: list[AggregateCandle],
    variant: PatternVariant,
    *,
    rsi_values: dict[int, float],
) -> list[PatternSignal]:
    signals = []
    for index in range(2, len(candles) - 1):
        c1 = candles[index - 2]
        c2 = candles[index - 1]
        c3 = candles[index]
        entry = candles[index + 1]
        rsi = rsi_values.get(index)
        if rsi is None:
            continue

        c2_body = _body(c2)
        c3_body = _body(c3)
        body_ok = c3_body > c2_body * variant.body_ratio

        if (
            c2.high > c1.high
            and c2.high > c3.high
            and c3.close < c3.open
            and body_ok
            and rsi < variant.rsi_short_threshold
            and entry.open < c2.high
        ):
            risk = c2.high - entry.open
            if risk > 0:
                hedge_ok, hedge_price, source1_edge = _passes_entry_filters(entry, "up", variant)
                if hedge_ok:
                    signals.append(
                        PatternSignal(
                            variant=variant,
                            direction="short",
                            hedge_side="up",
                            signal_index=index,
                            entry_index=index + 1,
                            entry_minute=entry.minute_index,
                            timestamp_utc=entry.timestamp_utc,
                            entry_price=entry.open,
                            stop_price=c2.high,
                            target_price=entry.open - variant.reward_r * risk,
                            risk_per_unit=risk,
                            hedge_price=hedge_price,
                            source1_edge=source1_edge,
                            displacement_pct=entry.displacement_pct,
                            rsi=rsi,
                        )
                    )

        if (
            c2.low < c1.low
            and c2.low < c3.low
            and c3.close > c3.open
            and body_ok
            and rsi > variant.rsi_long_threshold
            and entry.open > c2.low
        ):
            risk = entry.open - c2.low
            if risk > 0:
                hedge_ok, hedge_price, source1_edge = _passes_entry_filters(entry, "down", variant)
                if hedge_ok:
                    signals.append(
                        PatternSignal(
                            variant=variant,
                            direction="long",
                            hedge_side="down",
                            signal_index=index,
                            entry_index=index + 1,
                            entry_minute=entry.minute_index,
                            timestamp_utc=entry.timestamp_utc,
                            entry_price=entry.open,
                            stop_price=c2.low,
                            target_price=entry.open + variant.reward_r * risk,
                            risk_per_unit=risk,
                            hedge_price=hedge_price,
                            source1_edge=source1_edge,
                            displacement_pct=entry.displacement_pct,
                            rsi=rsi,
                        )
                    )
    return signals


def replay_trade(signal: PatternSignal, path: list[AggregateCandle]) -> TradeOutcome:
    if not path:
        return TradeOutcome(EXIT_RESOLUTION, signal.timestamp_utc, signal.entry_price, 0.0, 0)
    exit_reason = EXIT_RESOLUTION
    exit_price = path[-1].close
    exit_timestamp = path[-1].timestamp_utc
    bars_held = len(path)
    for offset, candle in enumerate(path, start=1):
        if signal.direction == "short":
            if candle.high >= signal.stop_price:
                exit_reason = EXIT_STOP
                exit_price = signal.stop_price
                exit_timestamp = candle.timestamp_utc
                bars_held = offset
                break
            if candle.low <= signal.target_price:
                exit_reason = EXIT_TARGET
                exit_price = signal.target_price
                exit_timestamp = candle.timestamp_utc
                bars_held = offset
                break
        else:
            if candle.low <= signal.stop_price:
                exit_reason = EXIT_STOP
                exit_price = signal.stop_price
                exit_timestamp = candle.timestamp_utc
                bars_held = offset
                break
            if candle.high >= signal.target_price:
                exit_reason = EXIT_TARGET
                exit_price = signal.target_price
                exit_timestamp = candle.timestamp_utc
                bars_held = offset
                break
    if signal.direction == "short":
        r_multiple = (signal.entry_price - exit_price) / signal.risk_per_unit
    else:
        r_multiple = (exit_price - signal.entry_price) / signal.risk_per_unit
    return TradeOutcome(exit_reason, exit_timestamp, exit_price, r_multiple, bars_held)


def hedge_pnl(
    hedge_side: str,
    *,
    hedge_price: float,
    resolution_spot: float,
    start_price: float,
    winner_fee: float = 0.02,
) -> float:
    hedge_wins = (
        hedge_side == "up" and resolution_spot > start_price
    ) or (
        hedge_side == "down" and resolution_spot < start_price
    )
    if hedge_wins:
        return (1.0 - winner_fee) - hedge_price
    return -hedge_price


def combined_trade_pnl(*, r_multiple: float, risk_dollars: float, hedge_result: float) -> float:
    return r_multiple * risk_dollars + hedge_result


def split_label(day: date) -> str:
    return V41_SPLIT.label(day)


def build_trade_record(
    market: LoadedMarket,
    signal: PatternSignal,
    candles: list[AggregateCandle],
    *,
    risk_dollars: float,
) -> TradeRecord:
    outcome = replay_trade(signal, candles[signal.entry_index:])
    hedge_result = hedge_pnl(
        signal.hedge_side,
        hedge_price=signal.hedge_price,
        resolution_spot=market.resolution_spot_price,
        start_price=market.start_reference_price,
    )
    futures_result = outcome.r_multiple * risk_dollars
    combined = combined_trade_pnl(
        r_multiple=outcome.r_multiple,
        risk_dollars=risk_dollars,
        hedge_result=hedge_result,
    )
    return TradeRecord(
        variant=signal.variant,
        market_slug=market.market_slug,
        market_date=market.market_date,
        split=split_label(market.market_date),
        direction=signal.direction,
        hedge_side=signal.hedge_side,
        entry_timestamp_utc=signal.timestamp_utc,
        exit_reason=outcome.exit_reason,
        entry_price=signal.entry_price,
        stop_price=signal.stop_price,
        target_price=signal.target_price,
        hedge_price=signal.hedge_price,
        futures_r=outcome.r_multiple,
        futures_pnl=futures_result,
        hedge_pnl=hedge_result,
        combined_pnl=combined,
        bars_held=outcome.bars_held,
        source1_edge=signal.source1_edge,
        displacement_pct=signal.displacement_pct,
        rsi=signal.rsi,
    )


def _max_drawdown(values: list[float]) -> float:
    equity = 0.0
    peak = 0.0
    max_dd = 0.0
    for value in values:
        equity += value
        if equity > peak:
            peak = equity
        max_dd = min(max_dd, equity - peak)
    return max_dd


def summarize_split(records: list[TradeRecord]) -> SplitStats:
    trades = len(records)
    futures_pnl = sum(record.futures_pnl for record in records)
    hedge_total = sum(record.hedge_pnl for record in records)
    combined = sum(record.combined_pnl for record in records)
    gains = sum(record.combined_pnl for record in records if record.combined_pnl > 0)
    losses = -sum(record.combined_pnl for record in records if record.combined_pnl < 0)
    futures_losers = [record for record in records if record.futures_pnl < 0]
    futures_loss_total = sum(record.futures_pnl for record in futures_losers)
    combined_loss_total = sum(record.combined_pnl for record in futures_losers)
    hedge_offset = combined_loss_total - futures_loss_total
    return SplitStats(
        trades=trades,
        target_hits=sum(1 for record in records if record.exit_reason == EXIT_TARGET),
        stops=sum(1 for record in records if record.exit_reason == EXIT_STOP),
        resolutions=sum(1 for record in records if record.exit_reason == EXIT_RESOLUTION),
        futures_pnl=futures_pnl,
        hedge_pnl_total=hedge_total,
        combined_pnl=combined,
        expectancy=combined / trades if trades else 0.0,
        win_rate=sum(1 for record in records if record.combined_pnl > 0) / trades if trades else 0.0,
        profit_factor=gains / losses if losses > 0 else (999.0 if gains > 0 else 0.0),
        max_drawdown=_max_drawdown([record.combined_pnl for record in records]),
        futures_losers=len(futures_losers),
        futures_loss_total=futures_loss_total,
        combined_loss_total=combined_loss_total,
        hedge_offset_on_futures_losers=hedge_offset,
    )


def iter_variants(
    *,
    timeframes: list[int],
    reward_rs: list[float],
    body_ratios: list[float],
    rsi_pairs: list[tuple[float, float]],
    hedge_price_caps: list[float],
    min_source1_edges: list[float],
    min_abs_displacements: list[float],
) -> Iterable[PatternVariant]:
    for timeframe in timeframes:
        for reward_r in reward_rs:
            for body_ratio in body_ratios:
                for long_threshold, short_threshold in rsi_pairs:
                    for hedge_cap in hedge_price_caps:
                        for min_edge in min_source1_edges:
                            for min_displacement in min_abs_displacements:
                                yield PatternVariant(
                                    timeframe_minutes=timeframe,
                                    reward_r=reward_r,
                                    body_ratio=body_ratio,
                                    rsi_long_threshold=long_threshold,
                                    rsi_short_threshold=short_threshold,
                                    hedge_price_cap=hedge_cap,
                                    min_source1_edge=min_edge,
                                    min_abs_displacement=min_displacement,
                                )


def mine_patterns(
    markets: list[LoadedMarket],
    variants: list[PatternVariant],
    *,
    risk_dollars: float,
) -> dict[str, list[TradeRecord]]:
    by_timeframe = sorted({variant.timeframe_minutes for variant in variants})
    variant_groups: dict[int, list[PatternVariant]] = {timeframe: [] for timeframe in by_timeframe}
    for variant in variants:
        variant_groups[variant.timeframe_minutes].append(variant)

    records_by_variant: dict[str, list[TradeRecord]] = {variant.key: [] for variant in variants}
    for market in markets:
        for timeframe in by_timeframe:
            candles = aggregate_rows(market.rows, timeframe)
            rsi_values = compute_rsi_values(candles)
            for variant in variant_groups[timeframe]:
                for signal in detect_pattern_signals(candles, variant, rsi_values=rsi_values):
                    records_by_variant[variant.key].append(
                        build_trade_record(market, signal, candles, risk_dollars=risk_dollars)
                    )
    return records_by_variant


def rank_variants(records_by_variant: dict[str, list[TradeRecord]], *, min_research_trades: int) -> list[tuple[str, dict[str, SplitStats]]]:
    ranked = []
    for key, records in records_by_variant.items():
        split_stats = {
            split: summarize_split([record for record in records if record.split == split])
            for split in ("research", "validation", "holdout")
        }
        research = split_stats["research"]
        validation = split_stats["validation"]
        if research.trades < min_research_trades:
            continue
        # Keep negative validation candidates in the CSV later, but rank the
        # report toward repeatable behavior.
        score = (
            min(research.expectancy, validation.expectancy)
            + 0.01 * min(research.trades, 100)
            + 0.25 * validation.win_rate
            - 0.01 * abs(split_stats["holdout"].max_drawdown)
        )
        ranked.append((score, key, split_stats))
    return [(key, stats) for _, key, stats in sorted(ranked, key=lambda item: item[0], reverse=True)]


def _summary_rows(
    records_by_variant: dict[str, list[TradeRecord]],
    *,
    min_research_trades: int,
) -> list[dict[str, str]]:
    rows = []
    for key, records in records_by_variant.items():
        split_stats = {
            split: summarize_split([record for record in records if record.split == split])
            for split in ("research", "validation", "holdout")
        }
        research = split_stats["research"]
        if research.trades < min_research_trades:
            continue
        row = {"variant": key}
        for split, stats in split_stats.items():
            prefix = f"{split}_"
            row.update(
                {
                    f"{prefix}trades": str(stats.trades),
                    f"{prefix}target_hits": str(stats.target_hits),
                    f"{prefix}stops": str(stats.stops),
                    f"{prefix}resolutions": str(stats.resolutions),
                    f"{prefix}win_rate": f"{stats.win_rate:.6f}",
                    f"{prefix}expectancy": f"{stats.expectancy:.6f}",
                    f"{prefix}combined_pnl": f"{stats.combined_pnl:.6f}",
                    f"{prefix}futures_pnl": f"{stats.futures_pnl:.6f}",
                    f"{prefix}hedge_pnl": f"{stats.hedge_pnl_total:.6f}",
                    f"{prefix}profit_factor": f"{stats.profit_factor:.6f}",
                    f"{prefix}max_drawdown": f"{stats.max_drawdown:.6f}",
                    f"{prefix}futures_losers": str(stats.futures_losers),
                    f"{prefix}futures_loss_total": f"{stats.futures_loss_total:.6f}",
                    f"{prefix}combined_loss_total": f"{stats.combined_loss_total:.6f}",
                    f"{prefix}hedge_offset_on_futures_losers": f"{stats.hedge_offset_on_futures_losers:.6f}",
                }
            )
        rows.append(row)
    rows.sort(
        key=lambda row: (
            min(float(row["research_expectancy"]), float(row["validation_expectancy"])),
            int(row["research_trades"]),
        ),
        reverse=True,
    )
    return rows


def write_summary_csv(path: Path, rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    fieldnames = list(rows[0].keys())
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def _trade_row(record: TradeRecord) -> dict[str, str]:
    return {
        "variant": record.variant.key,
        "market_slug": record.market_slug,
        "market_date": record.market_date.isoformat(),
        "split": record.split,
        "direction": record.direction,
        "hedge_side": record.hedge_side,
        "entry_timestamp_utc": record.entry_timestamp_utc,
        "exit_reason": record.exit_reason,
        "entry_price": f"{record.entry_price:.8f}",
        "stop_price": f"{record.stop_price:.8f}",
        "target_price": f"{record.target_price:.8f}",
        "hedge_price": f"{record.hedge_price:.8f}",
        "futures_r": f"{record.futures_r:.8f}",
        "futures_pnl": f"{record.futures_pnl:.8f}",
        "hedge_pnl": f"{record.hedge_pnl:.8f}",
        "combined_pnl": f"{record.combined_pnl:.8f}",
        "bars_held": str(record.bars_held),
        "source1_edge": f"{record.source1_edge:.8f}",
        "displacement_pct": f"{record.displacement_pct:.8f}",
        "rsi": f"{record.rsi:.8f}",
    }


def write_trades_csv(path: Path, records: list[TradeRecord]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = list(_trade_row(records[0]).keys()) if records else [
        "variant",
        "market_slug",
        "market_date",
        "split",
        "direction",
        "hedge_side",
        "entry_timestamp_utc",
        "exit_reason",
        "entry_price",
        "stop_price",
        "target_price",
        "hedge_price",
        "futures_r",
        "futures_pnl",
        "hedge_pnl",
        "combined_pnl",
        "bars_held",
        "source1_edge",
        "displacement_pct",
        "rsi",
    ]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for record in records:
            writer.writerow(_trade_row(record))


def _parse_number_list(value: str, cast=float):
    return [cast(item.strip()) for item in value.split(",") if item.strip()]


def _parse_rsi_pairs(value: str) -> list[tuple[float, float]]:
    pairs = []
    for item in value.split(","):
        if not item.strip():
            continue
        long_value, short_value = item.split("/")
        pairs.append((float(long_value), float(short_value)))
    return pairs


def format_report(ranked: list[tuple[str, dict[str, SplitStats]]], *, top_patterns: int) -> str:
    lines = ["top hedged pattern candidates:"]
    for rank, (key, stats) in enumerate(ranked[:top_patterns], start=1):
        research = stats["research"]
        validation = stats["validation"]
        holdout = stats["holdout"]
        lines.append(
            f"{rank:>2}. {key}"
        )
        lines.append(
            "    "
            f"research n={research.trades} exp={research.expectancy:.3f} "
            f"pnl={research.combined_pnl:.2f} win={research.win_rate*100:.1f}% | "
            f"validation n={validation.trades} exp={validation.expectancy:.3f} "
            f"pnl={validation.combined_pnl:.2f} win={validation.win_rate*100:.1f}% | "
            f"holdout n={holdout.trades} exp={holdout.expectancy:.3f} "
            f"pnl={holdout.combined_pnl:.2f} win={holdout.win_rate*100:.1f}%"
        )
    if len(ranked) == 0:
        lines.append("  no variants met the minimum research trade threshold")
    return "\n".join(lines)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--start-date", default="2025-04-01")
    parser.add_argument("--end-date", default="2026-04-30")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--timeframes", default="5,15,30,60")
    parser.add_argument("--reward-rs", default="1,2,3,4")
    parser.add_argument("--body-ratios", default="1,1.25,1.5")
    parser.add_argument(
        "--rsi-pairs",
        default="50/50,55/45,60/40",
        help="Comma-separated long/short thresholds, e.g. 50/50 means long RSI>50 and short RSI<50.",
    )
    parser.add_argument("--hedge-price-caps", default="0.35,0.5,0.65,0.8,1.0")
    parser.add_argument("--min-source1-edges", default="-1,0,0.02")
    parser.add_argument("--min-abs-displacements", default="0,0.0015,0.003")
    parser.add_argument("--risk-dollars", type=float, default=1.0)
    parser.add_argument("--min-research-trades", type=int, default=20)
    parser.add_argument("--top-patterns", type=int, default=20)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    start_date = date.fromisoformat(args.start_date)
    end_date = date.fromisoformat(args.end_date)
    markets = load_markets(args.root, start_date=start_date, end_date=end_date)
    variants = list(
        iter_variants(
            timeframes=_parse_number_list(args.timeframes, int),
            reward_rs=_parse_number_list(args.reward_rs, float),
            body_ratios=_parse_number_list(args.body_ratios, float),
            rsi_pairs=_parse_rsi_pairs(args.rsi_pairs),
            hedge_price_caps=_parse_number_list(args.hedge_price_caps, float),
            min_source1_edges=_parse_number_list(args.min_source1_edges, float),
            min_abs_displacements=_parse_number_list(args.min_abs_displacements, float),
        )
    )
    records_by_variant = mine_patterns(markets, variants, risk_dollars=args.risk_dollars)
    summary_rows = _summary_rows(records_by_variant, min_research_trades=args.min_research_trades)
    ranked = rank_variants(records_by_variant, min_research_trades=args.min_research_trades)

    write_summary_csv(args.output_dir / "pattern_summary.csv", summary_rows)
    top_keys = {key for key, _ in ranked[:args.top_patterns]}
    top_records = [
        record
        for key in top_keys
        for record in records_by_variant.get(key, [])
    ]
    top_records.sort(key=lambda record: (record.variant.key, record.market_date, record.entry_timestamp_utc))
    write_trades_csv(args.output_dir / "top_trades.csv", top_records)

    print(f"loaded markets: {len(markets)}")
    print(f"variants tested: {len(variants)}")
    print(f"summary rows: {len(summary_rows)}")
    print(f"wrote {args.output_dir / 'pattern_summary.csv'}")
    print(f"wrote {args.output_dir / 'top_trades.csv'}")
    print()
    print(format_report(ranked, top_patterns=args.top_patterns))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
