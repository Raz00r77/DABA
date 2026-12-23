"""Strict chronological Walk-Forward Backtest Simulator (zero look-ahead bias)."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from betting_agent.models.devig import compute_clv_pct, compute_ev, devig
from betting_agent.models.predictor import MatchPredictor, apply_market_shrinkage
from betting_agent.models.residual_ml import ResidualAlphaModel
from betting_agent.strategy.kelly import fractional_kelly_stake


@dataclass
class BacktestResult:
    league_code: str
    total_matches_evaluated: int
    total_bets: int
    wins: int
    losses: int
    win_rate_pct: float
    total_staked_units: float
    total_pnl_units: float
    yield_pct: float
    brier_score_1x2: float
    log_loss_1x2: float
    avg_clv_pct: float
    max_drawdown_pct: float
    final_bankroll_units: float
    log_loss_ou25: float = 0.0
    equity_curve: list[float] = field(default_factory=list)


def run_walk_forward_backtest(
    matches: list[dict[str, Any]],
    league_code: str = "ALL",
    warmup_matches: int = 120,
    retrain_every: int = 20,
    min_ev: float = 0.04,
    max_ev: float | None = None,
    min_odds: float = 1.45,
    max_odds: float = 4.50,
    min_model_prob: float = 0.25,
    kelly_fraction: float = 0.25,
    max_stake_pct: float = 0.03,
    initial_bankroll: float = 100.0,
    half_life_days: float = 180.0,
    xg_blend_weight: float = 0.65,
    attack_half_life_days: float | None = None,
    defense_half_life_days: float | None = None,
    enable_temperature_calibration: bool = False,
    market_shrinkage_weight: float = 0.0,
    uncertainty_penalty_z: float = 0.0,
    enable_residual_ml: bool = False,
    enable_graph_tensor: bool = False,
    graph_tensor_weights: tuple[float, float, float] = (0.45, 0.35, 0.20),
    graph_tensor_max_shift: float = 0.10,
) -> BacktestResult:
    """Simulate chronological walk-forward prediction & +EV betting."""
    ordered = sorted(
        [
            m for m in matches
            if m.get("home_goals") is not None
            and m.get("away_goals") is not None
            and (league_code == "ALL" or m.get("league_code") == league_code)
        ],
        key=lambda x: (x["match_date"], x.get("id", 0)),
    )

    if len(ordered) <= warmup_matches:
        return BacktestResult(
            league_code=league_code,
            total_matches_evaluated=0,
            total_bets=0,
            wins=0,
            losses=0,
            win_rate_pct=0.0,
            total_staked_units=0.0,
            total_pnl_units=0.0,
            yield_pct=0.0,
            brier_score_1x2=0.0,
            log_loss_1x2=0.0,
            avg_clv_pct=0.0,
            max_drawdown_pct=0.0,
            final_bankroll_units=initial_bankroll,
            equity_curve=[initial_bankroll],
        )

    predictor = MatchPredictor(
        half_life_days=half_life_days,
        attack_half_life_days=attack_half_life_days,
        defense_half_life_days=defense_half_life_days,
        xg_blend_weight=xg_blend_weight,
        enable_temperature_calibration=enable_temperature_calibration,
        enable_graph_tensor=enable_graph_tensor,
        graph_tensor_weights=graph_tensor_weights,
        graph_tensor_max_shift=graph_tensor_max_shift,
    )
    predictor.fit(ordered[:warmup_matches], as_of_date=ordered[warmup_matches]["match_date"])

    residual_model: ResidualAlphaModel | None = None
    if enable_residual_ml:
        residual_model = ResidualAlphaModel(min_training_matches=min(100, warmup_matches)).fit(
            ordered[:warmup_matches]
        )

    bankroll = initial_bankroll
    peak_bankroll = initial_bankroll
    max_dd_pct = 0.0
    equity_curve = [round(bankroll, 2)]

    total_bets = 0
    wins = 0
    losses = 0
    total_staked = 0.0
    total_pnl = 0.0
    clv_list: list[float] = []

    brier_sum = 0.0
    logloss_sum = 0.0
    ou_logloss_sum = 0.0
    evaluated = 0

    for i in range(warmup_matches, len(ordered)):
        if (i - warmup_matches) > 0 and (i - warmup_matches) % retrain_every == 0:
            predictor.fit(ordered[:i], as_of_date=ordered[i]["match_date"])
            if residual_model is not None:
                residual_model.fit(ordered[:i])

        m = ordered[i]
        hg = int(m["home_goals"])
        ag = int(m["away_goals"])
        pred = predictor.predict(
            m["home_team"],
            m["away_team"],
            match_league_code=str(m.get("league_code", "")),
            match_date=str(m["match_date"]),
        )
        if residual_model is not None and residual_model.is_fitted:
            pred = residual_model.adjust_prediction(pred, m, ordered[:i])
        if market_shrinkage_weight > 0.0:
            pred = apply_market_shrinkage(pred, m, market_weight=market_shrinkage_weight)

        # Calibration metrics on 1X2
        y_h = 1.0 if hg > ag else 0.0
        y_d = 1.0 if hg == ag else 0.0
        y_a = 1.0 if hg < ag else 0.0
        brier_sum += ((pred.prob_home - y_h) ** 2 + (pred.prob_draw - y_d) ** 2 + (pred.prob_away - y_a) ** 2) / 3.0
        eps = 1e-6
        p_actual = max(eps, pred.prob_home if hg > ag else (pred.prob_draw if hg == ag else pred.prob_away))
        logloss_sum += -math.log(p_actual)
        p_o25 = max(eps, min(1.0 - eps, pred.prob_over25))
        ou_logloss_sum += -(math.log(p_o25) if (hg + ag) > 2 else math.log(1.0 - p_o25))
        evaluated += 1

        # Evaluate 1X2 value bets if odds exist
        oh, od, oa = m.get("odds_home"), m.get("odds_draw"), m.get("odds_away")
        if not (oh and od and oa and oh > 1.0 and od > 1.0 and oa > 1.0):
            continue

        # Sharp closing odds for CLV (fallback to regular devigged odds)
        sh = m.get("sharp_home") or oh
        sd = m.get("sharp_draw") or od
        sa = m.get("sharp_away") or oa
        fair_close = devig([float(sh), float(sd), float(sa)], method="shin")

        candidates = [
            ("HOME", pred.prob_home, float(oh), fair_close[0], hg > ag),
            ("DRAW", pred.prob_draw, float(od), fair_close[1], hg == ag),
            ("AWAY", pred.prob_away, float(oa), fair_close[2], hg < ag),
        ]

        # Pick best +EV selection on the match (at most 1 bet per match)
        best = max(candidates, key=lambda c: compute_ev(c[1], c[2]))
        sel, p_mod, odds, p_close_fair, is_win = best
        ev = compute_ev(p_mod, odds)

        ev_ok = ev >= min_ev and (max_ev is None or ev <= max_ev)
        if ev_ok and min_odds <= odds <= max_odds and p_mod >= min_model_prob:
            stake_frac = fractional_kelly_stake(
                model_prob=p_mod,
                decimal_odds=odds,
                kelly_fraction=kelly_fraction,
                max_stake_pct=max_stake_pct,
                uncertainty=pred.uncertainty,
                uncertainty_penalty_z=uncertainty_penalty_z,
            )
            stake = round(bankroll * stake_frac, 4)
            if stake <= 0.0:
                continue

            pnl = stake * (odds - 1.0) if is_win else -stake
            bankroll += pnl
            total_bets += 1
            total_staked += stake
            total_pnl += pnl
            if is_win:
                wins += 1
            else:
                losses += 1

            clv_list.append(compute_clv_pct(odds, p_close_fair))
            peak_bankroll = max(peak_bankroll, bankroll)
            dd = ((peak_bankroll - bankroll) / peak_bankroll) * 100.0 if peak_bankroll > 0 else 0.0
            max_dd_pct = max(max_dd_pct, dd)
            equity_curve.append(round(bankroll, 2))

    yield_pct = (total_pnl / total_staked * 100.0) if total_staked > 0 else 0.0
    win_rate = (wins / total_bets * 100.0) if total_bets > 0 else 0.0
    avg_clv = (sum(clv_list) / len(clv_list)) if clv_list else 0.0

    return BacktestResult(
        league_code=league_code,
        total_matches_evaluated=evaluated,
        total_bets=total_bets,
        wins=wins,
        losses=losses,
        win_rate_pct=round(win_rate, 2),
        total_staked_units=round(total_staked, 2),
        total_pnl_units=round(total_pnl, 2),
        yield_pct=round(yield_pct, 2),
        brier_score_1x2=round(brier_sum / max(1, evaluated), 4),
        log_loss_1x2=round(logloss_sum / max(1, evaluated), 4),
        avg_clv_pct=round(avg_clv, 2),
        max_drawdown_pct=round(max_dd_pct, 2),
        final_bankroll_units=round(bankroll, 2),
        log_loss_ou25=round(ou_logloss_sum / max(1, evaluated), 4),
        equity_curve=equity_curve,
    )
