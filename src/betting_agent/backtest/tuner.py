"""Walk-Forward parameter grid search tuner per league (v1.1)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from betting_agent.backtest.simulator import BacktestResult, run_walk_forward_backtest


@dataclass
class TuneResult:
    league_code: str
    half_life_days: float
    xg_blend_weight: float
    min_ev_single: float
    score: float
    backtest: BacktestResult


def _composite_score(res: BacktestResult) -> float:
    """Reward low Log-Loss, positive CLV & Yield, while penalizing Drawdown."""
    if res.total_matches_evaluated == 0:
        return -999.0
    ll_term = -res.log_loss_1x2 * 10.0
    clv_term = res.avg_clv_pct * 0.6
    yield_term = res.yield_pct * 0.3 if res.total_bets >= 10 else 0.0
    dd_penalty = -res.max_drawdown_pct * 0.15
    return round(ll_term + clv_term + yield_term + dd_penalty, 4)


def tune_league_parameters(
    matches: list[dict[str, Any]],
    league_code: str = "ALL",
    half_life_grid: tuple[float, ...] = (120.0, 180.0, 240.0),
    xg_weight_grid: tuple[float, ...] = (0.55, 0.65, 0.75),
    min_ev_grid: tuple[float, ...] = (0.03, 0.04, 0.05),
    warmup_matches: int = 120,
    retrain_every: int = 30,
) -> list[TuneResult]:
    """Run chronological Walk-Forward grid search and return results sorted best-first."""
    results: list[TuneResult] = []
    for hl in half_life_grid:
        for xg_w in xg_weight_grid:
            for min_ev in min_ev_grid:
                bt = run_walk_forward_backtest(
                    matches=matches,
                    league_code=league_code,
                    warmup_matches=warmup_matches,
                    retrain_every=retrain_every,
                    min_ev=min_ev,
                    half_life_days=hl,
                    xg_blend_weight=xg_w,
                )
                results.append(
                    TuneResult(
                        league_code=league_code,
                        half_life_days=hl,
                        xg_blend_weight=xg_w,
                        min_ev_single=min_ev,
                        score=_composite_score(bt),
                        backtest=bt,
                    )
                )
    results.sort(key=lambda r: r.score, reverse=True)
    return results


def summarize_meta_allocation_shadow(store: Any, cfg: Any) -> dict[str, Any]:
    """Produce shadow diagnostic adjustments per league/market without changing live stakes."""
    from betting_agent.strategy.meta_allocator import MetaAllocator

    ma = MetaAllocator.from_store(store, cfg=cfg)
    leagues = sorted(ma.by_league_clv.keys())
    markets = sorted(ma.by_market_clv.keys()) or ["1X2", "TOTALS", "DOUBLE_CHANCE", "DNB"]
    adjustments: dict[str, dict[str, Any]] = {}
    for lg in leagues:
        adjustments[lg] = {}
        for mkt in markets:
            adj = ma.get_adjustment(lg, mkt, allow_shadow=True)
            adjustments[lg][mkt] = {
                "ev_delta": adj.ev_delta,
                "stake_multiplier": adj.stake_multiplier,
                "shrunk_clv_pct": adj.shrunk_clv_pct,
                "sample_size": adj.sample_size,
            }
    return {
        "enabled": bool(getattr(cfg, "enabled", False)),
        "shadow_mode": bool(getattr(cfg, "shadow_mode", True)),
        "total_settled": ma.total_settled,
        "min_samples": int(getattr(cfg, "min_samples", 200)),
        "adjustments": adjustments,
    }
