"""Postgres storage for option contract terms and per-contract OHLCV bars.

Two tables. `option_contracts` holds contract *terms* — strike, expiry, type —
keyed by the OCC ticker alone, because those terms never change once a contract
is listed. `option_bars` holds price history keyed by
(ticker, timespan, multiplier, ts), the same shape and the same upsert story as
`bars` in `store.py`: re-pulling an overlapping range updates rows in place, so
backfills and daily top-ups are the same command.

Option bars live in their own table rather than in `bars` even though the `O:`
prefix would keep the keys from colliding. Sharing would silently widen every
existing `bars` query — a forward-move distribution over "all of `bars`" would
start averaging SPY against 0DTE premium — and the cost of a second table is one
CREATE. The columns differ slightly too: `otc` is always null for options, so it
is not carried.

The terms table is what makes a bar interpretable. A row in `option_bars` says
premium was $2.16 at 09:31; only the join to `option_contracts` says that was
the 775 call expiring that afternoon, which is the whole of what "0DTE ATM"
means. `read_option_bars` always returns them joined for that reason.

Same lack of a migration story as the other tables: SCHEMA only runs on tables
that don't exist, so changing a column means dropping and re-pulling. Note that
this is now a slightly worse trade than it was for `bars` — an options backfill
is many more API calls than a single underlying's, so a re-pull is no longer
free.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta

import pandas as pd
import psycopg

from trader.data.store import dsn

EXCHANGE_TZ = "America/New_York"
RTH_OPEN, RTH_CLOSE = "09:30", "15:59"

SCHEMA = """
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

UPSERT_CONTRACTS = """
INSERT INTO option_contracts (ticker, underlying_ticker, contract_type,
                              expiration_date, strike_price, shares_per_contract,
                              exercise_style, primary_exchange)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (ticker) DO UPDATE SET
    underlying_ticker = EXCLUDED.underlying_ticker,
    contract_type = EXCLUDED.contract_type,
    expiration_date = EXCLUDED.expiration_date,
    strike_price = EXCLUDED.strike_price,
    shares_per_contract = EXCLUDED.shares_per_contract,
    exercise_style = EXCLUDED.exercise_style,
    primary_exchange = EXCLUDED.primary_exchange,
    -- now() is transaction start time, so every row in one write shares a stamp.
    modified_at = now();
"""

UPSERT_BARS = """
INSERT INTO option_bars (ticker, timespan, multiplier, ts, open, high, low,
                         close, volume, vwap, transactions)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (ticker, timespan, multiplier, ts) DO UPDATE SET
    open = EXCLUDED.open,
    high = EXCLUDED.high,
    low = EXCLUDED.low,
    close = EXCLUDED.close,
    volume = EXCLUDED.volume,
    vwap = EXCLUDED.vwap,
    transactions = EXCLUDED.transactions,
    -- now() is transaction start time, so every row in one write shares a stamp.
    modified_at = now();
"""

SELECT_CONTRACTS = """
SELECT ticker, underlying_ticker, contract_type, expiration_date, strike_price,
       shares_per_contract, exercise_style, primary_exchange
FROM option_contracts
WHERE underlying_ticker = %s
  AND (%s::date IS NULL OR expiration_date = %s)
  AND (%s::text IS NULL OR contract_type = %s)
  AND (%s::float8 IS NULL OR strike_price >= %s)
  AND (%s::float8 IS NULL OR strike_price <= %s)
ORDER BY expiration_date, strike_price, contract_type;
"""

SELECT_BARS = """
SELECT b.ts, b.ticker, c.contract_type, c.strike_price, c.expiration_date,
       b.open, b.high, b.low, b.close, b.volume, b.vwap, b.transactions
FROM option_bars b
JOIN option_contracts c USING (ticker)
WHERE c.underlying_ticker = %s AND b.timespan = %s AND b.multiplier = %s
  AND (%s::date IS NULL OR c.expiration_date = %s)
  AND (%s::text IS NULL OR c.contract_type = %s)
  AND (%s::timestamptz IS NULL OR b.ts >= %s)
  AND (%s::timestamptz IS NULL OR b.ts < %s)
ORDER BY b.ts, c.strike_price, c.contract_type;
"""


def write_contracts(contracts: Iterable, *, conninfo: str | None = None) -> int:
    """Upsert massive `OptionsContract` objects into `option_contracts`."""
    rows = [
        (
            c.ticker,
            c.underlying_ticker,
            c.contract_type,
            c.expiration_date,
            c.strike_price,
            c.shares_per_contract,
            c.exercise_style,
            c.primary_exchange,
        )
        for c in contracts
    ]
    if not rows:
        return 0

    with psycopg.connect(conninfo or dsn()) as conn, conn.cursor() as cur:
        cur.execute(SCHEMA)
        cur.executemany(UPSERT_CONTRACTS, rows)
    return len(rows)


