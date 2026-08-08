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
```

Needs `MASSIVE_API_KEY` in `.env` (see `.env.example`).

Bars land in the `bars` table, keyed by `(ticker, timespan, multiplier, ts)` — so
re-running an overlapping range updates rows rather than duplicating them, and
backfills and daily top-ups are the same command. `modified_at` records when we
last wrote a row; it says nothing about the market.

Connection comes from `DATABASE_URL`, or is assembled from the `POSTGRES_*` values
compose.yaml reads. Note that massive returns extended-hours bars — filter to RTH
downstream if you only want the regular session.

## Layout

```
src/trader/
  data/store.py         # postgres storage for OHLCV bars (schema + upsert)
scripts/
  pull_bars.py          # fetch bars from massive -> postgres
  greeks_reference.py   # regenerate GREEKS.md's tables (no deps, no network)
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
Options-quote data (real spreads, delta, theta) is the next thing worth paying for —
but only if the underlying clears the bar first.
