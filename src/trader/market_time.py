"""Exchange time: the time zone, regular session hours, and input parsing.

Every `read_*` function in the package runs `start`/`end` through
`et_bounds()`. Naive values (strings or datetimes with no zone) are exchange
time, America/New_York, the same zone the returned frames are indexed in.
Values that carry a zone are used as given. A naive time must never reach SQL
on its own: the session timezone is UTC, so Postgres would shift it by 4-5
hours without any error. See timezone-handling.md.
"""

from __future__ import annotations

import zoneinfo
from datetime import date, datetime, time, timedelta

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
