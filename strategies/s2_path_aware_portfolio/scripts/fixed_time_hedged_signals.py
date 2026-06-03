#!/usr/bin/env python3
"""Verify and mine fixed-time Polymarket-hedged futures signals."""

from __future__ import annotations

import argparse
import csv
import json
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.hca_backtest.lockbox import V41_SPLIT


@dataclass(frozen=True)
class TicketRow:
    index: int
    timestamp_utc: str
    futures_open: float
    futures_close: float
    futures_high: float
    futures_low: float
    poly_up: float
    poly_down: float


@dataclass(frozen=True)
class Market:
    path: Path
    slug: str
    day: date
    start_price: float
    rows: list[TicketRow]


@dataclass(frozen=True)
class SignalSpec:
    name: str
    minute: int
    low_bps: float
    high_bps: float
    direction: str

    @property
    def hedge_side(self) -> str:
        return "up" if self.direction == "short" else "down"

    @property
    def key(self) -> str:
        return f"{self.name}|T={self.minute}|bps=[{self.low_bps},{self.high_bps})|{self.direction}"


@dataclass(frozen=True)
class TradeResult:
    signal: str
    market_slug: str
    day: date
    split: str
    direction: str
    hedge_side: str
    entry_bps: float
    entry_price: float
    hedge_price: float
    q: float
    exit_reason: str
    exit_index: int
    futures_pnl: float
    hedge_pnl: float
    total_pnl: float
    r_multiple: float
    resolved_side: str


def hedge_quantity(*, leverage: float, stop_loss: float, hedge_price: float) -> float:
    if not 0.0 < hedge_price < 1.0:
        raise ValueError("hedge_price must be in (0, 1)")
    risk = leverage * stop_loss
    return risk / (1.0 - hedge_price + risk * hedge_price)


def _float(row: dict[str, str], key: str) -> float:
    value = row.get(key, "")
    if value == "":
        return 0.0
    return float(value)


def load_market(path: Path, start: date, end: date) -> Market | None:
    meta_path = path.with_suffix(".meta.json")
    if not meta_path.exists():
        return None
    day = datetime.fromisoformat(json.loads(meta_path.read_text(encoding="utf-8"))["close_time_utc"]).date()
    if day < start or day > end:
        return None
    with path.open(newline="", encoding="utf-8") as handle:
        raw = list(csv.DictReader(handle))
    if not raw:
        return None
    start_price = _float(raw[0], "futures_open")
    if start_price <= 0:
        return None
    rows = []
    for index, row in enumerate(raw):
        rows.append(
            TicketRow(
                index=index,
                timestamp_utc=row["timestamp_utc"],
                futures_open=_float(row, "futures_open"),
                futures_close=_float(row, "futures_close"),
                futures_high=_float(row, "futures_high"),
                futures_low=_float(row, "futures_low"),
                poly_up=_float(row, "poly_up_price"),
                poly_down=_float(row, "poly_down_price"),
            )
        )
    return Market(path=path, slug=path.stem, day=day, start_price=start_price, rows=rows)


def load_markets(root: Path, start: date, end: date) -> list[Market]:
    return [
        market
        for path in sorted(root.glob("*/*.csv"))
        if (market := load_market(path, start, end)) is not None
    ]


