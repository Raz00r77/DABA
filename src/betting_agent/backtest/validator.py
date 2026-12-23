"""Real-Data Walk-Forward A/B/C Validator comparing Market Baseline, v1.9.1, and v2.0.1."""

from __future__ import annotations

import math
from dataclasses import asdict
from datetime import datetime, timezone
from typing import Any

from betting_agent.backtest.simulator import BacktestResult, run_walk_forward_backtest
from betting_agent.config import StrategyConfig, get_leagues_config
from betting_agent.models.devig import devig


def compute_market_baseline(
    matches: list[dict[str, Any]],
    league_code: str = "ALL",
    warmup_matches: int = 150,
) -> dict[str, Any]:
    """Compute Shin-devigged market Log-Loss and Brier Score on the exact walk-forward evaluation slice."""
    ordered = sorted(
        [
            m for m in matches
            if m.get("home_goals") is not None
            and m.get("away_goals") is not None
            and (league_code == "ALL" or m.get("league_code") == league_code)
        ],
        key=lambda x: (str(x["match_date"]), x.get("id", 0)),
    )
    if len(ordered) <= warmup_matches:
        return {"evaluated": 0, "log_loss_1x2": 0.0, "brier_score_1x2": 0.0}

    eval_slice = ordered[warmup_matches:]
    brier_sum = 0.0
    logloss_sum = 0.0
    evaluated = 0
    eps = 1e-6

    for m in eval_slice:
        oh = m.get("sharp_home") or m.get("odds_home")
        od = m.get("sharp_draw") or m.get("odds_draw")
        oa = m.get("sharp_away") or m.get("odds_away")
        if not (oh and od and oa and float(oh) > 1.0 and float(od) > 1.0 and float(oa) > 1.0):
            continue
        probs = devig([float(oh), float(od), float(oa)], method="shin")
        hg, ag = int(m["home_goals"]), int(m["away_goals"])
        y_h = 1.0 if hg > ag else 0.0
        y_d = 1.0 if hg == ag else 0.0
        y_a = 1.0 if hg < ag else 0.0
        brier_sum += ((probs[0] - y_h) ** 2 + (probs[1] - y_d) ** 2 + (probs[2] - y_a) ** 2) / 3.0
        p_actual = max(eps, probs[0] if hg > ag else (probs[1] if hg == ag else probs[2]))
        logloss_sum += -math.log(p_actual)
        evaluated += 1

    if evaluated == 0:
        return {"evaluated": 0, "log_loss_1x2": 0.0, "brier_score_1x2": 0.0}

    return {
        "evaluated": evaluated,
        "log_loss_1x2": round(logloss_sum / evaluated, 4),
        "brier_score_1x2": round(brier_sum / evaluated, 4),
    }


def _bt_metrics(res: BacktestResult) -> dict[str, Any]:
    d = asdict(res)
    d.pop("equity_curve", None)
    return d


