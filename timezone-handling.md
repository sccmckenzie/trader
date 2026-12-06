# Timezone handling: naive timestamps and the 4-hour shift

## Symptom

`best_profit_contract(start="2026-08-28 12:44", end="2026-08-28 12:46")`
returned nothing, even though option bars existed for that window.

## Cause

- The database session timezone is `Etc/UTC` (`SHOW timezone`), and every `ts`
  column is `timestamptz` stored in UTC.
- A naive string such as `"2026-08-28 12:44"` carries no zone. Postgres reads
  it in the session timezone, so it becomes 12:44 **UTC**, which is 08:44 ET
  during daylight saving time.
- 08:44 ET is before the regular session opens, so the query hit premarket or
  empty minutes, and the RTH filter then dropped whatever was left.

The window you mean in Eastern time and the window queried were 4 hours apart
(5 hours in winter), with no error raised.

## Fix

`to_et()` in `src/trader/data/store.py` makes inputs timezone-aware in exchange
time before they reach SQL:

```python
def to_et(t: str | datetime) -> datetime:
    """Parse to a tz-aware datetime in exchange time. Already-aware values pass through."""
    et = zoneinfo.ZoneInfo(EXCHANGE_TZ)
    if isinstance(t, str):
        t = datetime.fromisoformat(t)
    if t.tzinfo is None:
        t = t.replace(tzinfo=et)
    return t
```

- Naive strings and datetimes are treated as `America/New_York`.
- Already-aware values pass through unchanged, so callers that are explicit
  about the zone are not affected.
- `contract_profits()` in `src/trader/data/options.py` calls it on both `start`
  and `end`. `best_profit_contract()` goes through `contract_profits()`, so it
  is covered too.

A related change in `contract_profits()`: `end` is pushed forward one bar
(`timedelta(minutes=multiplier)`) so that both ends of the window are
included. `read_option_bars()` queries `ts >= start AND ts < end`, which leaves
the end bar out on its own.

## Applied everywhere

Every reader now converts its inputs through `et_bounds()` in
`src/trader/data/store.py`: `read_bars()`, `read_option_bars()`, `read_macd()`,
`contract_profits()` / `best_profit_contract()`, `stored_tickers()`, and
`scripts/validate_ema.py`.

- Naive strings and datetimes are exchange time; aware values pass through.
- A bare date (`date` or `"YYYY-MM-DD"`) is midnight ET at the start of that day.
- `start` is inclusive and `end` exclusive, except that a bare-date `end`
  covers that whole day: `start="2026-08-24", end="2026-08-28"` is Mon-Fri.
- `contract_profits()` still pushes a datetime `end` forward one bar so both
  ends are inclusive.

`read_bars()` is new. Use it instead of hand-written SQL against `bars`.

The weekly analysis spec (`analysis/document-spec.md`) had a second instance
of this bug: it bounded the week with `ts < '{friday} 20:01:00+00'`, which
is correct under daylight time but drops 15:00-15:59 ET on Friday under
standard time. It now writes its bounds as Eastern wall-clock times.

## Raw SQL

Filter on `ts AT TIME ZONE 'America/New_York'`, convert Eastern bounds with
`'2026-08-28 12:44'::timestamp AT TIME ZONE 'America/New_York'`, or compare
against literals that include an offset (`'2026-08-28 12:44-04:00'`). Don't
hardcode UTC hours: the offset changes with daylight saving time.

## Rule of thumb

Any timestamp crossing into SQL should either be timezone-aware or go through
`et_bounds()` / `to_et()`. A naive timestamp reaching Postgres is a bug that
returns wrong data without any error.
