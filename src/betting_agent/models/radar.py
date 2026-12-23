"""Value & Trap Radar: Sharp vs Soft odds discrepancy and xG Luck/Regression index."""

from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING, Any

from betting_agent.models.devig import compute_ev, devig

if TYPE_CHECKING:
    from betting_agent.strategy.portfolio import BetCandidate


def compute_xg_regression_index(
    finished_matches: list[dict[str, Any]],
    window: int = 6,
) -> dict[str, list[dict[str, Any]]]:
    """Identify undervalued teams (xG >> goals) and overperforming teams (goals >> xG)."""
    team_history: dict[str, list[tuple[str, float, int]]] = defaultdict(list)

    ordered = sorted(
        [
            m for m in finished_matches
            if m.get("home_goals") is not None
            and m.get("away_goals") is not None
            and m.get("home_xg") is not None
            and m.get("away_xg") is not None
        ],
        key=lambda x: (x["match_date"], x.get("id", 0)),
    )

    for m in ordered:
        dt = str(m["match_date"])
        team_history[m["home_team"]].append((dt, float(m["home_xg"]), int(m["home_goals"])))
        team_history[m["away_team"]].append((dt, float(m["away_xg"]), int(m["away_goals"])))

    undervalued: list[dict[str, Any]] = []
    overperforming: list[dict[str, Any]] = []

    for team, games in team_history.items():
        recent = games[-window:]
        if len(recent) < 3:
            continue
        xg_sum = round(sum(g[1] for g in recent), 2)
        g_sum = sum(g[2] for g in recent)
        xg_diff = round(xg_sum - g_sum, 2)
        entry = {
            "team": team,
            "matches": len(recent),
            "xg_sum": xg_sum,
            "goals_sum": g_sum,
            "xg_diff": xg_diff,
        }
        if xg_diff >= 2.0:
            undervalued.append(entry)
        elif xg_diff <= -2.0:
            overperforming.append(entry)

    undervalued.sort(key=lambda x: x["xg_diff"], reverse=True)
    overperforming.sort(key=lambda x: x["xg_diff"])

    return {
        "undervalued_teams": undervalued[:5],
        "overperforming_teams": overperforming[:5],
    }


def compute_steam_divergence(
    candidates: list[BetCandidate],
    velocity_by_match: dict[int, dict[tuple[str, str], dict[str, Any]]],
) -> dict[str, Any]:
    """Identify picks supported by sharp steam vs blocked due to strong opposing steam."""
    steam_blocks: list[dict[str, Any]] = []
    steam_boosts: list[dict[str, Any]] = []
    blocked_keys: set[tuple[int, str, str]] = set()

    for c in candidates:
        vel_map = velocity_by_match.get(c.match_id)
        if not vel_map:
            continue
        vel = vel_map.get((c.market.upper(), c.selection.upper()))
        if not vel:
            continue
        delta = float(vel.get("implied_prob_delta", 0.0))
        entry = {
            "match_id": c.match_id,
            "league": c.league_code,
            "match": f"{c.home_team} - {c.away_team}",
            "market": c.market,
            "selection": c.selection,
            "open_odds": vel["open_odds"],
            "latest_odds": vel["latest_odds"],
            "implied_prob_delta_pct": round(delta * 100.0, 2),
        }
        if delta <= -0.04:
            blocked_keys.add((c.match_id, c.market.upper(), c.selection.upper()))
            steam_blocks.append(entry)
        elif delta >= 0.03:
            steam_boosts.append(entry)

    return {
        "steam_blocks": steam_blocks,
        "steam_boosts": steam_boosts,
        "blocked_keys": blocked_keys,
    }


