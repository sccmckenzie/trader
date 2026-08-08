"""Backtest: does a bullish EMA(9/21) cross precede a viable 10-60s SPY move?

Gathers N sessions of 1s underlying, fires the crossover signal, and compares its
target/stop expectancy to a random-entry baseline. Runs on synthetic data until a
real feed is wired up.

    uv run scripts/backtest_ema.py
    uv run scripts/backtest_ema.py --days 30 --target-bps 3 --stop-bps 3 --max-hold 60
"""

from __future__ import annotations

import argparse
from datetime import date, timedelta

from trader.analysis.backtest import backtest_signal
from trader.analysis.signals import ema_crossover_signals
from trader.data.providers import SyntheticProvider


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--days", type=int, default=30, help="sessions to gather")
    p.add_argument("--fast", type=int, default=9)
    p.add_argument("--slow", type=int, default=21)
    p.add_argument("--target-bps", type=float, default=3.0)
    p.add_argument("--stop-bps", type=float, default=3.0)
    p.add_argument("--max-hold", type=int, default=60, help="max hold seconds")
    p.add_argument("--baseline-mult", type=int, default=5, help="random entries per signal")
    p.add_argument("--seed", type=int, default=42)
    args = p.parse_args()

    provider = SyntheticProvider(seed=args.seed)
    start = date(2026, 6, 1)
    sessions = [provider.get_session(start + timedelta(days=i))["price"] for i in range(args.days)]

    def signal_fn(prices):
        return ema_crossover_signals(prices, fast=args.fast, slow=args.slow)

    report = backtest_signal(
        sessions,
        signal_fn,
        target_bps=args.target_bps,
        stop_bps=args.stop_bps,
        max_hold_s=args.max_hold,
        baseline_mult=args.baseline_mult,
        seed=args.seed,
    )

    print(
        f"\nEMA({args.fast}/{args.slow}) bullish cross  |  "
        f"target +{args.target_bps}bps / stop -{args.stop_bps}bps / "
        f"hold<={args.max_hold}s  |  {args.days} sessions (SYNTHETIC)"
    )
    print("=" * 90)
    print(report.to_string(index=False))
    print(
        "\nRead it as: does 'EMA signal' beat 'random baseline' on E[ret]?\n"
        "On synthetic GBM it should NOT — GBM has no momentum, so any edge here "
        "is noise.\nThat's the control: real data is where the comparison means "
        "something."
    )


if __name__ == "__main__":
    main()
