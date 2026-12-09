import tempfile
import unittest
from pathlib import Path

from betting_agent.agent.deep_analyst import analyze_pick_with_agent
from betting_agent.config import get_strategy_config
from betting_agent.dashboard_gen.build import build_static_dashboard
from betting_agent.models.predictor import MatchPrediction
from betting_agent.strategy.portfolio import build_portfolio, extract_candidates
from betting_agent.telegram_pub.formatter import format_pick_message, format_settlement_recap


class TestPortfolioAgentTelegram(unittest.TestCase):
    def test_portfolio_agent_and_formatter(self):
        cfg = get_strategy_config()
        rows = [
            {
                "id": 1, "league_code": "I2", "match_date": "2026-03-10",
                "home_team": "Pisa", "away_team": "Cosenza",
                "odds_home": 2.05, "odds_draw": 3.30, "odds_away": 3.80,
                "odds_over25": 2.15, "odds_under25": 1.72,
            },
            {
                "id": 2, "league_code": "I1", "match_date": "2026-03-10",
                "home_team": "Inter", "away_team": "Lecce",
                "odds_home": 1.35, "odds_draw": 5.00, "odds_away": 8.50,
                "odds_over25": 1.75, "odds_under25": 2.10,
            },
            {
                "id": 3, "league_code": "I2", "match_date": "2026-03-10",
                "home_team": "Sassuolo", "away_team": "Reggiana",
                "odds_home": 1.65, "odds_draw": 3.70, "odds_away": 5.20,
                "odds_over25": 1.90, "odds_under25": 1.90,
            },
        ]
        preds = [
            MatchPrediction("Pisa", "Cosenza", 1.75, 0.85, 0.56, 0.25, 0.19, 0.81, 0.44, 0.75, 0.76, 0.52, 0.48, 0.78, 0.46, 0.54),
            MatchPrediction("Inter", "Lecce", 2.25, 0.55, 0.76, 0.16, 0.08, 0.92, 0.24, 0.84, 0.80, 0.62, 0.38, 0.68, 0.40, 0.60),
            MatchPrediction("Sassuolo", "Reggiana", 1.95, 0.75, 0.64, 0.22, 0.14, 0.86, 0.36, 0.78, 0.77, 0.55, 0.45, 0.74, 0.44, 0.56),
        ]

        candidates = []
        for r, p in zip(rows, preds):
            candidates.extend(extract_candidates(r, p))

        picks = build_portfolio(candidates, cfg=cfg)
        self.assertGreaterEqual(len(picks), 1)
        singles = [pk for pk in picks if pk.pick_type == "SINGLE"]
        self.assertGreaterEqual(len(singles), 1)

        report = analyze_pick_with_agent(singles[0], weather_summary="11.0°C, pioggia 4.0mm [METEO AVVERSO]")
        msg = format_pick_message(singles[0], report=report)
        self.assertIn("SINGOLA VALUE", msg)
        self.assertIn("Quota Min. ADM", msg)
        self.assertIn("Giocata:", msg)

        recap = format_settlement_recap({"wins": 10, "losses": 5, "win_rate_pct": 66.7, "total_pnl_units": 5.4, "total_staked_units": 20.0, "yield_pct": 27.0, "avg_clv_pct": 2.4, "pending_picks": 1})
        self.assertIn("REPORT TRASPARENZA", recap)

    def test_static_dashboard_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            summary = {
                "total_picks": 1, "settled_picks": 1, "pending_picks": 0,
                "wins": 1, "losses": 0, "win_rate_pct": 100.0,
                "total_staked_units": 2.0, "total_pnl_units": 2.1,
                "yield_pct": 105.0, "avg_clv_pct": 3.2,
                "picks": [{"pick_type": "SINGLE", "total_odds": 2.05, "min_acceptable_odds": 1.85, "expected_value": 0.10, "stake_units": 2.0, "status": "WON", "pnl_units": 2.1}],
            }
            idx = build_static_dashboard(summary, output_dir=tmp)
            self.assertTrue(idx.exists())
            self.assertTrue((Path(tmp) / "data" / "stats.json").exists())


if __name__ == "__main__":
    unittest.main()
