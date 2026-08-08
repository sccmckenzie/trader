"""Go/no-go: characterize SPY's 10-60s forward moves.

Runs on synthetic data out of the box so the pipeline is provable with no data
account. Swap in a real provider once you have a feed.

    uv run scripts/analyze_movement.py
    uv run scripts/analyze_movement.py --days 5 --threshold-bps 5
"""

from __future__ import annotations

import argparse
from datetime import date, timedelta

import pandas as pd

from trader.analysis.movement import movement_report
from trader.data.providers import SyntheticProvider


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, default=1, help="sessions to simulate")
    parser.add_argument(
        "--threshold-bps",
        type=float,
        default=5.0,
        help="underlying move (bps) treated as the 'worth it' bar",
    )
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    provider = SyntheticProvider(seed=args.seed)
    start = date(2026, 7, 6)  # an arbitrary Monday
    frames = [provider.get_session(start + timedelta(days=i)) for i in range(args.days)]
    prices = pd.concat(frames)["price"]

    report = movement_report(prices, threshold_bps=args.threshold_bps)

    print(f"\nSPY forward-move distribution  ({args.days} session(s), SYNTHETIC data)")
    print("=" * 72)
    print(report.to_string(index=False))
    print(
        "\nReminder: synthetic GBM has no microstructure, no fat tails, no "
        "momentum.\nUse this only to prove the pipeline — not to judge the edge."
    )


if __name__ == "__main__":
    main()
