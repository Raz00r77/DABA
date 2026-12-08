"""Weekly structured slip generator (zero extra API calls at bot query time)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from betting_agent.models.devig import compute_ev, min_acceptable_odds
from betting_agent.strategy.portfolio import BetCandidate


def _build_slip_from_pool(
    pool: list[BetCandidate],
    slip_name: str,
    target_legs: int,
    min_prob: float,
    min_ev: float,
    max_odds_total: float,
    stake_pct: float,
) -> dict[str, Any] | None:
    """Select uncorrelated legs (max 1 per match) matching risk profile."""
    filtered = [
        c for c in pool
        if c.model_prob >= min_prob and c.ev >= min_ev
    ]
    # Rank by EV + probability balance
    filtered.sort(key=lambda c: (c.ev + 0.25 * c.model_prob), reverse=True)

    chosen: list[BetCandidate] = []
    used_matches: set[int] = set()
    tot_odds = 1.0
    tot_prob = 1.0

    for c in filtered:
        if len(chosen) >= target_legs:
            break
        if c.match_id in used_matches:
            continue
        if chosen and (tot_odds * c.odds) > max_odds_total:
            continue
        chosen.append(c)
        used_matches.add(c.match_id)
        tot_odds *= c.odds
        tot_prob *= c.model_prob

    if not chosen:
        return None

    tot_odds = round(tot_odds, 2)
    tot_prob = round(tot_prob, 4)
    tot_ev = round(compute_ev(tot_prob, tot_odds), 4)

    return {
        "profile": slip_name,
        "legs_count": len(chosen),
        "total_odds": tot_odds,
        "min_acceptable_odds": min_acceptable_odds(tot_prob, ev_buffer=0.0),
        "combined_prob": tot_prob,
        "expected_value": tot_ev,
        "recommended_stake_pct": stake_pct,
        "recommended_stake_units": round(stake_pct * 100.0, 2),
        "legs": [
            {
                "match_id": leg.match_id,
                "league": leg.league_code,
                "match_date": leg.match_date,
                "match": f"{leg.home_team} - {leg.away_team}",
                "market": leg.market,
                "selection": leg.selection,
                "odds": leg.odds,
                "min_odds": leg.min_odds,
                "model_prob": leg.model_prob,
                "ev": leg.ev,
                "xg": f"{leg.expected_home_goals:.2f}-{leg.expected_away_goals:.2f}",
            }
            for leg in chosen
        ],
    }


def build_weekly_pool_payload(
    candidates: list[BetCandidate],
    matches_summary: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build complete weekly JSON payload consumed by Telegram bot webhook at 0 API cost."""
    # Best single value bets
    singles_raw = sorted(
        [c for c in candidates if c.ev >= 0.03 and 1.45 <= c.odds <= 4.50],
        key=lambda c: c.ev,
        reverse=True,
    )
    singles: list[dict[str, Any]] = []
    seen_matches: set[int] = set()
    for c in singles_raw:
        if c.match_id in seen_matches:
            continue
        seen_matches.add(c.match_id)
        stake_pct = min(0.03, max(0.01, round(c.ev * 0.25, 4)))
        singles.append(
            {
                "match_id": c.match_id,
                "league": c.league_code,
                "match_date": c.match_date,
                "match": f"{c.home_team} - {c.away_team}",
                "market": c.market,
                "selection": c.selection,
                "odds": c.odds,
                "min_odds": c.min_odds,
                "model_prob": c.model_prob,
                "ev": c.ev,
                "recommended_stake_pct": stake_pct,
                "recommended_stake_units": round(stake_pct * 100.0, 2),
            }
        )
        if len(singles) >= 5:
            break

    presets = {
        "safe": _build_slip_from_pool(
            candidates,
            slip_name="SAFE (Raddoppio Prudente)",
            target_legs=2,
            min_prob=0.58,
            min_ev=-0.01,
            max_odds_total=2.65,
            stake_pct=0.02,  # 2.0u su 100u
        ),
        "smart": _build_slip_from_pool(
            candidates,
            slip_name="SMART (Multipla Bilanciata +EV)",
            target_legs=4,
            min_prob=0.50,
            min_ev=-0.02,
            max_odds_total=7.50,
            stake_pct=0.01,  # 1.0u su 100u
        ),
        "bomba": _build_slip_from_pool(
            candidates,
            slip_name="BOMBA (Alto Rischio Controllato)",
            target_legs=6,
            min_prob=0.42,
            min_ev=-0.03,
            max_odds_total=22.0,
            stake_pct=0.004,  # 0.4u su 100u
        ),
    }

    return {
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "matches_count": len(matches_summary or []),
        "singles": singles,
        "presets": {k: v for k, v in presets.items() if v is not None},
        "matches": matches_summary or [],
    }


def save_weekly_pool(payload: dict[str, Any], output_dir: str | Path = "docs") -> Path:
    data_dir = Path(output_dir) / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    out_path = data_dir / "weekly_pool.json"
    out_path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return out_path
