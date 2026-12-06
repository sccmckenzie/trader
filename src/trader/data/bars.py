"""Postgres storage for OHLCV aggregate bars.

One table, `bars`, keyed by (ticker, timespan, multiplier, ts) so re-pulling an
overlapping date range updates rows in place instead of duplicating them —
backfills and daily top-ups can both just run. `modified_at` records when a row
was last written — it tracks our write, not anything about the market.

Schema, connection and the migration caveat live in `db.py`; time-input rules
in `trader.market_time`.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, datetime

import pandas as pd

from trader.data.db import fetch_all, ms_to_utc, write_rows
from trader.market_time import EXCHANGE_TZ, RTH_CLOSE, RTH_OPEN, et_bounds

UPSERT = """
INSERT INTO bars (ticker, timespan, multiplier, ts, open, high, low, close,
                  volume, vwap, transactions, otc)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (ticker, timespan, multiplier, ts) DO UPDATE SET
    open = EXCLUDED.open,
    high = EXCLUDED.high,
    low = EXCLUDED.low,
    close = EXCLUDED.close,
    volume = EXCLUDED.volume,
    vwap = EXCLUDED.vwap,
    transactions = EXCLUDED.transactions,
    otc = EXCLUDED.otc,
    -- now() is transaction start time, so every row in one write shares a stamp.
    modified_at = now();
"""

SELECT = """
SELECT ts, open, high, low, close, volume, vwap, transactions
FROM bars
WHERE ticker = %(ticker)s AND timespan = %(timespan)s AND multiplier = %(multiplier)s
  AND (%(start)s::timestamptz IS NULL OR ts >= %(start)s)
  AND (%(end)s::timestamptz IS NULL OR ts < %(end)s)
ORDER BY ts;
"""


def write_aggs(
    aggs: Iterable,
    *,
    ticker: str,
    timespan: str,
    multiplier: int = 1,
    conninfo: str | None = None,
) -> int:
    """Upsert massive `Agg` objects into `bars`. Returns rows written."""
    rows = [
        (
            ticker,
            timespan,
            multiplier,
            ms_to_utc(a.timestamp),
            a.open,
            a.high,
            a.low,
            a.close,
            a.volume,
            a.vwap,
            a.transactions,
            a.otc,
        )
        for a in aggs
    ]
    return write_rows(UPSERT, rows, conninfo=conninfo)


def read_bars(
    *,
    ticker: str = "SPY",
    timespan: str = "minute",
    multiplier: int = 1,
    start: str | date | datetime | None = None,
    end: str | date | datetime | None = None,
    rth: bool = True,
    conninfo: str | None = None,
) -> pd.DataFrame:
    """Read OHLCV bars, indexed by exchange-local timestamp.

    `start`/`end` follow `et_bounds()`: naive values are exchange time, and a
    bare-date `end` includes that day. Columns are the OHLCV fields plus `day`.
    """
    lo, hi = et_bounds(start, end)
    params = {
        "ticker": ticker, "timespan": timespan, "multiplier": multiplier,
        "start": lo, "end": hi,
    }
    rows = fetch_all(SELECT, params, conninfo=conninfo)

    cols = ["ts", "open", "high", "low", "close", "volume", "vwap", "transactions"]
    df = pd.DataFrame(rows, columns=cols)
    if df.empty:
        return df.assign(day=[]).set_index("ts")

    df["ts"] = pd.to_datetime(df.ts, utc=True).dt.tz_convert(EXCHANGE_TZ)
    df = df.set_index("ts").sort_index()
    if rth:
        df = df.between_time(RTH_OPEN, RTH_CLOSE)
    df["day"] = df.index.normalize()
    return df
