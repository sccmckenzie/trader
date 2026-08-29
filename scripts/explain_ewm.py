"""Step-through of pandas ewm to show exactly what it computes.

    uv run scripts/explain_ewm.py
    uv run scripts/explain_ewm.py --span 10 --rows 20
    uv run scripts/explain_ewm.py --alpha 0.2

Prints a table showing, for each row: the raw value, the EMA from pandas, and
the EMA rebuilt by hand with the recurrence relation, so you can see they match
and watch the weights play out.

The core idea:

    EMA_0 = x_0
    EMA_t = alpha * x_t  +  (1 - alpha) * EMA_{t-1}

where alpha = 2 / (span + 1).  That's what ewm(span=N, adjust=False) does.

ewm(adjust=True) — the default — instead computes a weighted average of all
points seen so far, with weights (1-alpha)^k, without the recursive seed bias.
The two converge as t grows; adjust=False is standard for streaming/trading use
because it matches the recursive formula everyone writes by hand.
"""

from __future__ import annotations

import argparse

import numpy as np
import pandas as pd


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    g = p.add_mutually_exclusive_group()
    g.add_argument("--span", type=int, default=5,
                   help="EMA span (alpha = 2/(span+1))")
    g.add_argument("--alpha", type=float, default=None,
                   help="Set alpha directly instead of deriving from span")
    p.add_argument("--rows", type=int, default=12, help="Number of sample rows")
    p.add_argument("--seed", type=int, default=42, help="RNG seed")
    args = p.parse_args()

    if args.alpha is not None:
        alpha = args.alpha
        span = (2.0 / alpha) - 1
    else:
        span = args.span
        alpha = 2.0 / (span + 1)

    rng = np.random.default_rng(args.seed)
    prices = (100 + rng.normal(0, 0.5, args.rows).cumsum()).round(4)
    s = pd.Series(prices)

    # pandas EMA (adjust=False to match the simple recurrence)
    ema_pandas = s.ewm(span=span, adjust=False).mean()

    # hand-rolled EMA
    ema_hand = np.empty(len(prices))
    ema_hand[0] = prices[0]
    for i in range(1, len(prices)):
        ema_hand[i] = alpha * prices[i] + (1 - alpha) * ema_hand[i - 1]

    # effective weight of the current observation at each step
    # (alpha on step 1+, but 100% on step 0 since EMA_0 = x_0)
    weight_current = [1.0] + [alpha] * (len(prices) - 1)

    print(f"span = {span:.2f}   alpha = 2/(span+1) = {alpha:.6f}")
    print(f"recurrence:  EMA_0 = x_0")
    print(f"             EMA_t = {alpha:.4f} * x_t  +  {1-alpha:.4f} * EMA_{{t-1}}")
    print()

    hdr = f"{'t':>3}  {'x_t':>10}  {'EMA(pandas)':>12}  {'EMA(hand)':>12}  {'diff':>10}  {'wt(x_t)':>8}"
    print(hdr)
    print("-" * len(hdr))
    for i in range(len(prices)):
        diff = ema_pandas.iloc[i] - ema_hand[i]
        print(f"{i:3d}  {prices[i]:10.4f}  {ema_pandas.iloc[i]:12.6f}  "
              f"{ema_hand[i]:12.6f}  {diff:10.2e}  {weight_current[i]:8.4f}")

    print()
    print("-- wt(x_t) is the direct weight of the current price in the update.")
    print("   The remaining weight goes to EMA_{t-1}, which itself is a blend")
    print("   of all prior prices with exponentially decaying weights.")
    print()

    # show the implicit weight profile for the last row
    n = len(prices)
    weights = np.array([alpha * (1 - alpha) ** (n - 1 - k) for k in range(n)])
    weights[0] = (1 - alpha) ** (n - 1)  # seed bar carries the leftover mass
    print(f"Implicit weight of each x_t in EMA_{n-1} (most recent bar):")
    print(f"{'t':>3}  {'x_t':>10}  {'weight':>10}  {'cumul':>8}")
    print("-" * 36)
    cumul = 0.0
    for i in range(n):
        cumul += weights[i]
        bar = "#" * int(weights[i] / weights.max() * 30)
        print(f"{i:3d}  {prices[i]:10.4f}  {weights[i]:10.6f}  {cumul:8.4f}  {bar}")

    print()
    half_life = np.log(2) / np.log(1 / (1 - alpha))
    print(f"Half-life: {half_life:.1f} bars  (after this many bars, a price's "
          f"weight has decayed to 50%)")


if __name__ == "__main__":
    main()
