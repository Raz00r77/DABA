"""Dixon-Coles Bivariate Poisson model with exponential time-decay and xG blending."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


def _parse_date(date_str: str) -> datetime:
    return datetime.strptime(date_str[:10], "%Y-%m-%d")


def _tau(x: int, y: int, lam: float, mu: float, rho: float) -> float:
    if x == 0 and y == 0:
        return max(1e-6, 1.0 - lam * mu * rho)
    if x == 0 and y == 1:
        return max(1e-6, 1.0 + lam * rho)
    if x == 1 and y == 0:
        return max(1e-6, 1.0 + mu * rho)
    if x == 1 and y == 1:
        return max(1e-6, 1.0 - rho)
    return 1.0


def _poisson_pmf(k: int, lam: float) -> float:
    if lam <= 0.0:
        return 1.0 if k == 0 else 0.0
    return math.exp(-lam + k * math.log(lam) - math.lgamma(k + 1))


def compute_bivariate_markets(
    lam: float,
    mu: float,
    rho: float = -0.08,
    max_goals: int = 8,
) -> dict[str, float]:
    """Integrate the bivariate Dixon-Coles matrix to derive coherent market probabilities."""
    p_home = 0.0
    p_draw = 0.0
    p_away = 0.0
    p_over15 = 0.0
    p_over25 = 0.0
    p_under35 = 0.0
    p_btts = 0.0
    p_mg_1_3 = 0.0
    p_mg_1_4 = 0.0
    p_mg_1_5 = 0.0
    p_mg_2_3 = 0.0
    p_mg_2_4 = 0.0
    p_mg_2_5 = 0.0
    p_combo_1x_u35 = 0.0
    p_combo_x2_u35 = 0.0
    p_combo_1x_o15 = 0.0
    p_combo_x2_o15 = 0.0
    p_combo_1_o15 = 0.0
    p_combo_2_o15 = 0.0
    p_home_mg_1_2 = 0.0
    p_home_mg_1_3 = 0.0
    p_home_mg_2_3 = 0.0
    p_away_mg_1_2 = 0.0
    p_away_mg_1_3 = 0.0
    p_away_mg_0_1 = 0.0
    p_sum_0_1 = 0.0
    p_sum_2_3 = 0.0
    p_sum_4_plus = 0.0
    total_mass = 0.0

    for hg in range(max_goals + 1):
        px = _poisson_pmf(hg, lam)
        for ag in range(max_goals + 1):
            py = _poisson_pmf(ag, mu)
            p = px * py * _tau(hg, ag, lam, mu, rho)
            total_mass += p
            if hg > ag:
                p_home += p
            elif hg == ag:
                p_draw += p
            else:
                p_away += p

            tot = hg + ag
            if tot > 1:
                p_over15 += p
            if tot > 2:
                p_over25 += p
            if tot < 4:
                p_under35 += p
            if hg > 0 and ag > 0:
                p_btts += p
            if 1 <= tot <= 3:
                p_mg_1_3 += p
            if 1 <= tot <= 4:
                p_mg_1_4 += p
            if 1 <= tot <= 5:
                p_mg_1_5 += p
            if 2 <= tot <= 3:
                p_mg_2_3 += p
            if 2 <= tot <= 4:
                p_mg_2_4 += p
            if 2 <= tot <= 5:
                p_mg_2_5 += p
            if hg >= ag and tot <= 3:
                p_combo_1x_u35 += p
            if hg <= ag and tot <= 3:
                p_combo_x2_u35 += p
            if hg >= ag and tot >= 2:
                p_combo_1x_o15 += p
            if hg <= ag and tot >= 2:
                p_combo_x2_o15 += p
            if hg > ag and tot >= 2:
                p_combo_1_o15 += p
            if hg < ag and tot >= 2:
                p_combo_2_o15 += p
            if 1 <= hg <= 2:
                p_home_mg_1_2 += p
            if 1 <= hg <= 3:
                p_home_mg_1_3 += p
            if 2 <= hg <= 3:
                p_home_mg_2_3 += p
            if 1 <= ag <= 2:
                p_away_mg_1_2 += p
            if 1 <= ag <= 3:
                p_away_mg_1_3 += p
            if 0 <= ag <= 1:
                p_away_mg_0_1 += p
            if tot <= 1:
                p_sum_0_1 += p
            elif tot <= 3:
                p_sum_2_3 += p
            else:
                p_sum_4_plus += p

    inv_mass = (1.0 / total_mass) if total_mass > 0 else 1.0
    p_home *= inv_mass
    p_draw *= inv_mass
    p_away *= inv_mass
    p_over15 *= inv_mass
    p_over25 *= inv_mass
    p_under35 *= inv_mass
    p_btts *= inv_mass
    p_mg_1_3 *= inv_mass
    p_mg_1_4 *= inv_mass
    p_mg_1_5 *= inv_mass
    p_mg_2_3 *= inv_mass
    p_mg_2_4 *= inv_mass
    p_mg_2_5 *= inv_mass
    p_combo_1x_u35 *= inv_mass
    p_combo_x2_u35 *= inv_mass
    p_combo_1x_o15 *= inv_mass
    p_combo_x2_o15 *= inv_mass
    p_combo_1_o15 *= inv_mass
    p_combo_2_o15 *= inv_mass
    p_home_mg_1_2 *= inv_mass
    p_home_mg_1_3 *= inv_mass
    p_home_mg_2_3 *= inv_mass
    p_away_mg_1_2 *= inv_mass
    p_away_mg_1_3 *= inv_mass
    p_away_mg_0_1 *= inv_mass
    p_sum_0_1 *= inv_mass
    p_sum_2_3 *= inv_mass
    p_sum_4_plus *= inv_mass

    non_draw = max(1e-9, p_home + p_away)
    return {
        "prob_home": round(p_home, 5),
        "prob_draw": round(p_draw, 5),
        "prob_away": round(p_away, 5),
        "prob_1x": round(p_home + p_draw, 5),
        "prob_x2": round(p_draw + p_away, 5),
        "prob_12": round(p_home + p_away, 5),
        "prob_over15": round(p_over15, 5),
        "prob_under15": round(max(0.0, 1.0 - p_over15), 5),
        "prob_over25": round(p_over25, 5),
        "prob_under25": round(max(0.0, 1.0 - p_over25), 5),
        "prob_over35": round(max(0.0, 1.0 - p_under35), 5),
        "prob_under35": round(p_under35, 5),
        "prob_btts_yes": round(p_btts, 5),
        "prob_btts_no": round(max(0.0, 1.0 - p_btts), 5),
        "prob_dnb_home": round(p_home / non_draw, 5),
        "prob_dnb_away": round(p_away / non_draw, 5),
        "prob_ah_home_m025": round(p_home + 0.5 * p_draw, 5),
        "prob_ah_away_p05": round(p_away + p_draw, 5),
        "prob_multigol_1_3": round(p_mg_1_3, 5),
        "prob_multigol_1_4": round(p_mg_1_4, 5),
        "prob_multigol_1_5": round(p_mg_1_5, 5),
        "prob_multigol_2_3": round(p_mg_2_3, 5),
        "prob_multigol_2_4": round(p_mg_2_4, 5),
        "prob_multigol_2_5": round(p_mg_2_5, 5),
        "prob_combo_1x_u35": round(p_combo_1x_u35, 5),
        "prob_combo_x2_u35": round(p_combo_x2_u35, 5),
        "prob_combo_1x_o15": round(p_combo_1x_o15, 5),
        "prob_combo_x2_o15": round(p_combo_x2_o15, 5),
        "prob_combo_1_o15": round(p_combo_1_o15, 5),
        "prob_combo_2_o15": round(p_combo_2_o15, 5),
        "prob_home_mg_1_2": round(p_home_mg_1_2, 5),
        "prob_home_mg_1_3": round(p_home_mg_1_3, 5),
        "prob_home_mg_2_3": round(p_home_mg_2_3, 5),
        "prob_away_mg_1_2": round(p_away_mg_1_2, 5),
        "prob_away_mg_1_3": round(p_away_mg_1_3, 5),
        "prob_away_mg_0_1": round(p_away_mg_0_1, 5),
        "prob_sum_goals_0_1": round(p_sum_0_1, 5),
        "prob_sum_goals_2_3": round(p_sum_2_3, 5),
        "prob_sum_goals_4_plus": round(p_sum_4_plus, 5),
    }


@dataclass
class DixonColesPrediction:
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


@dataclass
class DixonColesModel:
    half_life_days: float = 180.0
    attack_half_life_days: float | None = None
    defense_half_life_days: float | None = None
    xg_blend_weight: float = 0.65
    l2_reg: float = 0.05
    max_goals: int = 8

    attack: dict[str, float] = field(default_factory=dict)
    defense: dict[str, float] = field(default_factory=dict)
    current_season_games: dict[str, int] = field(default_factory=dict)
    home_adv: float = 0.25
    rho: float = -0.08
    avg_goal_rate: float = 1.30
    avg_home_rate: float = 1.45
    avg_away_rate: float = 1.15
    _ha_residual: float = 0.0

    def fit(self, matches: list[dict[str, Any]], as_of_date: str | None = None) -> "DixonColesModel":
        finished = [
            m for m in matches
            if m.get("home_goals") is not None and m.get("away_goals") is not None
        ]
        if len(finished) < 20:
            return self

        ref_dt = _parse_date(as_of_date) if as_of_date else max(_parse_date(m["match_date"]) for m in finished)
        # Keep recent 540 days (~1.5 seasons) when plenty of matches exist to keep scipy fit fast
        recent_finished = [
            m for m in finished
            if (ref_dt - _parse_date(m["match_date"])).days <= 540
        ]
        if len(recent_finished) >= 200:
            finished = recent_finished
        att_hl = max(1.0, self.attack_half_life_days or self.half_life_days)
        def_hl = max(1.0, self.defense_half_life_days or self.half_life_days)
        att_decay = math.log(2.0) / att_hl
        def_decay = math.log(2.0) / def_hl

        teams = sorted({m["home_team"] for m in finished} | {m["away_team"] for m in finished})
        idx = {t: i for i, t in enumerate(teams)}
        n_teams = len(teams)

        seasons = [str(m["season"]) for m in finished if m.get("season")]
        if seasons:
            latest_season = max(seasons)
            season_counts = {t: 0 for t in teams}
            for m in finished:
                if str(m.get("season") or "") == latest_season:
                    season_counts[m["home_team"]] = season_counts.get(m["home_team"], 0) + 1
                    season_counts[m["away_team"]] = season_counts.get(m["away_team"], 0) + 1
            self.current_season_games = season_counts
        else:
            self.current_season_games = {}

        # Mean-preserving xG safeguard against corrupted/inflated legacy proxy-xG rows
        xg_scale = 1.0
        xg_sum_tot = 0.0
        real_sum_tot = 0.0
        xg_pair_count = 0
        for m in finished:
            if m.get("home_xg") is not None and m.get("away_xg") is not None:
                xg_sum_tot += float(m["home_xg"]) + float(m["away_xg"])
                real_sum_tot += int(m["home_goals"]) + int(m["away_goals"])
                xg_pair_count += 1
        if xg_pair_count >= 10 and xg_sum_tot > 1e-6 and real_sum_tot > 0.0:
            mean_xg = xg_sum_tot / xg_pair_count
            mean_real = real_sum_tot / xg_pair_count
            if abs(mean_xg / mean_real - 1.0) > 0.05:
                xg_scale = max(0.4, min(2.0, mean_real / mean_xg))

        # Precompute effective goals (blending real goals with xG / Proxy-xG) and asymmetric time weights
        prepared: list[tuple[int, int, float, float, int, int, float, float, float]] = []
        total_w = 0.0
        total_g_h = 0.0
        total_g_a = 0.0
        tw_att = [0.0] * n_teams
        tw_def = [0.0] * n_teams
        for m in finished:
            dt = _parse_date(m["match_date"])
            days_ago = max(0.0, (ref_dt - dt).days)
            w_att = math.exp(-att_decay * days_ago)
            w_def = math.exp(-def_decay * days_ago)
            w_mid = 0.5 * (w_att + w_def)
            hg_real = int(m["home_goals"])
            ag_real = int(m["away_goals"])
            if m.get("home_xg") is not None and m.get("away_xg") is not None:
                alpha = self.xg_blend_weight
                h_xg_c = float(m["home_xg"]) * xg_scale
                a_xg_c = float(m["away_xg"]) * xg_scale
                hg_eff = (1.0 - alpha) * hg_real + alpha * h_xg_c
                ag_eff = (1.0 - alpha) * ag_real + alpha * a_xg_c
            else:
                hg_eff = float(hg_real)
                ag_eff = float(ag_real)

            hi = idx[m["home_team"]]
            ai = idx[m["away_team"]]
            prepared.append(
                (hi, ai, hg_eff, ag_eff, hg_real, ag_real, w_att, w_def, w_mid)
            )
            total_w += w_mid
            total_g_h += w_mid * hg_eff
            total_g_a += w_mid * ag_eff
            tw_att[hi] += w_att
            tw_att[ai] += w_att
            tw_def[hi] += w_def
            tw_def[ai] += w_def

        self.avg_home_rate = max(0.4, total_g_h / max(1e-6, total_w))
        self.avg_away_rate = max(0.35, total_g_a / max(1e-6, total_w))
        self.avg_goal_rate = max(0.5, 0.5 * (self.avg_home_rate + self.avg_away_rate))
        base_log_h = math.log(self.avg_home_rate)
        base_log_a = math.log(self.avg_away_rate)

        try:
            import numpy as np  # type: ignore
            from scipy.optimize import minimize  # type: ignore

            x0 = np.zeros(2 * n_teams + 2, dtype=float)
            x0[-2] = 0.0  # residual home_adv around (base_log_h - base_log_a)
            x0[-1] = -0.07  # rho
            l2_att = self.l2_reg
            l2_def = self.l2_reg * (att_hl / max(1.0, def_hl))

            def nll(params: Any) -> float:
                att = params[:n_teams]
                dfn = params[n_teams : 2 * n_teams]
                ha_res = params[-2]
                rho_val = params[-1]
                # Mean-center both attack and defense to remove identifiability shift
                att_c = att - np.mean(att)
                dfn_c = dfn - np.mean(dfn)
                loss = 0.0
                for hi, ai, hg_e, ag_e, hg_r, ag_r, _, _, w_mid in prepared:
                    lam = math.exp(max(-3.0, min(3.0, base_log_h + att_c[hi] + dfn_c[ai] + 0.5 * ha_res)))
                    mu = math.exp(max(-3.0, min(3.0, base_log_a + att_c[ai] + dfn_c[hi] - 0.5 * ha_res)))
                    tau_val = _tau(hg_r, ag_r, lam, mu, rho_val)
                    ll = (
                        hg_e * math.log(lam) - lam
                        + ag_e * math.log(mu) - mu
                        + math.log(tau_val)
                    )
                    loss -= w_mid * ll
                reg = l2_att * float(np.sum(att_c ** 2)) + l2_def * float(np.sum(dfn_c ** 2))
                return loss + reg

            bounds = [(-1.8, 1.8)] * (2 * n_teams) + [(-0.4, 0.4), (-0.25, 0.25)]
            res = minimize(nll, x0, method="L-BFGS-B", bounds=bounds, options={"maxiter": 120})
            att_final = res.x[:n_teams] - float(np.mean(res.x[:n_teams]))
            dfn_final = res.x[n_teams : 2 * n_teams] - float(np.mean(res.x[n_teams : 2 * n_teams]))
            ha_res_final = float(res.x[-2])
            self._ha_residual = ha_res_final
            self.home_adv = round((base_log_h - base_log_a) + ha_res_final, 4)
            self.rho = float(res.x[-1])
            self.attack = {t: float(att_final[i]) for i, t in enumerate(teams)}
            self.defense = {t: float(dfn_final[i]) for i, t in enumerate(teams)}
        except ImportError:
            # Zero-dependency normalized per-team IRLS / coordinate gradient updates
            att = [0.0] * n_teams
            dfn = [0.0] * n_teams

            for _ in range(35):
                g_att = [0.0] * n_teams
                g_dfn = [0.0] * n_teams
                for hi, ai, hg_e, ag_e, _, _, w_att, w_def, _ in prepared:
                    lam = math.exp(max(-2.5, min(2.5, base_log_h + att[hi] + dfn[ai])))
                    mu = math.exp(max(-2.5, min(2.5, base_log_a + att[ai] + dfn[hi])))
                    err_h = hg_e - lam
                    err_a = ag_e - mu
                    g_att[hi] += w_att * err_h
                    g_dfn[ai] += w_def * err_h
                    g_att[ai] += w_att * err_a
                    g_dfn[hi] += w_def * err_a

                for i in range(n_teams):
                    att[i] = max(-1.5, min(1.5, att[i] + 0.35 * (g_att[i] - self.l2_reg * att[i]) / max(3.0, tw_att[i])))
                    dfn[i] = max(-1.5, min(1.5, dfn[i] + 0.35 * (g_dfn[i] - self.l2_reg * dfn[i]) / max(3.0, tw_def[i])))
                mean_att = sum(att) / n_teams
                mean_dfn = sum(dfn) / n_teams
                att = [a - mean_att for a in att]
                dfn = [d - mean_dfn for d in dfn]

            self._ha_residual = 0.0
            self.home_adv = round(base_log_h - base_log_a, 4)
            self.rho = -0.07
            self.attack = {t: att[i] for i, t in enumerate(teams)}
            self.defense = {t: dfn[i] for i, t in enumerate(teams)}

        return self

    def predict(
        self,
        home_team: str,
        away_team: str,
        match_date: str | None = None,
    ) -> DixonColesPrediction:
        base_log_h = math.log(max(0.4, self.avg_home_rate))
        base_log_a = math.log(max(0.35, self.avg_away_rate))
        ha_res = float(getattr(self, "_ha_residual", 0.0))
        att_h = self.attack.get(home_team, 0.0)
        def_h = self.defense.get(home_team, 0.0)
        att_a = self.attack.get(away_team, 0.0)
        def_a = self.defense.get(away_team, 0.0)

        # Early-season regime: shrink ratings for teams with < 6 games in current season
        if self.current_season_games:
            g_h = self.current_season_games.get(home_team, 0)
            if g_h < 6:
                f_h = min(1.0, (g_h + 2.0) / 8.0)
                att_h *= f_h
                def_h *= f_h
            g_a = self.current_season_games.get(away_team, 0)
            if g_a < 6:
                f_a = min(1.0, (g_a + 2.0) / 8.0)
                att_a *= f_a
                def_a *= f_a

        # End-season regime (April-May): slight low-score draw boost via rho
        eff_rho = self.rho
        if match_date and len(match_date) >= 7:
            try:
                month = int(match_date[5:7])
                if month in (4, 5):
                    eff_rho = max(-0.18, self.rho - 0.025)
            except ValueError:
                pass

        lam = math.exp(max(-2.5, min(2.5, base_log_h + att_h + def_a + 0.5 * ha_res)))
        mu = math.exp(max(-2.5, min(2.5, base_log_a + att_a + def_h - 0.5 * ha_res)))
        grid = compute_bivariate_markets(lam, mu, rho=eff_rho, max_goals=self.max_goals)

        return DixonColesPrediction(
            expected_home_goals=round(lam, 4),
            expected_away_goals=round(mu, 4),
            prob_home=grid["prob_home"],
            prob_draw=grid["prob_draw"],
            prob_away=grid["prob_away"],
            prob_1x=grid["prob_1x"],
            prob_x2=grid["prob_x2"],
            prob_12=grid["prob_12"],
            prob_over15=grid["prob_over15"],
            prob_over25=grid["prob_over25"],
            prob_under25=grid["prob_under25"],
            prob_under35=grid["prob_under35"],
            prob_btts_yes=grid["prob_btts_yes"],
            prob_btts_no=grid["prob_btts_no"],
            prob_dnb_home=grid["prob_dnb_home"],
            prob_dnb_away=grid["prob_dnb_away"],
            prob_ah_home_m025=grid["prob_ah_home_m025"],
            prob_ah_away_p05=grid["prob_ah_away_p05"],
            prob_multigol_1_3=grid["prob_multigol_1_3"],
            prob_multigol_2_4=grid["prob_multigol_2_4"],
            prob_combo_1x_u35=grid["prob_combo_1x_u35"],
            prob_combo_1_o15=grid["prob_combo_1_o15"],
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
