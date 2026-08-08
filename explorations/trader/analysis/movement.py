"""Does SPY move enough in 10-60s to be worth trading?

This answers the go/no-go question for a short-horizon scalp using the UNDERLYING
only. It does not model option P&L yet (that needs quote data + delta), but the
underlying move is the necessary raw material: if SPY doesn't travel far enough
in your holding window to clear a round-trip options spread + fees, no amount of
signal cleverness will save the strategy.

Interpretation aid — an at-the-money 0DTE SPY option has delta ~0.5, so a $D move
in SPY moves the option ~$0.5 * D per share (x100 per contract). Compare that to a
typical round-trip cost of ~$0.02-0.06 of option premium + ~$1.30/contract fees.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class HorizonStats:
    horizon_s: int
    n: int
    median_abs_move_bps: float
    p75_abs_move_bps: float
    p90_abs_move_bps: float
    median_abs_move_usd: float
    p90_abs_move_usd: float
    # Share of moments whose absolute forward move clears a reference threshold.
    prob_exceed_threshold: float
    threshold_bps: float

    def as_row(self) -> dict:
        return {
            "horizon_s": self.horizon_s,
            "n": self.n,
            "median_|move|_bps": round(self.median_abs_move_bps, 2),
            "p75_|move|_bps": round(self.p75_abs_move_bps, 2),
            "p90_|move|_bps": round(self.p90_abs_move_bps, 2),
            "median_|move|_$": round(self.median_abs_move_usd, 3),
            "p90_|move|_$": round(self.p90_abs_move_usd, 3),
            f"P(|move|>{self.threshold_bps:g}bps)": round(self.prob_exceed_threshold, 3),
        }


def forward_moves(prices: pd.Series, horizon_s: int) -> pd.Series:
    """Signed forward return (in bps) over `horizon_s` seconds, per starting second.

    Assumes an approximately 1-second-spaced index. Uses positional shift so gaps
    are ignored; for production you'd want to guard against session boundaries.
    """
    if not prices.index.is_monotonic_increasing:
        prices = prices.sort_index()
    fwd = prices.shift(-horizon_s)
    ret_bps = (fwd - prices) / prices * 1e4
    return ret_bps.dropna()


def horizon_stats(
    prices: pd.Series,
    horizon_s: int,
    threshold_bps: float,
) -> HorizonStats:
    ret_bps = forward_moves(prices, horizon_s)
    abs_bps = ret_bps.abs()
    price_level = float(prices.mean())
    return HorizonStats(
        horizon_s=horizon_s,
        n=int(abs_bps.size),
        median_abs_move_bps=float(abs_bps.median()),
        p75_abs_move_bps=float(abs_bps.quantile(0.75)),
        p90_abs_move_bps=float(abs_bps.quantile(0.90)),
        median_abs_move_usd=float(abs_bps.median()) / 1e4 * price_level,
        p90_abs_move_usd=float(abs_bps.quantile(0.90)) / 1e4 * price_level,
        prob_exceed_threshold=float((abs_bps > threshold_bps).mean()),
        threshold_bps=threshold_bps,
    )


def movement_report(
    prices: pd.Series,
    horizons_s: tuple[int, ...] = (10, 30, 60),
    threshold_bps: float = 5.0,
) -> pd.DataFrame:
    """Table of forward-move distributions across horizons.

    `threshold_bps` is a rough "is this move even worth it" bar on the underlying.
    5 bps of SPY (~$0.28 at 550) moves an ATM 0DTE option ~$0.14 — in the range of
    a round-trip spread + fees, so it's a sane default starting line.
    """
    rows = [horizon_stats(prices, h, threshold_bps).as_row() for h in horizons_s]
    return pd.DataFrame(rows)