def run_real_data_validation(
    matches: list[dict[str, Any]],
    cfg: StrategyConfig,
    league_codes: list[str] | None = None,
    warmup_matches: int = 150,
    retrain_every: int = 25,
    include_shadow: bool = False,
) -> dict[str, Any]:
    """Run chronological Walk-Forward A/B/C comparison per league and aggregate totals."""
    if league_codes is None:
        league_codes = [
            lg.code for lg in get_leagues_config(only_enabled=True)
            if not lg.is_cup
        ]

    per_league: dict[str, dict[str, Any]] = {}
    agg_v1: dict[str, float] = {"eval": 0, "bets": 0, "staked": 0.0, "pnl": 0.0, "ll": 0.0, "ll_ou": 0.0, "brier": 0.0, "clv_w": 0.0}
    agg_v2: dict[str, float] = {"eval": 0, "bets": 0, "staked": 0.0, "pnl": 0.0, "ll": 0.0, "ll_ou": 0.0, "brier": 0.0, "clv_w": 0.0}
    agg_v3: dict[str, float] = {"eval": 0, "bets": 0, "staked": 0.0, "pnl": 0.0, "ll": 0.0, "ll_ou": 0.0, "brier": 0.0, "clv_w": 0.0}
    gt = cfg.graph_tensor
    gt_weights = (gt.graph_weight, gt.vector_weight, gt.tensor_weight)
    agg_mkt: dict[str, float] = {"eval": 0, "ll": 0.0, "brier": 0.0}

    for lg in league_codes:
        lg_matches = [
            m for m in matches
            if m.get("league_code") == lg and m.get("home_goals") is not None and m.get("away_goals") is not None
        ]
        if len(lg_matches) <= warmup_matches + 20:
            continue

        ovr = cfg.league_overrides.get(lg, {})
        half_life = float(ovr.get("half_life_days", cfg.model.dixon_coles_half_life_days))
        att_hl = float(ovr.get("attack_half_life_days", cfg.model.attack_half_life_days))
        def_hl = float(ovr.get("defense_half_life_days", cfg.model.defense_half_life_days))
        xg_w = float(ovr.get("xg_blend_weight", cfg.model.xg_blend_weight))
        min_ev = float(ovr.get("min_ev_single", cfg.value_filter.min_ev_single))
        max_ev_lg = float(ovr.get("max_ev_single", cfg.value_filter.max_ev_single))
        max_odds_lg = float(ovr.get("max_odds_single", cfg.value_filter.max_odds_single))
        min_prob_lg = float(ovr.get("min_model_prob_single", cfg.value_filter.min_model_prob_single))
        shrink_lg = float(ovr.get("market_shrinkage_weight", cfg.model.market_shrinkage_weight))

        mkt_base = compute_market_baseline(lg_matches, league_code=lg, warmup_matches=warmup_matches)
        bt_v1 = run_walk_forward_backtest(
            matches=lg_matches,
            league_code=lg,
            warmup_matches=warmup_matches,
            retrain_every=retrain_every,
            min_ev=min_ev,
            kelly_fraction=cfg.portfolio.kelly_fraction,
            max_stake_pct=cfg.portfolio.max_stake_single_pct,
            half_life_days=half_life,
            xg_blend_weight=xg_w,
            enable_temperature_calibration=False,
            market_shrinkage_weight=0.0,
            uncertainty_penalty_z=0.0,
            enable_residual_ml=False,
        )
        bt_v2 = run_walk_forward_backtest(
            matches=lg_matches,
            league_code=lg,
            warmup_matches=warmup_matches,
            retrain_every=retrain_every,
            min_ev=min_ev,
            max_ev=max_ev_lg,
            min_odds=cfg.value_filter.min_odds_single,
            max_odds=max_odds_lg,
            min_model_prob=min_prob_lg,
            kelly_fraction=cfg.portfolio.kelly_fraction,
            max_stake_pct=cfg.portfolio.max_stake_single_pct,
            half_life_days=half_life,
            attack_half_life_days=att_hl,
            defense_half_life_days=def_hl,
            xg_blend_weight=xg_w,
            enable_temperature_calibration=cfg.model.enable_temperature_calibration,
            market_shrinkage_weight=shrink_lg,
            uncertainty_penalty_z=cfg.model.uncertainty_penalty_z,
            enable_residual_ml=False,
        )
        # v3.0 = v2.x production stack + Spectral Graph / R^5 Vector Space / CP-3 Tensor residuals
        bt_v3 = run_walk_forward_backtest(
            matches=lg_matches,
            league_code=lg,
            warmup_matches=warmup_matches,
            retrain_every=retrain_every,
            min_ev=min_ev,
            max_ev=max_ev_lg,
            min_odds=cfg.value_filter.min_odds_single,
            max_odds=max_odds_lg,
            min_model_prob=min_prob_lg,
            kelly_fraction=cfg.portfolio.kelly_fraction,
            max_stake_pct=cfg.portfolio.max_stake_single_pct,
            half_life_days=half_life,
            attack_half_life_days=att_hl,
            defense_half_life_days=def_hl,
            xg_blend_weight=xg_w,
            enable_temperature_calibration=cfg.model.enable_temperature_calibration,
            market_shrinkage_weight=shrink_lg,
            uncertainty_penalty_z=cfg.model.uncertainty_penalty_z,
            enable_residual_ml=False,
            enable_graph_tensor=True,
            graph_tensor_weights=gt_weights,
            graph_tensor_max_shift=gt.max_log_shift,
        )

        gate_pass = (
            bt_v2.log_loss_1x2 <= bt_v1.log_loss_1x2 + 0.002
            and bt_v2.avg_clv_pct >= bt_v1.avg_clv_pct - 0.10
        )
        v3_gate_pass = (
            bt_v3.log_loss_1x2 <= bt_v2.log_loss_1x2 + 0.001
            and bt_v3.brier_score_1x2 <= bt_v2.brier_score_1x2 + 0.0005
            and bt_v3.avg_clv_pct >= bt_v2.avg_clv_pct - 0.10
        )

        entry: dict[str, Any] = {
            "total_finished_matches": len(lg_matches),
            "warmup_matches": warmup_matches,
            "market_baseline": mkt_base,
            "v1_9_1": _bt_metrics(bt_v1),
            "v2_0_1": _bt_metrics(bt_v2),
            "v3_0": _bt_metrics(bt_v3),
            "gate_pass": gate_pass,
            "v3_gate_pass": v3_gate_pass,
        }

        if include_shadow:
            bt_shadow = run_walk_forward_backtest(
                matches=lg_matches,
                league_code=lg,
                warmup_matches=warmup_matches,
                retrain_every=retrain_every,
                min_ev=min_ev,
                kelly_fraction=cfg.portfolio.kelly_fraction,
                max_stake_pct=cfg.portfolio.max_stake_single_pct,
                half_life_days=half_life,
                attack_half_life_days=att_hl,
                defense_half_life_days=def_hl,
                xg_blend_weight=xg_w,
                enable_temperature_calibration=cfg.model.enable_temperature_calibration,
                market_shrinkage_weight=cfg.model.market_shrinkage_weight,
                uncertainty_penalty_z=cfg.model.uncertainty_penalty_z,
                enable_residual_ml=True,
            )
            entry["v2_0_1_shadow_resml"] = _bt_metrics(bt_shadow)

        per_league[lg] = entry

        if mkt_base["evaluated"] > 0:
            n_m = mkt_base["evaluated"]
            agg_mkt["eval"] += n_m
            agg_mkt["ll"] += mkt_base["log_loss_1x2"] * n_m
            agg_mkt["brier"] += mkt_base["brier_score_1x2"] * n_m

        for bucket, res in ((agg_v1, bt_v1), (agg_v2, bt_v2), (agg_v3, bt_v3)):
            n_e = res.total_matches_evaluated
            bucket["eval"] += n_e
            bucket["bets"] += res.total_bets
            bucket["staked"] += res.total_staked_units
            bucket["pnl"] += res.total_pnl_units
            bucket["ll"] += res.log_loss_1x2 * n_e
            bucket["ll_ou"] += res.log_loss_ou25 * n_e
            bucket["brier"] += res.brier_score_1x2 * n_e
            bucket["clv_w"] += res.avg_clv_pct * res.total_bets

    def _finalize_agg(b: dict[str, float]) -> dict[str, Any]:
        ev_n = max(1.0, b["eval"])
        bet_n = int(b["bets"])
        return {
            "evaluated": int(b["eval"]),
            "total_bets": bet_n,
            "total_staked_units": round(b["staked"], 2),
            "total_pnl_units": round(b["pnl"], 2),
            "yield_pct": round((b["pnl"] / b["staked"] * 100.0) if b["staked"] > 0 else 0.0, 2),
            "log_loss_1x2": round(b["ll"] / ev_n, 4) if b["eval"] > 0 else 0.0,
            "log_loss_ou25": round(b["ll_ou"] / ev_n, 4) if b["eval"] > 0 else 0.0,
            "brier_score_1x2": round(b["brier"] / ev_n, 4) if b["eval"] > 0 else 0.0,
            "avg_clv_pct": round(b["clv_w"] / max(1, bet_n), 2) if bet_n > 0 else 0.0,
        }

    v1_agg = _finalize_agg(agg_v1)
    v2_agg = _finalize_agg(agg_v2)
    v3_agg = _finalize_agg(agg_v3)
    mkt_agg = {
        "evaluated": int(agg_mkt["eval"]),
        "log_loss_1x2": round(agg_mkt["ll"] / max(1.0, agg_mkt["eval"]), 4) if agg_mkt["eval"] > 0 else 0.0,
        "brier_score_1x2": round(agg_mkt["brier"] / max(1.0, agg_mkt["eval"]), 4) if agg_mkt["eval"] > 0 else 0.0,
    }

    overall_pass = (
        len(per_league) > 0
        and v2_agg["log_loss_1x2"] <= v1_agg["log_loss_1x2"] + 0.002
        and v2_agg["avg_clv_pct"] >= v1_agg["avg_clv_pct"] - 0.10
    )
    v3_overall_pass = (
        len(per_league) > 0
        and v3_agg["log_loss_1x2"] <= v2_agg["log_loss_1x2"] + 0.001
        and v3_agg["brier_score_1x2"] <= v2_agg["brier_score_1x2"] + 0.0005
        and v3_agg["avg_clv_pct"] >= v2_agg["avg_clv_pct"] - 0.10
    )

    return {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "warmup_matches": warmup_matches,
        "retrain_every": retrain_every,
        "verdict": "PASS" if overall_pass else "REVIEW",
        "v3_verdict": "PASS" if v3_overall_pass else "REVIEW",
        "aggregate": {
            "market_baseline": mkt_agg,
            "v1_9_1": v1_agg,
            "v2_0_1": v2_agg,
            "v3_0": v3_agg,
        },
        "leagues": per_league,
    }


