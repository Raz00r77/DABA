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
    prob_dnb_home: float = 0.0
    prob_dnb_away: float = 0.0
    prob_ah_home_m025: float = 0.0
    prob_ah_away_p05: float = 0.0
    prob_multigol_1_3: float = 0.0
    prob_multigol_2_4: float = 0.0
    prob_combo_1x_u35: float = 0.0
    prob_combo_1_o15: float = 0.0
    uncertainty: float = 0.0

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
        if m == "DNB":
            dnb_h = self.prob_dnb_home or (self.prob_home / max(1e-9, self.prob_home + self.prob_away))
            dnb_a = self.prob_dnb_away or (self.prob_away / max(1e-9, self.prob_home + self.prob_away))
            return {"HOME": dnb_h, "AWAY": dnb_a}.get(s, 0.0)
        if m == "AH":
            return {
                "HOME_-0.25": self.prob_ah_home_m025,
                "AWAY_+0.5": self.prob_ah_away_p05 or self.prob_x2,
            }.get(s, 0.0)
        if m == "MULTIGOL":
            return {
                "1_3": self.prob_multigol_1_3,
                "2_4": self.prob_multigol_2_4,
            }.get(s, 0.0)
        if m == "COMBO":
            return {
                "1X_U3.5": self.prob_combo_1x_u35,
                "1_O1.5": self.prob_combo_1_o15,
            }.get(s, 0.0)
        return 0.0


class TemperatureCalibrator:
    """Out-of-fold 1X2 temperature scaling optimizer minimizing multiclass Log-Loss."""

    def __init__(self, temperature: float = 1.0) -> None:
        self.temperature = temperature

    def calibrate(self, p_h: float, p_d: float, p_a: float) -> tuple[float, float, float]:
        t = max(0.5, min(2.5, self.temperature))
        if abs(t - 1.0) < 1e-6:
            tot = max(1e-9, p_h + p_d + p_a)
            return p_h / tot, p_d / tot, p_a / tot
        inv_t = 1.0 / t
        eps = 1e-6
        qh = max(eps, p_h) ** inv_t
        qd = max(eps, p_d) ** inv_t
        qa = max(eps, p_a) ** inv_t
        tot = qh + qd + qa
        return qh / tot, qd / tot, qa / tot

    def fit(
        self,
        probs_list: list[tuple[float, float, float]],
        outcomes: list[int],
    ) -> "TemperatureCalibrator":
        if len(probs_list) < 30 or len(probs_list) != len(outcomes):
            self.temperature = 1.0
            return self

        eps = 1e-6

        def _loss(temp: float) -> float:
            inv_t = 1.0 / temp
            total_ll = 0.0
            for (ph, pd, pa), y in zip(probs_list, outcomes):
                qh = max(eps, ph) ** inv_t
                qd = max(eps, pd) ** inv_t
                qa = max(eps, pa) ** inv_t
                tot = qh + qd + qa
                p_y = (qh if y == 0 else (qd if y == 1 else qa)) / tot
                total_ll += -math.log(max(eps, p_y))
            return total_ll / len(outcomes)

        best_t = 1.0
        best_ll = _loss(1.0)
        # Coarse grid search over [0.65, 1.80]
        for step in range(24):
            t_cand = 0.65 + step * 0.05
            ll = _loss(t_cand)
            if ll < best_ll:
                best_ll = ll
                best_t = t_cand

        # Local refinement around best_t
        low = max(0.65, best_t - 0.06)
        high = min(1.80, best_t + 0.06)
        for step in range(25):
            t_cand = low + (high - low) * (step / 24.0)
            ll = _loss(t_cand)
            if ll < best_ll:
                best_ll = ll
                best_t = t_cand

        self.temperature = round(best_t, 4)
        return self