def write_option_aggs(
    aggs: Iterable,
    *,
    ticker: str,
    timespan: str,
    multiplier: int = 1,
    conninfo: str | None = None,
) -> int:
    """Upsert massive `Agg` objects for one contract into `option_bars`."""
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
        )
        for a in aggs
    ]
    if not rows:
        return 0

    with psycopg.connect(conninfo or dsn()) as conn, conn.cursor() as cur:
        cur.execute(SCHEMA)
        cur.executemany(UPSERT_BARS, rows)
    return len(rows)


def read_contracts(
    *,
    underlying: str = "SPY",
    expiration: str | date | None = None,
    contract_type: str | None = None,
    strike_min: float | None = None,
    strike_max: float | None = None,
    conninfo: str | None = None,
) -> pd.DataFrame:
    """Read stored contract terms. One row per contract, no price data."""
    params = (
        underlying,
        expiration, expiration,
        contract_type, contract_type,
        strike_min, strike_min,
        strike_max, strike_max,
    )
    with psycopg.connect(conninfo or dsn()) as conn, conn.cursor() as cur:
        cur.execute(SELECT_CONTRACTS, params)
        rows = cur.fetchall()

    return pd.DataFrame(
        rows,
        columns=[
            "ticker", "underlying_ticker", "contract_type", "expiration_date",
            "strike_price", "shares_per_contract", "exercise_style",
            "primary_exchange",
        ],
    )


def read_option_bars(
    *,
    underlying: str = "SPY",
    expiration: str | date | None = None,
    contract_type: str | None = None,
    timespan: str = "minute",
    multiplier: int = 1,
    start: str | datetime | None = None,
    end: str | datetime | None = None,
    rth: bool = True,
    conninfo: str | None = None,
) -> pd.DataFrame:
    """Read option bars joined to their contract terms.

    Returns a frame indexed by exchange-local timestamp with columns `ticker`,
    `contract_type`, `strike_price`, `expiration_date`, the OHLCV fields, and
    `day`. Rows are *not* a rectangular grid: an option that did not trade in a
    given minute has no bar for it, and that is true mid-session, not just at
    the edges. Reindex onto the underlying's minute index before comparing a
    contract against SPY, and decide deliberately whether a missing minute
    forward-fills or drops — for a 1–10 minute hold, a premium that has not
    printed in four minutes is itself information about whether the trade was
    exitable.
    """
    params = (
        underlying, timespan, multiplier,
        expiration, expiration,
        contract_type, contract_type,
        start, start, end, end,
    )
    with psycopg.connect(conninfo or dsn()) as conn, conn.cursor() as cur:
        cur.execute(SELECT_BARS, params)
        rows = cur.fetchall()

    cols = [
        "ts", "ticker", "contract_type", "strike_price", "expiration_date",
        "open", "high", "low", "close", "volume", "vwap", "transactions",
    ]
    df = pd.DataFrame(rows, columns=cols)
    if df.empty:
        return df.assign(day=[]).set_index("ts")

    df["ts"] = pd.to_datetime(df.ts, utc=True).dt.tz_convert(EXCHANGE_TZ)
    df = df.set_index("ts").sort_index()
    if rth:
        df = df.between_time(RTH_OPEN, RTH_CLOSE)
    df["day"] = df.index.normalize()
    return df


SELECT_STORED = """
SELECT DISTINCT ticker
FROM option_bars
WHERE timespan = %s AND multiplier = %s
  AND ts >= %s AND ts < %s;
"""


def stored_tickers(
    *,
    session: date,
    timespan: str = "minute",
    multiplier: int = 1,
    conninfo: str | None = None,
) -> set[str]:
    """Contracts that already have at least one bar on `session`.

    This exists to make a backfill resumable. At the 5-requests-per-minute the
    API answers, a week of 0DTE chains is a twenty-minute run, and a run that
    dies halfway should not spend those minutes again — so the puller asks what
    is already down and skips it.

    "At least one bar" is the honest reading of this: a contract that printed
    twice all session looks identical here to one that printed all 390 minutes.
    That is the right call for skipping completed work but the wrong one for
    topping up a session that is still open, which is why the puller offers a
    flag to ignore it.
    """
    lo = datetime.combine(session, datetime.min.time())
    lo = pd.Timestamp(lo, tz=EXCHANGE_TZ).to_pydatetime()
    hi = lo + timedelta(days=1)
    with psycopg.connect(conninfo or dsn()) as conn, conn.cursor() as cur:
        cur.execute(SCHEMA)
        cur.execute(SELECT_STORED, (timespan, multiplier, lo, hi))
        return {r[0] for r in cur.fetchall()}
