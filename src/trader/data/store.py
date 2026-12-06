"""Postgres storage for OHLCV aggregate bars.

One table, `bars`, keyed by (ticker, timespan, multiplier, ts) so re-pulling an
overlapping date range updates rows in place instead of duplicating them —
backfills and daily top-ups can both just run. `modified_at` records when a row
was last written — it tracks our write, not anything about the market.

There is no migration story yet: SCHEMA only runs on a table that doesn't exist,
so changing a column here means dropping `bars` and re-pulling. That's the right
trade while the data is small and re-fetchable — revisit it once a backfill costs
real time or money.

Connection comes from `DATABASE_URL` if set; otherwise it is assembled from the
same POSTGRES_* variables compose.yaml reads, so overriding the password in .env
moves both the container and this module together.

Time inputs: every `read_*` function in this package runs `start`/`end` through
`et_bounds()`. Naive values (strings or datetimes with no zone) are exchange
time, America/New_York, the same zone the returned frames are indexed in.
Values that carry a zone are used as given. A naive time must never reach SQL
on its own: the session timezone is UTC, so Postgres would shift it by 4-5
hours without any error.
"""

from __future__ import annotations

import os
import zoneinfo
from collections.abc import Iterable
from datetime import UTC, date, datetime, time, timedelta
from urllib.parse import quote

import pandas as pd
import psycopg

EXCHANGE_TZ = "America/New_York"
RTH_OPEN, RTH_CLOSE = "09:30", "15:59"
ET = zoneinfo.ZoneInfo(EXCHANGE_TZ)


def date_only(t: object) -> date | None:
    """The date if `t` is a bare date (a `date` object or "YYYY-MM-DD"), else None."""
    if isinstance(t, datetime):
        return None
    if isinstance(t, date):
        return t
    if isinstance(t, str):
        try:
            return date.fromisoformat(t)
        except ValueError:
            return None
    return None


def to_et(t: str | date | datetime) -> datetime:
    """Parse to a tz-aware datetime. Naive values are exchange time; aware ones pass through.

    A bare date becomes midnight exchange time at the start of that day.
    """
    if (d := date_only(t)) is not None:
        return datetime.combine(d, time(), tzinfo=ET)
    if isinstance(t, str):
        t = datetime.fromisoformat(t)
    if t.tzinfo is None:
        t = t.replace(tzinfo=ET)
    return t


def et_bounds(
    start: str | date | datetime | None,
    end: str | date | datetime | None,
) -> tuple[datetime | None, datetime | None]:
    """Turn reader arguments into tz-aware `[start, end)` bounds for SQL.

    `start` is inclusive and `end` exclusive, with one exception: a bare-date
    `end` includes that whole day, so `start="2026-08-24", end="2026-08-28"`
    covers Monday through Friday. None means unbounded on that side.
    """
    lo = None if start is None else to_et(start)
    if end is None:
        hi = None
    elif (d := date_only(end)) is not None:
        hi = to_et(d + timedelta(days=1))
    else:
        hi = to_et(end)
    return lo, hi


SCHEMA = """
CREATE TABLE IF NOT EXISTS bars (
    ticker       TEXT        NOT NULL,
    timespan     TEXT        NOT NULL,
    multiplier   INTEGER     NOT NULL,
    ts           TIMESTAMPTZ NOT NULL,
    open         DOUBLE PRECISION,
    high         DOUBLE PRECISION,
    low          DOUBLE PRECISION,
    close        DOUBLE PRECISION,
    volume       DOUBLE PRECISION,
    vwap         DOUBLE PRECISION,
    transactions BIGINT,
    otc          BOOLEAN,
    modified_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (ticker, timespan, multiplier, ts)
);
"""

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
WHERE ticker = %s AND timespan = %s AND multiplier = %s
  AND (%s::timestamptz IS NULL OR ts >= %s)
  AND (%s::timestamptz IS NULL OR ts < %s)
ORDER BY ts;
"""


def dsn() -> str:
    """Connection string, read at call time so `load_dotenv()` has run first.

    Defaults mirror compose.yaml's, including postgres's own rule that the
    database name falls back to the user name when POSTGRES_DB is unset.
    """
    if url := os.environ.get("DATABASE_URL"):
        return url

    user = os.environ.get("POSTGRES_USER", "postgres")
    password = os.environ.get("POSTGRES_PASSWORD", "postgres")
    host = os.environ.get("POSTGRES_HOST", "localhost")
    port = os.environ.get("POSTGRES_PORT", "5432")
    database = os.environ.get("POSTGRES_DB", user)
    # safe="" so a "/" or "@" in the password can't break the URL apart.
    esc = lambda s: quote(s, safe="")  # noqa: E731
    return f"postgresql://{esc(user)}:{esc(password)}@{host}:{port}/{esc(database)}"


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
            # massive gives epoch milliseconds, UTC.
            datetime.fromtimestamp(a.timestamp / 1000, tz=UTC),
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
    if not rows:
        return 0

    with psycopg.connect(conninfo or dsn()) as conn, conn.cursor() as cur:
        cur.execute(SCHEMA)
        cur.executemany(UPSERT, rows)
    return len(rows)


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
    params = (ticker, timespan, multiplier, lo, lo, hi, hi)
    with psycopg.connect(conninfo or dsn()) as conn, conn.cursor() as cur:
        cur.execute(SELECT, params)
        rows = cur.fetchall()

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
