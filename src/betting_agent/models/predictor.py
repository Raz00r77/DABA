"""Unified MatchPredictor combining Dixon-Coles, Elo, and cross-league Cup offset."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from betting_agent.models.devig import devig
from betting_agent.models.dixon_coles import DixonColesModel, compute_bivariate_markets
from betting_agent.models.elo import EloTracker
from betting_agent.models.graph_tensor import GraphTensorAdjustment, GraphVectorTensorEngine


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
    prob_under15: float = 0.0
    prob_over35: float = 0.0
    prob_multigol_1_4: float = 0.0
    prob_multigol_1_5: float = 0.0
    prob_multigol_2_3: float = 0.0
    prob_multigol_2_5: float = 0.0
    prob_combo_x2_u35: float = 0.0
    prob_combo_1x_o15: float = 0.0
    prob_combo_x2_o15: float = 0.0
    prob_combo_2_o15: float = 0.0
    prob_home_mg_1_2: float = 0.0
    prob_home_mg_1_3: float = 0.0
    prob_home_mg_2_3: float = 0.0
    prob_away_mg_1_2: float = 0.0
    prob_away_mg_1_3: float = 0.0
    prob_away_mg_0_1: float = 0.0
    prob_sum_goals_0_1: float = 0.0
    prob_sum_goals_2_3: float = 0.0
    prob_sum_goals_4_plus: float = 0.0

    def get_market_prob(self, market: str, selection: str) -> float:
        m = market.upper()
        s = selection.upper()
        if m == "1X2":
            return {"HOME": self.prob_home, "DRAW": self.prob_draw, "AWAY": self.prob_away}.get(s, 0.0)
        if m == "DOUBLE_CHANCE":
            return {"1X": self.prob_1x, "X2": self.prob_x2, "12": self.prob_12}.get(s, 0.0)
        if m == "TOTALS":
            u15 = self.prob_under15 if self.prob_under15 > 0.0 else max(0.0, 1.0 - self.prob_over15)
            o35 = self.prob_over35 if self.prob_over35 > 0.0 else max(0.0, 1.0 - self.prob_under35)
            return {
                "OVER_1.5": self.prob_over15,
                "UNDER_1.5": u15,
                "OVER_2.5": self.prob_over25,
                "UNDER_2.5": self.prob_under25,
                "OVER_3.5": o35,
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
                "1_4": self.prob_multigol_1_4,
                "1_5": self.prob_multigol_1_5,
                "2_3": self.prob_multigol_2_3,
                "2_4": self.prob_multigol_2_4,
                "2_5": self.prob_multigol_2_5,
            }.get(s, 0.0)
        if m == "COMBO":
            return {
                "1X_U3.5": self.prob_combo_1x_u35,
                "X2_U3.5": self.prob_combo_x2_u35,
                "1X_O1.5": self.prob_combo_1x_o15,
                "X2_O1.5": self.prob_combo_x2_o15,
                "1_O1.5": self.prob_combo_1_o15,
                "2_O1.5": self.prob_combo_2_o15,
            }.get(s, 0.0)
        if m == "MG_HOME":
            return {
                "1_2": self.prob_home_mg_1_2,
                "1_3": self.prob_home_mg_1_3,
                "2_3": self.prob_home_mg_2_3,
            }.get(s, 0.0)
        if m == "MG_AWAY":
            return {
                "1_2": self.prob_away_mg_1_2,
                "1_3": self.prob_away_mg_1_3,
                "0_1": self.prob_away_mg_0_1,
            }.get(s, 0.0)
        if m == "SUM_GOALS":
            return {
                "0_1": self.prob_sum_goals_0_1,
                "2_3": self.prob_sum_goals_2_3,
                "4_PLUS": self.prob_sum_goals_4_plus,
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
        enable_graph_tensor: bool = False,
        graph_tensor_shadow: bool = False,
        graph_tensor_weights: tuple[float, float, float] = (0.45, 0.35, 0.20),
        graph_tensor_max_shift: float = 0.10,
        graph_tensor_min_matches: int = 60,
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
        self.h2h_matches: dict[frozenset[str], list[dict[str, Any]]] = {}
        # v3.0 Spectral Graph / Vector Space / CP-3 Tensor residual engine
        self.enable_graph_tensor = enable_graph_tensor
        self.graph_tensor_shadow = graph_tensor_shadow
        self.graph_tensor: GraphVectorTensorEngine | None = None
        if enable_graph_tensor:
            gw, vw, tw = graph_tensor_weights
            self.graph_tensor = GraphVectorTensorEngine(
                graph_weight=gw,
                vector_weight=vw,
                tensor_weight=tw,
                max_log_shift=graph_tensor_max_shift,
                min_training_matches=graph_tensor_min_matches,
            )
        self.last_graph_tensor_adj: GraphTensorAdjustment | None = None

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
        self.h2h_matches = {}
        as_of_cut = str(as_of_date)[:10] if as_of_date else None
        for m in matches:
            ht = str(m["home_team"])
            at = str(m["away_team"])
            if m.get("home_goals") is not None and m.get("away_goals") is not None:
                self.team_match_counts[ht] = self.team_match_counts.get(ht, 0) + 1
                self.team_match_counts[at] = self.team_match_counts.get(at, 0) + 1
                m_dt = str(m.get("match_date") or "")[:10]
                if not as_of_cut or m_dt <= as_of_cut:
                    self.h2h_matches.setdefault(frozenset((ht, at)), []).append(m)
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
        if self.graph_tensor is not None:
            self.graph_tensor.fit(finished, as_of_date=as_of_date)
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

    def _compute_h2h_multipliers(
        self,
        home_team: str,
        away_team: str,
        base_h: float,
        base_a: float,
        match_date: str | None = None,
    ) -> tuple[float, float]:
        """Bayesian shrunk H2H multiplier (strictly prior to match_date) capped within [0.93, 1.07]."""
        pair_games = self.h2h_matches.get(frozenset((home_team, away_team)), [])
        if not pair_games:
            return 1.0, 1.0

        cut = str(match_date)[:10] if match_date else None
        ref_dt: datetime | None = None
        if cut:
            try:
                ref_dt = datetime.strptime(cut, "%Y-%m-%d")
            except ValueError:
                ref_dt = None

        sum_w = 0.0
        sum_w_h = 0.0
        sum_w_a = 0.0
        for g in pair_games:
            g_dt_str = str(g.get("match_date") or "")[:10]
            if cut and g_dt_str >= cut:
                continue
            try:
                g_dt = datetime.strptime(g_dt_str, "%Y-%m-%d")
            except ValueError:
                continue
            delta_days = max(0, (ref_dt - g_dt).days) if ref_dt else 180
            w = 0.5 ** (delta_days / 540.0)

            hg = float(g["home_goals"])
            ag = float(g["away_goals"])
            h_xg = float(g["home_xg"]) if g.get("home_xg") is not None else hg
            a_xg = float(g["away_xg"]) if g.get("away_xg") is not None else ag
            obs_home_raw = 0.65 * h_xg + 0.35 * hg
            obs_away_raw = 0.65 * a_xg + 0.35 * ag

            if str(g["home_team"]) == home_team:
                w_eff = w * 1.35
                obs_h = obs_home_raw
                obs_a = obs_away_raw
            else:
                w_eff = w * 0.85
                obs_h = obs_away_raw * 1.12
                obs_a = obs_home_raw / 1.12

            sum_w += w_eff
            sum_w_h += w_eff * obs_h
            sum_w_a += w_eff * obs_a

        if sum_w <= 0.0:
            return 1.0, 1.0

        prior_w = 8.0
        safe_base_h = max(0.25, base_h)
        safe_base_a = max(0.25, base_a)
        post_h = (sum_w_h + prior_w * safe_base_h) / (sum_w + prior_w)
        post_a = (sum_w_a + prior_w * safe_base_a) / (sum_w + prior_w)
        mult_h = max(0.93, min(1.07, post_h / safe_base_h))
        mult_a = max(0.93, min(1.07, post_a / safe_base_a))
        return mult_h, mult_a

    def predict(
        self,
        home_team: str,
        away_team: str,
        match_league_code: str | None = None,
        match_date: str | None = None,
    ) -> MatchPrediction:
        dc_pred = self.dc.predict(home_team, away_team, match_date=match_date)
        eh, ed, ea = self.elo.predict_1x2_prior(home_team, away_team)

        exp_h = dc_pred.expected_home_goals
        exp_a = dc_pred.expected_away_goals

        # Bayesian H2H coupling (zero leakage, prior matches only)
        h2h_mh, h2h_ma = self._compute_h2h_multipliers(
            home_team,
            away_team,
            exp_h,
            exp_a,
            match_date=match_date,
        )
        if abs(h2h_mh - 1.0) > 1e-4 or abs(h2h_ma - 1.0) > 1e-4:
            exp_h = round(exp_h * h2h_mh, 4)
            exp_a = round(exp_a * h2h_ma, 4)

        # v3.0 bounded multiplicative log-residual (graph + R^5 vector space + CP-3 tensor)
        self.last_graph_tensor_adj = None
        if self.graph_tensor is not None and self.graph_tensor.is_fitted:
            gt_adj = self.graph_tensor.predict_adjustment(
                home_team, away_team, match_date=match_date, league_code=match_league_code
            )
            self.last_graph_tensor_adj = gt_adj
            if not self.graph_tensor_shadow and not gt_adj.is_neutral:
                exp_h = round(exp_h * math.exp(gt_adj.delta_home), 4)
                exp_a = round(exp_a * math.exp(gt_adj.delta_away), 4)

        grid = compute_bivariate_markets(exp_h, exp_a, rho=self.dc.rho, max_goals=self.dc.max_goals)

        w_dc = self.dc_weight
        w_el = self.elo_weight
        p_h = w_dc * grid["prob_home"] + w_el * eh
        p_d = w_dc * grid["prob_draw"] + w_el * ed
        p_a = w_dc * grid["prob_away"] + w_el * ea

        # Cross-league adjustment for European Cups (UCL / UEL) or inter-league fixtures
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
                exp_h = round(exp_h * math.exp(diff * 0.5), 4)
                exp_a = round(exp_a * math.exp(-diff * 0.5), 4)
                grid = compute_bivariate_markets(exp_h, exp_a, rho=self.dc.rho, max_goals=self.dc.max_goals)

        tot = max(1e-9, p_h + p_d + p_a)
        p_h, p_d, p_a = p_h / tot, p_d / tot, p_a / tot

        p_over25 = grid["prob_over25"]
        p_under25 = grid["prob_under25"]
        if self.enable_temperature_calibration:
            p_h, p_d, p_a = self.calibrator.calibrate(p_h, p_d, p_a)
            p_over25, p_under25 = self.ou_calibrator.calibrate(p_over25)

        min_games = min(
            self.team_match_counts.get(home_team, 0),
            self.team_match_counts.get(away_team, 0),
        )
        uncertainty = compute_prediction_uncertainty(
            dc_probs=(grid["prob_home"], grid["prob_draw"], grid["prob_away"]),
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
            prob_over15=grid["prob_over15"],
            prob_over25=round(p_over25, 5),
            prob_under25=round(p_under25, 5),
            prob_under35=grid["prob_under35"],
            prob_btts_yes=grid["prob_btts_yes"],
            prob_btts_no=grid["prob_btts_no"],
            prob_dnb_home=round(p_h / non_draw, 5),
            prob_dnb_away=round(p_a / non_draw, 5),
            prob_ah_home_m025=round(p_h + 0.5 * p_d, 5),
            prob_ah_away_p05=round(p_a + p_d, 5),
            prob_multigol_1_3=grid["prob_multigol_1_3"],
            prob_multigol_2_4=grid["prob_multigol_2_4"],
            prob_combo_1x_u35=grid["prob_combo_1x_u35"],
            prob_combo_1_o15=grid["prob_combo_1_o15"],
            uncertainty=uncertainty,
            prob_under15=grid["prob_under15"],
            prob_over35=grid["prob_over35"],
            prob_multigol_1_4=grid["prob_multigol_1_4"],
            prob_multigol_1_5=grid["prob_multigol_1_5"],
            prob_multigol_2_3=grid["prob_multigol_2_3"],
            prob_multigol_2_5=grid["prob_multigol_2_5"],
            prob_combo_x2_u35=grid["prob_combo_x2_u35"],
            prob_combo_1x_o15=grid["prob_combo_1x_o15"],
            prob_combo_x2_o15=grid["prob_combo_x2_o15"],
            prob_combo_2_o15=grid["prob_combo_2_o15"],
            prob_home_mg_1_2=grid["prob_home_mg_1_2"],
            prob_home_mg_1_3=grid["prob_home_mg_1_3"],
            prob_home_mg_2_3=grid["prob_home_mg_2_3"],
            prob_away_mg_1_2=grid["prob_away_mg_1_2"],
            prob_away_mg_1_3=grid["prob_away_mg_1_3"],
            prob_away_mg_0_1=grid["prob_away_mg_0_1"],
            prob_sum_goals_0_1=grid["prob_sum_goals_0_1"],
            prob_sum_goals_2_3=grid["prob_sum_goals_2_3"],
            prob_sum_goals_4_plus=grid["prob_sum_goals_4_plus"],
        )


def apply_contextual_matchup(
    pred: MatchPrediction,
    *,
    home_metrics: dict[str, Any] | None = None,
    away_metrics: dict[str, Any] | None = None,
    referee_profile: dict[str, Any] | None = None,
    rho: float = -0.08,
) -> MatchPrediction:
    """Adjust expected goals & probabilities using department tactical mismatch and referee tempo."""
    if not home_metrics and not away_metrics and not referee_profile:
        return pred

    hm = home_metrics or {}
    am = away_metrics or {}
    mult_h = 1.0
    mult_a = 1.0
    if home_metrics or away_metrics:
        h_sot_for = float(hm.get("sot_for_90", 4.2))
        h_sot_ag = float(hm.get("sot_against_90", 4.2))
        a_sot_for = float(am.get("sot_for_90", 4.2))
        a_sot_ag = float(am.get("sot_against_90", 4.2))
        h_ppda = float(hm.get("ppda", 10.5))
        a_ppda = float(am.get("ppda", 10.5))

        h_edge = 0.5 * ((h_sot_for - 4.2) / 4.2 + (a_sot_ag - 4.2) / 4.2)
        a_edge = 0.5 * ((a_sot_for - 4.2) / 4.2 + (h_sot_ag - 4.2) / 4.2)
        pace_edge = ((10.5 - 0.5 * (h_ppda + a_ppda)) / 10.5) * 0.03
        mult_h = max(0.93, min(1.07, 1.0 + 0.05 * h_edge + pace_edge))
        mult_a = max(0.93, min(1.07, 1.0 + 0.05 * a_edge + pace_edge))

    ref_mult = 1.0
    if referee_profile:
        avg_f = float(referee_profile.get("avg_fouls", 24.0))
        sev = float(referee_profile.get("severity_index", 0.0))
        ref_mult = max(0.94, min(1.03, 1.0 - 0.02 * ((avg_f - 24.0) / 4.0) - 0.012 * max(0.0, sev - 0.5)))

    old_h = max(0.15, pred.expected_home_goals)
    old_a = max(0.15, pred.expected_away_goals)
    new_h = round(max(0.20, old_h * mult_h * ref_mult), 4)
    new_a = round(max(0.20, old_a * mult_a * ref_mult), 4)

    old_grid = compute_bivariate_markets(old_h, old_a, rho=rho)
    new_grid = compute_bivariate_markets(new_h, new_a, rho=rho)

    p_h = max(0.01, pred.prob_home + (new_grid["prob_home"] - old_grid["prob_home"]))
    p_d = max(0.01, pred.prob_draw + (new_grid["prob_draw"] - old_grid["prob_draw"]))
    p_a = max(0.01, pred.prob_away + (new_grid["prob_away"] - old_grid["prob_away"]))
    tot = p_h + p_d + p_a
    p_h, p_d, p_a = p_h / tot, p_d / tot, p_a / tot
    non_draw = max(1e-9, p_h + p_a)

    return MatchPrediction(
        home_team=pred.home_team,
        away_team=pred.away_team,
        expected_home_goals=new_h,
        expected_away_goals=new_a,
        prob_home=round(p_h, 5),
        prob_draw=round(p_d, 5),
        prob_away=round(p_a, 5),
        prob_1x=round(p_h + p_d, 5),
        prob_x2=round(p_d + p_a, 5),
        prob_12=round(p_h + p_a, 5),
        prob_over15=new_grid["prob_over15"],
        prob_over25=new_grid["prob_over25"],
        prob_under25=new_grid["prob_under25"],
        prob_under35=new_grid["prob_under35"],
        prob_btts_yes=new_grid["prob_btts_yes"],
        prob_btts_no=new_grid["prob_btts_no"],
        prob_dnb_home=round(p_h / non_draw, 5),
        prob_dnb_away=round(p_a / non_draw, 5),
        prob_ah_home_m025=round(p_h + 0.5 * p_d, 5),
        prob_ah_away_p05=round(p_a + p_d, 5),
        prob_multigol_1_3=new_grid["prob_multigol_1_3"],
        prob_multigol_2_4=new_grid["prob_multigol_2_4"],
        prob_combo_1x_u35=new_grid["prob_combo_1x_u35"],
        prob_combo_1_o15=new_grid["prob_combo_1_o15"],
        uncertainty=pred.uncertainty,
        prob_under15=new_grid["prob_under15"],
        prob_over35=new_grid["prob_over35"],
        prob_multigol_1_4=new_grid["prob_multigol_1_4"],
        prob_multigol_1_5=new_grid["prob_multigol_1_5"],
        prob_multigol_2_3=new_grid["prob_multigol_2_3"],
        prob_multigol_2_5=new_grid["prob_multigol_2_5"],
        prob_combo_x2_u35=new_grid["prob_combo_x2_u35"],
        prob_combo_1x_o15=new_grid["prob_combo_1x_o15"],
        prob_combo_x2_o15=new_grid["prob_combo_x2_o15"],
        prob_combo_2_o15=new_grid["prob_combo_2_o15"],
        prob_home_mg_1_2=new_grid["prob_home_mg_1_2"],
        prob_home_mg_1_3=new_grid["prob_home_mg_1_3"],
        prob_home_mg_2_3=new_grid["prob_home_mg_2_3"],
        prob_away_mg_1_2=new_grid["prob_away_mg_1_2"],
        prob_away_mg_1_3=new_grid["prob_away_mg_1_3"],
        prob_away_mg_0_1=new_grid["prob_away_mg_0_1"],
        prob_sum_goals_0_1=new_grid["prob_sum_goals_0_1"],
        prob_sum_goals_2_3=new_grid["prob_sum_goals_2_3"],
        prob_sum_goals_4_plus=new_grid["prob_sum_goals_4_plus"],
    )


def apply_market_shrinkage(
    pred: MatchPrediction,
    match_row: dict[str, Any],
    market_weight: float = 0.20,
) -> MatchPrediction:
    """Blend model probabilities toward Shin-devigged sharp/market line and rescale 9x9 matrix."""
    w = max(0.0, min(0.75, market_weight))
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

    # Rescale (exp_h, exp_a) so secondary markets (Over 1.5, Under 3.5, BTTS, Multigol, Combo)
    # remain mathematically consistent with shrunk 1X2 and O/U 2.5
    base_h = max(0.15, pred.expected_home_goals)
    base_a = max(0.15, pred.expected_away_goals)
    tot_base = base_h + base_a
    model_share = base_h / tot_base
    if mkt_1x2 is not None:
        mkt_share = max(0.22, min(0.78, mkt_1x2[0] + 0.5 * mkt_1x2[1]))
        adj_share = (1.0 - w) * model_share + w * mkt_share
        base_h = tot_base * adj_share
        base_a = tot_base * (1.0 - adj_share)

    lo, hi = 0.72, 1.35
    for _ in range(16):
        mid = 0.5 * (lo + hi)
        g_mid = compute_bivariate_markets(base_h * mid, base_a * mid, rho=-0.08, max_goals=8)
        if g_mid["prob_over25"] < p_o25:
            lo = mid
        else:
            hi = mid
    scale = 0.5 * (lo + hi)
    adj_h = round(base_h * scale, 4)
    adj_a = round(base_a * scale, 4)
    grid = compute_bivariate_markets(adj_h, adj_a, rho=-0.08, max_goals=8)

    non_draw = max(1e-9, p_h + p_a)

    return MatchPrediction(
        home_team=pred.home_team,
        away_team=pred.away_team,
        expected_home_goals=adj_h,
        expected_away_goals=adj_a,
        prob_home=round(p_h, 5),
        prob_draw=round(p_d, 5),
        prob_away=round(p_a, 5),
        prob_1x=round(p_h + p_d, 5),
        prob_x2=round(p_d + p_a, 5),
        prob_12=round(p_h + p_a, 5),
        prob_over15=grid["prob_over15"],
        prob_over25=round(p_o25, 5),
        prob_under25=round(p_u25, 5),
        prob_under35=grid["prob_under35"],
        prob_btts_yes=grid["prob_btts_yes"],
        prob_btts_no=grid["prob_btts_no"],
        prob_dnb_home=round(p_h / non_draw, 5),
        prob_dnb_away=round(p_a / non_draw, 5),
        prob_ah_home_m025=round(p_h + 0.5 * p_d, 5),
        prob_ah_away_p05=round(p_a + p_d, 5),
        prob_multigol_1_3=grid["prob_multigol_1_3"],
        prob_multigol_2_4=grid["prob_multigol_2_4"],
        prob_combo_1x_u35=grid["prob_combo_1x_u35"],
        prob_combo_1_o15=grid["prob_combo_1_o15"],
        uncertainty=uncertainty,
        prob_under15=grid["prob_under15"],
        prob_over35=grid["prob_over35"],
        prob_multigol_1_4=grid["prob_multigol_1_4"],
        prob_multigol_1_5=grid["prob_multigol_1_5"],
        prob_multigol_2_3=grid["prob_multigol_2_3"],
        prob_multigol_2_5=grid["prob_multigol_2_5"],
        prob_combo_x2_u35=grid["prob_combo_x2_u35"],
        prob_combo_1x_o15=grid["prob_combo_1x_o15"],
        prob_combo_x2_o15=grid["prob_combo_x2_o15"],
        prob_combo_2_o15=grid["prob_combo_2_o15"],
        prob_home_mg_1_2=grid.get("prob_home_mg_1_2", 0.0),
        prob_home_mg_1_3=grid.get("prob_home_mg_1_3", 0.0),
        prob_home_mg_2_3=grid.get("prob_home_mg_2_3", 0.0),
        prob_away_mg_1_2=grid.get("prob_away_mg_1_2", 0.0),
        prob_away_mg_1_3=grid.get("prob_away_mg_1_3", 0.0),
        prob_away_mg_0_1=grid.get("prob_away_mg_0_1", 0.0),
        prob_sum_goals_0_1=grid.get("prob_sum_goals_0_1", 0.0),
        prob_sum_goals_2_3=grid.get("prob_sum_goals_2_3", 0.0),
        prob_sum_goals_4_plus=grid.get("prob_sum_goals_4_plus", 0.0),
    )


def apply_key_absence_delta(
    pred: MatchPrediction,
    operational_tags: list[str] | set[str] | tuple[str, ...],
    home_affected: bool = False,
    away_affected: bool = False,
    reason_hint: str = "",
    max_xg_delta: float = 0.20,
) -> tuple[MatchPrediction, dict[str, Any] | None]:
    """Apply a regularized, bounded (±0.20 xG) delta ONLY on confirmed KEY_INJURY / TURNOVER_ALERT.

    Avoids per-player overfitting while preserving full 9x9 bivariate matrix coherence.
    """
    tags = {str(t).upper() for t in (operational_tags or [])}
    active_tags = [t for t in ("KEY_INJURY", "TURNOVER_ALERT") if t in tags]
    if not active_tags:
        return pred, None

    cap = max(0.05, min(0.20, float(max_xg_delta)))
    raw_pen = (0.14 if "KEY_INJURY" in tags else 0.0) + (0.10 if "TURNOVER_ALERT" in tags else 0.0)
    pen = round(min(cap, raw_pen), 3)

    if home_affected and not away_affected:
        delta_h, delta_a = -pen, 0.0
    elif away_affected and not home_affected:
        delta_h, delta_a = 0.0, -pen
    elif home_affected and away_affected:
        half_p = round(min(cap, pen * 0.65), 3)
        delta_h, delta_a = -half_p, -half_p
    else:
        # Unspecified side: apply a symmetric, mild regularized dampening (capped)
        mild = round(min(cap, pen * 0.50), 3)
        delta_h, delta_a = -mild, -mild

    new_h = round(max(0.20, pred.expected_home_goals + delta_h), 4)
    new_a = round(max(0.20, pred.expected_away_goals + delta_a), 4)
    actual_dh = round(new_h - pred.expected_home_goals, 3)
    actual_da = round(new_a - pred.expected_away_goals, 3)

    grid = compute_bivariate_markets(new_h, new_a, rho=-0.08, max_goals=8)
    p_h = float(grid["prob_home"])
    p_d = float(grid["prob_draw"])
    p_a = float(grid["prob_away"])
    tot = max(1e-9, p_h + p_d + p_a)
    p_h, p_d, p_a = p_h / tot, p_d / tot, p_a / tot
    non_draw = max(1e-9, p_h + p_a)
    new_unc = round(min(0.25, pred.uncertainty + 0.03), 5)

    adj_pred = MatchPrediction(
        home_team=pred.home_team,
        away_team=pred.away_team,
        expected_home_goals=new_h,
        expected_away_goals=new_a,
        prob_home=round(p_h, 5),
        prob_draw=round(p_d, 5),
        prob_away=round(p_a, 5),
        prob_1x=round(p_h + p_d, 5),
        prob_x2=round(p_d + p_a, 5),
        prob_12=round(p_h + p_a, 5),
        prob_over15=grid["prob_over15"],
        prob_over25=grid["prob_over25"],
        prob_under25=grid["prob_under25"],
        prob_under35=grid["prob_under35"],
        prob_btts_yes=grid["prob_btts_yes"],
        prob_btts_no=grid["prob_btts_no"],
        prob_dnb_home=round(p_h / non_draw, 5),
        prob_dnb_away=round(p_a / non_draw, 5),
        prob_ah_home_m025=round(p_h + 0.5 * p_d, 5),
        prob_ah_away_p05=round(p_a + p_d, 5),
        prob_multigol_1_3=grid["prob_multigol_1_3"],
        prob_multigol_2_4=grid["prob_multigol_2_4"],
        prob_combo_1x_u35=grid["prob_combo_1x_u35"],
        prob_combo_1_o15=grid["prob_combo_1_o15"],
        uncertainty=new_unc,
        prob_under15=grid["prob_under15"],
        prob_over35=grid["prob_over35"],
        prob_multigol_1_4=grid["prob_multigol_1_4"],
        prob_multigol_1_5=grid["prob_multigol_1_5"],
        prob_multigol_2_3=grid["prob_multigol_2_3"],
        prob_multigol_2_5=grid["prob_multigol_2_5"],
        prob_combo_x2_u35=grid["prob_combo_x2_u35"],
        prob_combo_1x_o15=grid["prob_combo_1x_o15"],
        prob_combo_x2_o15=grid["prob_combo_x2_o15"],
        prob_combo_2_o15=grid["prob_combo_2_o15"],
        prob_home_mg_1_2=grid.get("prob_home_mg_1_2", 0.0),
        prob_home_mg_1_3=grid.get("prob_home_mg_1_3", 0.0),
        prob_home_mg_2_3=grid.get("prob_home_mg_2_3", 0.0),
        prob_away_mg_1_2=grid.get("prob_away_mg_1_2", 0.0),
        prob_away_mg_1_3=grid.get("prob_away_mg_1_3", 0.0),
        prob_away_mg_0_1=grid.get("prob_away_mg_0_1", 0.0),
        prob_sum_goals_0_1=grid.get("prob_sum_goals_0_1", 0.0),
        prob_sum_goals_2_3=grid.get("prob_sum_goals_2_3", 0.0),
        prob_sum_goals_4_plus=grid.get("prob_sum_goals_4_plus", 0.0),
    )

    reason_txt = reason_hint.strip() if reason_hint else f"{'+'.join(active_tags)}: delta xG regolarizzato ({actual_dh:+.2f} / {actual_da:+.2f})"
    meta = {
        "delta_home": actual_dh,
        "delta_away": actual_da,
        "tags": active_tags,
        "reason": reason_txt,
    }
    return adj_pred, meta
