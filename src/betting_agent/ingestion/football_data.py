"""Football-Data.co.uk historical CSV downloader and parser (Serie A, Serie B, Top EU)."""

from __future__ import annotations

import csv
import io
import time
import urllib.error
import urllib.request
from datetime import datetime

from betting_agent.db.store import MatchRecord
from betting_agent.ingestion.team_names import normalize_team_name

BASE_URL = "https://www.football-data.co.uk/mmz4281/{season}/{league_code}.csv"


def _to_int(val: str | None) -> int | None:
    if val is None or val.strip() == "":
        return None
    try:
        return int(float(val.strip()))
    except ValueError:
        return None


def _to_float(val: str | None) -> float | None:
    if val is None or val.strip() == "":
        return None
    try:
        f = float(val.strip())
        return f if f > 1.0 else None
    except ValueError:
        return None


def _parse_fd_date(raw: str) -> str:
    raw = raw.strip()
    for fmt in ("%d/%m/%Y", "%d/%m/%y", "%Y-%m-%d"):
        try:
            return datetime.strptime(raw, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return raw


def parse_football_data_csv(csv_text: str, league_code: str, season: str) -> list[MatchRecord]:
    """Parse raw Football-Data.co.uk CSV text into MatchRecord objects."""
    records: list[MatchRecord] = []
    reader = csv.DictReader(io.StringIO(csv_text))
    for row in reader:
        home_raw = (row.get("HomeTeam") or "").strip()
        away_raw = (row.get("AwayTeam") or "").strip()
        date_raw = (row.get("Date") or "").strip()
        if not home_raw or not away_raw or not date_raw:
            continue

        hg = _to_int(row.get("FTHG"))
        ag = _to_int(row.get("FTAG"))
        status = "FINISHED" if (hg is not None and ag is not None) else "SCHEDULED"

        odds_h = _to_float(row.get("B365H")) or _to_float(row.get("AvgH"))
        odds_d = _to_float(row.get("B365D")) or _to_float(row.get("AvgD"))
        odds_a = _to_float(row.get("B365A")) or _to_float(row.get("AvgA"))

        sharp_h = _to_float(row.get("PSH")) or _to_float(row.get("PSCH"))
        sharp_d = _to_float(row.get("PSD")) or _to_float(row.get("PSCD"))
        sharp_a = _to_float(row.get("PSA")) or _to_float(row.get("PSCA"))

        odds_o25 = _to_float(row.get("B365>2.5")) or _to_float(row.get("Avg>2.5"))
        odds_u25 = _to_float(row.get("B365<2.5")) or _to_float(row.get("Avg<2.5"))

        records.append(
            MatchRecord(
                league_code=league_code,
                season=season,
                match_date=_parse_fd_date(date_raw),
                home_team=normalize_team_name(home_raw),
                away_team=normalize_team_name(away_raw),
                status=status,
                home_goals=hg,
                away_goals=ag,
                home_shots=_to_int(row.get("HS")),
                away_shots=_to_int(row.get("AS")),
                home_shots_on_target=_to_int(row.get("HST")),
                away_shots_on_target=_to_int(row.get("AST")),
                home_corners=_to_int(row.get("HC")),
                away_corners=_to_int(row.get("AC")),
                home_yellow=_to_int(row.get("HY")),
                away_yellow=_to_int(row.get("AY")),
                home_red=_to_int(row.get("HR")),
                away_red=_to_int(row.get("AR")),
                home_fouls=_to_int(row.get("HF")),
                away_fouls=_to_int(row.get("AF")),
                referee=(row.get("Referee") or "").strip() or None,
                odds_home=odds_h,
                odds_draw=odds_d,
                odds_away=odds_a,
                odds_over25=odds_o25,
                odds_under25=odds_u25,
                sharp_home=sharp_h,
                sharp_draw=sharp_d,
                sharp_away=sharp_a,
            )
        )
    return records


def fetch_football_data_season(
    league_code: str,
    season: str,
    timeout: float = 20.0,
    retries: int = 2,
) -> list[MatchRecord]:
    """Download and parse a season CSV from Football-Data.co.uk with transient SSL/network retry."""
    url = BASE_URL.format(season=season, league_code=league_code)
    req = urllib.request.Request(url, headers={"User-Agent": "DeepAnalysisBettingAgent/0.1"})
    raw_bytes: bytes | None = None
    last_exc: Exception | None = None
    attempts = max(1, int(retries))
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw_bytes = resp.read()
            break
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_exc = exc
            if attempt + 1 < attempts:
                time.sleep(1.5)
    if raw_bytes is None:
        raise last_exc if last_exc is not None else RuntimeError(f"Failed to fetch {url}")
    text = raw_bytes.decode("utf-8", errors="replace")
    return parse_football_data_csv(text, league_code=league_code, season=season)
