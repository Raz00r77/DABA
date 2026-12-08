import tempfile
import unittest
from pathlib import Path

from betting_agent.backtest.simulator import run_walk_forward_backtest
from betting_agent.db.store import BettingStore, MatchRecord
from tests.test_dixon_coles_and_elo import make_synthetic_season


class TestBacktestAndStore(unittest.TestCase):
    def test_walk_forward_backtest(self):
        matches = make_synthetic_season(180)
        res = run_walk_forward_backtest(matches, league_code="I1", warmup_matches=120, retrain_every=20)
        self.assertEqual(res.total_matches_evaluated, 60)
        self.assertGreater(res.brier_score_1x2, 0.0)
        self.assertGreater(res.log_loss_1x2, 0.0)
        self.assertGreaterEqual(len(res.equity_curve), 1)

    def test_store_upsert_and_settlement(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "test.db"
            store = BettingStore(db_path)
            m_id = store.upsert_match(
                MatchRecord(
                    league_code="I2", season="2526", match_date="2026-03-14",
                    home_team="Palermo", away_team="Bari", status="SCHEDULED",
                    odds_home=2.10, odds_draw=3.20, odds_away=3.50,
                )
            )
            store.save_pick(
                pick_type="SINGLE", total_odds=2.10, min_acceptable_odds=1.90,
                model_prob=0.53, expected_value=0.113, stake_units=2.0,
                risk_flag="OK", rationale="Test",
                legs=[{"match_id": m_id, "market": "1X2", "selection": "HOME", "odds": 2.10, "model_prob": 0.53}],
            )
            # Mark match finished as 2-0 home win
            store.upsert_match(
                MatchRecord(
                    league_code="I2", season="2526", match_date="2026-03-14",
                    home_team="Palermo", away_team="Bari", status="FINISHED",
                    home_goals=2, away_goals=0,
                )
            )
            res = store.settle_pending_picks()
            self.assertEqual(res["won"], 1)
            summary = store.get_performance_summary()
            self.assertAlmostEqual(summary["total_pnl_units"], 2.2, places=2)
            store.close()


if __name__ == "__main__":
    unittest.main()
