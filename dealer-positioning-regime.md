# Dealer positioning as a market regime

How options market makers' hedging shapes intraday SPY behaviour, and how to
use that as a filter for short-horizon scalps.

## 1. The short version

Every option trade has a counterparty, and most of the time it is a market
maker (a "dealer"). Dealers don't want directional risk. They make money on the
spread and hedge the rest away by trading the underlying, mostly in ES futures
but also in SPY.

The size and direction of that hedging depend on the dealer's **gamma**, which
measures how fast an option's delta changes as the underlying moves. Gamma's
sign decides how dealers behave:

- **Dealers long gamma:** their hedging *opposes* moves. They sell rallies and
  buy dips. The market tends to mean-revert, ranges hold, and realised
  volatility is suppressed.
- **Dealers short gamma:** their hedging *amplifies* moves. They buy rallies
  and sell dips. Moves tend to extend, breakouts follow through, and realised
  volatility expands.

Dealer gamma won't tell you when to enter a trade. It tells you which kind of
trade is more likely to work today: fading or following. For a 1–10 minute
scalp with an EMA/MACD trigger, that is the difference between taking profit
at the first push and letting the trade run.

## 2. Delta, gamma and why dealers hedge

### Delta

An option's **delta** is how much its price changes for a $1 move in the
underlying. An ATM call has a delta near 0.50: if SPY rises $1, the call gains
about $0.50. One contract covers 100 shares, so one ATM call behaves like
holding about 50 shares of SPY.

A dealer who is long 1,000 of those calls is effectively long 50,000 shares. To
be flat, the dealer shorts 50,000 shares (or the equivalent in ES futures). That
is a **delta hedge**.

### How the hedge is executed

**Mechanics of the short.** Shorting means selling shares you don't own:
borrow them, sell them, and buy them back later to return. SPY is very cheap
to borrow. Market makers are exempt from Regulation SHO's requirement to
"locate" shares before short selling, so they can sell immediately and settle
the borrow afterward. "Short 50,000 shares" often isn't a literal borrow:

- If the dealer already holds SPY or long ES from other positions, it just
  sells 50,000 of what it owns. Only the net position matters.
- Many dealers hedge in ES futures instead (one ES contract is $50 × the index,
  about 500 SPY shares in dollar terms, so roughly 100 contracts here). Selling
  a future involves no borrowing.

**The option trade comes first.** A dealer quotes thousands of contracts and
can't know which will trade until a customer hits a quote, so it can't hedge in
advance. The sequence is:

1. The customer's order fills against the dealer's quote.
2. The dealer's risk system recalculates its position delta.
3. Automated hedging trades the residual delta, typically within milliseconds.

The dealer charges for that brief unhedged gap through its bid/ask spread.
There are exceptions. Tied-to-stock orders package the option and its stock
hedge into one ticket, so both execute together. For large negotiated blocks,
dealers may hedge around the time of execution. Hedging *before* a trade is
agreed is regulated and contentious, because it can move the price against the
customer.

**Dealers hedge the book, not the trade.** A dealer holds tens of thousands of
positions, and many customer trades offset each other. If one customer sells
1,000 calls and another buys 800 similar calls a minute later, only the net 200
needs hedging. Dealers hedge the **net delta of the whole book**, often only
when it moves past a set threshold. This is why GEX (section 4) is built from
aggregate open interest: what moves the market is the net imbalance across all
dealers, not any single trade.

**Why this matters for signals.** The hedge follows the option fill by
milliseconds, so the option trade and the hedge land in the same bar at any
resolution available from Massive. This is why option flow showed up
*alongside* SPY moves rather than ahead of them in the 1-minute review
(`option-flow-as-signal.md`). Hedging flow is useful as a description of the
regime, not as a timing signal.

### Gamma

Delta doesn't stay fixed. As SPY rises, a call moves further into the money and
its delta climbs toward 1.0. As SPY falls, delta drops toward 0. **Gamma** is
the rate of that change: the change in delta per $1 move in the underlying.

Gamma is highest for ATM options and shrinks as you move away from the strike.
It also grows sharply as expiry approaches. A 0DTE ATM option can have gamma
several times larger than a 30-day option at the same strike, because with
hours left the option is deciding between finishing worthless and finishing in
the money.

### Why gamma forces trading

