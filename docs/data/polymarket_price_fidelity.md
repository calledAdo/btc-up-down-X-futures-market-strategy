# Polymarket Price History Fidelity

Polymarket outcome price histories are fetched from:

```text
https://clob.polymarket.com/prices-history
```

The backtest data refresh should request minute-level histories:

```text
--price-fidelity 1
```

Older cached files used `fidelity=15`, which produced roughly one price point
every 15 minutes. Those files should not be mixed with minute-level refreshed
files when rebuilding joined snapshots.

## March 2025 Availability

The March 2025 Polymarket data available to this project is only:

```text
2025-03-16 through 2025-03-30
```

This fragment is intentionally excluded from the formal v4.1 lockbox split.
It may be used for pipeline sanity checks only.

The committed v4.1 backtest window starts on:

```text
2025-04-01
```

