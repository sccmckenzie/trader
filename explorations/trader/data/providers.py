"""Historical underlying-price providers.

Every provider returns the same tidy frame so downstream analysis never has to
care where the data came from:

    index : pandas.DatetimeIndex   (tz-aware, US/Eastern, ~1-second spacing)
    price : float                  (last / mid price of SPY)

Start with `SyntheticProvider` (no account needed) to build and sanity-check the
analysis, then swap in a real feed (`DatabentoProvider`) once you have a key.
"""

from __future__ import annotations

from datetime import date
from typing import Protocol

import numpy as np
import pandas as pd

EASTERN = "US/Eastern"


class PriceProvider(Protocol):
    """Anything that can hand back second-level SPY prices for one session."""

    def get_session(self, day: date) -> pd.DataFrame: ...


class SyntheticProvider:
    """Generates a plausible intraday SPY tape via GBM.

    This is NOT real data and must never be used to conclude the strategy works.
    Its only job is to exercise the analysis code end-to-end so the pipeline is
    proven before you pay for a real feed. Realistic-ish defaults: ~12% annual
    vol, 6.5h RTH session, 1-second bars.
    """

    def __init__(
        self,
        start_price: float = 550.0,
        annual_vol: float = 0.12,
        seed: int | None = None,
    ) -> None:
        self.start_price = start_price
        self.annual_vol = annual_vol
        self.rng = np.random.default_rng(seed)

    def get_session(self, day: date) -> pd.DataFrame:
        seconds = int(6.5 * 3600)  # 09:30 -> 16:00
        # Per-second vol from annualized: 252 trading days * 6.5h * 3600s.
        dt = 1.0 / (252 * 6.5 * 3600)
        sigma = self.annual_vol * np.sqrt(dt)
        shocks = self.rng.normal(0.0, sigma, size=seconds)
        prices = self.start_price * np.exp(np.cumsum(shocks))

        index = pd.date_range(
            start=pd.Timestamp(day).tz_localize(EASTERN) + pd.Timedelta(hours=9, minutes=30),
            periods=seconds,
            freq="1s",
        )
        return pd.DataFrame({"price": prices}, index=index)


class DatabentoProvider:
    """Real second-level SPY from Databento (fill in when you have a key).

    Databento's `XNAS.ITCH` / consolidated feeds give trades and quotes we can
    resample to 1s. Left as a stub so the interface is settled; wire it up once a
    provider is chosen so the analysis doesn't have to change.
    """

    def __init__(self, api_key: str) -> None:
        self.api_key = api_key

    def get_session(self, day: date) -> pd.DataFrame:  # pragma: no cover - stub
        raise NotImplementedError(
            "DatabentoProvider not wired up yet. Pick a data source, add "
            "`databento` as a dependency, and implement get_session()."
        )
