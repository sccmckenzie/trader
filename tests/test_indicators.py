"""MACD computed from bars: the recurrence, session seeding, and output filtering."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from trader.indicators import macd, session_macd
from trader.market_time import EXCHANGE_TZ


def minute_bars(day: str, start: str, end: str, seed: int = 0) -> pd.DataFrame:
    idx = pd.date_range(f"{day} {start}", f"{day} {end}", freq="min", tz=EXCHANGE_TZ)
    rng = np.random.default_rng(seed)
    return pd.DataFrame({"close": 500 + rng.normal(0, 0.1, len(idx)).cumsum()}, index=idx)


def hand_ema(x: list[float], span: int) -> list[float]:
    a = 2 / (span + 1)
    out = [x[0]]
    for v in x[1:]:
        out.append(a * v + (1 - a) * out[-1])
    return out


def test_macd_matches_hand_rolled_recurrence():
    x = [100.0, 101.0, 100.5, 102.0, 101.5, 103.0, 102.0]
    got = macd(pd.Series(x), fast=2, slow=4, signal=3)
    f, s = hand_ema(x, 2), hand_ema(x, 4)
    line = [a - b for a, b in zip(f, s)]
    sig = hand_ema(line, 3)
    np.testing.assert_allclose(got.ema_fast, f)
    np.testing.assert_allclose(got.ema_slow, s)
    np.testing.assert_allclose(got.macd, line)
    np.testing.assert_allclose(got.signal, sig)
    np.testing.assert_allclose(got.histogram, np.array(line) - np.array(sig))


def test_macd_rejects_fast_not_shorter_than_slow():
    with pytest.raises(ValueError):
        macd(pd.Series([1.0, 2.0]), fast=10, slow=10)


def test_each_session_restarts_at_its_first_bar():
    mon = minute_bars("2026-08-24", "04:00", "19:59", seed=1)
    tue = minute_bars("2026-08-25", "04:00", "19:59", seed=2)
    both = session_macd(pd.concat([mon, tue]))
    tue_alone = session_macd(tue)
    # Tuesday is unaffected by Monday: no carry across the overnight gap.
    pd.testing.assert_frame_equal(both.loc["2026-08-25"], tue_alone, check_freq=False)
    # And the first bar of a session is its own seed: the line starts at zero.
    assert both.loc["2026-08-25 04:00", "macd"] == 0.0


def test_premarket_false_seeds_at_the_open():
    bars = minute_bars("2026-08-24", "04:00", "15:59")
    out = session_macd(bars, premarket=False)
    assert out.index.min().strftime("%H:%M") == "09:30"
    assert out.loc["2026-08-24 09:30", "macd"] == 0.0
    # Premarket seeding gives a warm value at the open instead.
    warm = session_macd(bars, premarket=True)
    assert warm.loc["2026-08-24 09:30", "macd"] != 0.0


def test_warmup_bars_dropped_per_session():
    mon = minute_bars("2026-08-24", "09:30", "15:59")
    tue = minute_bars("2026-08-25", "09:30", "15:59")
    out = session_macd(pd.concat([mon, tue]), warmup_bars=30)
    assert len(out) == len(mon) + len(tue) - 60
    assert out.loc["2026-08-25"].index.min().strftime("%H:%M") == "10:00"


def test_day_column_and_empty_input():
    bars = minute_bars("2026-08-24", "09:30", "09:40")
    out = session_macd(bars)
    assert (out.day == pd.Timestamp("2026-08-24", tz=EXCHANGE_TZ)).all()
    empty = session_macd(bars.iloc[:0])
    assert empty.empty and "signal" in empty.columns
