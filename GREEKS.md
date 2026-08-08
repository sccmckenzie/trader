# The greeks, for a 1–10 minute 0DTE SPY scalp

Reference for the terms in the trade's P&L. Scoped deliberately: this is not a
derivatives primer, it's *which greeks matter at a ten-minute hold on 0DTE, and
how big they actually are*. Everything here is per **share** — multiply by 100
for per-contract.

The repo's cost bar, restated from the [README](README.md):

```
round-trip spread   $0.02 – $0.06 / share
fees                ~$1.30 / contract = $0.013 / share
                    ------------------------------------
total to clear      ~$0.033 – $0.073 / share
```

Every number below is measured against that bar.

## The short version

| Greek | Symbol | What it measures | At a 10-min 0DTE hold |
|---|---|---|---|
| Delta | Δ | $ per $1 of SPY | **The whole thesis.** ~0.50 ATM. This is what you're buying |
| Gamma | Γ | Δ per $1 of SPY | **Your friend, small.** Convexity adds ~2–20% on top of delta |
| Theta | Θ | $ per unit time | **The tax, and it's not small.** Rivals the spread in the last hour |
| Vega | ν | $ per 1 vol point | **The ambush.** Not in your model, and it can exceed the move |
| Rho | ρ | $ per 1% rates | Zero. Ignore it. `T` is measured in hours |

## Reference values

ATM 0DTE SPY call, S = $600, IV as noted. Theta columns are the decay you eat
over 1 minute and over 10 minutes — the actual hold window.

| Hrs to expiry | IV | Price | Δ | Γ | Θ /min | **Θ /10 min** | ν /1 vol pt |
|---|---|---|---|---|---|---|---|
| 6.5 (open) | 13% | 1.96 | 0.502 | 0.081 | -0.0025 | **-0.025** | 0.151 |
| 3.0 (midday) | 13% | 1.33 | 0.501 | 0.120 | -0.0037 | **-0.037** | 0.102 |
| 1.0 (power hr) | 13% | 0.77 | 0.501 | 0.207 | -0.0064 | **-0.064** | 0.059 |
| 0.5 | 13% | 0.54 | 0.500 | 0.293 | -0.0091 | **-0.091** | 0.042 |
| 3.0 | 25% | 2.56 | 0.502 | 0.062 | -0.0071 | **-0.071** | 0.102 |
| 1.0 | 25% | 1.48 | 0.501 | 0.108 | -0.0123 | **-0.123** | 0.059 |

Read the rightmost theta column as *a cost you pay for being in the trade at
all*. In the last hour it is **$0.064–0.123/share — the same order as the entire
round-trip spread.** That is the single most important fact on this page, and
it's why the README says theta stopped being negligible when the window widened
from seconds to minutes.

Note also that time-decay is not linear: it goes as `√T`, so the last hour of a
0DTE decays roughly as fast as the preceding five combined. Holding the same
nominal ten minutes costs ~2.6× more at 3pm than at 9:30am.

## Where the P&L actually comes from

Ten-minute hold, ATM call, IV 13%, per share:

| Hrs left | SPY move | Δ P&L | Γ P&L | Θ P&L | **Net** |
|---|---|---|---|---|---|
| 6.5 | $0.25 | 0.125 | 0.003 | -0.025 | **0.103** |
| 6.5 | $0.50 | 0.251 | 0.010 | -0.025 | **0.236** |
| 6.5 | $1.00 | 0.502 | 0.041 | -0.025 | **0.517** |
| 3.0 | $0.25 | 0.125 | 0.004 | -0.037 | **0.092** |
| 3.0 | $0.50 | 0.251 | 0.015 | -0.037 | **0.229** |
| 3.0 | $1.00 | 0.501 | 0.060 | -0.037 | **0.524** |
| 1.0 | $0.25 | 0.125 | 0.006 | -0.064 | **0.068** |
| 1.0 | $0.50 | 0.250 | 0.026 | -0.064 | **0.212** |
| 1.0 | $1.00 | 0.501 | 0.104 | -0.064 | **0.540** |

Three things fall out of this table:

1. **Delta dominates.** The README's `$0.5 × D` shorthand is a good approximation
   and stays good. Nothing below changes the conclusion that the underlying has
   to move first.
2. **Gamma is a real but second-order bonus** — 2% of the move at $0.25, 20% at
   $1.00, and it grows as expiry approaches. It's why a big fast move pays more
   than proportionally, and why this trade wants *bursts*, not drift.
3. **A $0.25 SPY move does not reliably clear the bar.** Net $0.068–0.103 against
   a $0.033–0.073 cost is not an edge, it's a coin flip against the spread. This
   is the whole reason the movement analysis is the first question.

## Vega, the one that isn't in the model

`vega/1 vol pt` looks small in the table — $0.042–0.151/share. It isn't, because
0DTE IV does not move in 1-point increments. A routine post-open or pre-close
vol drop of 2 points, with 1 hour left:

```
ATM call, IV 13% -> 11%:   0.769 -> 0.651   (-$0.118/share)
```

**That is larger than the delta P&L of a $0.25 SPY move in your favor.** You can
be right on direction, get the move you wanted, and still lose — because the
premium you paid deflated underneath you.

This matters more than it would for a longer hold, for a specific reason: the
moments most likely to produce a tradeable 1–10 minute burst (the open, a data
release) are the same moments with the most elevated IV, which then crushes.
Buying the move and buying the vol spike are the same click.

## What this repo can and can't see

Honest accounting, since the numbers above are model output, not measurement:

- **Everything on this page is Black-Scholes with assumed IV.** No options quote
  has ever been in this repo. The `bars` table ([`store.py`](src/trader/data/store.py))
  holds underlying OHLCV only.
- **Δ ≈ 0.5 ATM is safe** — it's structural, not a fitted parameter.
- **Θ and ν depend entirely on the IV assumption**, and 0DTE IV swings intraday
  in ways an assumed constant won't capture. Treat the theta column as an order
  of magnitude ("tens of cents per ten minutes, worse late"), not a forecast.
- **The real spread is unmeasured too.** The $0.02–0.06 is a plausible range for
  ATM SPY 0DTE, not something observed here.

This is the case for the README's "options-quote data is the next thing worth
paying for" — real quotes replace three assumptions (spread, IV, and the greeks
derived from it) with one dataset. But the ordering stands: if the underlying
doesn't clear the delta-only bar, better cost data won't rescue it.

## Consequences for the strategy

Falling out of the above, and worth testing rather than believing:

- **Prefer earlier in the session.** Same move, less theta, cheaper vol.
  Ten minutes at 9:45 costs a third of what it costs at 3:15.
- **A hold is a decision, not a default.** Theta accrues whether or not you're
  right; there's no free "let it work" the way there is on the underlying.
  A stalled trade is a losing trade on a clock.
- **Size the target off net, not delta.** The `$0.5 × D` heuristic overstates a
  10-minute outcome by the theta term — around $0.03–0.12/share, which is most
  of the margin on a small move.
- **Any backtest on underlying bars is an upper bound.** Delta and gamma are the
  only terms it can model, and both are the favorable ones. Theta and vega are
  invisible to it and both cut the same direction.

## Notation

Standard Black-Scholes, `T` in years of *trading* time (6.5 × 252 hours), `r = 0`
— at these horizons discounting is noise. Theta reported per minute rather than
the conventional per day, since per-day is meaningless for a ten-minute hold.
Regenerate rather than hand-edit these tables:

```bash
uv run scripts/greeks_reference.py --spot 600      # markdown, straight to stdout
```
