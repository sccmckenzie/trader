# trader

Research tooling for a short-horizon **SPY options scalp** — trades held ~10–60s,
executed manually (e.g. Robinhood Legend). This repo is *analysis*, not execution:
its job is to figure out **what** to trade, not to place orders.

## The question this repo exists to answer first

> Does SPY move enough in 10–60 seconds to clear a round-trip options spread + fees?

At this timescale, cost — not direction — dominates P&L. So the first job is
boring and unavoidable: get real market data into a place we can query it.
That's all this repo currently does, and it does it end to end.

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
explorations/           # parked earlier work — see below
data/                   # git-ignored; real market data lives here
```

## Earlier work

[`explorations/`](explorations/README.md) holds a previous iteration: a forward-move
distribution analysis, an EMA-crossover signal, and a target/stop backtester with a
random-entry baseline. It's parked, not wired up — all of it ran only on synthetic
GBM data, so none of its output means anything about the real market. The analysis
questions it poses are still the right ones; read its README before reusing any of it.

## Next step

Pull enough real SPY history to characterize 10–60s forward moves, then decide
whether the underlying clears the cost bar before paying for options-quote data.
There's a resolution question to settle first: `pull_bars.py` defaults to 1-minute
bars, and a 10-second horizon needs second-level data.