class BinaryTemperatureCalibrator:
    """Out-of-fold binary temperature scaling (e.g. Over/Under 2.5) minimizing Log-Loss."""

    def __init__(self, temperature: float = 1.0) -> None:
        self.temperature = temperature

    def calibrate(self, p_pos: float) -> tuple[float, float]:
        t = max(0.5, min(2.5, self.temperature))
        eps = 1e-6
        p = max(eps, min(1.0 - eps, p_pos))
        if abs(t - 1.0) < 1e-6:
            return p, 1.0 - p
        inv_t = 1.0 / t
        q1 = p ** inv_t
        q0 = (1.0 - p) ** inv_t
        cal_p = q1 / (q1 + q0)
        return cal_p, 1.0 - cal_p

    def fit(self, probs_pos: list[float], outcomes: list[int]) -> "BinaryTemperatureCalibrator":
        if len(probs_pos) < 80 or len(probs_pos) != len(outcomes):
            self.temperature = 1.0
            return self

        eps = 1e-6

        def _loss(temp: float) -> float:
            inv_t = 1.0 / temp
            tot = 0.0
            for p_raw, y in zip(probs_pos, outcomes):
                p = max(eps, min(1.0 - eps, p_raw))
                q1 = p ** inv_t
                q0 = (1.0 - p) ** inv_t
                cal_p = q1 / (q1 + q0)
                p_y = cal_p if y == 1 else (1.0 - cal_p)
                tot += -math.log(max(eps, p_y))
            return (tot / len(outcomes)) + 0.02 * ((temp - 1.0) ** 2)

        best_t = 1.0
        best_ll = _loss(1.0)
        # Only soften overconfidence (T >= 1.0); never sharpen noisy O/U probabilities
        for step in range(17):
            t_cand = 1.0 + step * 0.05
            ll = _loss(t_cand)
            if ll < best_ll:
                best_ll = ll
                best_t = t_cand

        low = max(1.0, best_t - 0.06)
        high = min(1.80, best_t + 0.06)
        for step in range(25):
            t_cand = low + (high - low) * (step / 24.0)
            ll = _loss(t_cand)
            if ll < best_ll:
                best_ll = ll
                best_t = t_cand

        self.temperature = round(best_t, 4)
        return self


def compute_prediction_uncertainty(
    dc_probs: tuple[float, float, float],
    elo_probs: tuple[float, float, float],
    market_probs: tuple[float, float, float] | None = None,
    min_team_games: int = 10,
    min_required: int = 6,
) -> float:
    """Estimate epistemic prediction uncertainty from model disagreement and sample size."""
    dc_elo_rmse = math.sqrt(
        sum((a - b) ** 2 for a, b in zip(dc_probs, elo_probs)) / 3.0
    )
    disagreement = dc_elo_rmse
    if market_probs is not None:
        dc_mkt_rmse = math.sqrt(
            sum((a - b) ** 2 for a, b in zip(dc_probs, market_probs)) / 3.0
        )
        disagreement = 0.60 * dc_elo_rmse + 0.40 * dc_mkt_rmse

    sample_penalty = max(0.0, (min_required + 4 - min_team_games) / float(min_required + 4)) * 0.05
    return round(max(0.0, min(0.25, disagreement + sample_penalty)), 5)


