# AI Regime Calibration Examples

This note captures the days where the frozen HAR-RV volatility model
underestimated the realized maximum BTC displacement inside a Polymarket daily
market window.

The purpose is not to hardcode these dates. The purpose is to provide concrete
examples for calibrating the future AI regime layer so it can learn when to
inflate volatility moderately, inflate aggressively, or veto trading entirely.

## Definition Used

The volatility audit defines an underestimation window as:

```text
actual_max_abs_to_expected_max > 1
```

Meaning:

```text
actual_max_abs_displacement_pct
>
model_expected_max_abs_displacement_pct
```

Where:

```text
actual_max_abs_displacement_pct
= max(
    abs(max_spot_high_during_window - K) / K,
    abs(min_spot_low_during_window - K) / K
)
```

And:

```text
model_expected_max_abs_displacement_pct
= sqrt(pi / 2) * sigma_final * sqrt(horizon_hours / 8760)
```

This is an audit of maximum intraday movement from the Polymarket start price
`K`. It is not the Stage 4 survival/excursion gate.

## AI Multiplier Sensitivity

The audit also recomputed the model max-displacement bands under hypothetical
AI volatility multipliers. These are not claims that a historical AI model would
have known the regime in real time. They are sensitivity examples.

| AI multiplier | Expected-max breaches | 95% max breaches | 99% max breaches | Expected-max coverage |
|---:|---:|---:|---:|---:|
| 1.0x | 25 | 6 | 2 | 89.67% |
| 1.5x | 8 | 1 | 0 | 96.69% |
| 2.0x | 2 | 1 | 0 | 99.17% |
| 3.0x | 1 | 0 | 0 | 99.59% |
| 4.0x | 0 | 0 | 0 | 100.00% |

Interpretation:

- `1.0x` is the baseline statistical model.
- `1.5x` covers most moderate stress days without massively widening all days.
- `2.0x` covers nearly everything except the most extreme shock windows.
- `3.0x` is crisis-grade inflation, leaving only the worst observed move.
- `4.0x` covers all observed windows, but would likely overestimate ordinary
  days and should be reserved for true crisis/veto conditions.

The aim is balance: anticipate maximum movement without blindly overestimating
every day.

## Strongest Underestimation Windows

