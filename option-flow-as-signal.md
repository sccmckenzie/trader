# Option flow as signal: does OTM activity lead SPY?

Session date: 2026-12-05

## 1. What counts as the "best" contract: profit vs. % return

- Ranking by % return favours cheap far-OTM contracts. On a $0.05 premium, a
  one-tick change is a 20% move, so the ranking mostly measures tick-size noise
  rather than an edge you could trade.
- Ranking by absolute profit favours ATM and ITM contracts, which track SPY
  more closely and have enough liquidity to actually fill.
- To judge which contract really won a window, check it against what SPY did
  over the same period.

## 2. A new idea: options as the signal, not just the trade

- Until now, EMA/MACD on SPY was the predictor and options were only how the
  trade was expressed.
- The new hypothesis is that OTM call price and volume might *lead* SPY.
  Aggressive OTM buying forces market makers to delta-hedge by buying the
  underlying, so option flow could show up before the SPY move.

## 3. What the four-case visual showed

- Cases: Aug 28, Sep 2, Sep 3, Sep 4 (2026).
- At 1-minute resolution, OTM call prices and call volume moved together with
  SPY, not ahead of it. On Aug 28 at 12:45, for example, the SPY volume spike
  and the call volume spike land in the same bar.
- Conclusion: using flow as a leading signal for a 1–10 minute hold needs much
  finer resolution than 1-minute bars.

## 4. Data resolution available (Massive API)

- Aggregate bars go down to 1 second (`timespan=second`).
- Raw tick-level trades (`/v3/trades/{optionsTicker}`) carry nanosecond
  timestamps.
- 1- to 5-second bars look like the practical middle ground. Tick data is
  ideal, but at 5 requests a minute a backfill would be very slow.

## 5. Strike selection

- **Deep ITM:** nearly 1:1 with SPY and little time decay, but expensive,
  often wider spreads, and thinner liquidity on 0DTE. At that point it is close
  to holding SPY shares or futures, with extra friction.
- **OTM:** the most leverage, but the most fragile. Its value falls fastest on
  a stall or a reversal, time decay hurts most in percentage terms, and exit
  fills are unreliable.
- **ATM to slightly ITM:** the best fit for manual 1–10 minute scalps. The
  delta is meaningful, spreads are tightest, liquidity is deepest, and it
  survives a few minutes of bad timing. It gives up upside on winners in
  exchange for keeping more of the edge on the exit.

## Open threads

- Re-run the lead-lag test on second-level bars.
- All four cases were picked after the fact as winning windows. Any lead-lag
  pattern needs testing on unselected windows too, including ones where nothing
  happened, before trusting it.
