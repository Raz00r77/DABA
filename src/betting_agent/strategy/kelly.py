"""Fractional Kelly Criterion staking with bankroll caps."""

from __future__ import annotations


def uncertainty_adjusted_prob(
    model_prob: float,
    uncertainty: float = 0.0,
    z_penalty: float = 0.50,
) -> float:
    """Apply conservative lower confidence bound to model probability given disagreement."""
    if uncertainty <= 0.0 or z_penalty <= 0.0:
        return model_prob
    return max(0.01, model_prob - z_penalty * uncertainty)


def uncertainty_adjusted_ev(
    model_prob: float,
    decimal_odds: float,
    uncertainty: float = 0.0,
    z_penalty: float = 0.50,
) -> float:
    """Compute conservative Expected Value after uncertainty discount."""
    eff_prob = uncertainty_adjusted_prob(model_prob, uncertainty, z_penalty)
    return (eff_prob * decimal_odds) - 1.0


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
    uncertainty: float = 0.0,
    uncertainty_penalty_z: float = 0.50,
) -> float:
    """Return bounded fractional Kelly stake as a fraction of bankroll (e.g. 0.015 = 1.5%)."""
    eff_prob = uncertainty_adjusted_prob(model_prob, uncertainty, uncertainty_penalty_z)
    f_star = full_kelly_fraction(eff_prob, decimal_odds)
    if f_star <= 0.0:
        return 0.0
    scaled = f_star * kelly_fraction
    if scaled < min_stake_pct:
        return 0.0
    return round(min(max_stake_pct, scaled), 4)
