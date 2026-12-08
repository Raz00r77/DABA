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


def parse_understat_html(html: str) -> list[UnderstatMatchXG]:
    """Extract datesData JSON from an Understat league page."""
    match = re.search(r"datesData\s*=\s*JSON\.parse\('([^']+)'\)", html)
    if not match:
        return []
    encoded = match.group(1)
    decoded = encoded.encode("utf-8").decode("unicode_escape")
    data = json.loads(decoded)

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


def fetch_understat_season_xg(slug: str, season_code: str, timeout: float = 20.0) -> list[UnderstatMatchXG]:
    year = season_code_to_understat_year(season_code)
    url = UNDERSTAT_URL.format(slug=slug, year=year)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        html = resp.read().decode("utf-8", errors="replace")
    return parse_understat_html(html)