class MatchPredictor:
    """Blends Dixon-Coles Poisson matrix with Elo prior, OOF calibration, and Cup offset."""

    def __init__(
        self,
        dc_weight: float = 0.78,
        elo_weight: float = 0.22,
        half_life_days: float = 180.0,
        attack_half_life_days: float | None = None,
        defense_half_life_days: float | None = None,
        xg_blend_weight: float = 0.65,
        league_strengths: dict[str, float] | None = None,
        enable_temperature_calibration: bool = False,
    ) -> None:
        self.dc_weight = dc_weight
        self.elo_weight = elo_weight
        self.half_life_days = half_life_days
        self.attack_half_life_days = attack_half_life_days
        self.defense_half_life_days = defense_half_life_days
        self.xg_blend_weight = xg_blend_weight
        self.enable_temperature_calibration = enable_temperature_calibration
        self.dc = DixonColesModel(
            half_life_days=half_life_days,
            attack_half_life_days=attack_half_life_days,
            defense_half_life_days=defense_half_life_days,
            xg_blend_weight=xg_blend_weight,
        )
        self.elo = EloTracker()
        self.calibrator = TemperatureCalibrator(temperature=1.0)
        self.ou_calibrator = BinaryTemperatureCalibrator(temperature=1.0)
        self.league_strengths: dict[str, float] = league_strengths or {}
        self.team_league: dict[str, str] = {}
        self.team_match_counts: dict[str, int] = {}

    def _raw_blend_1x2(
        self,
        dc_model: DixonColesModel,
        elo_model: EloTracker,
        home_team: str,
        away_team: str,
        match_league_code: str | None = None,
        match_date: str | None = None,
    ) -> tuple[Any, tuple[float, float, float], tuple[float, float, float]]:
        dc_pred = dc_model.predict(home_team, away_team, match_date=match_date)
        eh, ed, ea = elo_model.predict_1x2_prior(home_team, away_team)

        p_h = self.dc_weight * dc_pred.prob_home + self.elo_weight * eh
        p_d = self.dc_weight * dc_pred.prob_draw + self.elo_weight * ed
        p_a = self.dc_weight * dc_pred.prob_away + self.elo_weight * ea

        lg_h = self.team_league.get(home_team)
        lg_a = self.team_league.get(away_team)
        if (match_league_code in ("UCL", "UEL") or (lg_h and lg_a and lg_h != lg_a)) and self.league_strengths:
            s_h = self.league_strengths.get(lg_h or "", 0.0)
            s_a = self.league_strengths.get(lg_a or "", 0.0)
            diff = max(-0.4, min(0.4, s_h - s_a))
            if abs(diff) > 1e-6:
                shift = math.exp(diff)
                p_h = p_h * shift
                p_a = p_a / shift

        tot = max(1e-9, p_h + p_d + p_a)
        return dc_pred, (p_h / tot, p_d / tot, p_a / tot), (eh, ed, ea)

    def fit(self, matches: list[dict[str, Any]], as_of_date: str | None = None) -> "MatchPredictor":
        finished = sorted(
            [
                m for m in matches
                if m.get("home_goals") is not None and m.get("away_goals") is not None
            ],
            key=lambda x: (str(x["match_date"]), x.get("id", 0)),
        )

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

        # Strict chronological Out-Of-Fold calibration (70% fit -> 30% OOF log-loss optimization)
        self.calibrator = TemperatureCalibrator(temperature=1.0)
        self.ou_calibrator = BinaryTemperatureCalibrator(temperature=1.0)
        if self.enable_temperature_calibration and len(finished) >= 80:
            split_idx = int(len(finished) * 0.70)
            train_slice = finished[:split_idx]
            oof_slice = finished[split_idx:]
            if len(train_slice) >= 20 and len(oof_slice) >= 30:
                oof_dc = DixonColesModel(
                    half_life_days=self.half_life_days,
                    attack_half_life_days=self.attack_half_life_days,
                    defense_half_life_days=self.defense_half_life_days,
                    xg_blend_weight=self.xg_blend_weight,
                ).fit(train_slice, as_of_date=str(oof_slice[0]["match_date"]))
                oof_elo = EloTracker()
                oof_elo.fit_matches(train_slice)

                oof_probs: list[tuple[float, float, float]] = []
                oof_outcomes: list[int] = []
                oof_ou_probs: list[float] = []
                oof_ou_outcomes: list[int] = []
                for m in oof_slice:
                    dc_p, probs, _ = self._raw_blend_1x2(
                        oof_dc,
                        oof_elo,
                        str(m["home_team"]),
                        str(m["away_team"]),
                        match_league_code=str(m.get("league_code", "")),
                        match_date=str(m["match_date"]),
                    )
                    hg = int(m["home_goals"])
                    ag = int(m["away_goals"])
                    outcome = 0 if hg > ag else (1 if hg == ag else 2)
                    oof_probs.append(probs)
                    oof_outcomes.append(outcome)
                    oof_ou_probs.append(dc_p.prob_over25)
                    oof_ou_outcomes.append(1 if (hg + ag) > 2 else 0)

                self.calibrator.fit(oof_probs, oof_outcomes)
                self.ou_calibrator.fit(oof_ou_probs, oof_ou_outcomes)

        self.dc = DixonColesModel(
            half_life_days=self.half_life_days,
            attack_half_life_days=self.attack_half_life_days,
            defense_half_life_days=self.defense_half_life_days,
            xg_blend_weight=self.xg_blend_weight,
        ).fit(finished, as_of_date=as_of_date)
        self.elo = EloTracker()
        self.elo.fit_matches(finished)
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
        match_date: str | None = None,
    ) -> MatchPrediction:
        dc_pred = self.dc.predict(home_team, away_team, match_date=match_date)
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

        tot = max(1e-9, p_h + p_d + p_a)
        p_h, p_d, p_a = p_h / tot, p_d / tot, p_a / tot

        p_over25 = dc_pred.prob_over25
        p_under25 = dc_pred.prob_under25
        if self.enable_temperature_calibration:
            p_h, p_d, p_a = self.calibrator.calibrate(p_h, p_d, p_a)
            p_over25, p_under25 = self.ou_calibrator.calibrate(p_over25)

        min_games = min(
            self.team_match_counts.get(home_team, 0),
            self.team_match_counts.get(away_team, 0),
        )
        uncertainty = compute_prediction_uncertainty(
            dc_probs=(dc_pred.prob_home, dc_pred.prob_draw, dc_pred.prob_away),
            elo_probs=(eh, ed, ea),
            min_team_games=min_games,
        )
        non_draw = max(1e-9, p_h + p_a)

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
            prob_over25=round(p_over25, 5),
            prob_under25=round(p_under25, 5),
            prob_under35=dc_pred.prob_under35,
            prob_btts_yes=dc_pred.prob_btts_yes,
            prob_btts_no=dc_pred.prob_btts_no,
            prob_dnb_home=round(p_h / non_draw, 5),
            prob_dnb_away=round(p_a / non_draw, 5),
            prob_ah_home_m025=round(p_h + 0.5 * p_d, 5),
            prob_ah_away_p05=round(p_a + p_d, 5),
            prob_multigol_1_3=dc_pred.prob_multigol_1_3,
            prob_multigol_2_4=dc_pred.prob_multigol_2_4,
            prob_combo_1x_u35=dc_pred.prob_combo_1x_u35,
            prob_combo_1_o15=dc_pred.prob_combo_1_o15,
            uncertainty=uncertainty,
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
    mkt_1x2: tuple[float, float, float] | None = None
    oh = match_row.get("sharp_home") or match_row.get("odds_home")
    od = match_row.get("sharp_draw") or match_row.get("odds_draw")
    oa = match_row.get("sharp_away") or match_row.get("odds_away")
    if oh and od and oa and float(oh) > 1.0 and float(od) > 1.0 and float(oa) > 1.0:
        mkt = devig([float(oh), float(od), float(oa)], method="shin")
        mkt_1x2 = (mkt[0], mkt[1], mkt[2])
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

    uncertainty = pred.uncertainty
    if mkt_1x2 is not None:
        mkt_rmse = math.sqrt(
            sum((a - b) ** 2 for a, b in zip((pred.prob_home, pred.prob_draw, pred.prob_away), mkt_1x2)) / 3.0
        )
        uncertainty = round(max(0.0, min(0.25, 0.65 * pred.uncertainty + 0.35 * mkt_rmse)), 5)

    non_draw = max(1e-9, p_h + p_a)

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
        prob_dnb_home=round(p_h / non_draw, 5),
        prob_dnb_away=round(p_a / non_draw, 5),
        prob_ah_home_m025=round(p_h + 0.5 * p_d, 5),
        prob_ah_away_p05=round(p_a + p_d, 5),
        prob_multigol_1_3=pred.prob_multigol_1_3,
        prob_multigol_2_4=pred.prob_multigol_2_4,
        prob_combo_1x_u35=pred.prob_combo_1x_u35,
        prob_combo_1_o15=pred.prob_combo_1_o15,
        uncertainty=uncertainty,
    )
