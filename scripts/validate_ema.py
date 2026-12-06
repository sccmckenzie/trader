"""Compare stored EMA values against EMAs re-derived from the bars table.

    uv run scripts/validate_ema.py
    uv run scripts/validate_ema.py --ticker SPY --fast 3 --slow 10 --from 2026-08-11

Reads close prices from `bars` and MACD rows from `macd`, computes EMAs locally
with pandas ewm(span, adjust=False), and prints per-column error stats. The
re-derived EMA starts cold at the first bar in the range, while massive warms
from earlier history, so the first ~2×slow_window bars will diverge — the script
reports stats both with and without those warm-up bars so you can see the
steady-state agreement.
"""

from __future__ import annotations

import argparse
from datetime import datetime

import pandas as pd
import psycopg

from trader.data.store import EXCHANGE_TZ, dsn, et_bounds


def load_bars(conn, *, ticker: str, timespan: str, multiplier: int,
              start: datetime, end: datetime | None) -> pd.DataFrame:
    q = """
    SELECT ts, close FROM bars
    WHERE ticker = %s AND timespan = %s AND multiplier = %s AND ts >= %s
    """
    params: list = [ticker, timespan, multiplier, start]
    if end:
        q += " AND ts < %s"
        params.append(end)
    q += " ORDER BY ts"
    df = pd.read_sql(q, conn, params=params)
    df["ts"] = pd.to_datetime(df.ts, utc=True)
    return df.set_index("ts").sort_index()


def load_macd(conn, *, ticker: str, timespan: str, multiplier: int,
              fast_window: int, slow_window: int,
              start: datetime, end: datetime | None) -> pd.DataFrame:
    q = """
    SELECT ts, ema_fast, ema_slow, macd FROM macd
    WHERE ticker = %s AND timespan = %s AND multiplier = %s
      AND fast_window = %s AND slow_window = %s AND ts >= %s
    """
    params: list = [ticker, timespan, multiplier, fast_window, slow_window, start]
    if end:
        q += " AND ts < %s"
        params.append(end)
    q += " ORDER BY ts"
    df = pd.read_sql(q, conn, params=params)
    df["ts"] = pd.to_datetime(df.ts, utc=True)
    return df.set_index("ts").sort_index()


def report(label: str, stored: pd.Series, derived: pd.Series) -> None:
    diff = (stored - derived).dropna()
    if diff.empty:
        print(f"  {label}: no overlapping rows")
        return
    abs_diff = diff.abs()
    print(f"  {label}: n={len(diff)}  "
          f"max_abs={abs_diff.max():.8f}  mean_abs={abs_diff.mean():.8f}  "
          f"median_abs={abs_diff.median():.8f}")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--ticker", default="SPY")
    p.add_argument("--from", dest="from_", default="2026-08-01")
    p.add_argument("--to", default=None, help="inclusive exchange date")
    p.add_argument("--timespan", default="minute")
    p.add_argument("--multiplier", type=int, default=1)
    p.add_argument("--fast", type=int, default=3)
    p.add_argument("--slow", type=int, default=10)
    args = p.parse_args()

    # Dates are exchange days; --to is inclusive. See et_bounds().
    start, end = et_bounds(args.from_, args.to)
    with psycopg.connect(dsn()) as conn:
        bars = load_bars(conn, ticker=args.ticker, timespan=args.timespan,
                         multiplier=args.multiplier, start=start, end=end)
        stored = load_macd(conn, ticker=args.ticker, timespan=args.timespan,
                           multiplier=args.multiplier, fast_window=args.fast,
                           slow_window=args.slow, start=start, end=end)

    if bars.empty:
        print("No bars found."); return
    if stored.empty:
        print("No MACD rows found."); return
    print(f"bars: {len(bars)}  macd rows: {len(stored)}")

    derived = pd.DataFrame(index=bars.index)
    derived["ema_fast"] = bars.close.ewm(span=args.fast, adjust=False).mean()
    derived["ema_slow"] = bars.close.ewm(span=args.slow, adjust=False).mean()
    derived["macd"] = derived.ema_fast - derived.ema_slow

    joined = stored.join(derived, rsuffix="_local", how="inner")
    if joined.empty:
        print("No overlapping timestamps between bars and macd."); return
    print(f"joined rows: {len(joined)}")

    warmup = 2 * args.slow
    print(f"\nAll rows:")
    for col in ("ema_fast", "ema_slow", "macd"):
        report(col, joined[col], joined[f"{col}_local"])

    if len(joined) > warmup:
        tail = joined.iloc[warmup:]
        print(f"\nAfter warm-up (dropping first {warmup} bars):")
        for col in ("ema_fast", "ema_slow", "macd"):
            report(col, tail[col], tail[f"{col}_local"])
    else:
        print(f"\nOnly {len(joined)} rows — not enough to skip {warmup} warm-up bars.")

    worst = (joined["ema_fast"] - joined["ema_fast_local"]).abs()
    idx = worst.idxmax()
    ts_local = idx.tz_convert(EXCHANGE_TZ)
    print(f"\nWorst ema_fast divergence: {worst.max():.8f} at {ts_local}"
          f"  (stored={joined.loc[idx, 'ema_fast']:.6f}"
          f"  derived={joined.loc[idx, 'ema_fast_local']:.6f})")


if __name__ == "__main__":
    main()
