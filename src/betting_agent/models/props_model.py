"""Granular Quantitative Models: Referees, Department Ratings, and Team/Player Props (Pure-Stdlib)."""

from __future__ import annotations

import math
from collections import defaultdict
from typing import Any


def _poisson_pmf(k: int, lam: float) -> float:
    if lam <= 0.0:
        return 1.0 if k == 0 else 0.0
    return math.exp(-lam + k * math.log(lam) - math.lgamma(k + 1))


def poisson_prob_over(line: float, lam: float) -> float:
    """Return P(X > line) for integer X ~ Poisson(lam)."""
    cutoff = int(math.floor(line))
    cdf = sum(_poisson_pmf(k, lam) for k in range(max(0, cutoff + 1)))
    return max(0.0, min(1.0, 1.0 - cdf))


def min_fair_odds_for_prob(prob: float, edge_buffer: float = 0.03) -> float:
    """Return minimum decimal odds needed for +edge_buffer EV."""
    if prob <= 0.05:
        return 99.0
    return round((1.0 + edge_buffer) / prob, 2)


def build_referee_profiles(
    finished_matches: list[dict[str, Any]],
    prior_n: float = 8.0,
) -> list[dict[str, Any]]:
    """Aggregate referee fouls/cards averages with Bayesian shrinkage toward league baseline."""
    by_ref: dict[str, dict[str, Any]] = {}
    league_yellows: dict[str, list[float]] = defaultdict(list)
    league_fouls: dict[str, list[float]] = defaultdict(list)

    for m in finished_matches:
        hy, ay = m.get("home_yellow"), m.get("away_yellow")
        hf, af = m.get("home_fouls"), m.get("away_fouls")
        hr, ar = m.get("home_red") or 0, m.get("away_red") or 0
        lg = str(m.get("league_code") or "")
        if hy is not None and ay is not None:
            tot_y = float(int(hy) + int(ay))
            league_yellows[lg].append(tot_y)
        if hf is not None and af is not None:
            tot_f = float(int(hf) + int(af))
            league_fouls[lg].append(tot_f)

        ref = str(m.get("referee") or "").strip()
        if not ref:
            continue
        b = by_ref.setdefault(
            ref,
            {"league_code": lg, "n": 0, "fouls": 0.0, "n_fouls": 0, "yellow": 0.0, "n_y": 0, "red": 0.0},
        )
        b["n"] += 1
        if lg:
            b["league_code"] = lg
        if hf is not None and af is not None:
            b["fouls"] += float(int(hf) + int(af))
            b["n_fouls"] += 1
        if hy is not None and ay is not None:
            b["yellow"] += float(int(hy) + int(ay))
            b["n_y"] += 1
        b["red"] += float(int(hr) + int(ar))

    # Global fallback averages
    all_y = [v for vals in league_yellows.values() for v in vals]
    global_avg_y = (sum(all_y) / len(all_y)) if all_y else 4.2
    all_f = [v for vals in league_fouls.values() for v in vals]
    global_avg_f = (sum(all_f) / len(all_f)) if all_f else 24.0

    profiles: list[dict[str, Any]] = []
    for ref_name, b in by_ref.items():
        lg = b["league_code"]
        lg_ys = league_yellows.get(lg) or all_y
        lg_avg_y = (sum(lg_ys) / len(lg_ys)) if lg_ys else global_avg_y
        if len(lg_ys) >= 5:
            var_y = sum((v - lg_avg_y) ** 2 for v in lg_ys) / len(lg_ys)
            lg_std_y = max(0.6, math.sqrt(var_y))
        else:
            lg_std_y = 1.6

        lg_fs = league_fouls.get(lg) or all_f
        lg_avg_f = (sum(lg_fs) / len(lg_fs)) if lg_fs else global_avg_f

        n_y = b["n_y"]
        shrunk_y = ((b["yellow"] + prior_n * lg_avg_y) / (n_y + prior_n)) if n_y > 0 else lg_avg_y
        n_f = b["n_fouls"]
        shrunk_f = ((b["fouls"] + prior_n * lg_avg_f) / (n_f + prior_n)) if n_f > 0 else lg_avg_f
        avg_r = b["red"] / max(1, b["n"])
        sev = max(-2.0, min(2.0, (shrunk_y - lg_avg_y) / lg_std_y))

        profiles.append(
            {
                "referee_name": ref_name,
                "league_code": lg,
                "matches_count": b["n"],
                "avg_fouls": round(shrunk_f, 2),
                "avg_yellow": round(shrunk_y, 2),
                "avg_red": round(avg_r, 3),
                "severity_index": round(sev, 3),
            }
        )

    profiles.sort(key=lambda r: r["matches_count"], reverse=True)
    return profiles


