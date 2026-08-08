# explorations/ — parked, not wired up

Earlier iterations of this repo. **None of it runs as-is** — it lives outside
`src/`, so it isn't importable and isn't on the `uv` project path. It's kept
because the reasoning is worth re-reading, not because the code is ready.

Everything here shares one disqualifying property: **it was only ever run on
synthetic GBM data.** No conclusion drawn from it says anything about the real
market. GBM has no microstructure, no fat tails, and no momentum — which makes
it a useful *control* (a signal that "works" on it is definitionally noise) and
a useless *proving ground*.

## What's here

| File | What it does | Worth keeping because |
|---|---|---|
| `trader/data/providers.py` | `PriceProvider` protocol, `SyntheticProvider` (GBM 1s tape), `DatabentoProvider` stub | Mostly superseded: bars now come from postgres, so the second-level-feed abstraction has no job. The `get_session(day) -> DataFrame[price]` shape is still a decent per-session read signature |
| `trader/analysis/movement.py` | Forward-move distributions (median/p75/p90 in bps and $) per horizon vs a cost threshold | This is the actual go/no-go analysis. Re-point it at real bars and it answers the question |
| `trader/analysis/signals.py` | `ema_crossover_signals` — bullish EMA(9/21) cross on 1s bars | Small and correct; a template for "signal = pure boolean Series on the price index" |
| `trader/analysis/backtest.py` | First-touch target/stop bracket evaluator, per session, vs a random-entry baseline | The random-entry baseline is the part to keep. Expectancy without a baseline is meaningless |
| `scripts/analyze_movement.py` | CLI for `movement.py` | — |
| `scripts/backtest_ema.py` | CLI for `backtest.py` + `signals.py` | — |

## The question it was built to answer

> Does SPY move enough in 10–60 seconds to clear a round-trip options spread + fees?

At that timescale cost dominates direction, so the plan was to answer the cheap
version — underlying only, no options quotes — before paying for granular data.
An ATM 0DTE SPY option has delta ~0.5, so a `$D` move in SPY moves the option
~`$0.5 × D`/share (×100/contract), against ~$0.02–0.06 of premium in spread plus
~$1.30/contract in fees.

**The window has since moved to 1–10 minutes** (see the top-level README). The
question and the cost arithmetic carry over unchanged; what changes is that
minute bars are now adequate, and 0DTE theta over a ten-minute hold stops being
negligible. What was missing was real data, not more code.

## Reviving a piece

The intent is that you take one file, not the tree. To bring `movement.py` back:

1. Move it to `src/trader/analysis/movement.py` (add `__init__.py`).
2. Replace `SyntheticProvider` with a read from the `bars` table — `store.py`
   already has real bars in it, which is what these never had.
3. Re-read the bar-spacing assumptions before trusting any output:
   - `forward_moves` shifts **positionally**, so its horizon is really "N bars",
     not "N seconds" — the `horizon_s` name is now a lie. On minute bars,
     `horizon_s=10` conveniently means 10 minutes, which is what you want, but
     it's a coincidence of units rather than the code understanding time.
   - There is no session-boundary guard, so forward windows near the close reach
     across the overnight gap. This got *worse* with the wider window, not better:
     a 10-bar horizon contaminates the last 10 of ~390 daily minute bars (~2.6%)
     versus 60 of ~23,400 one-second bars (~0.26%). Group by session first.
   - `backtest.py` has the same positional assumption in `max_hold_s`, and its
     "enter at the next second's price" comment now means the next *minute's*.

Point 3 is the reason this is parked rather than deleted-and-forgotten: the code
looks reusable and mostly is, but it will produce confident wrong numbers if you
hand it minute bars without reading it.
