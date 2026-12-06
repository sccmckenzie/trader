"""Indicators computed from stored bars.

MACD used to be pulled from massive's EMA endpoint and stored in its own table.
It is computed here from `bars` instead: the same `ewm(span, adjust=False)`
recurrence massive uses, so the values agree, but deterministic across runs,
free of API calls, and seeded where we choose rather than from massive's
warm-up over thin overnight prints.

Seeding: every EMA (both legs and the signal line) restarts at each session's
first bar. With `premarket=True` (default) that is the first premarket print,
around 04:00 ET, so by the 09:30 open the legs have had a few hundred bars and
the signal line has settled; nothing in regular hours needs to be discarded.
With `premarket=False` the EMAs restart at 09:30 from regular-hours bars only,
and the first ~30-50 minutes are still warming up: pass `warmup_bars` to drop
them.

EMAs run over bars as recorded, not over a clock grid: a minute with no trade
has no bar and is not a period. That only matters premarket, where prints are
sparse; SPY trades every minute of regular hours.
"""

from __future__ import annotations

from datetime import date, datetime

import pandas as pd

from trader.data.bars import read_bars
from trader.market_time import ET, RTH_CLOSE, RTH_OPEN, et_bounds


def macd(close: pd.Series, *, fast: int = 3, slow: int = 10, signal: int = 16) -> pd.DataFrame:
    """MACD over one continuous series, seeded at its first value.

    Returns columns `ema_fast`, `ema_slow`, `macd`, `signal`, `histogram` on
    `close`'s index. No session handling: see `session_macd`.
    """
    if fast >= slow:
        raise ValueError(f"fast ({fast}) must be shorter than slow ({slow})")
    ema_fast = close.ewm(span=fast, adjust=False).mean()
    ema_slow = close.ewm(span=slow, adjust=False).mean()
    line = ema_fast - ema_slow
    sig = line.ewm(span=signal, adjust=False).mean()
    return pd.DataFrame(
        {
            "ema_fast": ema_fast,
            "ema_slow": ema_slow,
            "macd": line,
            "signal": sig,
            "histogram": line - sig,
        }
    )


def session_macd(
    bars: pd.DataFrame,
    *,
    fast: int = 3,
    slow: int = 10,
    signal: int = 16,
    premarket: bool = True,
    warmup_bars: int = 0,
) -> pd.DataFrame:
    """MACD restarted at each session's first bar.

    `bars` is a frame like `read_bars(rth=False)` returns: indexed by
    exchange-local timestamp with a `close` column. Returns the MACD columns
    plus `day`. `premarket=False` drops pre-09:30 bars before computing, and
    `warmup_bars` drops that many bars from the start of each session after.
    """
    cols = ["ema_fast", "ema_slow", "macd", "signal", "histogram", "day"]
    if not premarket:
        bars = bars[bars.index.time >= pd.Timestamp(RTH_OPEN).time()]
    if bars.empty:
        return pd.DataFrame(columns=cols, index=bars.index)

    sessions = []
    for day, g in bars.groupby(bars.index.normalize(), sort=True):
        out = macd(g["close"], fast=fast, slow=slow, signal=signal)
        out["day"] = day
        sessions.append(out.iloc[warmup_bars:])
    return pd.concat(sessions)[cols]


def read_macd(
    *,
    ticker: str = "SPY",
    timespan: str = "minute",
    multiplier: int = 1,
    fast_window: int = 3,
    slow_window: int = 10,
    signal_window: int = 16,
    start: str | date | datetime | None = None,
    end: str | date | datetime | None = None,
    rth: bool = True,
    premarket: bool = True,
    warmup_bars: int = 0,
    conninfo: str | None = None,
) -> pd.DataFrame:
    """Read bars and compute session-seeded MACD, indexed by exchange-local time.

    Columns: `ema_fast`, `ema_slow`, `macd`, `signal`, `histogram`, `day`.
    `start`/`end` follow `et_bounds()`. Bars are loaded from midnight of
    `start`'s session so a mid-session `start` sees the same values as a
    whole-day read. `rth` filters the output to regular hours; it does not
    change the seeding (that is `premarket`).
    """
    lo, hi = et_bounds(start, end)
    load_from = None
    if lo is not None:
        load_from = lo.astimezone(ET).replace(hour=0, minute=0, second=0, microsecond=0)
    bars = read_bars(
        ticker=ticker,
        timespan=timespan,
        multiplier=multiplier,
        start=load_from,
        end=hi,
        rth=False,
        conninfo=conninfo,
    )
    out = session_macd(
        bars,
        fast=fast_window,
        slow=slow_window,
        signal=signal_window,
        premarket=premarket,
        warmup_bars=warmup_bars,
    )
    if lo is not None:
        out = out[out.index >= lo]
    if rth:
        out = out.between_time(RTH_OPEN, RTH_CLOSE)
    return out
