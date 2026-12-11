"""Risk Profile Engine (v2.2): 4 strict risk profiles with hard cut thresholds + Best-Pick-Per-Match.

Supports dual operating mode:
- ``mix``: preserves existing mixed presets/logic without strict single-profile cuts.
- ``profilo``: enforces strict odds, EV, probability, leg count, stake cap, and calibrated-league
  cuts for ``conservativo``, ``equilibrato``, ``aggressivo``, and ``bomba`` without fallback.
"""

from __future__ import annotations

from typing import Any

from betting_agent.config import RiskProfileConfig, StrategyConfig, get_strategy_config
from betting_agent.models.devig import compute_ev, min_acceptable_odds
from betting_agent.strategy.portfolio import BetCandidate

PROFILE_ORDER: tuple[str, ...] = ("conservativo", "equilibrato", "aggressivo", "bomba")

PROFILE_ALIASES: dict[str, str] = {
    "conservativo": "conservativo",
    "safe": "conservativo",
    "prudente": "conservativo",
    "equilibrato": "equilibrato",
    "smart": "equilibrato",
    "bilanciato": "equilibrato",
    "aggressivo": "aggressivo",
    "value": "aggressivo",
    "bomba": "bomba",
    "high": "bomba",
    "high-odds": "bomba",
    "high_odds": "bomba",
}


def normalize_profile_name(raw: str | None) -> str | None:
    """Normalize user input to one of the 4 canonical risk profile names, or None."""
    if not raw:
        return None
    cleaned = str(raw).strip().lower()
    if cleaned in ("mix", "misto", "default"):
        return None
    return PROFILE_ALIASES.get(cleaned)


def get_calibrated_leagues(cfg: StrategyConfig) -> set[str]:
    """Return league codes that have calibrated overrides in strategy.yaml."""
    if cfg.league_overrides:
        return {str(code).upper() for code in cfg.league_overrides.keys()}
    return {"I1", "I2", "E0", "D1", "SP1", "F1"}


def _candidate_key(leg: BetCandidate) -> str:
    return f"{leg.match_id}:{leg.market}:{leg.selection}"


def _match_identity(leg: BetCandidate) -> tuple[str, str, str, str]:
    return (
        leg.league_code.upper(),
        leg.match_date[:10],
        leg.home_team.strip().lower(),
        leg.away_team.strip().lower(),
    )


def _tag_adjustment(leg: BetCandidate, tags: list[str]) -> float:
    adj = 0.0
    if "TURNOVER_ALERT" in tags or "KEY_INJURY" in tags:
        adj -= 0.08
    if "WEATHER_UNDER" in tags:
        if leg.market == "TOTALS" and "UNDER" in leg.selection:
            adj += 0.03
        elif leg.market == "TOTALS" and "OVER" in leg.selection:
            adj -= 0.05
    if "MOTIVATION_HIGH" in tags:
        adj += 0.02
    if "SHARP_CONFIRMED" in tags:
        adj += 0.02
    return adj


def _leg_to_dict(
    leg: BetCandidate,
    reasons: dict[str, str] | None = None,
    badges: dict[str, str] | None = None,
    tags_map: dict[str, list[str]] | None = None,
    stake_pct: float | None = None,
) -> dict[str, Any]:
    reasons = reasons or {}
    badges = badges or {}
    tags_map = tags_map or {}
    key = _candidate_key(leg)
    badge = badges.get(str(leg.match_id), "")
    tags = tags_map.get(key, [])
    reason = reasons.get(
        key,
        f"xG {leg.expected_home_goals:.1f}-{leg.expected_away_goals:.1f}, "
        f"prob {leg.model_prob*100:.0f}% (EV {leg.ev*100:+.1f}%)",
    )
    out: dict[str, Any] = {
        "match_id": leg.match_id,
        "league": leg.league_code,
        "match_date": leg.match_date,
        "kickoff_time": leg.kickoff_time,
        "match": f"{leg.home_team} - {leg.away_team}",
        "market": leg.market,
        "selection": leg.selection,
        "odds": leg.odds,
        "min_odds": leg.min_odds,
        "model_prob": leg.model_prob,
        "ev": leg.ev,
        "xg": f"{leg.expected_home_goals:.2f}-{leg.expected_away_goals:.2f}",
        "badge": badge,
        "tags": tags,
        "reason": reason,
    }
    if stake_pct is not None:
        out["recommended_stake_pct"] = round(stake_pct, 4)
        out["recommended_stake_units"] = round(stake_pct * 100.0, 2)
    return out