Since delta changes as the market moves, a delta hedge goes stale the moment
SPY moves. The dealer has to keep re-hedging, and gamma decides which way.

**Worked example: dealer long gamma.** The dealer is long 1,000 ATM calls,
delta 0.50, gamma 0.10 per $1.

| SPY move | Call delta | Position delta (shares) | Hedge needed | Dealer action |
|---|---|---|---|---|
| Start | 0.50 | +50,000 | short 50,000 | — |
| +$1 | 0.60 | +60,000 | short 60,000 | **sell** 10,000 into the rally |
| −$1 | 0.40 | +40,000 | short 40,000 | **buy** 10,000 into the dip |

A long-gamma dealer sells strength and buys weakness. That pushes against the
move, which dampens it.

**Dealer short gamma.** Flip the position: the dealer is *short* 1,000 calls
(position delta −50,000, hedged by buying 50,000 shares).

| SPY move | Position delta | Hedge needed | Dealer action |
|---|---|---|---|
| +$1 | −60,000 | long 60,000 | **buy** 10,000 into the rally |
| −$1 | −40,000 | long 40,000 | **sell** 10,000 into the dip |

A short-gamma dealer buys strength and sells weakness. That adds fuel to the
move, which amplifies it.

This is the whole mechanism. Everything else in this document is about
estimating which situation the market is in, and how strongly.

## 3. Who is long and who is short?

Dealers don't publish their books, so their positioning has to be inferred. The
standard inference rests on an assumption about what *customers* do:

- **Customers buy puts** to protect portfolios. Dealers sell those puts, so
  dealers are **short put gamma**.
- **Customers sell calls** through covered calls, overwriting and yield
  products. Dealers buy those calls, so dealers are **long call gamma**.

Under this assumption, dealer gamma at each strike is:

- **positive** where call open interest dominates (usually strikes above spot)
- **negative** where put open interest dominates (usually strikes below spot)

The assumption is a simplification, and it breaks in important ways (section
8). Retail traders *buying* short-dated OTM calls is the opposite of the
overwriting assumption: there the dealer is short calls. That is what happened
in the 2020–2021 single-stock "gamma squeezes". Treat any dealer gamma estimate
as a model, not a measurement.

## 4. Measuring it: gamma exposure (GEX)

### Per-strike GEX

The common metric is **gamma exposure**, in dollars of hedging per 1% move in
the underlying:

```
GEX_strike = gamma × open_interest × 100 × S² × 0.01 × sign
```

- `gamma`: per-contract gamma from Black-Scholes, using that strike's implied
  volatility
- `open_interest`: contracts outstanding
- `100`: shares per contract
- `S² × 0.01`: converts "delta change per $1" into "dollar delta change per 1%
  move"
- `sign`: +1 for calls, −1 for puts, under the customer assumption above

**Example.** SPY at $600, a strike with gamma 0.02 and open interest 50,000:

```
0.02 × 50,000 × 100 × 600² × 0.01 = $360 million per 1% move
```

So a 1% move in SPY would force dealers to trade about $360M of the underlying
to stay hedged at that strike alone: against the move if the strike is net
long gamma, with it if net short.

### Total GEX and the gamma profile

Summing across all strikes and expiries gives **total GEX**:

- **Large positive total:** a strongly dampened market
- **Near zero:** little hedging pressure either way
- **Negative total:** an amplified, trend-prone market

GEX depends on spot, so it is more useful as a **profile**: recompute total GEX
for a range of hypothetical SPY prices and plot it. That gives you the
landmarks traders talk about.

### The landmarks

- **Gamma flip (zero-gamma level):** the price where total GEX crosses zero.
  Above it, dealers are net long gamma and markets are calmer. Below it, they
  are net short gamma and markets are jumpier. It is the single most-watched
  number in this framework.
- **Call wall:** the strike with the largest positive call gamma, usually above
  spot. Dealer selling intensifies as price approaches it, so it often acts as
  resistance.
- **Put wall:** the strike with the largest negative put gamma, usually below
  spot. It often acts as support, though a *broken* put wall can accelerate
  selling, because it sits in short-gamma territory.
- **High-OI strikes near expiry:** can act as magnets (section 6).

## 5. The two regimes in practice

### Positive gamma (above the flip)

What tends to happen:

