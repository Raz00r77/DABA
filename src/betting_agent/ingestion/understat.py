"""Understat xG data parser for Serie A and top European leagues."""

from __future__ import annotations

import json
import re
import urllib.request
from dataclasses import dataclass

from betting_agent.ingestion.team_names import normalize_team_name

UNDERSTAT_URL = "https://understat.com/league/{slug}/{year}"


@dataclass
class UnderstatMatchXG:
    match_date: str  # YYYY-MM-DD
    home_team: str
    away_team: str
    home_xg: float
    away_xg: float


def season_code_to_understat_year(season_code: str) -> str:
    """Convert '2324' -> '2023'."""
    return f"20{season_code[:2]}"


def _extract_understat_json_var(html: str, var_name: str) -> Any:
    match = re.search(rf"{re.escape(var_name)}\s*=\s*JSON\.parse\('([^']+)'\)", html)
    if not match:
        return None
    encoded = match.group(1)
    decoded = encoded.encode("utf-8").decode("unicode_escape")
    return json.loads(decoded)


def parse_understat_html(html: str) -> list[UnderstatMatchXG]:
    """Extract datesData JSON from an Understat league page."""
    data = _extract_understat_json_var(html, "datesData")
    if not data:
        return []

    results: list[UnderstatMatchXG] = []
    for item in data:
        if not item.get("isResult"):
            continue
        dt_str = str(item.get("datetime", ""))[:10]
        h_title = item.get("h", {}).get("title", "")
        a_title = item.get("a", {}).get("title", "")
        xg_obj = item.get("xG", {})
        try:
            h_xg = float(xg_obj.get("h"))
            a_xg = float(xg_obj.get("a"))
        except (TypeError, ValueError):
            continue
        results.append(
            UnderstatMatchXG(
                match_date=dt_str,
                home_team=normalize_team_name(h_title),
                away_team=normalize_team_name(a_title),
                home_xg=h_xg,
                away_xg=a_xg,
            )
        )
    return results


def parse_understat_teams_data(html: str, league_code: str, season: str) -> list[dict]:
    """Extract per-team tactical PPDA & deep completions from Understat teamsData."""
    data = _extract_understat_json_var(html, "teamsData")
    if not isinstance(data, dict):
        return []
    out: list[dict] = []
    for _team_id, info in data.items():
        if not isinstance(info, dict):
            continue
        title = normalize_team_name(str(info.get("title", "")))
        hist = info.get("history") or []
        if not title or not hist:
            continue
        ppda_vals: list[float] = []
        deep_vals: list[float] = []
        for h in hist:
            ppda_obj = h.get("ppda") or {}
            att = float(ppda_obj.get("att") or 0.0)
            dfn = float(ppda_obj.get("def") or 0.0)
            if dfn > 0:
                ppda_vals.append(min(30.0, att / dfn))
            if h.get("deep") is not None:
                deep_vals.append(float(h["deep"]))
        avg_ppda = round(sum(ppda_vals) / len(ppda_vals), 2) if ppda_vals else 10.0
        avg_deep = round(sum(deep_vals) / len(deep_vals), 2) if deep_vals else 0.0
        out.append(
            {
                "team_name": title,
                "league_code": league_code,
                "season": season,
                "ppda": avg_ppda,
                "deep_completions": avg_deep,
            }
        )
    return out


def parse_understat_players_data(html: str, league_code: str, season: str) -> list[dict]:
    """Extract per-player season shooting/disciplinary per-90 stats from Understat playersData."""
    data = _extract_understat_json_var(html, "playersData")
    if not isinstance(data, list):
        return []
    out: list[dict] = []
    for p in data:
        if not isinstance(p, dict):
            continue
        name = str(p.get("player_name") or "").strip()
        raw_team = str(p.get("team_title") or "").split(",")[0].strip()
        team = normalize_team_name(raw_team) if raw_team else ""
        if not name or not team:
            continue
        minutes = int(float(p.get("time") or 0))
        games = int(float(p.get("games") or 0))
        if minutes < 90 or games < 1:
            continue
        nineties = max(1.0, minutes / 90.0)
        shots = float(p.get("shots") or 0.0)
        xg = float(p.get("xG") or 0.0)
        yc = float(p.get("yellow_cards") or 0.0)
        rc = float(p.get("red_cards") or 0.0)
        shots_90 = round(shots / nineties, 3)
        # Conservative baseline SoT conversion when exact SoT is not yet enriched by API-Football
        sot_90 = round(shots_90 * 0.36, 3)
        pos_raw = str(p.get("position") or "M").strip().upper()
        pos = pos_raw[0] if pos_raw else "M"
        out.append(
            {
                "player_name": name,
                "team_name": team,
                "league_code": league_code,
                "season": season,
                "position": pos,
                "appearances": games,
                "minutes_played": minutes,
                "shots_per90": shots_90,
                "sot_per90": sot_90,
                "xg_per90": round(xg / nineties, 3),
                "fouls_committed_per90": 0.0,
                "fouls_drawn_per90": 0.0,
                "yellow_per90": round(yc / nineties, 3),
                "red_per90": round(rc / nineties, 3),
                "is_regular_starter": minutes >= 270 and (minutes / max(1, games)) >= 55.0,
            }
        )
    return out


def fetch_understat_season_bundle(
    slug: str,
    league_code: str,
    season_code: str,
    timeout: float = 20.0,
) -> tuple[list[UnderstatMatchXG], list[dict], list[dict]]:
    """Download Understat league page ONCE and return (matches_xg, teams_tactics, players_stats)."""
    year = season_code_to_understat_year(season_code)
    url = UNDERSTAT_URL.format(slug=slug, year=year)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        html = resp.read().decode("utf-8", errors="replace")
    return (
        parse_understat_html(html),
        parse_understat_teams_data(html, league_code=league_code, season=season_code),
        parse_understat_players_data(html, league_code=league_code, season=season_code),
    )


def fetch_understat_season_xg(slug: str, season_code: str, timeout: float = 20.0) -> list[UnderstatMatchXG]:
    year = season_code_to_understat_year(season_code)
    url = UNDERSTAT_URL.format(slug=slug, year=year)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        html = resp.read().decode("utf-8", errors="replace")
    return parse_understat_html(html)