def format_validation_markdown(report: dict[str, Any]) -> str:
    """Format validation report as Markdown tables for CLI output and GitHub Actions Summary."""
    lines = [
        f"## Walk-Forward Validation Report ({report.get('generated_at', '')}) — Verdict: **{report.get('verdict', 'N/A')}**",
        "",
        "| Lega | Eval | Market LL | v1.9.1 LL | v2.0.1 LL | v1.9.1 CLV | v2.0.1 CLV | v1.9.1 Yield | v2.0.1 Yield | v2.0.1 DD | Gate |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for lg, data in (report.get("leagues") or {}).items():
        mkt = data["market_baseline"]
        v1 = data["v1_9_1"]
        v2 = data["v2_0_1"]
        gate = "PASS" if data.get("gate_pass") else "REVIEW"
        lines.append(
            f"| `{lg}` | {v2['total_matches_evaluated']} | {mkt['log_loss_1x2']:.4f} | "
            f"{v1['log_loss_1x2']:.4f} | **{v2['log_loss_1x2']:.4f}** | "
            f"{v1['avg_clv_pct']:+.2f}% | **{v2['avg_clv_pct']:+.2f}%** | "
            f"{v1['yield_pct']:+.2f}% | **{v2['yield_pct']:+.2f}%** | {v2['max_drawdown_pct']:.2f}% | {gate} |"
        )
        if "v2_0_1_shadow_resml" in data:
            sh = data["v2_0_1_shadow_resml"]
            lines.append(
                f"| `{lg} (Shadow ResML)` | {sh['total_matches_evaluated']} | - | - | {sh['log_loss_1x2']:.4f} | "
                f"- | {sh['avg_clv_pct']:+.2f}% | - | {sh['yield_pct']:+.2f}% | {sh['max_drawdown_pct']:.2f}% | SHADOW |"
            )

    agg = report.get("aggregate") or {}
    if agg:
        mkt_a = agg.get("market_baseline", {})
        v1_a = agg.get("v1_9_1", {})
        v2_a = agg.get("v2_0_1", {})
        lines.append(
            f"| **TOTALE** | {v2_a.get('evaluated', 0)} | {mkt_a.get('log_loss_1x2', 0.0):.4f} | "
            f"{v1_a.get('log_loss_1x2', 0.0):.4f} | **{v2_a.get('log_loss_1x2', 0.0):.4f}** | "
            f"{v1_a.get('avg_clv_pct', 0.0):+.2f}% | **{v2_a.get('avg_clv_pct', 0.0):+.2f}%** | "
            f"{v1_a.get('yield_pct', 0.0):+.2f}% | **{v2_a.get('yield_pct', 0.0):+.2f}%** | - | **{report.get('verdict', 'N/A')}** |"
        )

    # v3.0 Graph-Tensor A/B (vs current v2.x production stack)
    lines += [
        "",
        f"### v3.0 Graph-Tensor A/B — Verdict: **{report.get('v3_verdict', 'N/A')}**",
        "",
        "| Lega | v2.x LL | v3.0 LL | ΔLL | v2.x Brier | v3.0 Brier | v2.x CLV | v3.0 CLV | v2.x Yield | v3.0 Yield | Gate |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    rows = [(lg, d.get("v2_0_1"), d.get("v3_0"), d.get("v3_gate_pass")) for lg, d in (report.get("leagues") or {}).items()]
    if agg.get("v3_0"):
        rows.append(("TOTALE", agg.get("v2_0_1"), agg.get("v3_0"), report.get("v3_verdict") == "PASS"))
    for lg, a, b, ok in rows:
        if not a or not b:
            continue
        lines.append(
            f"| `{lg}` | {a['log_loss_1x2']:.4f} | **{b['log_loss_1x2']:.4f}** | {b['log_loss_1x2'] - a['log_loss_1x2']:+.4f} | "
            f"{a['brier_score_1x2']:.4f} | {b['brier_score_1x2']:.4f} | {a['avg_clv_pct']:+.2f}% | {b['avg_clv_pct']:+.2f}% | "
            f"{a['yield_pct']:+.2f}% | {b['yield_pct']:+.2f}% | {'PASS' if ok else 'REVIEW'} |"
        )
    return "\n".join(lines)
