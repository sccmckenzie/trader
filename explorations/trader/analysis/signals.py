"""Entry signals on the underlying tape.

Signals are returned as a boolean Series aligned to the price index: True at each
second an entry would fire. Keep signals pure (no P&L, no forward-looking data) so
the same series can be fed to the evaluator or plotted as-is.
"""

from __future__ import annotations

import pandas as pd


def ema_crossover_signals(
    prices: pd.Series,
    fast: int = 9,
    slow: int = 21,
    require_rising: bool = True,
) -> pd.Series:
    """Bullish EMA crossover: `fast` EMA crosses above `slow` EMA.

    On 1-second bars, `fast=9`/`slow=21` are 9- and 21-second EMAs — deliberately
    fast and noisy; the point is to measure how often such a cross precedes a
    tradeable move.

    `require_rising` additionally demands the fast EMA be rising at the cross,
    filtering crosses that happen only because the slow EMA is falling faster.
    """
    ema_fast = prices.ewm(span=fast, adjust=False).mean()
    ema_slow = prices.ewm(span=slow, adjust=False).mean()

    above = ema_fast > ema_slow
    cross_up = above & ~above.shift(1, fill_value=False)

    if require_rising:
        cross_up &= ema_fast > ema_fast.shift(1)

    return cross_up.rename("signal")
