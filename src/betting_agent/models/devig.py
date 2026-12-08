"""Market odds devigging (Shin & Power methods), EV, and Min-Odds calculation."""

from __future__ import annotations

import math


def _bisect_root(fn, low: float, high: float, tol: float = 1e-9, max_iter: int = 100) -> float:
    f_low = fn(low)
    f_high = fn(high)
    if abs(f_low) < tol:
        return low
    if abs(f_high) < tol:
        return high
    for _ in range(max_iter):
        mid = 0.5 * (low + high)
        f_mid = fn(mid)
        if abs(f_mid) < tol or (high - low) < tol:
            return mid
        if (f_low < 0 < f_mid) or (f_low > 0 > f_mid):
            high = mid
            f_high = f_mid
        else:
            low = mid
            f_low = f_mid
    return 0.5 * (low + high)


def devig_power(odds: list[float]) -> list[float]:
    """Power method devigging: finds k such that sum((1/o_i)^k) == 1."""
    implied = [1.0 / o for o in odds]
    if sum(implied) <= 1.0:
        s = sum(implied)
        return [p / s for p in implied]

    k = _bisect_root(lambda x: sum(p ** x for p in implied) - 1.0, 1.0, 10.0)
    probs = [p ** k for p in implied]
    s = sum(probs)
    return [p / s for p in probs]


def devig_shin(odds: list[float]) -> list[float]:
    """Shin's method devigging: accounts for favorite-longshot bias."""
    n = len(odds)
    implied = [1.0 / o for o in odds]
    overround = sum(implied)
    if overround <= 1.0:
        return [p / overround for p in implied]

    def shin_probs(z: float) -> list[float]:
        out: list[float] = []
        for p_imp in implied:
            disc = max(0.0, z * z + 4.0 * (1.0 - z) * (p_imp * p_imp) / overround)
            num = math.sqrt(disc) - z
            den = 2.0 * (1.0 - z)
            out.append(num / den if den > 1e-12 else p_imp / overround)
        return out

    z_opt = _bisect_root(lambda z: sum(shin_probs(z)) - 1.0, 0.0, 0.4999)
    probs = shin_probs(z_opt)
    s = sum(probs)
    return [p / s for p in probs]


def devig(odds: list[float], method: str = "shin") -> list[float]:
    if method.lower() == "power":
        return devig_power(odds)
    return devig_shin(odds)


def compute_ev(model_prob: float, decimal_odds: float) -> float:
    """Expected Value as a fraction (e.g. 0.05 means +5% EV)."""
    return (model_prob * decimal_odds) - 1.0


def min_acceptable_odds(model_prob: float, ev_buffer: float = 0.02) -> float:
    """Minimum decimal odds needed to retain at least `ev_buffer` positive EV."""
    if model_prob <= 0.0:
        return 999.0
    return round((1.0 + ev_buffer) / model_prob, 2)


def compute_clv_pct(taken_odds: float, fair_closing_prob: float) -> float:
    """Closing Line Value in percentage points: (taken_odds * fair_closing_prob - 1) * 100."""
    return round(((taken_odds * fair_closing_prob) - 1.0) * 100.0, 2)
