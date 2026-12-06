"""Postgres storage for option contract terms and per-contract OHLCV bars.

Two tables. `option_contracts` holds contract *terms* — strike, expiry, type —
keyed by the OCC ticker alone, because those terms never change once a contract
is listed. `option_bars` holds price history keyed by
(ticker, timespan, multiplier, ts), the same shape and the same upsert story as
`bars` in `bars.py`: re-pulling an overlapping range updates rows in place, so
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

Schema, connection and the migration caveat live in `db.py`. Note that a
re-pull is costlier here than for `bars`: an options backfill is many more
rate-limited API calls than a single underlying's.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, datetime

import pandas as pd

from trader.data.db import fetch_all, ms_to_utc, write_rows
from trader.market_time import EXCHANGE_TZ, RTH_CLOSE, RTH_OPEN, et_bounds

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
WHERE underlying_ticker = %(underlying)s
  AND (%(expiration)s::date IS NULL OR expiration_date = %(expiration)s)
  AND (%(contract_type)s::text IS NULL OR contract_type = %(contract_type)s)
  AND (%(strike_min)s::float8 IS NULL OR strike_price >= %(strike_min)s)
  AND (%(strike_max)s::float8 IS NULL OR strike_price <= %(strike_max)s)
ORDER BY expiration_date, strike_price, contract_type;
"""

SELECT_BARS = """
SELECT b.ts, b.ticker, c.contract_type, c.strike_price, c.expiration_date,
       b.open, b.high, b.low, b.close, b.volume, b.vwap, b.transactions
FROM option_bars b
JOIN option_contracts c USING (ticker)
WHERE c.underlying_ticker = %(underlying)s
  AND b.timespan = %(timespan)s AND b.multiplier = %(multiplier)s
  AND (%(expiration)s::date IS NULL OR c.expiration_date = %(expiration)s)
  AND (%(contract_type)s::text IS NULL OR c.contract_type = %(contract_type)s)
  AND (%(start)s::timestamptz IS NULL OR b.ts >= %(start)s)
  AND (%(end)s::timestamptz IS NULL OR b.ts < %(end)s)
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
    return write_rows(UPSERT_CONTRACTS, rows, conninfo=conninfo)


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
            ms_to_utc(a.timestamp),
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
    return write_rows(UPSERT_BARS, rows, conninfo=conninfo)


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
    params = {
        "underlying": underlying, "expiration": expiration,
        "contract_type": contract_type,
        "strike_min": strike_min, "strike_max": strike_max,
    }
    rows = fetch_all(SELECT_CONTRACTS, params, conninfo=conninfo)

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
    start: str | date | datetime | None = None,
    end: str | date | datetime | None = None,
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

    `start`/`end` follow `et_bounds()`: naive values are exchange time, and a
    bare-date `end` includes that day.
    """
    lo, hi = et_bounds(start, end)
    params = {
        "underlying": underlying, "timespan": timespan, "multiplier": multiplier,
        "expiration": expiration, "contract_type": contract_type,
        "start": lo, "end": hi,
    }
    rows = fetch_all(SELECT_BARS, params, conninfo=conninfo)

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
WHERE timespan = %(timespan)s AND multiplier = %(multiplier)s
  AND ts >= %(start)s AND ts < %(end)s;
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
    lo, hi = et_bounds(session, session)
    params = {"timespan": timespan, "multiplier": multiplier, "start": lo, "end": hi}
    return {r[0] for r in fetch_all(SELECT_STORED, params, conninfo=conninfo)}
