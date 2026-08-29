"""Pull option contract terms and per-contract minute bars from massive.

    uv run scripts/pull_option_bars.py --dry-run          # count the calls first
    uv run scripts/pull_option_bars.py                    # SPY 0DTE, defaults below
    uv run scripts/pull_option_bars.py --from 2026-08-17 --to 2026-08-21
    uv run scripts/pull_option_bars.py --dte 1 --band 8 --type call

This writes both tables in `trader.data.options`: the contracts it selected go
to `option_contracts`, their bars to `option_bars`. They are one script because
a bar is uninterpretable without the terms behind it — pulling premium history
and not recording which strike it belonged to would be storing a number with no
units.

Unlike the underlying, this is not one call per range. Each session needs its
own chain lookup plus one aggregate call *per contract*, so the cost scales as
sessions x strikes x types — a week of SPY 0DTE at the default +/-5 band is 5
chain calls and 100 aggregate calls.

That number is the whole design of this script, because the API answers **5
requests per minute** on this key and returns a bare 429 past that, with no
Retry-After header to read a backoff from. 105 calls is therefore a ~21 minute
run no matter how it is written. Two consequences, both of them defaults here:
every request is spaced by `--rate` (5/min), and a run that dies partway is
resumable — contracts that already have bars for a session are skipped, so
re-running costs only what is actually missing. Pass `--refresh` to re-fetch
them anyway, which is what a top-up of a session still in progress needs.

Run `--dry-run` first; it resolves the chains and prints the plan and its ETA
without fetching a single bar. Note that the chain lookups themselves are real
requests — a dry run of a week spends 5 calls, i.e. one minute of budget.

Strike selection is anchored to the session's *open*, because that is the only
reference price known before the session runs. A trending day therefore walks
out of a band centred on the open: SPY moving $4 leaves a +/-5 band holding
only one strike on the far side. Widen `--band` rather than assuming the ATM
contract stayed in the set, and check `--dry-run`'s per-session strike range
against where the session actually went.

Contracts are fetched with `expired=True` and `as_of` set to the session date,
which is what makes a backfill of already-expired 0DTE chains work at all — the
default listing only returns contracts still live today.

Needs the compose postgres running (`docker compose up -d`) and MASSIVE_API_KEY
in .env. Re-running an overlapping range is safe — rows upsert on their key.
"""

from __future__ import annotations

import argparse
import os
import time
from datetime import UTC, date, datetime, timedelta

from dotenv import load_dotenv
from massive import RESTClient

from trader.data.options import stored_tickers, write_contracts, write_option_aggs


class Pacer:
    """Space requests to at most `rate` per minute, and survive a 429 anyway.

    Fixed spacing rather than a token bucket: a burst of five would be allowed
    by the limit but leaves nothing in the window for a retry, and there is no
    Retry-After header here to tell us how long the window has left. Even
    spacing keeps every request the same distance from the edge and makes the
    ETA a straight multiplication.

    `call` still wraps a retry around the request, because the limit is enforced
    on the server's clock, not ours — a stall anywhere in a twenty-minute run
    can bunch two calls into one window. One backoff of a full window is enough
    to clear that; anything past it is a real failure and should surface.
    """

    def __init__(self, rate: float, *, backoff: float = 61.0, tries: int = 3):
        self.interval = 60.0 / rate
        self.backoff = backoff
        self.tries = tries
        self.last = 0.0

    def call(self, fn, *args, **kw):
        for attempt in range(self.tries):
            gap = self.interval - (time.monotonic() - self.last)
            if gap > 0:
                time.sleep(gap)
            self.last = time.monotonic()
            try:
                return fn(*args, **kw)
            except Exception as e:  # the client wraps 429 in several types
                if "429" not in str(e) or attempt == self.tries - 1:
                    raise
                print(f"    rate limited — backing off {self.backoff:.0f}s")
                time.sleep(self.backoff)
        raise AssertionError("unreachable")


def sessions(client: RESTClient, pacer: Pacer, ticker: str, from_: str, to: str):
    """Yield `(session_date, open_price)` for each trading day in the range.

    Daily bars answer both questions in one call: which dates the market
    actually opened, and the reference price to centre the strike band on.
    """
    aggs = pacer.call(
        lambda: list(
            client.list_aggs(
                ticker=ticker, multiplier=1, timespan="day",
                from_=from_, to=to, limit=50000,
            )
        )
    )
    for a in aggs:
        # massive gives epoch milliseconds, UTC. A daily bar is stamped at the
        # session's 00:00 exchange time, which is 04:00/05:00 UTC — so the UTC
        # date is the session date.
        yield datetime.fromtimestamp(a.timestamp / 1000, tz=UTC).date(), a.open


