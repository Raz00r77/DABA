"""Unified MatchPredictor combining Dixon-Coles, Elo, and contextual LightGBM."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from betting_agent.models.dixon_coles import DixonColesModel
from betting_agent.models.elo import EloTracker


@dataclass
class MatchPrediction:
    home_team: str
    away_team: str
    expected_home_goals: float
    expected_away_goals: float
    prob_home: float
    prob_draw: float
    prob_away: float
    prob_1x: float
    prob_x2: float
    prob_12: float
    prob_over15: float
    prob_over25: float
    prob_under25: float
    prob_under35: float
    prob_btts_yes: float
    prob_btts_no: float

    def get_market_prob(self, market: str, selection: str) -> float:
        m = market.upper()
        s = selection.upper()
        if m == "1X2":
            return {"HOME": self.prob_home, "DRAW": self.prob_draw, "AWAY": self.prob_away}.get(s, 0.0)
        if m == "DOUBLE_CHANCE":
            return {"1X": self.prob_1x, "X2": self.prob_x2, "12": self.prob_12}.get(s, 0.0)
        if m == "TOTALS":
            return {
                "OVER_1.5": self.prob_over15,
                "OVER_2.5": self.prob_over25,
                "UNDER_2.5": self.prob_under25,
                "UNDER_3.5": self.prob_under35,
            }.get(s, 0.0)
        if m == "BTTS":
            return {"YES": self.prob_btts_yes, "NO": self.prob_btts_no}.get(s, 0.0)
        return 0.0


class MatchPredictor:
    """Blends Dixon-Coles Poisson matrix with Elo/contextual prior."""

    def __init__(
        self,
        dc_weight: float = 0.78,
        elo_weight: float = 0.22,
        half_life_days: float = 180.0,
        xg_blend_weight: float = 0.65,
    ) -> None:
        self.dc_weight = dc_weight
        self.elo_weight = elo_weight
        self.dc = DixonColesModel(half_life_days=half_life_days, xg_blend_weight=xg_blend_weight)
        self.elo = EloTracker()

    def fit(self, matches: list[dict[str, Any]], as_of_date: str | None = None) -> "MatchPredictor":
        self.dc.fit(matches, as_of_date=as_of_date)
        self.elo = EloTracker()
        self.elo.fit_matches(matches)
        return self

    def predict(self, home_team: str, away_team: str) -> MatchPrediction:
        dc_pred = self.dc.predict(home_team, away_team)
        eh, ed, ea = self.elo.predict_1x2_prior(home_team, away_team)

        w_dc = self.dc_weight
        w_el = self.elo_weight
        p_h = w_dc * dc_pred.prob_home + w_el * eh
        p_d = w_dc * dc_pred.prob_draw + w_el * ed
        p_a = w_dc * dc_pred.prob_away + w_el * ea
        tot = p_h + p_d + p_a
        p_h, p_d, p_a = p_h / tot, p_d / tot, p_a / tot

        return MatchPrediction(
            home_team=home_team,
            away_team=away_team,
            expected_home_goals=dc_pred.expected_home_goals,
            expected_away_goals=dc_pred.expected_away_goals,
            prob_home=round(p_h, 5),
            prob_draw=round(p_d, 5),
            prob_away=round(p_a, 5),
            prob_1x=round(p_h + p_d, 5),
            prob_x2=round(p_d + p_a, 5),
            prob_12=round(p_h + p_a, 5),
            prob_over15=dc_pred.prob_over15,
            prob_over25=dc_pred.prob_over25,
            prob_under25=dc_pred.prob_under25,
            prob_under35=dc_pred.prob_under35,
            prob_btts_yes=dc_pred.prob_btts_yes,
            prob_btts_no=dc_pred.prob_btts_no,
        )