def _score_candidate_for_profile(
    c: BetCandidate,
    profile_name: str,
    prof: RiskProfileConfig,
    tags: list[str],
) -> float:
    prob_weight = 0.35 if profile_name == "conservativo" else (0.20 if profile_name == "equilibrato" else 0.10)
    market_bonus = 0.0
    if prof.preferred_markets:
        upper_pref = [m.upper() for m in prof.preferred_markets]
        if c.market.upper() in upper_pref:
            rank = upper_pref.index(c.market.upper())
            market_bonus = max(0.002, 0.010 - rank * 0.002)
    return c.ev + prob_weight * c.model_prob + market_bonus + _tag_adjustment(c, tags)


def filter_candidates_by_profile(
    candidates: list[BetCandidate],
    profile_name: str,
    cfg: StrategyConfig | None = None,
    calibrated_leagues: set[str] | None = None,
    tags_map: dict[str, list[str]] | None = None,
) -> list[BetCandidate]:
    """Strictly filter candidates by a single risk profile's hard cut thresholds (no fallback)."""
    cfg = cfg or get_strategy_config()
    canonical = normalize_profile_name(profile_name)
    if not canonical or canonical not in cfg.risk_profiles:
        return []
    prof = cfg.risk_profiles[canonical]
    cal_leagues = calibrated_leagues if calibrated_leagues is not None else get_calibrated_leagues(cfg)
    tags_map = tags_map or {}

    filtered: list[BetCandidate] = []
    for c in candidates:
        if c.odds < prof.min_odds or c.odds > prof.max_odds:
            continue
        if c.ev < prof.min_ev or c.ev > prof.max_ev:
            continue
        if c.model_prob < prof.min_prob:
            continue
        if prof.require_calibrated_league and c.league_code.upper() not in cal_leagues:
            continue
        tags = tags_map.get(_candidate_key(c), [])
        if canonical == "conservativo" and ("TURNOVER_ALERT" in tags or "KEY_INJURY" in tags):
            continue
        filtered.append(c)

    filtered.sort(
        key=lambda c: _score_candidate_for_profile(c, canonical, prof, tags_map.get(_candidate_key(c), [])),
        reverse=True,
    )
    return filtered


