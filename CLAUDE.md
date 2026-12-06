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
uv run scripts/pull_macd.py --from 2026-08-01 --to 2026-08-05   # SPY 3/10 on 1m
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
`store.py`).

## Key tables

| Table              | Key                                                    | Notes                                     |
|--------------------|--------------------------------------------------------|-------------------------------------------|
| `bars`             | `(ticker, timespan, multiplier, ts)`                   | OHLCV; `modified_at` is write time        |
| `macd`             | `(ticker, timespan, multiplier, fast_window, slow_window, ts)` | Stores EMA legs only; signal line computed on read via `read_macd()` |
| `option_contracts` | OCC ticker                                             | Strike, expiry, type                      |
| `option_bars`      | `(ticker, timespan, multiplier, ts)`                   | Separate from `bars` to avoid query cross-contamination |

## MACD specifics

- Uses massive's EMA endpoint (not the MACD endpoint, which rejects
  `signal_window >= long_window`).
- `read_macd()` resets the signal EMA per session and drops each session's
  first `warmup_bars` to avoid overnight-gap artefacts.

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
  data/store.py         # OHLCV bars storage + read_bars(); et_bounds() time parsing
  data/macd.py          # MACD legs storage + signal line on read
  data/options.py       # option contract terms + bars storage
scripts/
  pull_bars.py          # fetch bars from massive -> postgres
  pull_macd.py          # fetch MACD legs from massive -> postgres
  pull_option_bars.py   # fetch 0DTE chain terms + minute bars -> postgres
  greeks_reference.py   # regenerate GREEKS.md tables (no deps, no network)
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
