import unittest
import tempfile
from pathlib import Path

from betting_agent.config import get_leagues_config
from betting_agent.db.store import BettingStore, MatchRecord, infer_season_code
from betting_agent.ingestion.odds_api import parse_odds_api_scores


class TestCommercialReadinessV19(unittest.TestCase):
    def test_season_inference_and_2627_config(self):
        self.assertEqual(infer_season_code("2026-12-09"), "2627")
        self.assertEqual(infer_season_code("2026-05-15"), "2526")
        self.assertEqual(infer_season_code("2027-02-01"), "2627")
        leagues = {lg.code: lg for lg in get_leagues_config(only_enabled=True)}
        for code in ("I1", "I2", "E0", "D1"):
            self.assertIn("2627", leagues[code].seasons_to_fetch)

    def test_parse_odds_api_scores(self):
        payload = [
            {
                "completed": True,
                "commence_time": "2026-12-09T20:00:00Z",
                "home_team": "Inter Milan",
                "away_team": "Arsenal FC",
                "scores": [
                    {"name": "Inter Milan", "score": "2"},
                    {"name": "Arsenal FC", "score": "1"},
                ],
            },
            {
                "completed": False,
                "commence_time": "2026-12-10T20:00:00Z",
                "home_team": "Liverpool",
                "away_team": "PSG",
                "scores": None,
            },
        ]
        recs = parse_odds_api_scores(payload, league_code="UCL")
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0].home_team, "Inter")
        self.assertEqual(recs[0].away_team, "Arsenal")
        self.assertEqual(recs[0].home_goals, 2)
        self.assertEqual(recs[0].away_goals, 1)
        self.assertEqual(recs[0].season, "2627")

    def test_dedup_real_clv_and_breakdowns(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = BettingStore(Path(tmp) / "v19.db")
            m_id = store.upsert_match(
                MatchRecord(
                    league_code="UCL",
                    season="2627",
                    match_date="2026-12-09",
                    home_team="Inter",
                    away_team="Arsenal",
                    status="SCHEDULED",
                    odds_home=2.20,
                    odds_draw=3.40,
                    odds_away=3.30,
                    sharp_home=1.95,
                    sharp_draw=3.50,
                    sharp_away=4.00,
                )
            )
            store.save_odds_snapshots(
                m_id,
                {"pinnacle": {"home": 1.95, "draw": 3.50, "away": 4.00}},
            )

            legs = [{"match_id": m_id, "market": "1X2", "selection": "HOME", "odds": 2.20, "model_prob": 0.52}]
            self.assertFalse(store.has_pending_pick("SINGLE", legs))
            store.save_pick(
                pick_type="SINGLE",
                total_odds=2.20,
                min_acceptable_odds=1.96,
                model_prob=0.52,
                expected_value=0.144,
                stake_units=2.0,
                risk_flag="OK",
                rationale="CLV test",
                legs=legs,
                model_version="v1.9",
            )
            # Duplicate check must catch identical pending pick
            self.assertTrue(store.has_pending_pick("SINGLE", legs))

            # Settle via update_match_result (simulating /scores fetch)
            updated = store.update_match_result("UCL", "2026-12-09", "Inter", "Arsenal", 2, 1)
            self.assertEqual(updated, 1)
            res = store.settle_pending_picks()
            self.assertEqual(res["won"], 1)

            summary = store.get_performance_summary()
            self.assertGreater(summary["avg_clv_pct"], 0.0)
            self.assertIn("SINGLE", summary["by_pick_type"])
            self.assertIn("UCL", summary["by_league"])
            self.assertEqual(summary["by_league"]["UCL"]["wins"], 1)
            self.assertEqual(summary["picks"][0]["model_version"], "v1.9")
            store.close()


if __name__ == "__main__":
    unittest.main()
