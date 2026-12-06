# CLAUDE.md

## What this repo is

Research tooling for a short-horizon SPY options scalp (1–10 min holds,
manual execution). This repo is *analysis*, not execution — it figures out
what to trade, not how to place orders.

## Python

Use `uv` exclusively — never bare `python`, `python3`, or `pip`.

Tests: `uv run pytest` (no database needed).

## vital/

Licensed market commentary (`.eml` exports). The entire directory is gitignored
because the content is copyrighted and must not reach a public repo.

`scripts/eml_to_md.py` converts `.eml` files to clean markdown:

```bash
uv run scripts/eml_to_md.py            # all .eml in vital/ -> .md in vital/
uv run scripts/eml_to_md.py vital/ out/ # write to a different directory
```

After converting, delete the source `.eml` files — only the `.md` output
should remain in `vital/`.

Never reproduce this content verbatim in committed files, artifacts, or any
output that could be shared externally. Summarise or paraphrase instead.

## Infrastructure

```bash
docker compose up -d    # postgres on :5432
uv sync
```

Needs `MASSIVE_API_KEY` in `.env` (see `.env.example`). Connection comes from
`DATABASE_URL`, or is assembled from the `POSTGRES_*` values in compose.yaml.

## Data commands

```bash
uv run scripts/pull_bars.py --ticker SPY --from 2026-08-01 --to 2026-08-05
uv run scripts/pull_option_bars.py --from 2026-08-17 --to 2026-08-21
uv run scripts/pull_option_bars.py --dry-run   # count API calls first
```

Re-running an overlapping date range upserts rather than duplicating. Massive
returns extended-hours bars — filter to RTH downstream if needed.

**Timestamps are UTC.** All `ts` columns are `timestamp with time zone` stored
in UTC. To filter for regular trading hours, convert to Eastern time first:
`ts AT TIME ZONE 'America/New_York'`. Filtering on raw `ts` values like
`EXTRACT(hour FROM ts) BETWEEN 9 AND 15` silently pulls premarket data.

In Python, every `read_*` function treats naive `start`/`end` values as
Eastern time, and a bare-date `end` includes that day (see `et_bounds()` in
`trader/market_time.py`).

## Key tables

| Table              | Key                                                    | Notes                                     |
|--------------------|--------------------------------------------------------|-------------------------------------------|
| `bars`             | `(ticker, timespan, multiplier, ts)`                   | OHLCV; `modified_at` is write time        |
| `option_contracts` | OCC ticker                                             | Strike, expiry, type                      |
| `option_bars`      | `(ticker, timespan, multiplier, ts)`                   | Separate from `bars` to avoid query cross-contamination |

## MACD specifics

- Computed from `bars` by `trader.indicators.read_macd()`; there is no MACD
  table or pull script. Values match massive's EMA endpoint during RTH.
- Every EMA restarts at each session's first bar. Default `premarket=True`
  seeds from the first premarket print, so no RTH bars are dropped;
  `premarket=False` seeds at 09:30 and pairs with `warmup_bars`.

## Options data specifics

- API limit: **5 requests/min** on this key. A week of 0DTE ±$5 is ~105
  calls (~21 min). The script paces itself and skips contracts that already
  have bars; pass `--refresh` to override.
- Strikes are selected against the session open — a trending day can walk
  out of that band.
- Bars are not rectangular: contracts that didn't trade in a minute have no
  row. Reindex onto SPY's minute index before comparing.
- This is *trade* history, not quotes — realized premium, not bid/ask.

## Analysis documents

`analysis/document-spec.md` defines the spec for HTML price-action review
documents: Observable Plot / d3, date picker driven by postgres data, market 
commentary at the top, candlestick chart with zoom. Read it before
generating or modifying these documents.

Always use the `/analysis-doc` skill when creating analysis documents.

## Layout

```
src/trader/
  data/db.py            # connection, full schema (created on first connect), helpers
  data/bars.py          # OHLCV bars storage + read_bars()
  data/options.py       # option contract terms + bars storage
  market_time.py        # exchange tz, RTH hours, to_et() / et_bounds() input parsing
  indicators.py         # MACD computed from bars (read_macd)
  option_profits.py     # contract_profits() / best_profit_contract() (see issue #1)
scripts/
  pull_bars.py          # fetch bars from massive -> postgres
  pull_option_bars.py   # fetch 0DTE chain terms + minute bars -> postgres
  greeks_reference.py   # regenerate GREEKS.md tables (no deps, no network)
  eml_to_md.py          # vital/*.eml -> markdown (see vital/ above)
  explain_ewm.py        # step-through of the EMA recurrence (teaching aid)
tests/                  # pytest; no database needed
data/                   # git-ignored; real market data lives here
```

## Earlier work

Forward-move distributions, EMA-crossover signal, and target/stop backtester
were removed from `explorations/`. They only ran on synthetic GBM data.
Still in git history:

```bash
git show 7d5d1da:explorations/README.md
git checkout 7d5d1da -- explorations/
```