def replay_fixed_time_trade(
    rows: list[TicketRow],
    *,
    entry_index: int,
    direction: str,
    hedge_side: str,
    leverage: float,
    stop_loss: float,
    start_price: float,
) -> TradeResult:
    entry = rows[entry_index]
    hedge_price = entry.poly_up if hedge_side == "up" else entry.poly_down
    q = hedge_quantity(leverage=leverage, stop_loss=stop_loss, hedge_price=hedge_price)
    futures_capital = 1.0 - q * hedge_price
    entry_price = entry.futures_close
    stop_price = entry_price * (1.0 + stop_loss) if direction == "short" else entry_price * (1.0 - stop_loss)
    exit_reason = "resolution"
    exit_index = len(rows) - 1
    exit_price = rows[-1].futures_close
    hedge_exit_price: float | None = None

    for row in rows[entry_index + 1:]:
        if direction == "short" and row.futures_high >= stop_price:
            exit_reason = "stop"
            exit_index = row.index
            exit_price = stop_price
            hedge_exit_price = row.poly_up if hedge_side == "up" else row.poly_down
            break
        if direction == "long" and row.futures_low <= stop_price:
            exit_reason = "stop"
            exit_index = row.index
            exit_price = stop_price
            hedge_exit_price = row.poly_up if hedge_side == "up" else row.poly_down
            break

    signed_return = (entry_price - exit_price) / entry_price if direction == "short" else (exit_price - entry_price) / entry_price
    futures_pnl = futures_capital * leverage * signed_return

    final_price = rows[-1].futures_close
    resolved_side = "up" if final_price > start_price else "down"
    if exit_reason == "stop":
        hedge_pnl = q * ((hedge_exit_price or 0.0) - hedge_price)
    else:
        hedge_pnl = q * ((1.0 - hedge_price) if hedge_side == resolved_side else -hedge_price)

    total = futures_pnl + hedge_pnl
    risk = futures_capital * leverage * stop_loss
    entry_bps = (entry_price / start_price - 1.0) * 10_000.0
    return TradeResult(
        signal="",
        market_slug="",
        day=date(1970, 1, 1),
        split="",
        direction=direction,
        hedge_side=hedge_side,
        entry_bps=entry_bps,
        entry_price=entry_price,
        hedge_price=hedge_price,
        q=q,
        exit_reason=exit_reason,
        exit_index=exit_index,
        futures_pnl=futures_pnl,
        hedge_pnl=hedge_pnl,
        total_pnl=total,
        r_multiple=total / risk if risk else 0.0,
        resolved_side=resolved_side,
    )


CLAUDE_SIGNALS = [
    SignalSpec("S1_late_mild_down", 1080, -30, -5, "short"),
    SignalSpec("S2_quiet_midday", 240, -5, 5, "short"),
    SignalSpec("S3_early_modest_up", 240, 5, 30, "long"),
    SignalSpec("S4_midday_modest_up", 540, 5, 30, "long"),
    SignalSpec("S5_morning_dump", 60, -80, -30, "short"),
    SignalSpec("S6_mid_dump", 540, -150, -80, "short"),
    SignalSpec("S8_late_dump", 1080, -150, -80, "short"),
]


def evaluate_signal(market: Market, spec: SignalSpec, *, leverage: float, stop_loss: float) -> TradeResult | None:
    if spec.minute >= len(market.rows):
        return None
    entry = market.rows[spec.minute]
    if min(entry.futures_close, entry.poly_up, entry.poly_down) <= 0:
        return None
    bps = (entry.futures_close / market.start_price - 1.0) * 10_000.0
    if not (spec.low_bps <= bps < spec.high_bps):
        return None
    result = replay_fixed_time_trade(
        market.rows,
        entry_index=spec.minute,
        direction=spec.direction,
        hedge_side=spec.hedge_side,
        leverage=leverage,
        stop_loss=stop_loss,
        start_price=market.start_price,
    )
    return TradeResult(
        signal=spec.key,
        market_slug=market.slug,
        day=market.day,
        split=V41_SPLIT.label(market.day),
        direction=result.direction,
        hedge_side=result.hedge_side,
        entry_bps=bps,
        entry_price=result.entry_price,
        hedge_price=result.hedge_price,
        q=result.q,
        exit_reason=result.exit_reason,
        exit_index=result.exit_index,
        futures_pnl=result.futures_pnl,
        hedge_pnl=result.hedge_pnl,
        total_pnl=result.total_pnl,
        r_multiple=result.r_multiple,
        resolved_side=result.resolved_side,
    )


def summarize(results: list[TradeResult]) -> dict[str, float | int | str]:
    n = len(results)
    wins = [r for r in results if r.total_pnl > 0]
    losses = [r for r in results if r.total_pnl < 0]
    avg_win = sum(r.total_pnl for r in wins) / len(wins) if wins else 0.0
    avg_loss = -sum(r.total_pnl for r in losses) / len(losses) if losses else 0.0
    return {
        "n": n,
        "win_rate": len(wins) / n if n else 0.0,
        "mean": sum(r.total_pnl for r in results) / n if n else 0.0,
        "worst": min((r.total_pnl for r in results), default=0.0),
        "best": max((r.total_pnl for r in results), default=0.0),
        "avg_win": avg_win,
        "avg_loss": avg_loss,
        "observed_reward_risk": avg_win / avg_loss if avg_loss else 0.0,
        "stops": sum(1 for r in results if r.exit_reason == "stop"),
        "up_resolutions": sum(1 for r in results if r.resolved_side == "up"),
        "down_resolutions": sum(1 for r in results if r.resolved_side == "down"),
        "avg_hedge_price": sum(r.hedge_price for r in results) / n if n else 0.0,
    }


