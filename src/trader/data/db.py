"""Postgres plumbing shared by the storage modules: connection, schema, conversions.

Connection comes from `DATABASE_URL` if set; otherwise it is assembled from the
same POSTGRES_* variables compose.yaml reads, so overriding the password in .env
moves both the container and this module together.

The whole schema lives here, in one place. `connect()` creates any missing
table the first time it opens a given database in a process, so reads work on a
fresh database as well as writes. There is no migration story: the DDL only
runs on tables that don't exist, so changing a column means dropping the table
and re-pulling. That is cheap for `bars` and costly for the option tables (many
rate-limited API calls), which is the point at which a real migration tool
starts to pay for itself.
"""

from __future__ import annotations

import os
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from urllib.parse import quote

import psycopg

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

CREATE TABLE IF NOT EXISTS option_contracts (
    ticker              TEXT        NOT NULL,
    underlying_ticker   TEXT        NOT NULL,
    contract_type       TEXT,
    expiration_date     DATE,
    strike_price        DOUBLE PRECISION,
    shares_per_contract INTEGER,
    exercise_style      TEXT,
    primary_exchange    TEXT,
    modified_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (ticker)
);

-- The selection every pull and every read starts from: "the contracts on this
-- underlying expiring this day, near this strike".
CREATE INDEX IF NOT EXISTS option_contracts_chain
    ON option_contracts (underlying_ticker, expiration_date, strike_price);

-- Same shape as `bars`, minus `otc` (always null for options). Kept separate so
-- a query over "all of bars" never mixes SPY with option premium.
CREATE TABLE IF NOT EXISTS option_bars (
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
    modified_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (ticker, timespan, multiplier, ts)
);
"""

# Connection strings whose schema has been ensured in this process.
_schema_ready: set[str] = set()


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


@contextmanager
def connect(conninfo: str | None = None) -> Iterator[psycopg.Connection]:
    """Open a connection with the schema in place. Commits on clean exit."""
    info = conninfo or dsn()
    with psycopg.connect(info) as conn:
        if info not in _schema_ready:
            conn.execute(SCHEMA)
            _schema_ready.add(info)
        yield conn


def write_rows(sql: str, rows: Sequence[Sequence], *, conninfo: str | None = None) -> int:
    """Run `sql` once per row in one transaction. Returns rows written."""
    if not rows:
        return 0
    with connect(conninfo) as conn, conn.cursor() as cur:
        cur.executemany(sql, rows)
    return len(rows)


def fetch_all(sql: str, params: dict, *, conninfo: str | None = None) -> list[tuple]:
    """Run a query with named parameters and return every row."""
    with connect(conninfo) as conn, conn.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def ms_to_utc(ms: int | float) -> datetime:
    """Massive's epoch-millisecond timestamp as an aware UTC datetime."""
    return datetime.fromtimestamp(ms / 1000, tz=UTC)
