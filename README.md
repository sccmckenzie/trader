# trader

Research tooling for a short-horizon **SPY options scalp** — trades held ~1–10
minutes, executed manually (e.g. Robinhood Legend). This repo is *analysis*, not
execution: its job is to figure out **what** to trade, not to place orders.

## The question this repo exists to answer first

> Does SPY move enough in 1–10 minutes to clear a round-trip options spread + fees?

Cost still has to be cleared before direction matters, so this stays the first
question. An ATM 0DTE SPY option has delta ~0.5, so a `$D` move in SPY moves the
option ~`$0.5 × D`/share (×100/contract), against ~$0.02–0.06 of premium in spread
plus ~$1.30/contract in fees.

At a 1–10 minute hold, one term that was negligible at seconds is not: **0DTE theta**.
Ten minutes of decay near expiry is a real cost, and it works against you whether or
not the trade moves. The underlying-move analysis below is still the necessary first
filter — it just isn't sufficient on its own anymore. [`GREEKS.md`](GREEKS.md) sizes
theta and the other terms against the cost bar.

## Quick start

```bash
docker compose up -d                              # postgres on :5432
uv sync
uv run scripts/pull_bars.py --ticker SPY --from 2026-08-01 --to 2026-08-05
uv run pytest                                     # no database needed
```

Needs `MASSIVE_API_KEY` in `.env` (see `.env.example`).

Bars land in the `bars` table, keyed by `(ticker, timespan, multiplier, ts)` — so
re-running an overlapping range updates rows rather than duplicating them, and
backfills and daily top-ups are the same command. `modified_at` records when we
last wrote a row; it says nothing about the market.

Connection comes from `DATABASE_URL`, or is assembled from the `POSTGRES_*` values
compose.yaml reads. Note that massive returns extended-hours bars — filter to RTH
downstream if you only want the regular session.

Read them back with `read_bars()`, which returns a frame indexed in Eastern time
and filtered to regular hours by default:

```python
from trader.data.bars import read_bars
read_bars(start="2026-08-24", end="2026-08-28")          # Mon-Fri, RTH
read_bars(start="2026-08-28 12:44", end="2026-08-28 13:00", rth=False)
```

Every `read_*` function treats a `start`/`end` with no zone as Eastern time, and a
bare-date `end` includes that whole day. Values with a zone are used as given.
Timestamps are stored in UTC, so raw SQL must convert explicitly; see
[`timezone-handling.md`](timezone-handling.md).

## MACD

```python
from trader.indicators import read_macd
read_macd(start="2026-08-24", end="2026-08-28")   # SPY 3/10/16 on 1m, RTH
```

MACD is computed from `bars` on read: there is no MACD table and no pull. It uses
the same `ewm(span, adjust=False)` recurrence as massive's EMA endpoint (the two
agree during regular hours), but every window, fast, slow and signal, is a
free parameter, and the result is identical on every run.

Every EMA restarts at each session's first bar, so nothing carries across the
overnight gap. By default that is the first premarket print, which leaves the
EMAs warm by 09:30 and nothing to discard. `premarket=False` seeds at the open
instead; pair it with `warmup_bars` to drop the minutes still warming up.

## Options price history

```bash
uv run scripts/pull_option_bars.py --dry-run          # count the calls first
uv run scripts/pull_option_bars.py --from 2026-08-17 --to 2026-08-21
```

Per-contract minute bars for the 0DTE chain around the money. `option_contracts`
holds contract terms (strike, expiry, type) keyed by the OCC ticker;
`option_bars` holds OHLCV keyed by `(ticker, timespan, multiplier, ts)` — same
upsert story as `bars`. `trader.data.options.read_option_bars()` returns them
joined, because a premium of $2.16 means nothing without the strike behind it.

They are separate tables from `bars` on purpose. The `O:` prefix would keep the
keys from colliding, but sharing would silently widen every existing `bars`
query — a forward-move distribution over "all of `bars`" would start averaging
SPY against 0DTE premium.

Two things shape how this is used. **The API allows 5 requests per minute** on
this key, and each session costs one chain lookup plus one aggregate call per
contract — a week of 0DTE at the default ±$5 band is 105 calls, so ~21 minutes.
The script paces itself to stay under the limit and skips contracts that already
have bars, so a run that dies partway resumes cheaply (`--refresh` to override).
And **strikes are selected against the session open**, the only reference price
known in advance; a trending day walks out of a band centred there, so check
`--dry-run`'s strike range against where the session actually went before
assuming the ATM contract stayed in the set.

Bars are not a rectangular grid. A contract that did not trade in a minute has
no row for it, mid-session included — on 2026-08-17 the 781 call printed in 302
of 390 RTH minutes. Reindex onto the underlying's minute index before comparing
against SPY, and decide deliberately whether a gap fills or drops: at a 1–10
minute hold, premium that has not printed in four minutes is itself information
about whether the trade was exitable.

Note this is *trade* history, not quotes — it gives realized premium, not the
bid/ask spread the cost bar is mostly made of. Quotes are a separate, much
larger pull (`/v3/quotes/{optionsTicker}` is tick-level) and are the next thing
to add once the underlying analysis says which contracts are worth the calls.

## Layout

```
src/trader/
  data/db.py            # connection, full schema (created on first connect), helpers
  data/bars.py          # postgres storage for OHLCV bars + read_bars()
  data/options.py       # postgres storage for option contract terms + bars
  market_time.py        # exchange tz, RTH hours, start/end parsing
  indicators.py         # MACD computed from bars
  option_profits.py     # rank contracts by premium change in a window
scripts/
  pull_bars.py          # fetch bars from massive -> postgres
  pull_option_bars.py   # fetch 0DTE chain terms + minute bars -> postgres
  greeks_reference.py   # regenerate GREEKS.md's tables (no deps, no network)
  eml_to_md.py          # convert vital/*.eml newsletters to markdown
  explain_ewm.py        # step-through of the EMA recurrence (teaching aid)
tests/                  # pytest; no database needed
data/                   # git-ignored; real market data lives here
```

## Earlier work

An earlier iteration — forward-move distributions, an EMA-crossover signal, and a
target/stop backtester with a random-entry baseline — lived in `explorations/` and
was removed to keep the tree small. It only ever ran on synthetic GBM data, so none
of its output said anything about the real market.

It is still in git history, along with a README explaining what each piece did and
which assumptions to re-check before reusing it:

```bash
git show 7d5d1da:explorations/README.md     # what was there and why
git checkout 7d5d1da -- explorations/       # bring the tree back
```

## Next step

Backfill real SPY minute bars and characterize 1–10 minute forward moves against the
cost bar above.

The resolution question is settled by the wider window: `pull_bars.py`'s default
1-minute bars are the right granularity for a 1–10 minute hold, so this no longer
needs a second-level data source. Horizons of 1/5/10 minutes are 1/5/10 bars.

Option *trade* history now has a home (see above), which makes the realized side
of a scalp measurable: how far premium actually moved over 1/5/10 minutes, and
how often the contract printed at all. Quotes — the real spread, and with it most
of the cost bar — are still unbought, and still only worth buying if the
underlying clears the bar first.