def select_best_pick_for_match(
    candidates: list[BetCandidate],
    match_identifier: int | str,
    profile_name: str,
    cfg: StrategyConfig | None = None,
    calibrated_leagues: set[str] | None = None,
    tags_map: dict[str, list[str]] | None = None,
    reasons: dict[str, str] | None = None,
    badges: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Select the single best market pick for a specific match under strict profile cuts.

    Never falls back to another profile if no market meets the active profile's cuts.
    """
    cfg = cfg or get_strategy_config()
    canonical = normalize_profile_name(profile_name)
    if not canonical or canonical not in cfg.risk_profiles:
        return {
            "found": False,
            "profile": str(profile_name),
            "pick": None,
            "reason": f"Profilo '{profile_name}' non riconosciuto. Usa: conservativo, equilibrato, aggressivo, bomba.",
        }

    prof = cfg.risk_profiles[canonical]
    cal_leagues = calibrated_leagues if calibrated_leagues is not None else get_calibrated_leagues(cfg)

    if isinstance(match_identifier, int):
        match_cands = [c for c in candidates if c.match_id == match_identifier]
    else:
        q = str(match_identifier).strip().lower()
        match_cands = [
            c for c in candidates
            if q in f"{c.home_team} - {c.away_team}".lower()
            or q in c.home_team.lower()
            or q in c.away_team.lower()
        ]

    if not match_cands:
        return {
            "found": False,
            "profile": canonical,
            "profile_label": prof.label,
            "pick": None,
            "reason": "Partita non presente nei candidati analizzati.",
        }

    league_code = match_cands[0].league_code.upper()
    if prof.require_calibrated_league and league_code not in cal_leagues:
        return {
            "found": False,
            "profile": canonical,
            "profile_label": prof.label,
            "match": f"{match_cands[0].home_team} - {match_cands[0].away_team}",
            "league": league_code,
            "pick": None,
            "reason": (
                f"Il profilo {canonical.upper()} richiede una lega calibrata ({', '.join(sorted(cal_leagues))}); "
                f"'{league_code}' e' esclusa dai guardrail di qualita'."
            ),
        }

    qualifying = filter_candidates_by_profile(
        match_cands,
        canonical,
        cfg=cfg,
        calibrated_leagues=cal_leagues,
        tags_map=tags_map,
    )
    if not qualifying:
        return {
            "found": False,
            "profile": canonical,
            "profile_label": prof.label,
            "match": f"{match_cands[0].home_team} - {match_cands[0].away_team}",
            "league": league_code,
            "pick": None,
            "reason": (
                f"Nessun mercato rispetta i cut del profilo {canonical.upper()} "
                f"(quota {prof.min_odds:.2f}-{prof.max_odds:.2f}, EV >= +{prof.min_ev*100:.1f}%, "
                f"prob >= {prof.min_prob*100:.0f}%). Nessun fallback applicato."
            ),
        }

    best = qualifying[0]
    stake_pct = min(prof.max_stake_pct, max(0.002, round(best.ev * 0.25, 4)))
    return {
        "found": True,
        "profile": canonical,
        "profile_label": prof.label,
        "match": f"{best.home_team} - {best.away_team}",
        "league": league_code,
        "pick": _leg_to_dict(best, reasons=reasons, badges=badges, tags_map=tags_map, stake_pct=stake_pct),
        "reason": (
            f"Miglior mercato entro i cut {canonical.upper()} "
            f"(quota {prof.min_odds:.2f}-{prof.max_odds:.2f}, EV >= +{prof.min_ev*100:.1f}%)."
        ),
    }


def build_strict_profile_slip(
    candidates: list[BetCandidate],
    profile_name: str,
    cfg: StrategyConfig | None = None,
    calibrated_leagues: set[str] | None = None,
    reasons: dict[str, str] | None = None,
    badges: dict[str, str] | None = None,
    tags_map: dict[str, list[str]] | None = None,
) -> dict[str, Any] | None:
    """Build a strict multi-leg (or single-leg) slip respecting only the given profile's cuts."""
    cfg = cfg or get_strategy_config()
    canonical = normalize_profile_name(profile_name)
    if not canonical or canonical not in cfg.risk_profiles:
        return None
    prof = cfg.risk_profiles[canonical]
    qualifying = filter_candidates_by_profile(
        candidates,
        canonical,
        cfg=cfg,
        calibrated_leagues=calibrated_leagues,
        tags_map=tags_map,
    )
    if not qualifying:
        return None

    chosen: list[BetCandidate] = []
    used_matches: set[tuple[str, str, str, str]] = set()
    tot_odds = 1.0
    tot_prob = 1.0

    for c in qualifying:
        if len(chosen) >= prof.max_legs:
            break
        m_key = _match_identity(c)
        if m_key in used_matches:
            continue
        chosen.append(c)
        used_matches.add(m_key)
        tot_odds *= c.odds
        tot_prob *= c.model_prob

    if len(chosen) < prof.min_legs:
        return None

    tot_odds = round(tot_odds, 2)
    tot_prob = round(tot_prob, 4)
    tot_ev = round(compute_ev(tot_prob, tot_odds), 4)

    return {
        "profile_key": canonical,
        "profile": prof.label or canonical.upper(),
        "mode": "profilo",
        "cuts": {
            "min_odds": prof.min_odds,
            "max_odds": prof.max_odds,
            "min_ev": prof.min_ev,
            "max_ev": prof.max_ev,
            "min_prob": prof.min_prob,
            "min_legs": prof.min_legs,
            "max_legs": prof.max_legs,
            "max_stake_pct": prof.max_stake_pct,
            "require_calibrated_league": prof.require_calibrated_league,
        },
        "legs_count": len(chosen),
        "total_odds": tot_odds,
        "min_acceptable_odds": min_acceptable_odds(tot_prob, ev_buffer=0.0),
        "combined_prob": tot_prob,
        "expected_value": tot_ev,
        "recommended_stake_pct": prof.max_stake_pct,
        "recommended_stake_units": round(prof.max_stake_pct * 100.0, 2),
        "legs": [_leg_to_dict(leg, reasons=reasons, badges=badges, tags_map=tags_map) for leg in chosen],
    }


def serialize_profiles_config(cfg: StrategyConfig) -> dict[str, dict[str, Any]]:
    """Serialize profile cut thresholds for weekly_pool.json and Telegram bot transparency."""
    out: dict[str, dict[str, Any]] = {}
    for name in PROFILE_ORDER:
        prof = cfg.risk_profiles.get(name)
        if not prof:
            continue
        out[name] = {
            "label": prof.label or name.upper(),
            "min_odds": prof.min_odds,
            "max_odds": prof.max_odds,
            "min_ev": prof.min_ev,
            "max_ev": prof.max_ev,
            "min_prob": prof.min_prob,
            "min_legs": prof.min_legs,
            "max_legs": prof.max_legs,
            "max_stake_pct": prof.max_stake_pct,
            "require_calibrated_league": prof.require_calibrated_league,
            "preferred_markets": list(prof.preferred_markets),
        }
    return out


def build_profiles_payload(
    candidates: list[BetCandidate],
    cfg: StrategyConfig | None = None,
    reasons: dict[str, str] | None = None,
    badges: dict[str, str] | None = None,
    tags_map: dict[str, list[str]] | None = None,
    calibrated_leagues: set[str] | None = None,
) -> dict[str, Any]:
    """Generate strict profile slips, profile singles, and per-match best picks for all 4 profiles."""
    cfg = cfg or get_strategy_config()
    cal_leagues = calibrated_leagues if calibrated_leagues is not None else get_calibrated_leagues(cfg)

    profile_slips: dict[str, dict[str, Any] | None] = {}
    profile_singles: dict[str, list[dict[str, Any]]] = {}

    for prof_name in PROFILE_ORDER:
        prof = cfg.risk_profiles.get(prof_name)
        if not prof:
            continue
        profile_slips[prof_name] = build_strict_profile_slip(
            candidates,
            prof_name,
            cfg=cfg,
            calibrated_leagues=cal_leagues,
            reasons=reasons,
            badges=badges,
            tags_map=tags_map,
        )
        qualifying = filter_candidates_by_profile(
            candidates,
            prof_name,
            cfg=cfg,
            calibrated_leagues=cal_leagues,
            tags_map=tags_map,
        )
        singles_list: list[dict[str, Any]] = []
        seen_matches: set[tuple[str, str, str, str]] = set()
        for c in qualifying:
            m_key = _match_identity(c)
            if m_key in seen_matches:
                continue
            seen_matches.add(m_key)
            stake_pct = min(prof.max_stake_pct, max(0.002, round(c.ev * 0.25, 4)))
            singles_list.append(
                _leg_to_dict(c, reasons=reasons, badges=badges, tags_map=tags_map, stake_pct=stake_pct)
            )
            if len(singles_list) >= 15:
                break
        profile_singles[prof_name] = singles_list

    # Per-match best pick for each of the 4 profiles
    distinct_match_ids: list[int] = []
    seen_ids: set[int] = set()
    for c in candidates:
        if c.match_id not in seen_ids:
            seen_ids.add(c.match_id)
            distinct_match_ids.append(c.match_id)

    match_profile_picks: dict[str, dict[str, Any]] = {}
    for mid in distinct_match_ids:
        per_prof: dict[str, Any] = {}
        for prof_name in PROFILE_ORDER:
            per_prof[prof_name] = select_best_pick_for_match(
                candidates,
                mid,
                prof_name,
                cfg=cfg,
                calibrated_leagues=cal_leagues,
                tags_map=tags_map,
                reasons=reasons,
                badges=badges,
            )
        match_profile_picks[str(mid)] = per_prof

    return {
        "default_mode": cfg.default_operating_mode,
        "calibrated_leagues": sorted(cal_leagues),
        "profiles_config": serialize_profiles_config(cfg),
        "profile_slips": profile_slips,
        "profile_singles": profile_singles,
        "match_profile_picks": match_profile_picks,
    }