def compute_value_and_trap_radar(
    scheduled_matches: list[dict[str, Any]],
    candidates: list[BetCandidate],
    finished_matches: list[dict[str, Any]],
    velocity_by_match: dict[int, dict[tuple[str, str], dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """Compute Sharp Value signals, Public Trap Alerts, Steam alerts, and xG Regression teams."""
    regression = compute_xg_regression_index(finished_matches, window=6)
    undervalued_set = {t["team"] for t in regression["undervalued_teams"]}
    overperforming_set = {t["team"] for t in regression["overperforming_teams"]}

    scheduled_by_id = {int(m["id"]): m for m in scheduled_matches if m.get("id") is not None}

    sharp_signals: list[dict[str, Any]] = []
    trap_alerts: list[dict[str, Any]] = []
    match_badges: dict[int, str] = {}

    steam_data = (
        compute_steam_divergence(candidates, velocity_by_match)
        if velocity_by_match
        else {"steam_blocks": [], "steam_boosts": [], "blocked_keys": set()}
    )
    for b in steam_data["steam_blocks"]:
        match_badges[b["match_id"]] = "⛔ STEAM AGAINST"
    for s in steam_data["steam_boosts"]:
        match_badges.setdefault(s["match_id"], "🔥 SHARP STEAM")

    # 1. Sharp Money vs Soft Odds (where Pinnacle fair prob confirms +EV, bounded <= +25% EV)
    seen_sharp_matches: set[tuple[str, str, str, str]] = set()
    for c in sorted(candidates, key=lambda x: x.ev, reverse=True):
        if c.ev > 0.25:
            continue
        if (c.match_id, c.market.upper(), c.selection.upper()) in steam_data["blocked_keys"]:
            continue
        m = scheduled_by_id.get(c.match_id)
        m_key = (c.league_code.upper(), c.match_date[:10], c.home_team.strip().lower(), c.away_team.strip().lower())
        if not m or m_key in seen_sharp_matches:
            continue

        sh, sd, sa = m.get("sharp_home"), m.get("sharp_draw"), m.get("sharp_away")
        sharp_edge_pct: float | None = c.sharp_edge_pct
        sharp_fair_odds: float | None = c.sharp_fair_odds
        if sharp_edge_pct is None and c.market == "1X2" and sh and sd and sa and sh > 1.0 and sd > 1.0 and sa > 1.0:
            fair = devig([float(sh), float(sd), float(sa)], method="shin")
            p_sharp = {"HOME": fair[0], "DRAW": fair[1], "AWAY": fair[2]}.get(c.selection, 0.0)
            if p_sharp > 0.02:
                sharp_fair_odds = round(1.0 / p_sharp, 2)
                sharp_edge_pct = round(compute_ev(p_sharp, c.odds) * 100.0, 2)

        if (sharp_edge_pct is not None and sharp_edge_pct >= 1.5) or c.ev >= 0.06:
            seen_sharp_matches.add(m_key)
            match_badges.setdefault(c.match_id, "💎 SHARP VALUE")
            sharp_signals.append(
                {
                    "match_id": c.match_id,
                    "league": c.league_code,
                    "match": f"{c.home_team} - {c.away_team}",
                    "selection": f"{c.market} {c.selection}",
                    "odds": c.odds,
                    "sharp_fair_odds": sharp_fair_odds,
                    "ev_pct": round(c.ev * 100.0, 1),
                    "sharp_edge_pct": sharp_edge_pct,
                    "market_vig_pct": c.market_vig_pct,
                }
            )
        if len(sharp_signals) >= 5:
            break

    # 2. Trap Alerts: heavy public favorites (odds <= 1.65) with negative model xG EV <= -5%
    seen_trap_matches: set[tuple[str, str, str, str]] = set()
    for c in candidates:
        m_key = (c.league_code.upper(), c.match_date[:10], c.home_team.strip().lower(), c.away_team.strip().lower())
        if m_key in seen_trap_matches:
            continue
        if c.market == "1X2" and c.selection in ("HOME", "AWAY") and c.odds <= 1.65 and c.ev <= -0.05:
            seen_trap_matches.add(m_key)
            match_badges.setdefault(c.match_id, "⚠️ TRAP ALERT")
            trap_alerts.append(
                {
                    "match_id": c.match_id,
                    "league": c.league_code,
                    "match": f"{c.home_team} - {c.away_team}",
                    "selection": c.selection,
                    "odds": c.odds,
                    "model_prob_pct": round(c.model_prob * 100.0, 1),
                    "ev_pct": round(c.ev * 100.0, 1),
                    "reason": f"Favorita @{c.odds:.2f} ma prob. reale xG solo {c.model_prob*100:.0f}%",
                }
            )
            if len(trap_alerts) >= 5:
                break

    # 3. Enrich badges with xG regression where no Sharp/Trap/Steam badge exists
    for m_id, m in scheduled_by_id.items():
        if m_id in match_badges:
            continue
        if m.get("home_team") in undervalued_set or m.get("away_team") in undervalued_set:
            match_badges[m_id] = "📈 xG UNDERVALUED"
        elif m.get("home_team") in overperforming_set or m.get("away_team") in overperforming_set:
            match_badges[m_id] = "📉 REGRESSION RISK"

    return {
        "sharp_signals": sharp_signals,
        "trap_alerts": trap_alerts,
        "steam_boosts": steam_data["steam_boosts"],
        "steam_blocks": steam_data["steam_blocks"],
        "undervalued_teams": regression["undervalued_teams"],
        "overperforming_teams": regression["overperforming_teams"],
        "match_badges": {str(k): v for k, v in match_badges.items()},
    }
