"""Rank option contracts by premium change over a time window.

Analysis on top of `trader.data.options`: reads stored option bars and
summarises each contract's first open to last close. See issue #1 for known
comparability problems (mixed expiries, sparse contracts, minute-only end bump).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pandas as pd

from trader.data.options import read_option_bars
from trader.market_time import date_only, et_bounds


def contract_profits(
    *,
    start: str | date | datetime,
    end: str | date | datetime,
    underlying: str = "SPY",
    timespan: str = "minute",
    multiplier: int = 1,
    rth: bool = True,
    sort_by: str = "profit",
    conninfo: str | None = None,
) -> pd.DataFrame:
    """Profit summary for every contract that traded in a datetime range.

    Both *start* and *end* are inclusive.  Naive datetimes (and bare strings)
    are interpreted as exchange-local time (America/New_York), matching the
    timestamps shown in the bars index.  A bare-date *end* covers that day.

    Returns a DataFrame indexed by ticker with columns ``contract_type``,
    ``strike_price``, ``expiration_date``, ``first_open``, ``last_close``,
    ``profit``, ``pct_return``, ``first_ts``, ``last_ts``, sorted descending
    by *sort_by* (``"profit"`` or ``"pct_return"``).  Empty when no bars exist.
    """
    # Inclusive end: a datetime `end` is pushed forward one bar so the bar
    # stamped `end` is read. A bare-date `end` already covers its whole day.
    lo, hi = et_bounds(start, end)
    if date_only(end) is None:
        hi += timedelta(minutes=multiplier)
    start, end = lo, hi
    df = read_option_bars(
        underlying=underlying,
        timespan=timespan,
        multiplier=multiplier,
        start=start,
        end=end,
        rth=rth,
        conninfo=conninfo,
    )
    if df.empty:
        return pd.DataFrame()

    def _summarise(g: pd.DataFrame) -> pd.Series:
        first = g.iloc[0]
        last = g.iloc[-1]
        profit = last["close"] - first["open"]
        return pd.Series({
            "contract_type": first["contract_type"],
            "strike_price": first["strike_price"],
            "expiration_date": first["expiration_date"],
            "first_open": first["open"],
            "last_close": last["close"],
            "profit": profit,
            "pct_return": profit / first["open"] * 100 if first["open"] else 0.0,
            "first_ts": g.index[0],
            "last_ts": g.index[-1],
        })

    result = df.groupby("ticker").apply(_summarise, include_groups=False)
    return result.sort_values(sort_by, ascending=False)


def best_profit_contract(
    *,
    start: str | date | datetime,
    end: str | date | datetime,
    underlying: str = "SPY",
    timespan: str = "minute",
    multiplier: int = 1,
    rth: bool = True,
    pct: bool = False,
    conninfo: str | None = None,
) -> pd.DataFrame:
    """Return the single contract with the largest profit in a datetime range.

    Convenience wrapper around ``contract_profits``.  When *pct* is True the
    winner is the highest percentage return instead of the largest absolute
    move.  Returns an empty DataFrame when no bars exist in the range.
    """
    sort_by = "pct_return" if pct else "profit"
    profits = contract_profits(
        start=start,
        end=end,
        underlying=underlying,
        timespan=timespan,
        multiplier=multiplier,
        rth=rth,
        sort_by=sort_by,
        conninfo=conninfo,
    )
    return profits.head(1)
