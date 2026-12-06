"""Postgres storage for MACD legs, plus the signal line derived on read.

One table, `macd`, keyed by (ticker, timespan, multiplier, fast_window,
slow_window, ts) — the window pair is part of the key so several
parameterizations coexist without a schema change, and re-pulling an overlapping
range updates rows in place. Same upsert story as `bars` in `store.py`, and the
same lack of a migration story: changing a column means dropping the table and
re-pulling.

Only what massive returned is stored — the two EMAs and their difference. The
signal line is an EMA of that difference, so it is a *choice* of period rather
than an observation, and `read_macd` computes it at whatever period the caller
asks for. Re-parameterizing the signal window therefore costs nothing; changing
the fast/slow pair is what needs a new pull.

The reason the legs come from the EMA endpoint rather than massive's own MACD
endpoint is that the latter rejects `signal_window >= long_window`, which rules
out 3/10/16. The MACD line is `EMA(fast) - EMA(slow)` regardless of signal
period, so two EMA calls reconstruct it with no such constraint.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, date, datetime

import pandas as pd
import psycopg

from trader.data.store import EXCHANGE_TZ, RTH_CLOSE, RTH_OPEN, dsn, et_bounds

SCHEMA = """
CREATE TABLE IF NOT EXISTS macd (
    ticker       TEXT        NOT NULL,
    timespan     TEXT        NOT NULL,
    multiplier   INTEGER     NOT NULL,
    fast_window  INTEGER     NOT NULL,
    slow_window  INTEGER     NOT NULL,
    ts           TIMESTAMPTZ NOT NULL,
    ema_fast     DOUBLE PRECISION,
    ema_slow     DOUBLE PRECISION,
    macd         DOUBLE PRECISION,
    modified_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (ticker, timespan, multiplier, fast_window, slow_window, ts)
);
"""

UPSERT = """
INSERT INTO macd (ticker, timespan, multiplier, fast_window, slow_window, ts,
                  ema_fast, ema_slow, macd)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (ticker, timespan, multiplier, fast_window, slow_window, ts) DO UPDATE SET
    ema_fast = EXCLUDED.ema_fast,
    ema_slow = EXCLUDED.ema_slow,
    macd = EXCLUDED.macd,
    -- now() is transaction start time, so every row in one write shares a stamp.
    modified_at = now();
"""

SELECT = """
SELECT ts, ema_fast, ema_slow, macd
FROM macd
WHERE ticker = %s AND timespan = %s AND multiplier = %s
  AND fast_window = %s AND slow_window = %s
  AND (%s::timestamptz IS NULL OR ts >= %s)
  AND (%s::timestamptz IS NULL OR ts < %s)
ORDER BY ts;
"""


def write_macd(
    rows: Iterable[tuple[int, float, float, float]],
    *,
    ticker: str,
    timespan: str,
    fast_window: int,
    slow_window: int,
    multiplier: int = 1,
    conninfo: str | None = None,
) -> int:
    """Upsert `(timestamp_ms, ema_fast, ema_slow, macd)` tuples. Returns rows written."""
    prepared = [
        (
            ticker,
            timespan,
            multiplier,
            fast_window,
            slow_window,
            # massive gives epoch milliseconds, UTC.
            datetime.fromtimestamp(ts / 1000, tz=UTC),
            ema_fast,
            ema_slow,
            macd,
        )
        for ts, ema_fast, ema_slow, macd in rows
    ]
    if not prepared:
        return 0

    with psycopg.connect(conninfo or dsn()) as conn, conn.cursor() as cur:
        cur.execute(SCHEMA)
        cur.executemany(UPSERT, prepared)
    return len(prepared)


def read_macd(
    *,
    ticker: str = "SPY",
    timespan: str = "minute",
    fast_window: int = 3,
    slow_window: int = 10,
    signal_window: int = 16,
    multiplier: int = 1,
    start: str | date | datetime | None = None,
    end: str | date | datetime | None = None,
    rth: bool = True,
    warmup_bars: int = 60,
    conninfo: str | None = None,
) -> pd.DataFrame:
    """Read stored MACD legs and derive the signal line and histogram.

    Returns a frame indexed by exchange-local timestamp with columns
    `ema_fast`, `ema_slow`, `macd`, `signal`, `histogram`, `day`.
    `start`/`end` follow `et_bounds()`: naive values are exchange time, and a
    bare-date `end` includes that day.

    The signal EMA is reset per session and the first `warmup_bars` of each
    session are dropped. Both matter: an EMA carried across the overnight gap
    reads that gap as a large momentum impulse, and the first bars of a session
    are still dominated by whatever seeded the average.

    That handling is a mitigation, not a fix. The `macd` column itself came from
    massive, whose EMAs run continuously across session boundaries and are
    warmed from thin overnight prints — on 2026-08-05 the warm-up window behind
    the 04:00 bar held 36 prints spanning 8.6 hours, which the API treats as 36
    consecutive periods. Nothing on the read side can undo that; discarding the
    early bars is what keeps it out of the usable range.
    """
    lo, hi = et_bounds(start, end)
    params = (
        ticker, timespan, multiplier, fast_window, slow_window,
        lo, lo, hi, hi,
    )
    with psycopg.connect(conninfo or dsn()) as conn, conn.cursor() as cur:
        cur.execute(SELECT, params)
        rows = cur.fetchall()

    df = pd.DataFrame(rows, columns=["ts", "ema_fast", "ema_slow", "macd"])
    if df.empty:
        return df.assign(signal=[], histogram=[], day=[]).set_index("ts")

    df["ts"] = pd.to_datetime(df.ts, utc=True).dt.tz_convert(EXCHANGE_TZ)
    df = df.set_index("ts").sort_index()
    if rth:
        df = df.between_time(RTH_OPEN, RTH_CLOSE)
    df["day"] = df.index.normalize()

    sessions = []
    for _, g in df.groupby("day", sort=True):
        g = g.copy()
        g["signal"] = g.macd.ewm(span=signal_window, adjust=False).mean()
        g["histogram"] = g.macd - g.signal
        sessions.append(g.iloc[warmup_bars:])

    if not sessions:
        return df.assign(signal=pd.NA, histogram=pd.NA)
    return pd.concat(sessions)
