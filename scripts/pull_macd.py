"""Pull MACD legs for a ticker from massive and store them in postgres.

    uv run scripts/pull_macd.py                     # SPY 3/10 on 1m, defaults below
    uv run scripts/pull_macd.py --from 2026-07-01 --to 2026-08-05
    uv run scripts/pull_macd.py --fast 12 --slow 26

The MACD line is `EMA(fast) - EMA(slow)`, so this pulls the two legs from
massive's EMA endpoint and subtracts them. It does not use massive's MACD
endpoint, which rejects `signal_window >= long_window` and so cannot serve
3/10/16 at all. The signal line is computed on read — see `trader.data.macd`.

Unlike `list_aggs` in pull_bars.py, `get_ema` does not paginate: it returns one
page capped at `limit`, so the date range is walked in `--chunk-days` slices.

Two things to know about the values themselves. massive picks its EMA warm-up
depth relative to each query's start, so chunk boundaries introduce small
discontinuities (~1e-4 on the values seen so far — negligible against a ~$0.09
cost bar, but it means a given bar is not bit-stable across pulls; don't join
cached values from different runs expecting equality). And the response includes
extended-hours bars, like `bars` does — filter to RTH downstream.

Needs the compose postgres running (`docker compose up -d`) and MASSIVE_API_KEY
in .env. Re-running an overlapping range is safe — rows upsert on their key.
"""

from __future__ import annotations

import argparse
import os
from datetime import date, timedelta

from dotenv import load_dotenv
from massive import RESTClient

from trader.data.macd import write_macd

# get_ema's server-side cap. A chunk that comes back exactly this long was
# almost certainly truncated, and storing it would leave a silent hole.
PAGE_LIMIT = 5000


def ema_values(client: RESTClient, *, window: int, **kw) -> dict[int, float]:
    """Fetch one EMA window as {timestamp_ms: value}, refusing truncated pages."""
    res = client.get_ema(window=window, limit=PAGE_LIMIT, **kw)
    values = res.values or []
    if len(values) >= PAGE_LIMIT:
        raise RuntimeError(
            f"EMA({window}) hit the {PAGE_LIMIT}-row page limit for "
            f"{kw.get('timestamp_gte')}..{kw.get('timestamp_lt')} — the range is "
            f"truncated. Re-run with a smaller --chunk-days."
        )
    return {v.timestamp: v.value for v in values}


def chunks(start: date, end: date, days: int):
    """Yield [from, to) slices covering start..end inclusive."""
    cur = start
    while cur <= end:
        nxt = min(cur + timedelta(days=days), end + timedelta(days=1))
        yield cur, nxt
        cur = nxt


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--ticker", default="SPY")
    p.add_argument("--from", dest="from_", default="2026-08-01")
    p.add_argument("--to", default="2026-08-05")
    p.add_argument("--timespan", default="minute")
    p.add_argument("--multiplier", type=int, default=1)
    p.add_argument("--fast", type=int, default=3)
    p.add_argument("--slow", type=int, default=10)
    # ~960 bars/session with extended hours, so 4 trading days ≈ 3840 — comfortably
    # under PAGE_LIMIT even when a chunk lands on five straight sessions.
    p.add_argument("--chunk-days", type=int, default=4)
    args = p.parse_args()

    if args.fast >= args.slow:
        p.error(f"--fast ({args.fast}) must be shorter than --slow ({args.slow})")

    load_dotenv()
    client = RESTClient(api_key=os.environ["MASSIVE_API_KEY"])  # set in .env (gitignored)

    rows: list[tuple[int, float, float, float]] = []
    for lo, hi in chunks(
        date.fromisoformat(args.from_), date.fromisoformat(args.to), args.chunk_days
    ):
        kw = {
            "ticker": args.ticker,
            "timespan": args.timespan,
            "series_type": "close",
            "order": "asc",
            "timestamp_gte": lo.isoformat(),
            "timestamp_lt": hi.isoformat(),
        }
        fast = ema_values(client, window=args.fast, **kw)
        slow = ema_values(client, window=args.slow, **kw)

        # The two windows warm up over different depths but land on the same
        # grid in practice. Intersect rather than zip, and say so if they differ.
        shared = fast.keys() & slow.keys()
        if len(shared) != len(fast) or len(shared) != len(slow):
            print(
                f"  {lo}..{hi}: grid mismatch — "
                f"EMA({args.fast}) {len(fast)}, EMA({args.slow}) {len(slow)}, "
                f"kept {len(shared)}"
            )
        rows.extend(
            (ts, fast[ts], slow[ts], fast[ts] - slow[ts]) for ts in sorted(shared)
        )
        print(f"  {lo}..{hi}: {len(shared)} bars")

    print(
        f"fetched {len(rows)} bars for {args.ticker} "
        f"{args.fast}/{args.slow} {args.from_}..{args.to}"
    )

    n = write_macd(
        rows,
        ticker=args.ticker,
        timespan=args.timespan,
        multiplier=args.multiplier,
        fast_window=args.fast,
        slow_window=args.slow,
    )
    print(f"wrote {n} rows to macd")


if __name__ == "__main__":
    main()