def build_team_department_metrics(
    finished_matches: list[dict[str, Any]],
    understat_tactics: list[dict[str, Any]] | None = None,
    window: int = 16,
) -> list[dict[str, Any]]:
    """Compute rolling Attack, Midfield, and Defense department indices & per-90 rates."""
    ordered = sorted(
        [m for m in finished_matches if m.get("home_goals") is not None and m.get("away_goals") is not None],
        key=lambda x: (str(x["match_date"]), x.get("id", 0)),
    )

    tactics_by_team: dict[str, dict[str, Any]] = {}
    if understat_tactics:
        for t in understat_tactics:
            tactics_by_team[str(t["team_name"])] = t

    team_games: dict[str, list[dict[str, Any]]] = defaultdict(list)
    team_meta: dict[str, tuple[str, str]] = {}

    for m in ordered:
        lg = str(m.get("league_code") or "")
        season = str(m.get("season") or "2627")
        ht = str(m["home_team"])
        at = str(m["away_team"])
        if lg not in ("UCL", "UEL"):
            team_meta[ht] = (lg, season)
            team_meta[at] = (lg, season)

        h_xg = float(m["home_xg"]) if m.get("home_xg") is not None else float(m["home_goals"])
        a_xg = float(m["away_xg"]) if m.get("away_xg") is not None else float(m["away_goals"])

        team_games[ht].append(
            {
                "sf": float(m["home_shots"]) if m.get("home_shots") is not None else None,
                "sa": float(m["away_shots"]) if m.get("away_shots") is not None else None,
                "sotf": float(m["home_shots_on_target"]) if m.get("home_shots_on_target") is not None else None,
                "sota": float(m["away_shots_on_target"]) if m.get("away_shots_on_target") is not None else None,
                "ff": float(m["home_fouls"]) if m.get("home_fouls") is not None else None,
                "fd": float(m["away_fouls"]) if m.get("away_fouls") is not None else None,
                "yc": float(m["home_yellow"]) if m.get("home_yellow") is not None else None,
                "xgf": h_xg,
                "xga": a_xg,
            }
        )
        team_games[at].append(
            {
                "sf": float(m["away_shots"]) if m.get("away_shots") is not None else None,
                "sa": float(m["home_shots"]) if m.get("home_shots") is not None else None,
                "sotf": float(m["away_shots_on_target"]) if m.get("away_shots_on_target") is not None else None,
                "sota": float(m["home_shots_on_target"]) if m.get("home_shots_on_target") is not None else None,
                "ff": float(m["away_fouls"]) if m.get("away_fouls") is not None else None,
                "fd": float(m["home_fouls"]) if m.get("home_fouls") is not None else None,
                "yc": float(m["away_yellow"]) if m.get("away_yellow") is not None else None,
                "xgf": a_xg,
                "xga": h_xg,
            }
        )

    def _avg(vals: list[float | None], default: float) -> float:
        clean = [v for v in vals if v is not None]
        return (sum(clean) / len(clean)) if clean else default

    results: list[dict[str, Any]] = []
    for team, games in team_games.items():
        recent = games[-window:]
        if len(recent) < 3:
            continue
        lg, season = team_meta.get(team, ("", "2627"))
        tac = tactics_by_team.get(team, {})
        ppda = float(tac.get("ppda", 10.5))
        deep = float(tac.get("deep_completions", 5.5))

        sf90 = _avg([g["sf"] for g in recent], 12.0)
        sotf90 = _avg([g["sotf"] for g in recent], 4.2)
        sa90 = _avg([g["sa"] for g in recent], 12.0)
        sota90 = _avg([g["sota"] for g in recent], 4.2)
        ff90 = _avg([g["ff"] for g in recent], 12.0)
        fd90 = _avg([g["fd"] for g in recent], 11.5)
        cards90 = _avg([g["yc"] for g in recent], 2.1)
        xgf90 = _avg([g["xgf"] for g in recent], 1.35)
        xga90 = _avg([g["xga"] for g in recent], 1.30)

        # Normalized 0..100 department ratings centered around ~50
        att_raw = 50.0 + (xgf90 - 1.35) * 22.0 + (sotf90 - 4.2) * 5.0
        mid_raw = 50.0 + (10.5 - ppda) * 3.0 + (deep - 5.5) * 2.2 + (sf90 - sa90) * 1.4
        def_raw = 50.0 + (1.30 - xga90) * 22.0 + (4.2 - sota90) * 5.0

        results.append(
            {
                "team_name": team,
                "league_code": lg,
                "season": str(tac.get("season") or season),
                "ppda": round(ppda, 2),
                "deep_completions": round(deep, 2),
                "shots_for_90": round(sf90, 2),
                "sot_for_90": round(sotf90, 2),
                "shots_against_90": round(sa90, 2),
                "sot_against_90": round(sota90, 2),
                "fouls_for_90": round(ff90, 2),
                "fouls_drawn_90": round(fd90, 2),
                "cards_for_90": round(cards90, 2),
                "attack_rating": round(max(15.0, min(95.0, att_raw)), 1),
                "midfield_rating": round(max(15.0, min(95.0, mid_raw)), 1),
                "defense_rating": round(max(15.0, min(95.0, def_raw)), 1),
            }
        )
    return results


