import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from betting_agent.cli import cmd_run_analysis
from betting_agent.db.store import BettingStore, MatchRecord
from tests.test_dixon_coles_and_elo import make_synthetic_season


class TestTrackingAndQuotaV18(unittest.TestCase):
    def test_run_analysis_populates_odds_snapshots_and_predictions(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "tracking.db"
            store = BettingStore(db_path)

            # Seed finished matches for model fitting
            for row in make_synthetic_season(80, seed=3):
                store.upsert_match(
                    MatchRecord(
                        league_code="I1",
                        season="2526",
                        match_date=row["match_date"],
                        home_team=row["home_team"],
                        away_team=row["away_team"],
                        status="FINISHED",
                        home_goals=row["home_goals"],
                        away_goals=row["away_goals"],
                        home_xg=row["home_xg"],
                        away_xg=row["away_xg"],
                        odds_home=row["odds_home"],
                        odds_draw=row["odds_draw"],
                        odds_away=row["odds_away"],
                    )
                )

            # Seed 2 scheduled matches with odds
            m1 = store.upsert_match(
                MatchRecord(
                    league_code="I1",
                    season="2526",
                    match_date="2026-12-13",
                    home_team="Inter",
                    away_team="Fiorentina",
                    status="SCHEDULED",
                    odds_home=1.80,
                    odds_draw=3.60,
                    odds_away=4.50,
                    odds_over25=1.85,
                    odds_under25=1.95,
                    sharp_home=1.72,
                    sharp_draw=3.65,
                    sharp_away=4.70,
                )
            )
            m2 = store.upsert_match(
                MatchRecord(
                    league_code="I1",
                    season="2526",
                    match_date="2026-12-13",
                    home_team="Milan",
                    away_team="Roma",
                    status="SCHEDULED",
                    odds_home=2.10,
                    odds_draw=3.35,
                    odds_away=3.50,
                )
            )

            # Mock external network calls inside cmd_run_analysis so test runs 100% offline
            with (
                patch("betting_agent.cli.get_env_settings") as mock_env,
                patch("betting_agent.cli.fetch_stadium_weather", return_value=None),
                patch("betting_agent.cli.fetch_team_news_snippets", return_value=[]),
                patch("betting_agent.cli.save_weekly_pool", return_value=Path(tmp) / "weekly_pool.json"),
                patch("betting_agent.cli.save_rag_context", return_value=Path(tmp) / "rag_context.json"),
            ):
                mock_env.return_value.the_odds_api_key = ""
                mock_env.return_value.gemini_api_key = ""
                mock_env.return_value.telegram_bot_token = ""
                mock_env.return_value.telegram_channel_id = ""
                mock_env.return_value.dashboard_url = "https://raz00r77.github.io/DABA/"

                cmd_run_analysis(store, publish=False)

            snapshots = store.get_odds_snapshots()
            predictions = store.get_predictions()

            self.assertGreaterEqual(len(snapshots), 11)  # 8 on m1 (5 best + 3 sharp) + 3 on m2
            self.assertEqual(len(predictions), 2)
            pred_match_ids = {p["match_id"] for p in predictions}
            self.assertEqual(pred_match_ids, {m1, m2})

            # Verify ask_usage table exists in schema
            store._exec(
                "INSERT INTO ask_usage (usage_date, telegram_user_id, ask_count) VALUES (?, ?, ?)",
                ("2026-12-09", 123456, 2),
            )
            store.conn.commit()
            row = store._exec(
                "SELECT ask_count FROM ask_usage WHERE usage_date = ? AND telegram_user_id = ?",
                ("2026-12-09", 123456),
            ).fetchone()
            self.assertEqual(int(row["ask_count"]), 2)
            store.close()


if __name__ == "__main__":
    unittest.main()
