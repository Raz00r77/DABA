"""Residual Alpha ML Model: predicts (y - P_market) using asymmetric contextual features.

Supports LightGBM on GitHub Actions and pure-stdlib Ridge regression locally.
"""

from __future__ import annotations

import math
from collections import defaultdict
from datetime import datetime
from typing import TYPE_CHECKING, Any

from betting_agent.ingestion.proxy_xg import _solve_linear_system
from betting_agent.ingestion.weather import ITALIAN_STADIUM_COORDS
from betting_agent.models.devig import devig

if TYPE_CHECKING:
    from betting_agent.models.predictor import MatchPrediction


def _parse_date(date_str: str) -> datetime:
    return datetime.strptime(str(date_str)[:10], "%Y-%m-%d")


def _haversine_km(c1: tuple[float, float] | None, c2: tuple[float, float] | None) -> float:
    if not c1 or not c2:
        return 0.0
    lat1, lon1 = map(math.radians, c1)
    lat2, lon2 = map(math.radians, c2)
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    a = math.sin(dlat / 2.0) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2.0) ** 2
    return 6371.0 * 2.0 * math.asin(min(1.0, math.sqrt(a)))


class ResidualAlphaModel:
    """Predicts bounded residual probability adjustments (y - P_market) on 1X2."""

    FEATURE_NAMES = (
        "bias",
        "rest_days_diff",
        "post_cup_fatigue_diff",
        "xg_regression_diff",
        "travel_km_norm",
        "is_heavy_weather",
    )

    def __init__(
        self,
        alpha: float = 25.0,
        min_training_matches: int = 150,
    ) -> None:
        self.alpha = alpha
        self.min_training_matches = min_training_matches
        self.weights: dict[int, list[float]] = {}
        self.lgbm_models: dict[int, Any] = {}
        self.is_fitted: bool = False

    @staticmethod
    def _build_team_state(
        ordered_finished: list[dict[str, Any]],
        as_of_dt: datetime | None = None,
    ) -> tuple[dict[str, datetime], dict[str, datetime], dict[str, list[float]]]:
        last_match_dt: dict[str, datetime] = {}
        last_cup_dt: dict[str, datetime] = {}
        recent_xg_diff: dict[str, list[float]] = defaultdict(list)

        for m in ordered_finished:
            if m.get("home_goals") is None or m.get("away_goals") is None:
                continue
            dt = _parse_date(m["match_date"])
            if as_of_dt is not None and dt >= as_of_dt:
                continue
            ht = str(m["home_team"])
            at = str(m["away_team"])
            last_match_dt[ht] = dt
            last_match_dt[at] = dt
            if str(m.get("league_code", "")) in ("UCL", "UEL"):
                last_cup_dt[ht] = dt
                last_cup_dt[at] = dt
            if m.get("home_xg") is not None and m.get("away_xg") is not None:
                recent_xg_diff[ht].append(float(m["home_xg"]) - int(m["home_goals"]))
                recent_xg_diff[at].append(float(m["away_xg"]) - int(m["away_goals"]))
        return last_match_dt, last_cup_dt, recent_xg_diff

    @staticmethod
    def extract_features_from_state(
        match_row: dict[str, Any],
        last_match_dt: dict[str, datetime],
        last_cup_dt: dict[str, datetime],
        recent_xg_diff: dict[str, list[float]],
    ) -> list[float]:
        dt = _parse_date(match_row["match_date"])
        ht = str(match_row["home_team"])
        at = str(match_row["away_team"])

        h_rest = float((dt - last_match_dt[ht]).days) if ht in last_match_dt else 7.0
        a_rest = float((dt - last_match_dt[at]).days) if at in last_match_dt else 7.0
        rest_diff = max(-7.0, min(7.0, h_rest - a_rest))

        h_cup = 1.0 if (ht in last_cup_dt and 0 <= (dt - last_cup_dt[ht]).days <= 4) else 0.0
        a_cup = 1.0 if (at in last_cup_dt and 0 <= (dt - last_cup_dt[at]).days <= 4) else 0.0
        post_cup_fatigue_diff = a_cup - h_cup

        h_xg_l = recent_xg_diff.get(ht, [])[-6:]
        a_xg_l = recent_xg_diff.get(at, [])[-6:]
        h_reg = sum(h_xg_l) / len(h_xg_l) if h_xg_l else 0.0
        a_reg = sum(a_xg_l) / len(a_xg_l) if a_xg_l else 0.0
        xg_reg_diff = max(-1.5, min(1.5, h_reg - a_reg))

        travel_km_norm = _haversine_km(
            ITALIAN_STADIUM_COORDS.get(ht),
            ITALIAN_STADIUM_COORDS.get(at),
        ) / 1000.0
        heavy = 1.0 if match_row.get("is_heavy_weather") else 0.0

        return [1.0, rest_diff, post_cup_fatigue_diff, xg_reg_diff, travel_km_norm, heavy]

    def fit(self, matches: list[dict[str, Any]]) -> "ResidualAlphaModel":
        ordered = sorted(
            [
                m for m in matches
                if m.get("home_goals") is not None and m.get("away_goals") is not None
            ],
            key=lambda x: (str(x["match_date"]), x.get("id", 0)),
        )
        if len(ordered) < self.min_training_matches:
            self.is_fitted = False
            return self

        xs: list[list[float]] = []
        ys_cls: dict[int, list[float]] = {0: [], 1: [], 2: []}

        last_match_dt: dict[str, datetime] = {}
        last_cup_dt: dict[str, datetime] = {}
        recent_xg_diff: dict[str, list[float]] = defaultdict(list)

        for m in ordered:
            dt = _parse_date(m["match_date"])
            ht = str(m["home_team"])
            at = str(m["away_team"])
            oh = m.get("sharp_home") or m.get("odds_home")
            od = m.get("sharp_draw") or m.get("odds_draw")
            oa = m.get("sharp_away") or m.get("odds_away")

            if oh and od and oa and float(oh) > 1.0 and float(od) > 1.0 and float(oa) > 1.0:
                p_mkt = devig([float(oh), float(od), float(oa)], method="shin")
                feats = self.extract_features_from_state(m, last_match_dt, last_cup_dt, recent_xg_diff)
                hg, ag = int(m["home_goals"]), int(m["away_goals"])
                y_h = 1.0 if hg > ag else 0.0
                y_d = 1.0 if hg == ag else 0.0
                y_a = 1.0 if hg < ag else 0.0

                xs.append(feats)
                ys_cls[0].append(y_h - p_mkt[0])
                ys_cls[1].append(y_d - p_mkt[1])
                ys_cls[2].append(y_a - p_mkt[2])

            last_match_dt[ht] = dt
            last_match_dt[at] = dt
            if str(m.get("league_code", "")) in ("UCL", "UEL"):
                last_cup_dt[ht] = dt
                last_cup_dt[at] = dt
            if m.get("home_xg") is not None and m.get("away_xg") is not None:
                recent_xg_diff[ht].append(float(m["home_xg"]) - int(m["home_goals"]))
                recent_xg_diff[at].append(float(m["away_xg"]) - int(m["away_goals"]))

        if len(xs) < self.min_training_matches:
            self.is_fitted = False
            return self

        self.lgbm_models = {}
        self.weights = {}

        try:
            import lightgbm as lgb  # type: ignore

            x_no_bias = [row[1:] for row in xs]
            for c_idx in (0, 1, 2):
                model = lgb.LGBMRegressor(
                    n_estimators=40,
                    max_depth=3,
                    num_leaves=7,
                    learning_rate=0.05,
                    min_child_samples=25,
                    reg_lambda=10.0,
                    verbose=-1,
                )
                model.fit(x_no_bias, ys_cls[c_idx])
                self.lgbm_models[c_idx] = model
        except ImportError:
            d = len(xs[0])
            for c_idx in (0, 1, 2):
                xtx = [[0.0] * d for _ in range(d)]
                xty = [0.0] * d
                for row, y in zip(xs, ys_cls[c_idx]):
                    for i in range(d):
                        xty[i] += row[i] * y
                        for j in range(d):
                            xtx[i][j] += row[i] * row[j]
                for i in range(1, d):
                    xtx[i][i] += self.alpha
                self.weights[c_idx] = _solve_linear_system(xtx, xty)

        self.is_fitted = True
        return self

    def predict_residuals(
        self,
        match_row: dict[str, Any],
        finished_history: list[dict[str, Any]],
        max_shift: float = 0.04,
    ) -> tuple[float, float, float]:
        if not self.is_fitted:
            return 0.0, 0.0, 0.0

        dt = _parse_date(match_row["match_date"])
        last_match_dt, last_cup_dt, recent_xg_diff = self._build_team_state(
            finished_history, as_of_dt=dt
        )
        feats = self.extract_features_from_state(
            match_row, last_match_dt, last_cup_dt, recent_xg_diff
        )

        deltas = [0.0, 0.0, 0.0]
        if self.lgbm_models:
            x_in = [feats[1:]]
            for c_idx in (0, 1, 2):
                raw_d = float(self.lgbm_models[c_idx].predict(x_in)[0])
                deltas[c_idx] = max(-max_shift, min(max_shift, raw_d))
        elif self.weights:
            for c_idx in (0, 1, 2):
                w = self.weights.get(c_idx, [])
                raw_d = sum(wi * xi for wi, xi in zip(w, feats)) if w else 0.0
                deltas[c_idx] = max(-max_shift, min(max_shift, raw_d))
        return deltas[0], deltas[1], deltas[2]

    def adjust_prediction(
        self,
        pred: "MatchPrediction",
        match_row: dict[str, Any],
        finished_history: list[dict[str, Any]],
        max_shift: float = 0.04,
    ) -> "MatchPrediction":
        if not self.is_fitted:
            return pred

        from betting_agent.models.predictor import MatchPrediction

        dh, dd, da = self.predict_residuals(match_row, finished_history, max_shift=max_shift)
        p_h = max(0.02, pred.prob_home + dh)
        p_d = max(0.02, pred.prob_draw + dd)
        p_a = max(0.02, pred.prob_away + da)
        tot = p_h + p_d + p_a
        p_h, p_d, p_a = p_h / tot, p_d / tot, p_a / tot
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
            prob_over25=pred.prob_over25,
            prob_under25=pred.prob_under25,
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
            uncertainty=pred.uncertainty,
        )