- Intraday ranges are narrower and realised volatility runs below implied.
- Moves away from a large strike tend to drift back toward it.
- Breakouts stall. The first push through a level often reverses.
- Dips are bought quickly, often in a series of small, orderly bounces.
- The VIX tends to drift lower, and the tape feels "sticky" or "pinned".

What it means for a scalp:

- Fading extremes works better than chasing.
- Take profit early. The move you are in is likely to be absorbed.
- A MACD cross *against* a recent stretched move (a mean-reversion signal) is
  more trustworthy than a cross that tries to extend it.
- Walls are reasonable targets and reasonable places to fade.

### Negative gamma (below the flip)

What tends to happen:

- Ranges widen and realised volatility can exceed implied.
- Moves feed on themselves. A break of a level is more likely to keep going.
- Selling begets selling as dealers hedge into weakness, and sharp short-covering
  rallies also happen, since the amplification works both ways.
- Gaps and air pockets are more common, and fills get worse.

What it means for a scalp:

- Trading with momentum works better than fading.
- Let winners run longer and use wider stops, or smaller size so the wider
  stop costs the same.
- A MACD cross in the direction of a break is more trustworthy.
- Don't try to catch a falling knife at a "support" level. Short-gamma selling
  doesn't respect levels the way positive-gamma buying does.

### Near the flip

Behaviour is the least predictable here, because a modest move can switch the
regime. Many traders cut size or wait for price to commit to one side.

## 6. 0DTE and the intraday clock

Your repo trades 0DTE, where gamma effects are the most extreme and
time-dependent.

### Gamma concentrates as expiry nears

A 0DTE ATM option's gamma rises through the day, sharply in the final hour. A
large 0DTE open interest strike can dominate the whole gamma profile late in
the session, even if it was minor at the open.

### Pinning

If dealers are long gamma at a big strike near expiry, their hedging pushes
price toward it from both sides: they sell above it and buy below it. The
result is **pinning**, where the underlying closes unusually often at or near a
high-OI strike on expiry. Ni, Pearson & Poteshman (2005) documented this for
individual stocks on monthly expiration dates. With daily SPX and SPY expiries,
a weaker version can show up every afternoon.

### Charm: the time-decay flow

**Charm** is how delta changes with the passage of time, with price unchanged.
As expiry approaches, OTM option deltas decay toward 0 and ITM deltas move
toward 1.

The typical case: customers hold lots of OTM puts, so dealers are short puts.
A short put has positive delta, so the dealer is hedged *short* the
underlying. As the day goes on and those puts decay toward zero delta, the
dealer needs less hedge and buys back the short. That creates steady buying
pressure, the so-called "charm bid", which is often described as a supportive
drift into the afternoon and into monthly expirations. It works in reverse
when dealers are short heavily held OTM calls.

### Vanna: the volatility flow

**Vanna** is how delta changes with implied volatility. When IV falls, OTM
option deltas shrink, much as they do with time.

With dealers short OTM puts, a drop in IV (say, after a CPI print or an FOMC
statement that removes uncertainty) shrinks those put deltas and again forces
dealers to buy back hedges. This is behind the familiar "vol crush rally" after
a scheduled event passes without surprise. A *rise* in IV does the opposite:
put deltas grow, dealers sell more, and a sell-off can feed itself. That is
part of why down moves often come with rising VIX and accelerate.

### The rough intraday shape

None of these patterns is reliable on its own, but they tend to look like
this:

- **Open to late morning:** the overnight positioning picture is freshest.
  The flip and walls from the prior day's open interest are most relevant.
- **Midday:** charm and vanna flows build. 0DTE volume makes the morning picture
  progressively stale.
- **Last hour:** 0DTE gamma peaks. Pinning toward large strikes or a fast move
  away from them is common. Baltussen, Da, Lammers & Martens (2021) linked
  the "intraday momentum" effect, where the last half hour tends to continue
  the day's direction, to hedging by short-gamma market participants.

## 7. Using the regime with your existing signal

The point is to change *how* you trade the EMA/MACD trigger, not to replace it.

| Question | Positive gamma | Negative gamma |
|---|---|---|
| Which MACD crosses to take | Crosses back toward a recent mean, or away from a wall | Crosses in the direction of a break |
| Profit target | Small, quick. Nearest wall or prior range edge | Larger. Trail the stop |
| Stop | Tight. A trade that doesn't work quickly is wrong | Wider (with smaller size). Noise is larger |
| Hold time | Shorter end of 1–10 minutes | Longer end |
| Contract choice | ATM. Less gamma needed for small moves | ATM to slightly ITM. More delta for longer runs, fewer fill problems in fast tape |
| Breakout of a level | Default to doubt | Default to belief |

