"""Fractional Kelly Criterion staking with bankroll caps."""

from __future__ import annotations


def full_kelly_fraction(model_prob: float, decimal_odds: float) -> float:
    """Compute full Kelly fraction f* = (p * o - 1) / (o - 1)."""
    if decimal_odds <= 1.0 or model_prob <= 0.0:
        return 0.0
    b = decimal_odds - 1.0
    ev = (model_prob * decimal_odds) - 1.0
    if ev <= 0.0:
        return 0.0
    return ev / b


def fractional_kelly_stake(
    model_prob: float,
    decimal_odds: float,
    kelly_fraction: float = 0.25,
    max_stake_pct: float = 0.03,
    min_stake_pct: float = 0.005,
) -> float:
    """Return bounded fractional Kelly stake as a fraction of bankroll (e.g. 0.015 = 1.5%)."""
    f_star = full_kelly_fraction(model_prob, decimal_odds)
    if f_star <= 0.0:
        return 0.0
    scaled = f_star * kelly_fraction
    if scaled < min_stake_pct:
        return 0.0
    return round(min(max_stake_pct, scaled), 4)
