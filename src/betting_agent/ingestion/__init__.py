"""Data ingestion layer exports."""

from betting_agent.ingestion.football_data import fetch_football_data_season, parse_football_data_csv
from betting_agent.ingestion.odds_api import MatchOddsQuote, OddsProvider, TheOddsApiClient
from betting_agent.ingestion.proxy_xg import ProxyXGModel
from betting_agent.ingestion.team_names import normalize_team_name
from betting_agent.ingestion.understat import fetch_understat_season_xg, parse_understat_html

__all__ = [
    "MatchOddsQuote",
    "OddsProvider",
    "ProxyXGModel",
    "TheOddsApiClient",
    "fetch_football_data_season",
    "fetch_understat_season_xg",
    "normalize_team_name",
    "parse_football_data_csv",
    "parse_understat_html",
]