def generate_match_props_and_profile(
    match_row: dict[str, Any],
    home_metrics: dict[str, Any] | None,
    away_metrics: dict[str, Any] | None,
    home_players: list[dict[str, Any]] | None = None,
    away_players: list[dict[str, Any]] | None = None,
    referee_profile: dict[str, Any] | None = None,
    pred_summary: dict[str, Any] | None = None,
    is_heavy_weather: bool = False,
    expected_home_goals: float | None = None,
    expected_away_goals: float | None = None,
) -> dict[str, Any]:
    """Compute granular department dossier + Team/Player Props signals for a single upcoming match."""
    m_id = int(match_row["id"])
    lg = str(match_row.get("league_code") or "")
    m_date = str(match_row.get("match_date") or "")[:10]
    ht = str(match_row["home_team"])
    at = str(match_row["away_team"])
    match_lbl = f"{ht} - {at}"

    hm = home_metrics or {
        "attack_rating": 50.0, "midfield_rating": 50.0, "defense_rating": 50.0,
        "ppda": 10.5, "sot_for_90": 4.2, "sot_against_90": 4.2, "cards_for_90": 2.1, "fouls_for_90": 12.0,
    }
    am = away_metrics or {
        "attack_rating": 50.0, "midfield_rating": 50.0, "defense_rating": 50.0,
        "ppda": 10.5, "sot_for_90": 4.2, "sot_against_90": 4.2, "cards_for_90": 2.1, "fouls_for_90": 12.0,
    }

    signals: list[dict[str, Any]] = []
    weather_mult = 0.92 if is_heavy_weather else 1.0

    # 1. Team Shots on Target (TEAM_SOT)
    lam_h_sot = max(1.5, 0.52 * (float(hm["sot_for_90"]) + float(am["sot_against_90"])) * 1.06 * weather_mult)
    lam_a_sot = max(1.2, 0.52 * (float(am["sot_for_90"]) + float(hm["sot_against_90"])) * 0.94 * weather_mult)

    team_props_summary: list[dict[str, Any]] = []
    for team_name, lam_sot, opp_sot_conceded in (
        (ht, lam_h_sot, float(am["sot_against_90"])),
        (at, lam_a_sot, float(hm["sot_against_90"])),
    ):
        for line in (3.5, 4.5):
            p_over = poisson_prob_over(line, lam_sot)
            if 0.56 <= p_over <= 0.85:
                fair_odds = min_fair_odds_for_prob(p_over, edge_buffer=0.03)
                sig = {
                    "match_id": m_id,
                    "league": lg,
                    "match_date": m_date,
                    "match": match_lbl,
                    "prop_type": "TEAM_SOT",
                    "subject_name": team_name,
                    "line": line,
                    "selection": f"Over {line} Tiri in Porta ({team_name})",
                    "expected_mean": round(lam_sot, 2),
                    "model_prob": round(p_over, 4),
                    "min_fair_odds": fair_odds,
                    "rationale": f"{team_name} attesa a {lam_sot:.1f} tiri in porta contro difesa che ne concede {opp_sot_conceded:.1f}/90'.",
                }
                signals.append(sig)
                team_props_summary.append(sig)
                break  # 1 clean primary SoT line per team

    # 2. Referee & Match Cards (MATCH_CARDS)
    ref_name = str((referee_profile or {}).get("referee_name") or match_row.get("referee") or "Non designato")
    ref_sev = float((referee_profile or {}).get("severity_index") or 0.0)
    ref_avg_y = float((referee_profile or {}).get("avg_yellow") or 4.2)
    ref_avg_f = float((referee_profile or {}).get("avg_fouls") or 24.0)
    ref_mult = max(0.78, min(1.30, 1.0 + 0.12 * ref_sev))

    lam_cards = max(1.8, (float(hm["cards_for_90"]) + float(am["cards_for_90"])) * ref_mult)
    for line in (3.5, 4.5):
        p_cards = poisson_prob_over(line, lam_cards)
        if p_cards >= 0.56:
            fair_odds = min_fair_odds_for_prob(p_cards, edge_buffer=0.03)
            sig = {
                "match_id": m_id,
                "league": lg,
                "match_date": m_date,
                "match": match_lbl,
                "prop_type": "MATCH_CARDS",
                "subject_name": match_lbl,
                "line": line,
                "selection": f"Over {line} Cartellini Gialli Totali",
                "expected_mean": round(lam_cards, 2),
                "model_prob": round(p_cards, 4),
                "min_fair_odds": fair_odds,
                "rationale": (
                    f"Media combinata alta ({float(hm['cards_for_90']) + float(am['cards_for_90']):.1f} gialli/90')"
                    + (f" con arbitro {ref_name} (media {ref_avg_y:.1f} gialli)." if ref_name != "Non designato" else ".")
                ),
            }
            signals.append(sig)
            break

    # 3. Player Shots on Target (PLAYER_SOT), Anytime Goalscorers (PLAYER_GOAL) & Player Card Risk (PLAYER_CARD)
    top_shooters: list[dict[str, Any]] = []
    top_scorers: list[dict[str, Any]] = []
    card_risks: list[dict[str, Any]] = []

    exp_h_goals = float(expected_home_goals) if expected_home_goals is not None else max(0.7, 1.35 * (float(hm["attack_rating"]) / 50.0) * (50.0 / max(25.0, float(am["defense_rating"]))))
    exp_a_goals = float(expected_away_goals) if expected_away_goals is not None else max(0.6, 1.15 * (float(am["attack_rating"]) / 50.0) * (50.0 / max(25.0, float(hm["defense_rating"]))))

    for team_name, players, opp_metrics, team_xg_exp in (
        (ht, home_players or [], am, exp_h_goals),
        (at, away_players or [], hm, exp_a_goals),
    ):
        opp_sot_factor = max(0.75, min(1.35, float(opp_metrics["sot_against_90"]) / 4.2))
        opp_foul_factor = max(0.80, min(1.30, float(opp_metrics["fouls_for_90"]) / 12.0))

        # Candidates for shots on target
        shooters = [
            p for p in players
            if int(p.get("minutes_played") or 0) >= 270 and float(p.get("sot_per90") or 0.0) >= 0.45
        ]
        shooters.sort(key=lambda p: float(p.get("sot_per90") or 0.0), reverse=True)
        for p in shooters[:2]:
            lam_p_sot = float(p["sot_per90"]) * opp_sot_factor * weather_mult
            line = 1.5 if lam_p_sot >= 1.75 else 0.5
            prob_sot = poisson_prob_over(line, lam_p_sot)
            fair_odds = min_fair_odds_for_prob(prob_sot, edge_buffer=0.04)
            p_entry = {
                "player": str(p["player_name"]),
                "team": team_name,
                "sot_per90": round(float(p["sot_per90"]), 2),
                "expected_sot": round(lam_p_sot, 2),
                "line": line,
                "prob": round(prob_sot, 4),
                "min_fair_odds": fair_odds,
            }
            top_shooters.append(p_entry)
            if prob_sot >= 0.57:
                signals.append(
                    {
                        "match_id": m_id,
                        "league": lg,
                        "match_date": m_date,
                        "match": match_lbl,
                        "prop_type": "PLAYER_SOT",
                        "subject_name": str(p["player_name"]),
                        "line": line,
                        "selection": f"{p['player_name']} ({team_name}): Over {line} Tiri in Porta",
                        "expected_mean": round(lam_p_sot, 2),
                        "model_prob": round(prob_sot, 4),
                        "min_fair_odds": fair_odds,
                        "rationale": f"{p['player_name']} viaggia a {float(p['sot_per90']):.2f} SoT/90' contro difesa da {float(opp_metrics['sot_against_90']):.1f} tiri concessi.",
                    }
                )

        # Candidates for anytime goalscorer (PLAYER_GOAL) from Understat xg_per90
        scorer_cands = [
            p for p in players
            if int(p.get("minutes_played") or 0) >= 270 and float(p.get("xg_per90") or 0.0) >= 0.18
        ]
        scorer_cands.sort(key=lambda p: float(p.get("xg_per90") or 0.0), reverse=True)
        team_goal_mult = max(0.65, min(1.65, team_xg_exp / 1.35))
        for p in scorer_cands[:2]:
            is_starter = int(p.get("is_regular_starter") or 0) == 1 or int(p.get("minutes_played") or 0) >= 540
            starter_factor = 0.88 if is_starter else 0.74
            lam_goal = float(p["xg_per90"]) * starter_factor * team_goal_mult * weather_mult
            prob_goal = max(0.0, min(0.80, 1.0 - math.exp(-lam_goal)))
            fair_goal_odds = min_fair_odds_for_prob(prob_goal, edge_buffer=0.05)
            g_entry = {
                "player": str(p["player_name"]),
                "team": team_name,
                "xg_per90": round(float(p["xg_per90"]), 2),
                "expected_goals": round(lam_goal, 2),
                "prob": round(prob_goal, 4),
                "min_fair_odds": fair_goal_odds,
            }
            top_scorers.append(g_entry)
            if prob_goal >= 0.28:
                signals.append(
                    {
                        "match_id": m_id,
                        "league": lg,
                        "match_date": m_date,
                        "match": match_lbl,
                        "prop_type": "PLAYER_GOAL",
                        "subject_name": str(p["player_name"]),
                        "line": 0.5,
                        "selection": f"{p['player_name']} ({team_name}): Marcatore Sì (90')",
                        "expected_mean": round(lam_goal, 2),
                        "model_prob": round(prob_goal, 4),
                        "min_fair_odds": fair_goal_odds,
                        "rationale": f"{p['player_name']} viaggia a {float(p['xg_per90']):.2f} xG/90' (xG squadra attesi {team_xg_exp:.2f}).",
                    }
                )

        # Candidates for card risk
        card_cands = [
            p for p in players
            if int(p.get("minutes_played") or 0) >= 270 and float(p.get("yellow_per90") or 0.0) >= 0.22
        ]
        card_cands.sort(key=lambda p: float(p.get("yellow_per90") or 0.0), reverse=True)
        for p in card_cands[:2]:
            lam_p_card = float(p["yellow_per90"]) * ref_mult * opp_foul_factor
            prob_card = max(0.0, min(0.85, 1.0 - math.exp(-lam_p_card)))
            fair_odds = min_fair_odds_for_prob(prob_card, edge_buffer=0.04)
            c_entry = {
                "player": str(p["player_name"]),
                "team": team_name,
                "yellow_per90": round(float(p["yellow_per90"]), 2),
                "prob": round(prob_card, 4),
                "min_fair_odds": fair_odds,
            }
            card_risks.append(c_entry)
            if prob_card >= 0.34:
                signals.append(
                    {
                        "match_id": m_id,
                        "league": lg,
                        "match_date": m_date,
                        "match": match_lbl,
                        "prop_type": "PLAYER_CARD",
                        "subject_name": str(p["player_name"]),
                        "line": 0.5,
                        "selection": f"{p['player_name']} ({team_name}): Ammonito Sì",
                        "expected_mean": round(lam_p_card, 2),
                        "model_prob": round(prob_card, 4),
                        "min_fair_odds": fair_odds,
                        "rationale": f"{p['player_name']} riceve {float(p['yellow_per90']):.2f} gialli/90' (arbitro {ref_name}).",
                    }
                )

    badges: list[str] = []
    if ref_sev >= 0.55:
        badges.append("🟨 Arbitro Severo")
    elif ref_sev <= -0.55:
        badges.append("🟢 Arbitro Permissivo")
    if (lam_h_sot + lam_a_sot) >= 9.5:
        badges.append("🎯 Gara ad Alto Volume Tiri")

    dossier = {
        "match_id": m_id,
        "league": lg,
        "match_date": m_date,
        "match": match_lbl,
        "probs": pred_summary or {},
        "badges": badges,
        "departments": {
            "home": {
                "team": ht,
                "attack": float(hm["attack_rating"]),
                "midfield": float(hm["midfield_rating"]),
                "defense": float(hm["defense_rating"]),
                "ppda": float(hm["ppda"]),
                "sot_for_90": float(hm["sot_for_90"]),
                "sot_against_90": float(hm["sot_against_90"]),
            },
            "away": {
                "team": at,
                "attack": float(am["attack_rating"]),
                "midfield": float(am["midfield_rating"]),
                "defense": float(am["defense_rating"]),
                "ppda": float(am["ppda"]),
                "sot_for_90": float(am["sot_for_90"]),
                "sot_against_90": float(am["sot_against_90"]),
            },
        },
        "referee": {
            "name": ref_name,
            "avg_yellow": round(ref_avg_y, 2),
            "avg_fouls": round(ref_avg_f, 1),
            "severity_index": round(ref_sev, 2),
            "expected_match_cards": round(lam_cards, 2),
        },
        "team_props": team_props_summary,
        "top_shooters": sorted(top_shooters, key=lambda x: x["prob"], reverse=True)[:4],
        "top_scorers": sorted(top_scorers, key=lambda x: x["prob"], reverse=True)[:4],
        "card_risks": sorted(card_risks, key=lambda x: x["prob"], reverse=True)[:4],
    }

    return {"signals": signals, "dossier": dossier}