def write_csv(path: Path, rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def result_row(r: TradeResult) -> dict[str, str]:
    return {
        "signal": r.signal,
        "market_slug": r.market_slug,
        "day": r.day.isoformat(),
        "split": r.split,
        "direction": r.direction,
        "hedge_side": r.hedge_side,
        "entry_bps": f"{r.entry_bps:.6f}",
        "entry_price": f"{r.entry_price:.8f}",
        "hedge_price": f"{r.hedge_price:.8f}",
        "q": f"{r.q:.8f}",
        "exit_reason": r.exit_reason,
        "exit_index": str(r.exit_index),
        "futures_pnl": f"{r.futures_pnl:.8f}",
        "hedge_pnl": f"{r.hedge_pnl:.8f}",
        "total_pnl": f"{r.total_pnl:.8f}",
        "r_multiple": f"{r.r_multiple:.8f}",
        "resolved_side": r.resolved_side,
    }


def summary_row(signal: str, results: list[TradeResult]) -> dict[str, str]:
    all_stats = summarize(results)
    row = {
        "signal": signal,
        "n": str(all_stats["n"]),
        "win_rate": f"{all_stats['win_rate']:.6f}",
        "mean": f"{all_stats['mean']:.6f}",
        "worst": f"{all_stats['worst']:.6f}",
        "best": f"{all_stats['best']:.6f}",
        "avg_win": f"{all_stats['avg_win']:.6f}",
        "avg_loss": f"{all_stats['avg_loss']:.6f}",
        "observed_reward_risk": f"{all_stats['observed_reward_risk']:.6f}",
        "stops": str(all_stats["stops"]),
        "up_resolutions": str(all_stats["up_resolutions"]),
        "down_resolutions": str(all_stats["down_resolutions"]),
        "avg_hedge_price": f"{all_stats['avg_hedge_price']:.6f}",
    }
    for split in ("research", "validation", "holdout"):
        stats = summarize([r for r in results if r.split == split])
        row[f"{split}_n"] = str(stats["n"])
        row[f"{split}_win_rate"] = f"{stats['win_rate']:.6f}"
        row[f"{split}_mean"] = f"{stats['mean']:.6f}"
    return row


def mine_specs() -> list[SignalSpec]:
    specs = []
    bins = [(-200, -150), (-150, -80), (-80, -30), (-30, -5), (-5, 5), (5, 30), (30, 80), (80, 150), (150, 200)]
    for minute in [60, 120, 240, 360, 540, 720, 900, 1080, 1200]:
        for low, high in bins:
            for direction in ("long", "short"):
                specs.append(SignalSpec(f"mine_T{minute}_{low}_{high}_{direction}", minute, low, high, direction))
    return specs


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--start-date", default="2025-04-01")
    parser.add_argument("--end-date", default="2026-04-30")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--leverage", type=float, default=5.0)
    parser.add_argument("--stop-loss", type=float, default=0.008)
    parser.add_argument("--min-n", type=int, default=25)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    markets = load_markets(args.root, date.fromisoformat(args.start_date), date.fromisoformat(args.end_date))
    specs = CLAUDE_SIGNALS + mine_specs()
    results_by_signal: dict[str, list[TradeResult]] = {}
    all_results: list[TradeResult] = []
    for spec in specs:
        signal_results = []
        for market in markets:
            result = evaluate_signal(market, spec, leverage=args.leverage, stop_loss=args.stop_loss)
            if result is not None:
                signal_results.append(result)
                all_results.append(result)
        results_by_signal[spec.key] = signal_results

    summary_rows = [
        summary_row(signal, results)
        for signal, results in results_by_signal.items()
        if len(results) >= args.min_n
    ]
    summary_rows.sort(key=lambda row: (float(row["win_rate"]), float(row["mean"]), int(row["n"])), reverse=True)
    write_csv(args.output_dir / "fixed_time_signal_summary.csv", summary_rows)
    write_csv(args.output_dir / "fixed_time_signal_trades.csv", [result_row(r) for r in all_results])

    print(f"loaded markets: {len(markets)}")
    print(f"signals tested: {len(specs)}")
    print(f"summary rows n>={args.min_n}: {len(summary_rows)}")
    for row in summary_rows[:20]:
        print(
            f"{row['signal']} n={row['n']} win={float(row['win_rate'])*100:.1f}% "
            f"mean={float(row['mean'])*100:.2f}% rr={float(row['observed_reward_risk']):.2f} "
            f"stops={row['stops']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
