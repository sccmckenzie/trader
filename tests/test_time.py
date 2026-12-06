"""Time-input handling for the readers: `to_et`, `date_only`, `et_bounds`.

These are the functions that stand between a caller's `start`/`end` and SQL.
The session timezone is UTC, so a naive value that slips past them is shifted
4-5 hours with no error. See timezone-handling.md.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta, timezone

import pandas as pd
import pytest

from trader.market_time import ET, date_only, et_bounds, to_et


def utc(*args: int) -> datetime:
    return datetime(*args, tzinfo=UTC)


# --- date_only -------------------------------------------------------------


@pytest.mark.parametrize(
    "value, expected",
    [
        ("2026-08-28", date(2026, 8, 28)),
        (date(2026, 8, 28), date(2026, 8, 28)),
        ("2026-08-28 12:44", None),
        ("2026-08-28T00:00", None),
        (datetime(2026, 8, 28), None),  # a datetime is a date subclass
        (pd.Timestamp("2026-08-28"), None),  # and so is a pandas Timestamp
        ("not a date", None),
        (None, None),
    ],
)
def test_date_only(value, expected):
    assert date_only(value) == expected


# --- to_et -----------------------------------------------------------------


def test_naive_string_is_eastern_daylight_time():
    assert to_et("2026-08-28 12:44") == utc(2026, 8, 28, 16, 44)


def test_naive_string_is_eastern_standard_time():
    assert to_et("2026-12-04 12:44") == utc(2026, 12, 4, 17, 44)


def test_naive_datetime_is_eastern():
    assert to_et(datetime(2026, 8, 28, 12, 44)) == utc(2026, 8, 28, 16, 44)


def test_naive_pandas_timestamp_is_eastern():
    assert to_et(pd.Timestamp("2026-08-28 12:44")) == utc(2026, 8, 28, 16, 44)


@pytest.mark.parametrize(
    "value",
    [
        "2026-08-28 16:44+00:00",
        "2026-08-28 16:44Z",
        "2026-08-28 12:44-04:00",
        utc(2026, 8, 28, 16, 44),
        datetime(2026, 8, 28, 18, 44, tzinfo=timezone(timedelta(hours=2))),
    ],
)
def test_aware_values_keep_their_instant(value):
    assert to_et(value) == utc(2026, 8, 28, 16, 44)


@pytest.mark.parametrize("value", ["2026-08-28", date(2026, 8, 28)])
def test_bare_date_is_midnight_eastern(value):
    assert to_et(value) == utc(2026, 8, 28, 4)


def test_result_is_always_aware():
    assert to_et("2026-08-28 12:44").tzinfo is not None
    assert to_et(date(2026, 8, 28)).tzinfo is not None


# --- et_bounds -------------------------------------------------------------


def test_unbounded():
    assert et_bounds(None, None) == (None, None)


def test_start_only():
    assert et_bounds("2026-08-24", None) == (utc(2026, 8, 24, 4), None)


def test_bare_date_end_includes_that_day():
    lo, hi = et_bounds("2026-08-24", "2026-08-28")
    assert lo == utc(2026, 8, 24, 4)
    assert hi == utc(2026, 8, 29, 4)  # midnight ET after Friday


def test_same_bare_date_is_one_session_day():
    lo, hi = et_bounds(date(2026, 8, 28), date(2026, 8, 28))
    assert hi - lo == timedelta(hours=24)


def test_datetime_end_is_exclusive_and_unchanged():
    lo, hi = et_bounds("2026-08-28 12:44", "2026-08-28 12:47")
    assert lo == utc(2026, 8, 28, 16, 44)
    assert hi == utc(2026, 8, 28, 16, 47)


def test_bounds_on_the_day_daylight_time_ends_span_25_hours():
    # Compare in UTC: subtracting two datetimes that share a tzinfo is
    # wall-clock arithmetic in Python and would report 24h.
    lo, hi = et_bounds("2026-11-01", "2026-11-01")
    assert hi.astimezone(UTC) - lo.astimezone(UTC) == timedelta(hours=25)


def test_winter_week_reaches_fridays_close():
    # The bug the old spec SQL had: a fixed 20:01 UTC cutoff loses Friday's
    # last hour under standard time. 15:59 ET Friday must be inside the range.
    lo, hi = et_bounds("2026-11-30", "2026-12-04")
    last_bar = datetime(2026, 12, 4, 15, 59, tzinfo=ET)
    assert lo <= last_bar < hi
    assert last_bar.astimezone(UTC) == utc(2026, 12, 4, 20, 59)