| Polymarket window start | Actual max | Model expected max | Ratio | Direction | Likely catalyst / notes |
|---|---:|---:|---:|---|---|
| 2025-10-10 | 14.21% | 4.27% | 3.33x | Down | Very clear shock day. Trump announced additional China tariffs; crypto had a historic liquidation cascade. CoinGecko reported BTC fell about 14.5%, total crypto market cap lost about $350B, and forced liquidations exceeded $19B. Sources: [CoinGecko](https://www.coingecko.com/learn/october-10-crypto-crash-explained), [Bloomberg](https://www.bloomberg.com/news/articles/2025-10-10/crypto-sees-more-than-3-billion-in-liquidations-in-past-hour). |
| 2026-02-05 | 11.90% | 5.03% | 2.36x | Down | Very clear. BTC plunged below about $64K, with forced liquidations and collapsing sentiment after the Feb 4 selloff. Axios reported BTC was down over 13% on the day and about 46% from its October high. Source: [Axios](https://www.axios.com/2026/02/05/btc-price-bitcoin-crypto). |
| 2026-02-04 | 9.59% | 4.94% | 1.94x | Down | Clear. Reported drivers were hawkish macro expectations, geopolitical/trade tensions, and leveraged liquidations. Crypto.news reported BTC touched about $72.9K and had broken below major support levels. Source: [crypto.news](https://crypto.news/heres-why-bitcoin-price-fell-today-feb-4/). |
| 2025-11-30 | 8.64% | 4.52% | 1.91x | Down | Continuation of late-November crypto weakness. Reports around Nov 30 / Dec 1 described BTC losing key support and sliding toward the mid-$80Ks. Source: [news.bitcoin.com](https://news.bitcoin.com/bitcoin-falls-off-a-cliff-as-91k-support-vaporizes/). |
| 2025-11-20 | 8.26% | 4.70% | 1.76x | Down | Clear. BTC fell below about $86K-$87K amid macro pressure, hawkish Fed/rate-cut repricing, and broader risk-off sentiment. Sources: [Forbes](https://www.forbes.com/sites/digital-assets/2025/11/20/bitcoin-falls-to-fresh-multimonth-low-as-macro-factors-fuel-continued-declines/), [Axios](https://www.axios.com/2025/11/21/bitcoin-value-price-crypto-coin-sell-off). |
| 2025-12-01 | 7.89% | 4.51% | 1.75x | Up | Broad volatility around a leverage reset. News framed Dec 1 as a crypto selloff / BTC crash to about $86K, but this market window's maximum was upside from K, likely because K was set after weakness and price rebounded intraday. Source: [TS2](https://ts2.tech/en/crypto-prices-today-december-1-2025-bitcoin-btc-crashes-to-86k-as-ethereum-eth-and-altcoins-slide/). |
| 2026-03-03 | 7.96% | 4.98% | 1.60x | Up | Search found rally/commentary, but no single clean macro catalyst. Likely relief rally or short squeeze after deeply bearish February conditions. Source: [FX Leaders](https://www.fxleaders.com/news/2026/03/03/bitcoins-march-3-rally-had-the-right-price-wrong-reason/). |
| 2026-04-07 | 6.85% | 4.45% | 1.54x | Up | Clear. BTC rallied around 4% on Iran ceasefire hopes / geopolitical de-escalation, creating risk-on flow. Source: [Middle East Insider](https://themiddleeastinsider.com/2026/04/07/bitcoin-price-today-69000-iran-ceasefire/). |

## Other Underestimation Windows

| Date | Ratio | Direction | Notes |
|---|---:|---|---|
| 2026-01-28 | 1.38x | Down | Part of late-January selloff. Reports cite Fed holding rates, fewer expected cuts, ETF outflows, geopolitical risk, and liquidation pressure. Source: [news.bitcoin.com](https://news.bitcoin.com/3-reasons-bitcoin-buckled-as-january-closed/). |
| 2025-11-13 | 1.34x | Down | BTC broke below $100K; sources cite liquidity drain, crypto-stock selloff, and weakening risk appetite. Sources: [CoinDesk](https://www.coindesk.com/markets/2025/11/13/bitcoin-slides-to-usd100k-crypto-stocks-eviscerated-as-liquidity-crunch-hammers-risk-markets), [Bloomberg](https://www.bloomberg.com/news/articles/2025-11-13/bitcoin-sinks-deeper-below-100-000-as-bear-market-grips-crypto). |
| 2026-01-31 | 1.31x | Down | Late-January selloff accelerated. Reported drivers: ETF outflows, U.S.-Iran tensions, shutdown/regulatory uncertainty, and weekend liquidity. Source: [news.bitcoin.com](https://news.bitcoin.com/3-reasons-bitcoin-buckled-as-january-closed/). |
| 2026-02-24 | 1.31x | Up | No single clean catalyst found. Likely rebound/aftershock following the Feb 22-23 selloff below $65K. |
| 2026-04-13 | 1.30x | Up | Search found BTC near about $71K amid shifting global sentiment; less clear than Apr 7 / Apr 21. Source: [LatestLY](https://www.latestly.com/business/bitcoin-price-today-april-13-2026-btc-price-trades-near-usd-71000-mark-amid-shifting-global-market-sentiment-7391059.html). |
| 2025-10-21 | 1.25x | Down | Post-Oct-10 leverage reset continued. CoinDesk/Incrypted cite excess leverage flush, liquidations, and U.S.-China trade tension ahead of Trump-Xi meeting. Sources: [CoinDesk](https://www.coindesk.com/daybook-us/2025/10/21/bitcoin-drops-as-market-flushes-excess-leverage-crypto-daybook-americas/), [Incrypted](https://incrypted.com/en/bitcoin-dropped-below-108000/). |
| 2026-03-01 | 1.21x | Up | Search found market commentary but no obvious single catalyst. Likely relief rally / positioning after February crash. |
| 2026-01-29 | 1.16x | Down | Same late-January risk-off cluster as Jan 28/31: Fed rate-cut repricing, ETF outflows, geopolitical tension. |
| 2025-11-17 | 1.14x | Down | Clear. Reuters reported BTC fell below $90K, with ETF outflows after Oct 10, weak buy-side demand, and concern around crypto treasury companies. Source: [Reuters via Investing.com](https://www.investing.com/news/economy-news/bitcoin-drops-below-90000-in-sign-of-souring-mood-4364115). |
| 2026-02-12 | 1.12x | Up | No strong single-date catalyst found. Probably post-crash rebound volatility after the Feb 4-6 liquidation event. |
| 2025-12-08 | 1.10x | Up | BTC/crypto market green on Fed rate-cut optimism and Santa-rally positioning. Source: [LiveMint](https://www.livemint.com/market/commodities/bitcoin-price-today-8-dec-91304-cryptocurrency-markets-green-why-optimism-us-fed-rates-brief-rebound-is-bear-run-ending-11765168016373.html). |
| 2026-03-12 | 1.08x | Up | CPI came in in-line, BTC dipped and recovered; next-day rally sources cite SEC/CFTC regulatory coordination and oil-fear easing. Sources: [Cryptora Media](https://cryptoramedia.com/bitcoin-price-prediction-march-12-2026/), [CoinCentral](https://coincentral.com/bitcoin-btc-price-btc-surges-near-72k-heres-what-sparked-the-rally/). |
| 2026-01-13 | 1.08x | Up | Clear. Crypto rally triggered by U.S. inflation data: headline CPI in-line, core CPI eased, supporting risk assets. Source: [crypto.news](https://crypto.news/heres-why-bitcoin-altcoins-today-13-jan/). |
| 2026-04-21 | 1.03x | Up | Clear-ish. BTC near about $76K amid Iran ceasefire talks, ETF inflows, and improved risk sentiment. Source: [LatestLY](https://www.latestly.com/business/bitcoin-price-today-april-21-2026-btc-price-trades-near-usd-76000-mark-amid-iran-ceasefire-talks-shifting-global-market-sentiment-7401689.html). |
| 2026-03-26 | 1.03x | Down | BTC slipped below about $69K as oil surge, no Fed cuts priced, and large BTC options expiry risk weighed on sentiment. Source: [TS2](https://ts2.tech/en/bitcoin-price-today-btc-slips-below-69000-as-oil-surge-drags-coinbase-strategy-stocks-lower/). |
| 2026-02-22 | 1.02x | Down | Clear. BTC fell below about $65K in a sharp two-hour move; reports cite large holders moving coins to exchanges, loss-taking by recent buyers, and fragile market structure. Sources: [Bitcoin Magazine](https://bitcoinmagazine.com/markets/bitcoin-price-crashes-below-65000), [CCN](https://www.ccn.com/analysis/crypto/bitcoin-btc-market-sentiment-worse-price-drop-65k/). |
| 2025-12-04 | 1.01x | Down | Weakest match. Market chatter and ongoing December volatility, but no obvious major single news event on that exact date. |

## Pattern For AI Calibration

The HAR-RV model does not fail randomly. The misses cluster around:

1. Macro shocks: tariffs, Fed/rate-cut repricing, CPI/FOMC expectations.
2. Geopolitical shocks: Iran / Middle East headlines and de-escalation rallies.
3. Crypto market structure: ETF outflows, thin liquidity, high open interest,
   forced liquidations, and leverage resets.
4. Post-crash aftershocks: smaller underestimates shortly after major shock
   days such as 2025-10-10 and 2026-02-05.

## Suggested AI Regime Behavior

The future AI layer should not output a hardcoded multiplier from this table.
Instead, these examples suggest rough behavior:

| Regime impression | Suggested behavior | Reason |
|---|---|---|
| Ordinary day, no clear macro/geopolitical/market-structure stress | `1.0x` | Avoid overestimating volatility and suppressing useful signals. |
| Moderate event risk or fragile market structure | `1.25x` to `1.5x` | Covers many near-miss days without over-widening every setup. |
| Active macro/geopolitical shock or liquidation risk | `1.5x` to `2.0x` | Covers most observed underestimates while staying below crisis-level inflation. |
| Crisis / cascading liquidation / headline shock already active | `3.0x` to `4.0x` or veto | Historical examples show hard jumps can exceed statistical volatility. Trading may be worse than merely widening σ. |

The goal is a balanced estimate of maximum daily movement: anticipate likely
stress when evidence is present, but avoid a permanently inflated volatility
model that makes every normal day look dangerous.

## Files Produced By Current Audit

- `data/processed/volatility_audit.csv`
- `data/processed/volatility_audit_ai_sensitivity.csv`

