"""Unified MatchPredictor combining Dixon-Coles, Elo, and cross-league Cup offset."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from betting_agent.models.devig import devig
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
    """Blends Dixon-Coles Poisson matrix with Elo prior and cross-league Cup adjustment."""

    def __init__(
        self,
        dc_weight: float = 0.78,
        elo_weight: float = 0.22,
        half_life_days: float = 180.0,
        xg_blend_weight: float = 0.65,
        league_strengths: dict[str, float] | None = None,
    ) -> None:
        self.dc_weight = dc_weight
        self.elo_weight = elo_weight
        self.dc = DixonColesModel(half_life_days=half_life_days, xg_blend_weight=xg_blend_weight)
        self.elo = EloTracker()
        self.league_strengths: dict[str, float] = league_strengths or {}
        self.team_league: dict[str, str] = {}
        self.team_match_counts: dict[str, int] = {}

    def fit(self, matches: list[dict[str, Any]], as_of_date: str | None = None) -> "MatchPredictor":
        self.dc.fit(matches, as_of_date=as_of_date)
        self.elo = EloTracker()
        self.elo.fit_matches(matches)
        self.team_league = {}
        self.team_match_counts = {}
        for m in matches:
            ht = str(m["home_team"])
            at = str(m["away_team"])
            if m.get("home_goals") is not None and m.get("away_goals") is not None:
                self.team_match_counts[ht] = self.team_match_counts.get(ht, 0) + 1
                self.team_match_counts[at] = self.team_match_counts.get(at, 0) + 1
            lg = str(m.get("league_code", ""))
            if lg and lg not in ("UCL", "UEL"):
                self.team_league[ht] = lg
                self.team_league[at] = lg
        return self

    def has_sufficient_history(
        self,
        home_team: str,
        away_team: str,
        min_matches: int = 6,
    ) -> bool:
        """Guard against cold-start anomalies on teams from uncovered leagues (e.g. UEL/UCL qualifiers)."""
        return (
            self.team_match_counts.get(home_team, 0) >= min_matches
            and self.team_match_counts.get(away_team, 0) >= min_matches
        )

    def predict(
        self,
        home_team: str,
        away_team: str,
        match_league_code: str | None = None,
    ) -> MatchPrediction:
        dc_pred = self.dc.predict(home_team, away_team)
        eh, ed, ea = self.elo.predict_1x2_prior(home_team, away_team)

        w_dc = self.dc_weight
        w_el = self.elo_weight
        p_h = w_dc * dc_pred.prob_home + w_el * eh
        p_d = w_dc * dc_pred.prob_draw + w_el * ed
        p_a = w_dc * dc_pred.prob_away + w_el * ea

        # Cross-league adjustment for European Cups (UCL / UEL) or inter-league fixtures
        lg_h = self.team_league.get(home_team)
        lg_a = self.team_league.get(away_team)
        exp_h = dc_pred.expected_home_goals
        exp_a = dc_pred.expected_away_goals

        if (match_league_code in ("UCL", "UEL") or (lg_h and lg_a and lg_h != lg_a)) and self.league_strengths:
            s_h = self.league_strengths.get(lg_h or "", 0.0)
            s_a = self.league_strengths.get(lg_a or "", 0.0)
            diff = max(-0.4, min(0.4, s_h - s_a))
            if abs(diff) > 1e-6:
                shift = math.exp(diff)
                p_h = p_h * shift
                p_a = p_a / shift
                exp_h = round(exp_h * math.exp(diff * 0.5), 4)
                exp_a = round(exp_a * math.exp(-diff * 0.5), 4)

        tot = p_h + p_d + p_a
        p_h, p_d, p_a = p_h / tot, p_d / tot, p_a / tot

        return MatchPrediction(
            home_team=home_team,
            away_team=away_team,
            expected_home_goals=exp_h,
            expected_away_goals=exp_a,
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


def apply_market_shrinkage(
    pred: MatchPrediction,
    match_row: dict[str, Any],
    market_weight: float = 0.20,
) -> MatchPrediction:
    """Blend model probabilities toward Shin-devigged sharp/market line (80/20 shrinkage)."""
    w = max(0.0, min(0.5, market_weight))
    if w <= 0.0:
        return pred

    p_h, p_d, p_a = pred.prob_home, pred.prob_draw, pred.prob_away
    oh = match_row.get("sharp_home") or match_row.get("odds_home")
    od = match_row.get("sharp_draw") or match_row.get("odds_draw")
    oa = match_row.get("sharp_away") or match_row.get("odds_away")
    if oh and od and oa and float(oh) > 1.0 and float(od) > 1.0 and float(oa) > 1.0:
        mkt = devig([float(oh), float(od), float(oa)], method="shin")
        p_h = (1.0 - w) * p_h + w * mkt[0]
        p_d = (1.0 - w) * p_d + w * mkt[1]
        p_a = (1.0 - w) * p_a + w * mkt[2]
        tot = p_h + p_d + p_a
        p_h, p_d, p_a = p_h / tot, p_d / tot, p_a / tot

    p_o25, p_u25 = pred.prob_over25, pred.prob_under25
    o25 = match_row.get("odds_over25")
    u25 = match_row.get("odds_under25")
    if o25 and u25 and float(o25) > 1.0 and float(u25) > 1.0:
        mkt_tot = devig([float(o25), float(u25)], method="shin")
        p_o25 = (1.0 - w) * p_o25 + w * mkt_tot[0]
        p_u25 = 1.0 - p_o25

    return MatchPrediction(
        home_team=pred.home_team,
        away_team=pred.away_team,
        expected_home_goals=pred.expected_home_goals,
        expected_away_goals=pred.expected_away_goals,
        prob_home=round(p_h, 5),
        prob_draw=round(p_d, 5),
        prob_away=round(p_a, 5),
        prob_1x=round(p_h + p_d, 5),
        prob_x2=round(p_d + p_a, 5),
        prob_12=round(p_h + p_a, 5),
        prob_over15=pred.prob_over15,
        prob_over25=round(p_o25, 5),
        prob_under25=round(p_u25, 5),
        prob_under35=pred.prob_under35,
        prob_btts_yes=pred.prob_btts_yes,
        prob_btts_no=pred.prob_btts_no,
    )
