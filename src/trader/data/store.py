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
"""

from __future__ import annotations

import os
import zoneinfo
from collections.abc import Iterable
from datetime import UTC, datetime
from urllib.parse import quote

import psycopg

EXCHANGE_TZ = "America/New_York"
RTH_OPEN, RTH_CLOSE = "09:30", "15:59"


def to_et(t: str | datetime) -> datetime:
    """Parse to a tz-aware datetime in exchange time. Already-aware values pass through."""
    et = zoneinfo.ZoneInfo(EXCHANGE_TZ)
    if isinstance(t, str):
        t = datetime.fromisoformat(t)
    if t.tzinfo is None:
        t = t.replace(tzinfo=et)
    return t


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
