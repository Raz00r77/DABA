"""Portfolio Engine: Value Filter, Singole +EV, Raddoppio Analitico, and Schedina Smart."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from betting_agent.config import StrategyConfig
from betting_agent.models.devig import compute_ev, devig, min_acceptable_odds
from betting_agent.models.dixon_coles import compute_bivariate_markets
from betting_agent.models.predictor import MatchPrediction
from betting_agent.strategy.kelly import fractional_kelly_stake


@dataclass
class BetCandidate:
    match_id: int
    league_code: str
    match_date: str
    home_team: str
    away_team: str
    market: str
    selection: str
    odds: float
    model_prob: float
    ev: float
    min_odds: float
    expected_home_goals: float
    expected_away_goals: float
    uncertainty: float = 0.0
    kickoff_time: str = ""
    sharp_fair_odds: float | None = None
    sharp_edge_pct: float | None = None
    market_vig_pct: float | None = None


@dataclass
class PortfolioPick:
    pick_type: str  # SINGLE | RADDOPPIO | SCHEDINA
    legs: list[BetCandidate]
    total_odds: float
    min_acceptable_odds: float
    model_prob: float
    expected_value: float
    stake_units: float
    risk_flag: str = "OK"
    rationale: str = ""


def extract_candidates(
    match_row: dict[str, Any],
    pred: MatchPrediction,
    ev_buffer: float = 0.02,
) -> list[BetCandidate]:
    """Extract all priced market candidates for a single match."""
    candidates: list[BetCandidate] = []
    market_odds = [
        ("1X2", "HOME", match_row.get("odds_home")),
        ("1X2", "DRAW", match_row.get("odds_draw")),
        ("1X2", "AWAY", match_row.get("odds_away")),
        ("TOTALS", "OVER_2.5", match_row.get("odds_over25")),
        ("TOTALS", "UNDER_2.5", match_row.get("odds_under25")),
    ]
    # Derive Double Chance proxy odds with realistic ADM payout (0.93) if 1X2 odds exist
    oh, od, oa = match_row.get("odds_home"), match_row.get("odds_draw"), match_row.get("odds_away")
    if oh and od and oh > 1.0 and od > 1.0:
        dc_1x = round(1.0 / (1.0 / float(oh) + 1.0 / float(od)) * 0.93, 2)
        if dc_1x > 1.05:
            market_odds.append(("DOUBLE_CHANCE", "1X", dc_1x))
    if od and oa and od > 1.0 and oa > 1.0:
        dc_x2 = round(1.0 / (1.0 / float(od) + 1.0 / float(oa)) * 0.93, 2)
        if dc_x2 > 1.05:
            market_odds.append(("DOUBLE_CHANCE", "X2", dc_x2))
    if oh and oa and oh > 1.0 and oa > 1.0:
        dc_12 = round(1.0 / (1.0 / float(oh) + 1.0 / float(oa)) * 0.93, 2)
        if dc_12 > 1.05:
            market_odds.append(("DOUBLE_CHANCE", "12", dc_12))
    # Derive Draw No Bet proxy odds with realistic ADM payout (0.93) when 1X2 odds exist
    if oh and od and float(oh) > 1.0 and float(od) > 1.05:
        dnb_h = round(float(oh) * (1.0 - 1.0 / float(od)) * 0.93, 2)
        if dnb_h > 1.15:
            market_odds.append(("DNB", "HOME", dnb_h))
    if oa and od and float(oa) > 1.0 and float(od) > 1.05:
        dnb_a = round(float(oa) * (1.0 - 1.0 / float(od)) * 0.93, 2)
        if dnb_a > 1.15:
            market_odds.append(("DNB", "AWAY", dnb_a))

    # Derive bivariate Dixon-Coles market-anchored odds (zero leakage from model) for Totals, BTTS, Multigol & Combo
    oo25, ou25 = match_row.get("odds_over25"), match_row.get("odds_under25")
    if oo25 and ou25 and float(oo25) > 1.05 and float(ou25) > 1.05:
        inv_o = 1.0 / float(oo25)
        inv_u = 1.0 / float(ou25)
        p_mkt_o25 = max(0.05, min(0.95, inv_o / (inv_o + inv_u)))

        h_share = 0.54
        if oh and od and oa and float(oh) > 1.0 and float(od) > 1.0 and float(oa) > 1.0:
            ih, id_, ia = 1.0 / float(oh), 1.0 / float(od), 1.0 / float(oa)
            sum_1x2 = ih + id_ + ia
            if sum_1x2 > 0:
                h_share = max(0.24, min(0.76, (ih + 0.5 * id_) / sum_1x2))

        lo, hi = 0.6, 6.0
        for _ in range(18):
            mid = 0.5 * (lo + hi)
            g_mid = compute_bivariate_markets(mid * h_share, mid * (1.0 - h_share), rho=-0.06, max_goals=8)
            if g_mid["prob_over25"] < p_mkt_o25:
                lo = mid
            else:
                hi = mid
        tot_lam = 0.5 * (lo + hi)
        mkt_grid = compute_bivariate_markets(
            tot_lam * h_share,
            tot_lam * (1.0 - h_share),
            rho=-0.06,
            max_goals=8,
        )

        derived_specs = [
            ("TOTALS", "OVER_1.5", mkt_grid["prob_over15"]),
            ("TOTALS", "UNDER_1.5", mkt_grid["prob_under15"]),
            ("TOTALS", "OVER_3.5", mkt_grid["prob_over35"]),
            ("TOTALS", "UNDER_3.5", mkt_grid["prob_under35"]),
            ("BTTS", "YES", mkt_grid["prob_btts_yes"]),
            ("BTTS", "NO", mkt_grid["prob_btts_no"]),
            ("MULTIGOL", "1_3", mkt_grid["prob_multigol_1_3"]),
            ("MULTIGOL", "1_4", mkt_grid["prob_multigol_1_4"]),
            ("MULTIGOL", "1_5", mkt_grid["prob_multigol_1_5"]),
            ("MULTIGOL", "2_3", mkt_grid["prob_multigol_2_3"]),
            ("MULTIGOL", "2_4", mkt_grid["prob_multigol_2_4"]),
            ("MULTIGOL", "2_5", mkt_grid["prob_multigol_2_5"]),
            ("COMBO", "1X_U3.5", mkt_grid["prob_combo_1x_u35"]),
            ("COMBO", "X2_U3.5", mkt_grid["prob_combo_x2_u35"]),
            ("COMBO", "1X_O1.5", mkt_grid["prob_combo_1x_o15"]),
            ("COMBO", "X2_O1.5", mkt_grid["prob_combo_x2_o15"]),
            ("COMBO", "1_O1.5", mkt_grid["prob_combo_1_o15"]),
            ("COMBO", "2_O1.5", mkt_grid["prob_combo_2_o15"]),
        ]
        for d_mkt, d_sel, p_mkt in derived_specs:
            p_c = max(0.05, min(0.95, float(p_mkt)))
            # Realistic Italian ADM payout for secondary/derived markets (9%-10% margin)
            vig = 0.90 if (p_c >= 0.72 or p_c < 0.40) else 0.91
            proxy_odds = round((1.0 / p_c) * vig, 2)
            if 1.10 <= proxy_odds <= 5.50:
                market_odds.append((d_mkt, d_sel, proxy_odds))

    # Compute market vig (overround %) and Pinnacle sharp fair probabilities (Shin devig)
    vig_1x2: float | None = None
    if oh and od and oa and float(oh) > 1.0 and float(od) > 1.0 and float(oa) > 1.0:
        vig_1x2 = round(((1.0 / float(oh)) + (1.0 / float(od)) + (1.0 / float(oa)) - 1.0) * 100.0, 2)
    vig_ou25: float | None = None
    if oo25 and ou25 and float(oo25) > 1.0 and float(ou25) > 1.0:
        vig_ou25 = round(((1.0 / float(oo25)) + (1.0 / float(ou25)) - 1.0) * 100.0, 2)

    sharp_1x2: tuple[float, float, float] | None = None
    sh, sd, sa = match_row.get("sharp_home"), match_row.get("sharp_draw"), match_row.get("sharp_away")
    if sh and sd and sa and float(sh) > 1.0 and float(sd) > 1.0 and float(sa) > 1.0:
        fair_s = devig([float(sh), float(sd), float(sa)], method="shin")
        sharp_1x2 = (fair_s[0], fair_s[1], fair_s[2])

    for market, sel, odds_val in market_odds:
        if not odds_val or float(odds_val) <= 1.05:
            continue
        odds_f = float(odds_val)
        p_mod = pred.get_market_prob(market, sel)
        if p_mod <= 0.0:
            continue
        ev = compute_ev(p_mod, odds_f)

        # Top-down sharp fair odds & edge vs Pinnacle
        sharp_fair_odds: float | None = None
        sharp_edge_pct: float | None = None
        if sharp_1x2 is not None:
            p_sharp = 0.0
            if market == "1X2":
                p_sharp = {"HOME": sharp_1x2[0], "DRAW": sharp_1x2[1], "AWAY": sharp_1x2[2]}.get(sel, 0.0)
            elif market == "DOUBLE_CHANCE":
                p_sharp = {
                    "1X": sharp_1x2[0] + sharp_1x2[1],
                    "X2": sharp_1x2[1] + sharp_1x2[2],
                    "12": sharp_1x2[0] + sharp_1x2[2],
                }.get(sel, 0.0)
            elif market == "DNB" and (sharp_1x2[0] + sharp_1x2[2]) > 0:
                nd = sharp_1x2[0] + sharp_1x2[2]
                p_sharp = {"HOME": sharp_1x2[0] / nd, "AWAY": sharp_1x2[2] / nd}.get(sel, 0.0)
            if p_sharp > 0.02:
                sharp_fair_odds = round(1.0 / p_sharp, 2)
                sharp_edge_pct = round(compute_ev(p_sharp, odds_f) * 100.0, 2)

        # Market overround (vig %)
        mkt_vig: float | None = None
        if market == "1X2":
            mkt_vig = vig_1x2
        elif market == "TOTALS" and sel in ("OVER_2.5", "UNDER_2.5"):
            mkt_vig = vig_ou25
        elif market in ("DOUBLE_CHANCE", "DNB"):
            mkt_vig = 7.0
        elif market in ("TOTALS", "BTTS", "MULTIGOL", "COMBO"):
            mkt_vig = 9.5

        candidates.append(
            BetCandidate(
                match_id=int(match_row["id"]),
                league_code=str(match_row["league_code"]),
                match_date=str(match_row["match_date"]),
                home_team=str(match_row["home_team"]),
                away_team=str(match_row["away_team"]),
                market=market,
                selection=sel,
                odds=round(odds_f, 2),
                model_prob=round(p_mod, 4),
                ev=round(ev, 4),
                min_odds=min_acceptable_odds(p_mod, ev_buffer=ev_buffer),
                expected_home_goals=pred.expected_home_goals,
                expected_away_goals=pred.expected_away_goals,
                uncertainty=pred.uncertainty,
                sharp_fair_odds=sharp_fair_odds,
                sharp_edge_pct=sharp_edge_pct,
                market_vig_pct=mkt_vig,
            )
        )
    return candidates


def _match_identity(c: BetCandidate) -> tuple[str, str, str, str]:
    return (
        c.league_code.upper(),
        c.match_date[:10],
        c.home_team.strip().lower(),
        c.away_team.strip().lower(),
    )


def build_portfolio(
    all_candidates: list[BetCandidate],
    cfg: StrategyConfig,
    bankroll_units: float = 100.0,
    meta_allocator: Any | None = None,
) -> list[PortfolioPick]:
    """Select uncorrelated Singles (+EV), Raddoppio, and Schedina Smart respecting exposure caps."""
    picks: list[PortfolioPick] = []
    max_exposure_units = bankroll_units * cfg.portfolio.max_daily_exposure_pct
    used_exposure = 0.0
    used_match_ids_singles: set[tuple[str, str, str, str]] = set()

    # 1. Singles (+EV) sorted by EV descending
    vf = cfg.value_filter

    def _effective_ev_threshold(c: BetCandidate) -> float:
        ovr = cfg.league_overrides.get(c.league_code, {})
        base_ev = float(ovr.get("min_ev_single", vf.min_ev_single))
        if meta_allocator is not None:
            adj = meta_allocator.get_adjustment(c.league_code, c.market)
            base_ev += adj.ev_delta
        return base_ev

    def _passes_single_filters(c: BetCandidate) -> bool:
        ovr = cfg.league_overrides.get(c.league_code, {})
        max_ev_lg = float(ovr.get("max_ev_single", vf.max_ev_single))
        max_odds_lg = float(ovr.get("max_odds_single", vf.max_odds_single))
        min_prob_lg = float(ovr.get("min_model_prob_single", vf.min_model_prob_single))
        return (
            _effective_ev_threshold(c) <= c.ev <= max_ev_lg
            and vf.min_odds_single <= c.odds <= max_odds_lg
            and c.model_prob >= min_prob_lg
        )

    single_pool = [c for c in all_candidates if _passes_single_filters(c)]
    single_pool.sort(key=lambda c: c.ev, reverse=True)

    for c in single_pool:
        if len(picks) >= cfg.portfolio.max_singles_per_day:
            break
        m_key = _match_identity(c)
        if m_key in used_match_ids_singles:
            continue
        stake_mult = 1.0
        if meta_allocator is not None:
            stake_mult = meta_allocator.get_adjustment(c.league_code, c.market).stake_multiplier
        stake_frac = fractional_kelly_stake(
            model_prob=c.model_prob,
            decimal_odds=c.odds,
            kelly_fraction=cfg.portfolio.kelly_fraction,
            max_stake_pct=cfg.portfolio.max_stake_single_pct,
            min_stake_pct=cfg.portfolio.min_stake_single_pct,
            uncertainty=c.uncertainty,
            uncertainty_penalty_z=cfg.model.uncertainty_penalty_z,
        )
        stake_frac = min(cfg.portfolio.max_stake_single_pct * 1.15, stake_frac * stake_mult)
        stake_units = round(bankroll_units * stake_frac, 2)
        if stake_units <= 0.0:
            continue
        if used_exposure + stake_units > max_exposure_units:
            continue

        used_match_ids_singles.add(m_key)
        used_exposure += stake_units
        picks.append(
            PortfolioPick(
                pick_type="SINGLE",
                legs=[c],
                total_odds=c.odds,
                min_acceptable_odds=c.min_odds,
                model_prob=c.model_prob,
                expected_value=c.ev,
                stake_units=stake_units,
            )
        )

    # Helper to pick best leg per distinct logical match (reject anomalous EV > max_ev_single)
    best_per_match: dict[tuple[str, str, str, str], BetCandidate] = {}
    for c in all_candidates:
        if c.ev > vf.max_ev_single:
            continue
        m_key = _match_identity(c)
        prev = best_per_match.get(m_key)
        if prev is None or c.ev > prev.ev:
            best_per_match[m_key] = c

    # 2. Raddoppio Analitico (2 high-prob independent legs)
    if cfg.raddoppio.enabled:
        rad_pool = [
            c for c in best_per_match.values()
            if c.model_prob >= cfg.raddoppio.min_leg_prob and c.ev >= cfg.raddoppio.min_leg_ev
        ]
        rad_pool.sort(key=lambda c: (c.ev + 0.3 * c.model_prob), reverse=True)
        chosen: list[BetCandidate] = []
        for c in rad_pool:
            if len(chosen) < cfg.raddoppio.legs:
                chosen.append(c)
        if len(chosen) == cfg.raddoppio.legs:
            tot_odds = round(chosen[0].odds * chosen[1].odds, 2)
            tot_prob = round(chosen[0].model_prob * chosen[1].model_prob, 4)
            tot_ev = round(compute_ev(tot_prob, tot_odds), 4)
            stake_units = round(bankroll_units * cfg.raddoppio.fixed_stake_pct, 2)
            if (
                cfg.raddoppio.target_odds_min <= tot_odds <= cfg.raddoppio.target_odds_max
                and tot_ev >= 0.0
                and used_exposure + stake_units <= max_exposure_units
            ):
                used_exposure += stake_units
                picks.append(
                    PortfolioPick(
                        pick_type="RADDOPPIO",
                        legs=chosen,
                        total_odds=tot_odds,
                        min_acceptable_odds=min_acceptable_odds(tot_prob, ev_buffer=0.01),
                        model_prob=tot_prob,
                        expected_value=tot_ev,
                        stake_units=stake_units,
                    )
                )

    # 3. Schedina Smart (3-5 low-variance uncorrelated legs)
    if cfg.schedina_smart.enabled:
        sch_pool = [
            c for c in best_per_match.values()
            if c.model_prob >= cfg.schedina_smart.min_leg_prob and c.ev >= cfg.schedina_smart.min_leg_ev
        ]
        sch_pool.sort(key=lambda c: c.ev, reverse=True)
        legs: list[BetCandidate] = []
        tot_odds = 1.0
        tot_prob = 1.0
        for c in sch_pool:
            if len(legs) >= cfg.schedina_smart.max_legs:
                break
            if tot_odds * c.odds > cfg.schedina_smart.target_odds_max and len(legs) >= cfg.schedina_smart.min_legs:
                break
            legs.append(c)
            tot_odds *= c.odds
            tot_prob *= c.model_prob

        tot_odds = round(tot_odds, 2)
        tot_prob = round(tot_prob, 4)
        tot_ev = round(compute_ev(tot_prob, tot_odds), 4)
        stake_units = round(bankroll_units * cfg.schedina_smart.fixed_stake_pct, 2)
        if (
            len(legs) >= cfg.schedina_smart.min_legs
            and cfg.schedina_smart.target_odds_min <= tot_odds <= cfg.schedina_smart.target_odds_max
            and used_exposure + stake_units <= max_exposure_units
        ):
            picks.append(
                PortfolioPick(
                    pick_type="SCHEDINA",
                    legs=legs,
                    total_odds=tot_odds,
                    min_acceptable_odds=min_acceptable_odds(tot_prob, ev_buffer=0.0),
                    model_prob=tot_prob,
                    expected_value=tot_ev,
                    stake_units=stake_units,
                )
            )

    return picks
