"""Abstract OddsProvider interface and The Odds API free-tier client."""

from __future__ import annotations

import json
import statistics
import time
import urllib.error
import urllib.parse
import urllib.request
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from betting_agent.db.store import BettingStore, MatchRecord, infer_season_code
from betting_agent.ingestion.team_names import normalize_team_name


@dataclass
class MatchOddsQuote:
    league_code: str
    commence_time: str
    home_team: str
    away_team: str
    best_home: float | None = None
    best_draw: float | None = None
    best_away: float | None = None
    best_over25: float | None = None
    best_under25: float | None = None
    sharp_home: float | None = None
    sharp_draw: float | None = None
    sharp_away: float | None = None
    bookmaker_quotes: dict[str, dict[str, float]] = field(default_factory=dict)


class OddsProvider(ABC):
    @abstractmethod
    def fetch_league_odds(self, sport_key: str, league_code: str) -> list[MatchOddsQuote]:
        raise NotImplementedError


def _urlopen_json_with_retry(
    req: urllib.request.Request,
    timeout: float = 20.0,
    retries: int = 2,
) -> tuple[Any, int]:
    """Perform urlopen JSON request with short retry on transient SSL/network timeouts."""
    last_exc: Exception | None = None
    attempts = max(1, int(retries))
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                last_cost = int(resp.headers.get("x-requests-last", "2"))
                payload = json.loads(resp.read().decode("utf-8"))
                return payload, last_cost
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_exc = exc
            if attempt + 1 < attempts:
                time.sleep(1.5)
    raise last_exc if last_exc is not None else RuntimeError("Odds API request failed")


class TheOddsApiClient(OddsProvider):
    """The Odds API v4 client with monthly credit budget protection (500/month free tier)."""

    BASE_URL = "https://api.the-odds-api.com/v4/sports/{sport_key}/odds/"

    def __init__(
        self,
        api_key: str,
        store: BettingStore | None = None,
        monthly_limit: int = 500,
        reserve_credits: int = 40,
        regions: str = "eu",
        markets: str = "h2h,totals",
    ) -> None:
        self.api_key = api_key
        self.store = store
        self.monthly_limit = monthly_limit
        self.reserve_credits = reserve_credits
        self.regions = regions
        self.markets = markets

    def _has_budget(self, estimated_cost: int = 2) -> bool:
        if not self.store:
            return True
        month_start = datetime.now(timezone.utc).strftime("%Y-%m-01T00:00:00")
        used = self.store.get_api_credits_used("the_odds_api", month_start)
        return (used + estimated_cost) <= (self.monthly_limit - self.reserve_credits)

    def fetch_league_odds(self, sport_key: str, league_code: str) -> list[MatchOddsQuote]:
        if not self.api_key:
            return []
        if not self._has_budget(estimated_cost=2):
            print(f"[WARN] Odds API credit budget limit reached; skipping {sport_key}")
            return []

        params = urllib.parse.urlencode(
            {
                "apiKey": self.api_key,
                "regions": self.regions,
                "markets": self.markets,
                "oddsFormat": "decimal",
            }
        )
        url = f"{self.BASE_URL.format(sport_key=sport_key)}?{params}"
        req = urllib.request.Request(url, headers={"User-Agent": "DeepAnalysisBettingAgent/0.1"})
        payload, last_cost = _urlopen_json_with_retry(req, timeout=20.0, retries=2)

        if self.store:
            self.store.log_api_call("the_odds_api", credits_used=last_cost, endpoint=sport_key)

        return parse_odds_api_payload(payload, league_code=league_code)

    def fetch_league_scores(
        self,
        sport_key: str,
        league_code: str,
        days_from: int = 3,
    ) -> list[MatchRecord]:
        """Fetch recent completed match scores (covers Cups UCL/UEL & all active leagues)."""
        if not self.api_key:
            return []
        if not self._has_budget(estimated_cost=2):
            print(f"[WARN] Odds API credit budget limit reached; skipping {sport_key}/scores")
            return []

        url = (
            f"https://api.the-odds-api.com/v4/sports/{sport_key}/scores/"
            f"?apiKey={self.api_key}&daysFrom={int(days_from)}"
        )
        req = urllib.request.Request(url, headers={"User-Agent": "DeepAnalysisBettingAgent/0.1"})
        payload, last_cost = _urlopen_json_with_retry(req, timeout=20.0, retries=2)

        if self.store:
            self.store.log_api_call("the_odds_api", credits_used=last_cost, endpoint=f"{sport_key}/scores")

        return parse_odds_api_scores(payload, league_code=league_code)


