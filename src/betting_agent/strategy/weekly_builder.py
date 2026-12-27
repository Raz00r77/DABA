"""Weekly structured slip generator (zero extra API calls at bot query time)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from betting_agent.config import StrategyConfig, get_strategy_config
from betting_agent.models.devig import compute_ev, min_acceptable_odds
from betting_agent.strategy.portfolio import BetCandidate
from betting_agent.strategy.profiles import build_profiles_payload


def _candidate_key(leg: BetCandidate) -> str:
    return f"{leg.match_id}:{leg.market}:{leg.selection}"


def _match_identity(leg: BetCandidate) -> tuple[str, str, str, str]:
    return (
        leg.league_code.upper(),
        leg.match_date[:10],
        leg.home_team.strip().lower(),
        leg.away_team.strip().lower(),
    )


def _tag_score_adjustment(leg: BetCandidate, tags: list[str]) -> float:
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


def _market_family(market: str, selection: str) -> str:
    m = str(market or "").upper()
    s = str(selection or "").upper()
    if m in ("1X2", "DOUBLE_CHANCE", "DNB", "AH"):
        return "OUTCOME"
    if m in ("MULTIGOL", "COMBO"):
        return "MG_COMBO"
    if (m == "TOTALS" and s.startswith("OVER")) or (m == "BTTS" and s == "YES"):
        return "OVER_GG"
    if (m == "TOTALS" and s.startswith("UNDER")) or (m == "BTTS" and s == "NO"):
        return "UNDER_NG"
    return "OTHER"


def _vig_tier(vig_pct: float | None) -> str | None:
    if vig_pct is None:
        return None
    if vig_pct <= 5.5:
        return "LOW"
    if vig_pct <= 8.0:
        return "MED"
    return "HIGH"


def _leg_dict(
    leg: BetCandidate,
    reasons: dict[str, str],
    badges: dict[str, str],
    tags_map: dict[str, list[str]],
    xg_adjustments: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    key = _candidate_key(leg)
    badge = badges.get(str(leg.match_id), "")
    tags = tags_map.get(key, [])
    xg_adj = (xg_adjustments or {}).get(str(leg.match_id))
    reason = reasons.get(
        key,
        f"xG {leg.expected_home_goals:.1f}-{leg.expected_away_goals:.1f}, prob {leg.model_prob*100:.0f}% (EV {leg.ev*100:+.1f}%)",
    )
    out = {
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
        "sharp_fair_odds": leg.sharp_fair_odds,
        "sharp_edge_pct": leg.sharp_edge_pct,
        "market_vig_pct": leg.market_vig_pct,
        "vig_tier": _vig_tier(leg.market_vig_pct),
        "xg": f"{leg.expected_home_goals:.2f}-{leg.expected_away_goals:.2f}",
        "badge": badge,
        "tags": tags,
        "reason": reason,
    }
    if xg_adj:
        out["xg_adjustment"] = xg_adj
    return out


def _build_slip_from_pool(
    pool: list[BetCandidate],
    slip_name: str,
    target_legs: int,
    min_prob: float,
    min_ev: float,
    max_odds_total: float,
    stake_pct: float,
    reasons: dict[str, str],
    badges: dict[str, str],
    tags_map: dict[str, list[str]],
    exclude_risk_tags: bool = False,
    max_leg_odds: float = 3.50,
    max_ev: float = 0.25,
) -> dict[str, Any] | None:
    """Select uncorrelated legs (max 1 per match) matching risk profile and operational tags."""
    filtered: list[BetCandidate] = []
    for c in pool:
        if c.model_prob < min_prob or c.ev < min_ev or c.ev > max_ev or c.odds > max_leg_odds:
            continue
        tags = tags_map.get(_candidate_key(c), [])
        if exclude_risk_tags and ("TURNOVER_ALERT" in tags or "KEY_INJURY" in tags):
            continue
        filtered.append(c)

    filtered.sort(
        key=lambda c: c.ev + 0.12 * c.model_prob + _tag_score_adjustment(c, tags_map.get(_candidate_key(c), [])),
        reverse=True,
    )

    chosen: list[BetCandidate] = []
    used_matches: set[tuple[str, str, str, str]] = set()
    tot_odds = 1.0
    tot_prob = 1.0

    for c in filtered:
        if len(chosen) >= target_legs:
            break
        m_key = _match_identity(c)
        if m_key in used_matches:
            continue
        if chosen and (tot_odds * c.odds) > max_odds_total:
            continue
        chosen.append(c)
        used_matches.add(m_key)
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
        "legs": [_leg_dict(leg, reasons, badges, tags_map) for leg in chosen],
    }


def _parse_iso_utc(raw: str | None) -> datetime | None:
    if not raw or "T" not in str(raw):
        return None
    try:
        dt = datetime.fromisoformat(str(raw).strip().replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def _within_time_window(
    match_date: str | None,
    kickoff_time: str | None,
    min_match_date: str | None,
    max_match_date: str | None,
    min_kickoff_iso: str | None,
) -> bool:
    d_str = str(match_date or "")[:10]
    if max_match_date and d_str and d_str > str(max_match_date)[:10]:
        return False
    min_ko_dt = _parse_iso_utc(min_kickoff_iso)
    ko_dt = _parse_iso_utc(kickoff_time)
    if min_ko_dt is not None and ko_dt is not None:
        return ko_dt >= min_ko_dt
    if min_match_date and d_str:
        return d_str >= str(min_match_date)[:10]
    return True


def build_weekly_pool_payload(
    candidates: list[BetCandidate],
    matches_summary: list[dict[str, Any]] | None = None,
    reasons: dict[str, str] | None = None,
    radar: dict[str, Any] | None = None,
    tags_map: dict[str, list[str]] | None = None,
    min_match_date: str | None = None,
    props_signals: list[dict[str, Any]] | None = None,
    match_dossiers: dict[str, dict[str, Any]] | None = None,
    cfg: StrategyConfig | None = None,
    max_match_date: str | None = None,
    min_kickoff_iso: str | None = None,
    kickoff_times: dict[int, str] | None = None,
    xg_adjustments: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build complete weekly JSON payload consumed by Telegram bot webhook at 0 API cost."""
    reasons = reasons or {}
    radar = radar or {}
    tags_map = tags_map or {}
    badges: dict[str, str] = radar.get("match_badges", {})
    props_signals = props_signals or []
    match_dossiers = match_dossiers or {}
    kickoff_times = kickoff_times or {}
    xg_adjustments = xg_adjustments or {}

    for c in candidates:
        if not c.kickoff_time and int(c.match_id) in kickoff_times:
            c.kickoff_time = str(kickoff_times[int(c.match_id)])

    if min_match_date or max_match_date or min_kickoff_iso:
        candidates = [
            c for c in candidates
            if _within_time_window(c.match_date, c.kickoff_time, min_match_date, max_match_date, min_kickoff_iso)
        ]
        if matches_summary is not None:
            matches_summary = [
                m for m in matches_summary
                if _within_time_window(
                    m.get("match_date"),
                    m.get("kickoff_time") or kickoff_times.get(int(m.get("match_id", 0)), ""),
                    min_match_date,
                    max_match_date,
                    min_kickoff_iso,
                )
            ]
        props_signals = [
            s for s in props_signals
            if _within_time_window(
                s.get("match_date"),
                s.get("kickoff_time") or kickoff_times.get(int(s.get("match_id", 0)), ""),
                min_match_date,
                max_match_date,
                min_kickoff_iso,
            )
        ]
        match_dossiers = {
            k: v for k, v in match_dossiers.items()
            if _within_time_window(
                v.get("match_date"),
                v.get("kickoff_time") or kickoff_times.get(int(v.get("match_id", 0)), ""),
                min_match_date,
                max_match_date,
                min_kickoff_iso,
            )
        }

    # 1. Best single value bets (respecting per-league overrides, aligned with portfolio.py)
    strategy_cfg_pre = cfg or get_strategy_config()
    vf = strategy_cfg_pre.value_filter

    def _passes_official(c: BetCandidate) -> bool:
        ovr = strategy_cfg_pre.league_overrides.get(c.league_code, {})
        min_ev_lg = float(ovr.get("min_ev_single", vf.min_ev_single))
        max_ev_lg = float(ovr.get("max_ev_single", vf.max_ev_single))
        max_odds_lg = float(ovr.get("max_odds_single", vf.max_odds_single))
        min_prob_lg = float(ovr.get("min_model_prob_single", vf.min_model_prob_single))
        return (
            min_ev_lg <= c.ev <= max_ev_lg
            and vf.min_odds_single <= c.odds <= max_odds_lg
            and c.model_prob >= min_prob_lg
        )

    singles_raw = sorted(
        [c for c in candidates if _passes_official(c)],
        key=lambda c: c.ev + _tag_score_adjustment(c, tags_map.get(_candidate_key(c), [])),
        reverse=True,
    )
    singles: list[dict[str, Any]] = []
    official_match_keys: set[tuple[str, str, str, str]] = set()
    for c in singles_raw:
        mk = _match_identity(c)
        if mk in official_match_keys:
            continue
        official_match_keys.add(mk)
        stake_pct = min(0.03, max(0.01, round(c.ev * 0.25, 4)))
        item = _leg_dict(c, reasons, badges, tags_map, xg_adjustments)
        item["recommended_stake_pct"] = stake_pct
        item["recommended_stake_units"] = round(stake_pct * 100.0, 2)
        item["signal_tier"] = "OFFICIAL"
        singles.append(item)
        if len(singles) >= 12:
            break

    # 1b. Secondary Watchlist / Balanced tier (broader range for user choice; excluded from official bot alerts)
    watchlist_raw = sorted(
        [
            c for c in candidates
            if 0.01 <= c.ev <= 0.18
            and 1.30 <= c.odds <= 3.20
            and c.model_prob >= 0.40
            and _match_identity(c) not in official_match_keys
        ],
        key=lambda c: c.ev + 0.12 * c.model_prob + _tag_score_adjustment(c, tags_map.get(_candidate_key(c), [])),
        reverse=True,
    )
    watchlist_candidates: list[dict[str, Any]] = []
    seen_watch_keys: set[tuple[str, str, str, str]] = set()
    for c in watchlist_raw:
        mk = _match_identity(c)
        if mk in seen_watch_keys:
            continue
        seen_watch_keys.add(mk)
        d = _leg_dict(c, reasons, badges, tags_map, xg_adjustments)
        d["signal_tier"] = "WATCHLIST"
        watchlist_candidates.append(d)
        if len(watchlist_candidates) >= 18:
            break

    # 2. Ranked candidates (top 60 uncorrelated legs) + family-diverse match alternatives (up to 5/match)
    ranked_raw = sorted(
        [c for c in candidates if c.model_prob >= 0.35 and -0.05 <= c.ev <= 0.25 and c.odds <= 3.80],
        key=lambda c: c.ev + 0.12 * c.model_prob + _tag_score_adjustment(c, tags_map.get(_candidate_key(c), [])),
        reverse=True,
    )
    ranked_candidates: list[dict[str, Any]] = []
    seen_ranked_matches: set[tuple[str, str, str, str]] = set()
    all_opts_by_mid: dict[str, list[BetCandidate]] = {}
    seen_alt_keys: dict[str, set[tuple[str, str]]] = {}
    for c in ranked_raw:
        m_key = _match_identity(c)
        mid_str = str(c.match_id) if c.match_id is not None else f"{c.home_team}-{c.away_team}|{c.match_date}"
        alt_seen = seen_alt_keys.setdefault(mid_str, set())
        ms_key = (c.market, c.selection)
        if ms_key not in alt_seen:
            alt_seen.add(ms_key)
            all_opts_by_mid.setdefault(mid_str, []).append(c)
        if m_key in seen_ranked_matches:
            continue
        if len(ranked_candidates) < 60:
            seen_ranked_matches.add(m_key)
            ranked_candidates.append(_leg_dict(c, reasons, badges, tags_map, xg_adjustments))

    match_alternatives: dict[str, list[dict[str, Any]]] = {}
    for mid_str, opts in all_opts_by_mid.items():
        picked: list[BetCandidate] = []
        used_ms: set[tuple[str, str]] = set()
        used_fams: set[str] = set()
        # Pass 1: pick best representative from each distinct market family
        for cand in opts:
            fam = _market_family(cand.market, cand.selection)
            if fam not in used_fams:
                used_fams.add(fam)
                used_ms.add((cand.market, cand.selection))
                picked.append(cand)
                if len(picked) >= 4:
                    break
        # Pass 2: fill remaining slots up to 5 by score order
        for cand in opts:
            if len(picked) >= 5:
                break
            if (cand.market, cand.selection) in used_ms:
                continue
            used_ms.add((cand.market, cand.selection))
            picked.append(cand)
        match_alternatives[mid_str] = [_leg_dict(cand, reasons, badges, tags_map, xg_adjustments) for cand in picked]

    # Map derived 9x9 fair markets (MG Casa/Ospite, Somma Gol) by match_id for read-only reference
    fair_markets_by_match: dict[str, list[dict[str, Any]]] = {}
    for ms in (matches_summary or []):
        fm = ms.get("fair_markets")
        if fm and ms.get("match_id") is not None:
            fair_markets_by_match[str(ms["match_id"])] = list(fm)

    presets = {
        "safe": _build_slip_from_pool(
            candidates,
            slip_name="SAFE (Raddoppio Prudente)",
            target_legs=2,
            min_prob=0.58,
            min_ev=-0.01,
            max_odds_total=2.65,
            stake_pct=0.02,
            reasons=reasons,
            badges=badges,
            tags_map=tags_map,
            exclude_risk_tags=True,
            max_leg_odds=2.10,
        ),
        "smart": _build_slip_from_pool(
            candidates,
            slip_name="SMART (Multipla Bilanciata +EV)",
            target_legs=4,
            min_prob=0.50,
            min_ev=-0.02,
            max_odds_total=7.50,
            stake_pct=0.01,
            reasons=reasons,
            badges=badges,
            tags_map=tags_map,
            max_leg_odds=2.60,
        ),
        "bomba": _build_slip_from_pool(
            candidates,
            slip_name="BOMBA (Alto Rischio Controllato)",
            target_legs=6,
            min_prob=0.42,
            min_ev=-0.03,
            max_odds_total=22.0,
            stake_pct=0.004,
            reasons=reasons,
            badges=badges,
            tags_map=tags_map,
        ),
        "superbomba": _build_slip_from_pool(
            candidates,
            slip_name="SUPERBOMBA (9 Eventi · Alto Moltiplicatore)",
            target_legs=9,
            min_prob=0.38,
            min_ev=-0.04,
            max_odds_total=120.0,
            stake_pct=0.002,
            reasons=reasons,
            badges=badges,
            tags_map=tags_map,
        ),
        "jackpot": _build_slip_from_pool(
            candidates,
            slip_name="JACKPOT (12 Eventi · Multipla Gigante)",
            target_legs=12,
            min_prob=0.35,
            min_ev=-0.05,
            max_odds_total=500.0,
            stake_pct=0.001,
            reasons=reasons,
            badges=badges,
            tags_map=tags_map,
        ),
    }

    sorted_props = sorted(props_signals, key=lambda s: float(s.get("model_prob") or 0.0), reverse=True)
    shots_props = [s for s in sorted_props if str(s.get("prop_type", "")).endswith("_SOT")][:12]
    cards_props = [s for s in sorted_props if "CARD" in str(s.get("prop_type", ""))][:12]
    scorers_props = [s for s in sorted_props if str(s.get("prop_type", "")) == "PLAYER_GOAL"][:12]

    strategy_cfg = cfg or get_strategy_config()
    profiles_data = build_profiles_payload(
        candidates,
        cfg=strategy_cfg,
        reasons=reasons,
        badges=badges,
        tags_map=tags_map,
    )

    calibrated_set = {str(lg).upper() for lg in (profiles_data.get("calibrated_leagues") or [])}
    top_pick_match_ids = {int(c["match_id"]) for c in ranked_candidates if c.get("match_id") is not None}
    cands_by_mid: dict[int, list[BetCandidate]] = {}
    for c in candidates:
        if c.match_id is not None:
            cands_by_mid.setdefault(int(c.match_id), []).append(c)

    enriched_matches: list[dict[str, Any]] = []
    seen_league_codes: set[str] = set()
    for ms_raw in (matches_summary or []):
        ms = dict(ms_raw)
        lg_code = str(ms.get("league") or "").upper()
        if lg_code:
            seen_league_codes.add(lg_code)
        mid_val = ms.get("match_id")
        mid_int = int(mid_val) if mid_val is not None else None
        ms["calibrated"] = lg_code in calibrated_set
        ms["is_top_pick"] = (mid_int is not None and mid_int in top_pick_match_ids)
        if not ms.get("best_model_pick"):
            mcands = cands_by_mid.get(mid_int, []) if mid_int is not None else []
            if mcands:
                best_c = max(mcands, key=lambda c: c.ev + 0.12 * c.model_prob)
                ms["best_model_pick"] = {
                    "match_id": best_c.match_id,
                    "league": lg_code,
                    "match_date": str(ms.get("match_date") or best_c.match_date),
                    "kickoff_time": str(ms.get("kickoff_time") or best_c.kickoff_time or ""),
                    "match": str(ms.get("match") or f"{best_c.home_team} - {best_c.away_team}"),
                    "market": best_c.market,
                    "selection": best_c.selection,
                    "odds": round(float(best_c.odds), 2),
                    "min_odds": round(float(best_c.min_odds), 2),
                    "model_prob": round(float(best_c.model_prob), 4),
                    "ev": round(float(best_c.ev), 4),
                    "sharp_fair_odds": best_c.sharp_fair_odds,
                    "sharp_edge_pct": best_c.sharp_edge_pct,
                    "market_vig_pct": best_c.market_vig_pct,
                    "vig_tier": _vig_tier(best_c.market_vig_pct),
                    "xg": str(ms.get("xg") or f"{best_c.expected_home_goals:.2f}-{best_c.expected_away_goals:.2f}"),
                    "has_real_odds": True,
                }
            else:
                p1 = float(ms.get("prob_1") or 0.0) / 100.0
                px = float(ms.get("prob_x") or 0.0) / 100.0
                p2 = float(ms.get("prob_2") or 0.0) / 100.0
                po25 = float(ms.get("prob_over25") or 0.0) / 100.0
                stat_opts = [
                    ("1X2", "HOME", p1),
                    ("1X2", "DRAW", px),
                    ("1X2", "AWAY", p2),
                    ("DOUBLE_CHANCE", "1X", p1 + px),
                    ("DOUBLE_CHANCE", "X2", px + p2),
                    ("TOTALS", "OVER_2.5", po25),
                    ("TOTALS", "UNDER_2.5", max(0.0, 1.0 - po25) if po25 > 0 else 0.0),
                ]
                stat_opts = [o for o in stat_opts if o[2] > 0.0]
                if stat_opts:
                    bal_opts = [o for o in stat_opts if 0.42 <= o[2] <= 0.85]
                    mk, sel, p_val = max(bal_opts if bal_opts else stat_opts, key=lambda x: x[2])
                    p_safe = max(0.05, p_val)
                    ms["best_model_pick"] = {
                        "match_id": mid_int,
                        "league": lg_code,
                        "match_date": str(ms.get("match_date") or ""),
                        "kickoff_time": str(ms.get("kickoff_time") or ""),
                        "match": str(ms.get("match") or ""),
                        "market": mk,
                        "selection": sel,
                        "odds": None,
                        "fair_odds": round(1.0 / p_safe, 2),
                        "min_odds": round((1.0 / p_safe) * 1.07, 2),
                        "model_prob": round(p_val, 4),
                        "ev": None,
                        "xg": str(ms.get("xg") or "-"),
                        "has_real_odds": False,
                    }
        enriched_matches.append(ms)

    league_priority = ["I1", "E0", "SP1", "D1", "I2", "F1", "UCL", "UEL", "E1", "N1", "P1", "B1"]
    active_leagues = [lg for lg in league_priority if lg in seen_league_codes] + sorted(
        lg for lg in seen_league_codes if lg not in league_priority
    )

    return {
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "default_mode": profiles_data["default_mode"],
        "matches_count": len(enriched_matches),
        "active_leagues": active_leagues,
        "singles": singles,
        "watchlist_candidates": watchlist_candidates,
        "presets": {k: v for k, v in presets.items() if v is not None},
        "ranked_candidates": ranked_candidates,
        "match_alternatives": match_alternatives,
        "fair_markets": fair_markets_by_match,
        "calibrated_leagues": profiles_data["calibrated_leagues"],
        "profiles_config": profiles_data["profiles_config"],
        "profile_slips": profiles_data["profile_slips"],
        "profile_singles": profiles_data["profile_singles"],
        "match_profile_picks": profiles_data["match_profile_picks"],
        "radar": {
            "sharp_signals": radar.get("sharp_signals", []),
            "trap_alerts": radar.get("trap_alerts", []),
            "undervalued_teams": radar.get("undervalued_teams", []),
            "overperforming_teams": radar.get("overperforming_teams", []),
        },
        "props": {
            "shots": shots_props,
            "cards": cards_props,
            "scorers": scorers_props,
            "all": sorted_props[:36],
        },
        "dossiers": match_dossiers,
        "matches": enriched_matches,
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