def chain(
    client: RESTClient,
    pacer: Pacer,
    *,
    underlying: str,
    expiration: date,
    as_of: date,
    lo: float,
    hi: float,
    contract_type: str | None,
) -> list:
    """Contracts on `underlying` expiring `expiration` with strike in [lo, hi]."""
    return pacer.call(
        lambda: list(
            client.list_options_contracts(
                underlying_ticker=underlying,
                expiration_date=expiration.isoformat(),
                as_of=as_of.isoformat(),
                contract_type=contract_type,
                strike_price_gte=lo,
                strike_price_lte=hi,
                expired=True,
                limit=1000,
            )
        )
    )


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--underlying", default="SPY")
    p.add_argument("--from", dest="from_", default="2026-08-17")
    p.add_argument("--to", default="2026-08-21")
    p.add_argument("--timespan", default="minute")
    p.add_argument("--multiplier", type=int, default=1)
    # Calendar days to expiry. 0 is the 0DTE case the repo is aimed at; SPY
    # lists an expiry every session, so 1 lands on the next one except across
    # a weekend or holiday, where the chain simply comes back empty.
    p.add_argument("--dte", type=int, default=0)
    p.add_argument("--band", type=float, default=5.0,
                   help="strike band in dollars either side of the session open")
    p.add_argument("--type", dest="contract_type", choices=["call", "put"],
                   default=None, help="default: both")
    p.add_argument("--rate", type=float, default=5.0,
                   help="requests per minute; the API allows 5 (default: 5)")
    p.add_argument("--refresh", action="store_true",
                   help="re-fetch contracts that already have bars for the session")
    p.add_argument("--dry-run", action="store_true",
                   help="resolve chains and print the plan; fetch no bars")
    args = p.parse_args()

    load_dotenv()
    client = RESTClient(api_key=os.environ["MASSIVE_API_KEY"])  # set in .env (gitignored)
    pacer = Pacer(args.rate)

    # (session, every contract in the band, the subset still needing bars)
    planned: list[tuple[date, list, list]] = []
    for session, open_px in sessions(client, pacer, args.underlying, args.from_, args.to):
        expiration = session + timedelta(days=args.dte)
        lo, hi = open_px - args.band, open_px + args.band
        contracts = chain(
            client,
            pacer,
            underlying=args.underlying,
            expiration=expiration,
            as_of=session,
            lo=lo,
            hi=hi,
            contract_type=args.contract_type,
        )
        if not contracts:
            print(f"{session}: open {open_px:.2f} -> no contracts expiring {expiration}")
            continue

        have = set() if args.refresh else stored_tickers(
            session=session, timespan=args.timespan, multiplier=args.multiplier
        )
        todo = [c for c in contracts if c.ticker not in have]
        strikes = sorted({c.strike_price for c in contracts})
        skipped = f", {len(contracts) - len(todo)} already stored" if have else ""
        print(
            f"{session}: open {open_px:.2f}, expiry {expiration}, "
            f"{len(contracts)} contracts, strikes {strikes[0]:g}..{strikes[-1]:g}"
            f"{skipped}"
        )
        planned.append((session, contracts, todo))

    total = sum(len(todo) for _, _, todo in planned)
    print(
        f"\n{len(planned)} sessions, {total} contracts to fetch "
        f"— about {total / args.rate:.0f} min at {args.rate:g}/min"
    )
    if args.dry_run:
        print("dry run — nothing fetched or written")
        return

    # Terms are written for the whole selection, not just what needs bars: they
    # cost no requests (the chain call already happened) and a read of stored
    # bars is a join against this table.
    n = write_contracts([c for _, cs, _ in planned for c in cs])
    print(f"wrote {n} rows to option_contracts")

    written = empty = done = 0
    for session, _, todo in planned:
        day = session.isoformat()
        session_bars = 0
        for c in todo:
            aggs = pacer.call(
                lambda c=c, day=day: list(
                    client.list_aggs(
                        ticker=c.ticker,
                        multiplier=args.multiplier,
                        timespan=args.timespan,
                        from_=day,
                        to=day,
                        limit=50000,
                    )
                )
            )
            done += 1
            # A listed strike that never traded is normal, not an error — far
            # strikes on a quiet session print nothing at all. It is also not
            # recorded anywhere, so the next run will ask for it again.
            if not aggs:
                empty += 1
                continue
            session_bars += write_option_aggs(
                aggs,
                ticker=c.ticker,
                timespan=args.timespan,
                multiplier=args.multiplier,
            )
        written += session_bars
        print(f"  {session}: {session_bars} bars ({done}/{total} contracts)")

    print(f"wrote {written} rows to option_bars ({empty} contracts had no prints)")


if __name__ == "__main__":
    main()
