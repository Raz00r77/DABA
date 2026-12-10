"""API-Football free-tier client (100 req/day) for fixtures, injuries, and T-65m lineups."""

from __future__ import annotations

import json
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Any

from betting_agent.db.store import BettingStore


class ApiFootballClient:
    BASE_URL = "https://v3.football.api-sports.io"

    def __init__(
        self,
        api_key: str,
        store: BettingStore | None = None,
        daily_limit: int = 100,
        reserve: int = 10,
    ) -> None:
        self.api_key = api_key
        self.store = store
        self.daily_limit = daily_limit
        self.reserve = reserve

    def _has_budget(self) -> bool:
        if not self.store:
            return True
        today_start = datetime.now(timezone.utc).strftime("%Y-%m-%dT00:00:00")
        used = self.store.get_api_credits_used("api_football", today_start)
        return (used + 1) <= (self.daily_limit - self.reserve)

    def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        if not self.api_key or not self._has_budget():
            return {"response": []}
        qs = urllib.parse.urlencode(params)
        url = f"{self.BASE_URL}{path}?{qs}"
        req = urllib.request.Request(
            url,
            headers={
                "x-apisports-key": self.api_key,
                "User-Agent": "DeepAnalysisBettingAgent/0.1",
            },
        )
        with urllib.request.urlopen(req, timeout=20.0) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if self.store:
            self.store.log_api_call("api_football", credits_used=1, endpoint=path)
        return data

    def fetch_injuries(self, fixture_id: int) -> list[dict[str, Any]]:
        data = self._get("/injuries", {"fixture": fixture_id})
        return list(data.get("response", []))

    def fetch_lineups(self, fixture_id: int) -> list[dict[str, Any]]:
        data = self._get("/fixtures/lineups", {"fixture": fixture_id})
        return list(data.get("response", []))

    def fetch_upcoming_fixtures(self, league_id: int, season: int, next_n: int = 10) -> list[dict[str, Any]]:
        data = self._get("/fixtures", {"league": league_id, "season": season, "next": next_n})
        return list(data.get("response", []))

    def fetch_fixture_players(self, fixture_id: int) -> list[dict[str, Any]]:
        data = self._get("/fixtures/players", {"fixture": fixture_id})
        return list(data.get("response", []))

    def fetch_team_players(self, team_id: int, season: int) -> list[dict[str, Any]]:
        data = self._get("/players", {"team": team_id, "season": season})
        return list(data.get("response", []))
