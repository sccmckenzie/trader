"""Regenerate the Black-Scholes reference tables in GREEKS.md.

    uv run scripts/greeks_reference.py                  # defaults: spot 600
    uv run scripts/greeks_reference.py --spot 650
    uv run scripts/greeks_reference.py --hold-min 5     # 5-minute hold instead of 10

Prints markdown tables to stdout for pasting into GREEKS.md. Pure arithmetic —
no network, no postgres, no dependencies beyond the stdlib. This is a calculator
for an *assumed* IV, not a measurement: the repo has never held an options quote,
so treat the theta and vega output as an order of magnitude. See GREEKS.md.

`T` is trading time (6.5 x 252 hours/year) and `r = 0` — at a ten-minute horizon
discounting is noise. Theta is reported per minute and per hold window rather
than the conventional per day, which is meaningless here. All values are per
share; multiply by 100 for per-contract.
"""

from __future__ import annotations

import argparse
import math

YEAR_HOURS = 6.5 * 252  # trading hours in a year


def _cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _pdf(x: float) -> float:
    return math.exp(-x * x / 2.0) / math.sqrt(2.0 * math.pi)


def black_scholes_call(spot: float, strike: float, t: float, iv: float) -> dict[str, float]:
    """Call price and greeks. `t` in years, `iv` annualized, rate assumed zero.

    Theta comes back per *year* and vega per 1.00 of vol (i.e. 100 points) —
    both are rescaled at the call site to the units this repo cares about.
    """
    if t <= 0:  # expiry: only intrinsic left, greeks degenerate
        return {"price": max(spot - strike, 0.0), "delta": float(spot > strike),
                "gamma": 0.0, "theta": 0.0, "vega": 0.0}
    vol_t = iv * math.sqrt(t)
    d1 = (math.log(spot / strike) + (iv * iv / 2.0) * t) / vol_t
    d2 = d1 - vol_t
    return {
        "price": spot * _cdf(d1) - strike * _cdf(d2),
        "delta": _cdf(d1),
        "gamma": _pdf(d1) / (spot * vol_t),
        "theta": -spot * _pdf(d1) * iv / (2.0 * math.sqrt(t)),
        "vega": spot * _pdf(d1) * math.sqrt(t),
    }


def theta_per_minute(greeks: dict[str, float]) -> float:
    return greeks["theta"] / YEAR_HOURS / 60.0


def reference_table(spot: float, hold_min: int) -> str:
    """Greeks across the session — the "how big is theta, really" table."""
    rows = [
        (6.5, 0.13, "open"), (3.0, 0.13, "midday"), (1.0, 0.13, "power hr"),
        (0.5, 0.13, ""), (3.0, 0.25, ""), (1.0, 0.25, ""),
    ]
    out = [
        f"| Hrs to expiry | IV | Price | \u0394 | \u0393 | \u0398 /min | **\u0398 /{hold_min} min** | \u03bd /1 vol pt |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for hrs, iv, label in rows:
        g = black_scholes_call(spot, spot, hrs / YEAR_HOURS, iv)
        tpm = theta_per_minute(g)
        when = f"{hrs} ({label})" if label else f"{hrs}"
        out.append(
            f"| {when} | {iv:.0%} | {g['price']:.2f} | {g['delta']:.3f} | {g['gamma']:.3f} "
            f"| {tpm:.4f} | **{tpm * hold_min:.3f}** | {g['vega'] / 100:.3f} |"
        )
    return "\n".join(out)


def decomposition_table(spot: float, hold_min: int, iv: float) -> str:
    """Where the P&L comes from: delta vs gamma vs theta over one hold window.

    Gamma's contribution is the second-order term 1/2 * G * D^2, so it grows with
    the square of the move — which is why this trade wants bursts, not drift.
    """
    out = [
        "| Hrs left | SPY move | \u0394 P&L | \u0393 P&L | \u0398 P&L | **Net** |",
        "|---|---|---|---|---|---|",
    ]
    for hrs in (6.5, 3.0, 1.0):
        g = black_scholes_call(spot, spot, hrs / YEAR_HOURS, iv)
        theta_pnl = theta_per_minute(g) * hold_min
        for move in (0.25, 0.50, 1.00):
            delta_pnl = g["delta"] * move
            gamma_pnl = 0.5 * g["gamma"] * move * move
            out.append(
                f"| {hrs} | ${move:.2f} | {delta_pnl:.3f} | {gamma_pnl:.3f} "
                f"| {theta_pnl:.3f} | **{delta_pnl + gamma_pnl + theta_pnl:.3f}** |"
            )
    return "\n".join(out)


def vol_crush(spot: float, hrs: float, iv_from: float, iv_to: float) -> str:
    """A vol drop costs more than a small favorable move earns — the vega ambush."""
    t = hrs / YEAR_HOURS
    before = black_scholes_call(spot, spot, t, iv_from)["price"]
    after = black_scholes_call(spot, spot, t, iv_to)["price"]
    return (f"ATM call, {hrs}hr left, IV {iv_from:.0%} -> {iv_to:.0%}:   "
            f"{before:.3f} -> {after:.3f}   ({after - before:+.3f}/share)")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--spot", type=float, default=600.0, help="reference SPY price")
    p.add_argument("--iv", type=float, default=0.13, help="IV for the decomposition table")
    p.add_argument("--hold-min", type=int, default=10, help="hold window in minutes")
    args = p.parse_args()

    print(f"## Reference values (ATM 0DTE call, S = ${args.spot:.0f}, per share)\n")
    print(reference_table(args.spot, args.hold_min))
    print(f"\n## {args.hold_min}-minute P&L decomposition (IV {args.iv:.0%})\n")
    print(decomposition_table(args.spot, args.hold_min, args.iv))
    print("\n## Vol crush\n")
    print(vol_crush(args.spot, hrs=1.0, iv_from=args.iv, iv_to=args.iv - 0.02))


if __name__ == "__main__":
    main()
