"""Pull aggregate bars for a ticker from massive and store them in postgres.

    uv run scripts/pull_bars.py                    # SPY 1m, defaults below
    uv run scripts/pull_bars.py --ticker QQQ --from 2026-07-01 --to 2026-08-05
    uv run scripts/pull_bars.py --timespan second --multiplier 1

Needs the compose postgres running (`docker compose up -d`) and MASSIVE_API_KEY
in .env. Re-running an overlapping range is safe — rows upsert on their key.
"""

from __future__ import annotations

import argparse
import os

from dotenv import load_dotenv
from massive import RESTClient

from trader.data.store import write_aggs


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--ticker", default="SPY")
    p.add_argument("--from", dest="from_", default="2026-08-01")
    p.add_argument("--to", default="2026-08-05")
    p.add_argument("--timespan", default="minute")
    p.add_argument("--multiplier", type=int, default=1)
    args = p.parse_args()

    load_dotenv()
    client = RESTClient(api_key=os.environ["MASSIVE_API_KEY"])  # set in .env (gitignored)

    aggs = list(
        client.list_aggs(
            ticker=args.ticker,
            multiplier=args.multiplier,
            timespan=args.timespan,
            from_=args.from_,
            to=args.to,
            limit=50000,
        )
    )
    print(f"fetched {len(aggs)} bars for {args.ticker} {args.from_}..{args.to}")

    n = write_aggs(
        aggs,
        ticker=args.ticker,
        timespan=args.timespan,
        multiplier=args.multiplier,
    )
    print(f"wrote {n} rows to bars")


if __name__ == "__main__":
    main()
