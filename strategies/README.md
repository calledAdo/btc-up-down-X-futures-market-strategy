# Strategies

Three distinct cross-market strategy tracks were tested on the same universe —
Polymarket daily "Bitcoin Up or Down" binaries paired with Binance BTCUSDT
perpetual futures, 410 daily markets (2025-03-16 → 2026-04-30), noon-ET →
noon-ET window. They share the raw inputs and the HAR-RV volatility model but
differ in signal family, exit discipline, dataset, and outcome.

Each subfolder is self-contained: it explains the strategy, states the verdict,
documents which dataset it uses and how to rebuild it, and gives a step-by-step
reproduction path to the result.

| # | Strategy | Signal family | Hedge exit | Verdict |
|---|---|---|---|---|
| [1](s1_hedge_funded_reversal/) | **Self-funding hedge-funded reversal** | fair-value mispricing + intraday confirmation | hold to resolution | ❌ Rejected |
| [2](s2_path_aware_portfolio/) | **Path-aware 7-signal portfolio** | fixed-time displacement buckets (S1–S8) | **closed at futures-stop minute** | ✅ Positive |
| [3](s3_swing_reversal_pattern_g/) | **Pattern G★ — 60-min swing reversal** | 3-candle swing + RSI(14) | hold to resolution | 🧪 Research candidate |

## Datasets at a glance

| Strategy | Processed build |
|---|---|
| 1 & 3 | `data/processed-plain-har-intraday-curve/binance_polymarket/20260522Tmarket-files-z025-plain-har-intraday-curve-signals-leverage-fees/` (rich: signals + leverage + fees) |
| 2 | `data/processed/binance_polymarket/20260521Tmarket-files-z025-plain-har-fair/` (lean: OHLC + poly + HAR fair value, with `.meta.json`) |

See [`../data/README.md`](../data/README.md) for how every dataset is built from
public Binance/Polymarket sources.

## Shared infrastructure

All three sit on the same pipeline:

- **Volatility:** frozen HAR-RV betas (`scripts/fit_har_betas.py`) + empirical
  intraday variance curve (`src/hca_backtest/intraday_curve.py`).
- **Fair pricing:** digital-option fair probability via Black–Scholes `d2`
  (`src/hca_backtest/pricing.py`, no SciPy — `math.erf`).
- **Path replay:** mark-price liquidation checks, adverse-event-first intrabar
  ordering (`src/hca_backtest/simulator.py`).
- **Split discipline:** research / validation / holdout lockbox
  (`src/hca_backtest/lockbox.py`).
