"""Evaluate entry signals as short-horizon target/stop trades.

Given entry timestamps, simulate a bracket trade on the UNDERLYING: enter at the
next second's price, then exit on whichever comes first —
  * price rises `target_bps`   -> win
  * price falls `stop_bps`      -> loss
  * `max_hold_s` elapses        -> timeout (exit at market)

This is still underlying-only (no option greeks/theta yet), so treat target/stop
in bps as a proxy for "the option cleared / didn't clear its round-trip cost".
The point is comparative: signal expectancy vs a random-entry baseline.

Everything is evaluated PER SESSION so forward windows never span the overnight
gap, and 1-second bars are assumed.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class BacktestResult:
    label: str
    n_trades: int
    win_rate: float
    loss_rate: float
    timeout_rate: float
    avg_return_bps: float  # expectancy per trade, incl. timeouts
    avg_hold_s: float
    avg_mfe_bps: float  # mean best-case excursion reached
    avg_mae_bps: float  # mean worst-case excursion reached

    def as_row(self) -> dict:
        return {
            "": self.label,
            "n": self.n_trades,
            "win%": round(self.win_rate * 100, 1),
            "loss%": round(self.loss_rate * 100, 1),
            "timeout%": round(self.timeout_rate * 100, 1),
            "E[ret] bps": round(self.avg_return_bps, 2),
            "avg_hold_s": round(self.avg_hold_s, 1),
            "avg_MFE": round(self.avg_mfe_bps, 2),
            "avg_MAE": round(self.avg_mae_bps, 2),
        }


def _evaluate_entries(
    price: np.ndarray,
    entries: np.ndarray,
    target_bps: float,
    stop_bps: float,
    max_hold_s: int,
) -> dict[str, np.ndarray]:
    """First-touch bracket outcome for each entry position (within one session)."""
    n = price.size
    outcomes, rets, holds, mfes, maes = [], [], [], [], []

    for i in entries:
        # Enter next second; need at least one bar ahead.
        entry_i = i + 1
        if entry_i >= n:
            continue
        entry_px = price[entry_i]
        end = min(entry_i + max_hold_s, n - 1)
        path = price[entry_i + 1 : end + 1]
        if path.size == 0:
            continue

        r = (path - entry_px) / entry_px * 1e4  # bps along the path
        mfes.append(float(r.max()))
        maes.append(float(r.min()))

        hit_tgt = np.flatnonzero(r >= target_bps)
        hit_stp = np.flatnonzero(r <= -stop_bps)
        t_tgt = hit_tgt[0] if hit_tgt.size else None
        t_stp = hit_stp[0] if hit_stp.size else None

        # First-touch. Ties within the same 1s bar resolve to loss (conservative:
        # we can't see intrabar order, so assume the adverse fill).
        if t_tgt is not None and (t_stp is None or t_tgt < t_stp):
            outcomes.append("win")
            rets.append(target_bps)
            holds.append(t_tgt + 1)
        elif t_stp is not None:
            outcomes.append("loss")
            rets.append(-stop_bps)
            holds.append(t_stp + 1)
        else:
            outcomes.append("timeout")
            rets.append(float(r[-1]))
            holds.append(path.size)

    return {
        "outcome": np.array(outcomes),
        "ret": np.array(rets, dtype=float),
        "hold": np.array(holds, dtype=float),
        "mfe": np.array(mfes, dtype=float),
        "mae": np.array(maes, dtype=float),
    }


def _summarize(label: str, agg: dict[str, np.ndarray]) -> BacktestResult:
    outcome = agg["outcome"]
    n = outcome.size
    if n == 0:
        return BacktestResult(label, 0, 0, 0, 0, 0, 0, 0, 0)
    return BacktestResult(
        label=label,
        n_trades=n,
        win_rate=float((outcome == "win").mean()),
        loss_rate=float((outcome == "loss").mean()),
        timeout_rate=float((outcome == "timeout").mean()),
        avg_return_bps=float(agg["ret"].mean()),
        avg_hold_s=float(agg["hold"].mean()),
        avg_mfe_bps=float(agg["mfe"].mean()),
        avg_mae_bps=float(agg["mae"].mean()),
    )


def _pool(aggs: list[dict[str, np.ndarray]]) -> dict[str, np.ndarray]:
    keys = ("outcome", "ret", "hold", "mfe", "mae")
    return {k: np.concatenate([a[k] for a in aggs]) if aggs else np.array([]) for k in keys}


def backtest_signal(
    sessions: list[pd.Series],
    signal_fn,
    target_bps: float = 3.0,
    stop_bps: float = 3.0,
    max_hold_s: int = 60,
    baseline_mult: int = 1,
    seed: int = 0,
) -> pd.DataFrame:
    """Run `signal_fn` over each session and compare to a random-entry baseline.

    `signal_fn(prices) -> bool Series`. The baseline draws random entry seconds
    (same count × `baseline_mult`) and runs the identical bracket logic — if the
    signal can't beat this, it has no edge. Returns a 2-row comparison frame.
    """
    rng = np.random.default_rng(seed)
    sig_aggs, base_aggs = [], []

    for prices in sessions:
        prices = prices.sort_index()
        price_arr = prices.to_numpy(dtype=float)
        signal = signal_fn(prices).to_numpy()
        entries = np.flatnonzero(signal)
        sig_aggs.append(
            _evaluate_entries(price_arr, entries, target_bps, stop_bps, max_hold_s)
        )

        # Random baseline: draw from the same tradeable range.
        n_base = min(entries.size * baseline_mult, price_arr.size - 2)
        if n_base > 0:
            rand_entries = rng.choice(price_arr.size - 2, size=n_base, replace=False)
            base_aggs.append(
                _evaluate_entries(price_arr, rand_entries, target_bps, stop_bps, max_hold_s)
            )

    signal_res = _summarize("EMA signal", _pool(sig_aggs))
    baseline_res = _summarize("random baseline", _pool(base_aggs))
    return pd.DataFrame([signal_res.as_row(), baseline_res.as_row()])