A simple daily routine:

1. Before the open, note the gamma flip, call wall and put wall from the prior
   day's open interest.
2. Note whether SPY opens above or below the flip, and how far.
3. Choose your playbook: fade/quick (positive) or follow/run (negative).
4. Re-check if price crosses the flip during the session. Expect behaviour to
   change.
5. In the last hour, watch the largest 0DTE strike near spot for pinning or
   rejection.

## 8. Limitations

This framework is popular, and widely sold by data vendors, so be clear about
what it can't do.

**The customer assumption is often wrong.** "Customers buy puts and sell calls"
was a fair description of institutional index flow for years. 0DTE changed
that. Retail and short-term traders now buy and sell both sides heavily, and
0DTE call buying puts dealers *short* call gamma, the opposite of the model.
Vendors try to infer trade direction from quotes, but you have trade prints
only, so you would be relying on the assumption.

**Open interest is stale for 0DTE.** OCC publishes open interest once a day,
reflecting the prior close. A 0DTE contract opened and closed within the
session never appears in open interest at all, and much of 0DTE volume is
exactly that. So the gamma profile you can build from open interest describes
positions held *coming into* the day, not the ones built during it. It is most
reliable at the open and least reliable in the afternoon, when 0DTE gamma
matters most.

**SPY is a fraction of the picture.** Most index option gamma sits in SPX
options (and options on ES futures), not SPY. Dealers net their exposure across
all of them, and much of the hedging happens in ES. A SPY-only GEX profile can
disagree with the full picture. Vendor numbers usually combine SPX and SPY.

**Dealers aren't one entity.** Different firms run different books, hedge at
different frequencies and offset risk against other positions. The aggregate
"dealer" is a convenient fiction.

**It's a tendency, not a rule.** Positive gamma doesn't stop a macro shock, and
negative gamma doesn't guarantee a trend. The regime shifts the odds of what
the next move looks like. It doesn't override news, liquidity or larger flows.

**The evidence is mixed.** Academic work supports parts of this: pinning near
expiry (Ni, Pearson & Poteshman 2005), the link between hedging and late-day
momentum (Baltussen et al. 2021), and work on "gamma fragility" by Barbon and
Buraschi. Much of the popular version, especially precise wall levels and
day-to-day calls, comes from vendors and has not been independently tested.
Check these papers yourself before relying on any specific claim.

## 9. What this repo would need to test it

The repo can't compute GEX yet:

- **No open interest.** `option_contracts` stores contract terms only. Massive's
  options snapshot endpoint includes open interest and greeks, but it gives
  the *current* state. A historical series would mean collecting snapshots daily
  from now on, or finding a historical source. Check what your plan includes.
- **No implied volatility or gamma.** Both can be computed from the option bar
  prices you already store, using Black-Scholes with a near-zero risk-free rate
  for 0DTE. It is rough with trade prints rather than quotes, but workable.
- **0DTE-only chain.** `pull_option_bars.py` pulls 0DTE strikes near the open.
  GEX needs all expiries and a wider strike range, ideally SPX as well.

A useful first test, when you want one, would be modest: does SPY's distance
from a SPY-only gamma flip, measured at the open, predict that day's realised
range or whether opening moves continue? That is a daily-frequency question, so
it is cheap in API calls and doesn't depend on second-level data.

## Glossary

- **Delta:** change in option price per $1 move in the underlying. Also the
  option's share-equivalent exposure.
- **Gamma:** change in delta per $1 move. Highest ATM and near expiry.
- **Charm:** change in delta as time passes.
- **Vanna:** change in delta as implied volatility changes.
- **Delta hedge:** trading the underlying to offset an option position's delta.
- **Short sale:** selling borrowed shares, to buy back and return later.
  Profits if the price falls.
- **GEX:** gamma exposure, dollars of hedging per 1% move.
- **Gamma flip:** price where total dealer gamma changes sign.
- **Call wall / put wall:** strikes with the largest call or put gamma. Often
  resistance and support.
- **Pinning:** the tendency to close near a large strike at expiry.
- **Realised vs. implied volatility:** the volatility that actually happens vs.
  the volatility priced into options.