def parse_odds_api_scores(payload: list[dict[str, Any]], league_code: str) -> list[MatchRecord]:
    """Parse completed match scores from The Odds API /scores endpoint."""
    records: list[MatchRecord] = []
    for ev in payload:
        if not ev.get("completed"):
            continue
        home_raw = ev.get("home_team", "")
        away_raw = ev.get("away_team", "")
        home = normalize_team_name(home_raw)
        away = normalize_team_name(away_raw)
        commence = str(ev.get("commence_time", ""))[:10]
        scores = ev.get("scores") or []
        hg: int | None = None
        ag: int | None = None
        for sc in scores:
            sc_name = normalize_team_name(str(sc.get("name", "")))
            try:
                val = int(sc.get("score"))
            except (TypeError, ValueError):
                continue
            if sc_name == home:
                hg = val
            elif sc_name == away:
                ag = val
        if hg is None or ag is None:
            continue
        records.append(
            MatchRecord(
                league_code=league_code,
                season=infer_season_code(commence),
                match_date=commence,
                home_team=home,
                away_team=away,
                status="FINISHED",
                home_goals=hg,
                away_goals=ag,
            )
        )
    return records


def parse_odds_api_payload(payload: list[dict[str, Any]], league_code: str) -> list[MatchOddsQuote]:
    quotes: list[MatchOddsQuote] = []
    for ev in payload:
        home = normalize_team_name(ev.get("home_team", ""))
        away = normalize_team_name(ev.get("away_team", ""))
        commence = str(ev.get("commence_time", ""))[:19]

        q = MatchOddsQuote(
            league_code=league_code,
            commence_time=commence,
            home_team=home,
            away_team=away,
        )

        home_prices: list[float] = []
        draw_prices: list[float] = []
        away_prices: list[float] = []
        over25_prices: list[float] = []
        under25_prices: list[float] = []

        for bm in ev.get("bookmakers", []):
            bm_key = bm.get("key", "")
            bm_map: dict[str, float] = {}
            for mkt in bm.get("markets", []):
                mkey = mkt.get("key")
                for out in mkt.get("outcomes", []):
                    name = out.get("name", "")
                    price = float(out.get("price", 0.0))
                    point = out.get("point")
                    if price <= 1.0:
                        continue
                    if mkey == "h2h":
                        if normalize_team_name(name) == home:
                            bm_map["home"] = price
                            home_prices.append(price)
                            if bm_key == "pinnacle":
                                q.sharp_home = price
                        elif normalize_team_name(name) == away:
                            bm_map["away"] = price
                            away_prices.append(price)
                            if bm_key == "pinnacle":
                                q.sharp_away = price
                        elif name.lower() == "draw":
                            bm_map["draw"] = price
                            draw_prices.append(price)
                            if bm_key == "pinnacle":
                                q.sharp_draw = price
                    elif mkey == "totals" and point == 2.5:
                        if name.lower() == "over":
                            bm_map["over25"] = price
                            over25_prices.append(price)
                        elif name.lower() == "under":
                            bm_map["under25"] = price
                            under25_prices.append(price)
            if bm_map:
                q.bookmaker_quotes[bm_key] = bm_map

        # Use median EU quote instead of max outlier to better match playable ADM odds;
        # Pinnacle sharp_* lines remain exact for model calibration / shrinkage.
        if home_prices:
            q.best_home = round(float(statistics.median(home_prices)), 2)
        if draw_prices:
            q.best_draw = round(float(statistics.median(draw_prices)), 2)
        if away_prices:
            q.best_away = round(float(statistics.median(away_prices)), 2)
        if over25_prices:
            q.best_over25 = round(float(statistics.median(over25_prices)), 2)
        if under25_prices:
            q.best_under25 = round(float(statistics.median(under25_prices)), 2)
        quotes.append(q)
    return quotes
