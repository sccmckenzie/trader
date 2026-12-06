# Weekly SPY price-action review — generation spec

The template at `analysis/spy-weekly-template.html` is a complete
document shell — all HTML, CSS, and JS are already written. Generation
is a data-fill exercise: copy the template, replace placeholders,
write the output file.

## Only show what is specified

Do not add charts, sections, or visual elements beyond what this spec
lists. Creativity applies to *how* specified elements are built, not
*what* elements appear.

## Inputs

| Input | Source |
|---|---|
| 1-minute RTH bars | `bars` table in postgres (already loaded) |
| Vital newsletters | `vital/vital-YYYY-MM-DD.md` files |

Ask before calling the python pull scripts. The data should already be
in postgres by the time this document is requested.

## Placeholders to fill

Copy the template. Replace these markers:

| Marker | Value |
|---|---|
| `__TITLE__` | `SPY Price Action · Mon M/D–Fri M/D, YYYY` |
| `__SUBTITLE__` | `Week of Month D–D, YYYY · 1-minute bars, regular trading hours` |
| `__GENERATED__` | Today's date |
| `__DATA__` | JSON array of bar objects (see below) |
| `__META__` | JSON object with `dayLabels`, `vital`, and `commentary` (see below) |

### `__DATA__` — bars JSON

Query RTH bars for the week, emit as a JSON array. Bars are stored in
UTC (`timestamp with time zone`). Write the bounds as Eastern wall-clock
times and let Postgres apply the offset. Never hardcode UTC hours: the
offset is -4 in summer and -5 in winter, and a fixed `20:01+00` cutoff
drops Friday's last hour under standard time.

```sql
SELECT ts AT TIME ZONE 'America/New_York' AS ts_et,
       open, high, low, close, volume
FROM bars
WHERE ticker = 'SPY'
  AND timespan = 'minute' AND multiplier = 1
  AND ts >= ('{monday}'::timestamp AT TIME ZONE 'America/New_York')
  AND ts <  (('{friday}'::timestamp + interval '1 day') AT TIME ZONE 'America/New_York')
  AND (ts AT TIME ZONE 'America/New_York')::time BETWEEN '09:30' AND '15:59'
ORDER BY ts;
```

Equivalent in Python: `read_bars(start="{monday}", end="{friday}")` from
`trader.data.store` (a bare-date `end` includes that day).

Each row: `{"ts":"2026-08-24T09:30:00","open":764.78,"high":764.81,"low":763.71,"close":763.765,"volume":475790.19}`

### `__META__` — day labels, vital paraphrases, candlestick commentary

```json
{
  "dayLabels": {
    "2026-08-24": "Mon 8/24",
    "2026-08-25": "Tue 8/25",
    ...
  },
  "vital": {
    "2026-08-24": "One paragraph paraphrase of that day's Vital newsletter...",
    ...
  },
  "commentary": {
    "2026-08-24": "One paragraph describing that day's candlestick price action...",
    ...
  }
}
```

**vital**: Read each `vital/vital-YYYY-MM-DD.md`. Paraphrase
"What's happening this morning", "What we'll be watching for", and
anything else relevant into one paragraph. Do not reproduce verbatim —
the content is copyrighted.

**commentary**: Write one paragraph per day summarizing the session's
price action — open, trend, key moves, close, volume context. Derive
from the bars data; draw on vital content for catalysts.

## What the template already handles

All of the following are baked into the template JS — do not rewrite:

- Date picker (defaults to last day), stat tiles (Open/Close/High/Low/Change/Volume)
- Vital box and per-day candlestick commentary
- Candlestick chart: two `Plot.ruleX` marks (wick: strokeWidth 1, body: auto-scaled 2–12px based on visible bar count)
- Drag-to-zoom with brush overlay, crosshair cursor, hint text, reset button
- Daily summary table with week totals
- Light/dark theme toggle with chart re-render
- `--up` / `--down` color vars for gain/loss

## Do not

- Add volume charts, MACD charts, or any indicator not listed above
- Modify the template CSS or JS unless explicitly asked
- Reference files under `analysis/old`
