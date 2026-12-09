import tempfile
import unittest
from pathlib import Path

from betting_agent.agent.deep_analyst import generate_batch_leg_reasons
from betting_agent.backtest.tuner import tune_league_parameters
from betting_agent.config import get_leagues_config, get_strategy_config
from betting_agent.dashboard_gen.build import build_static_dashboard
from betting_agent.models.predictor import MatchPredictor
from betting_agent.models.radar import compute_value_and_trap_radar
from betting_agent.strategy.portfolio import BetCandidate
from betting_agent.strategy.weekly_builder import build_weekly_pool_payload
from betting_agent.telegram_pub.client import TelegramPublisher
from tests.test_dixon_coles_and_elo import make_synthetic_season


class TestEvolutionV13(unittest.TestCase):
    def test_leagues_and_strategy_overrides_loaded(self):
        leagues = {lg.code: lg for lg in get_leagues_config(only_enabled=True)}
        for code in ("I1", "I2", "E0", "D1", "UCL", "UEL"):
            self.assertIn(code, leagues)
        self.assertTrue(leagues["UCL"].midweek_only)
        self.assertFalse(leagues["E0"].midweek_only)

        cfg = get_strategy_config()
        self.assertIn("I2", cfg.league_overrides)
        self.assertIn("E0", cfg.league_overrides)

    def test_cross_league_cup_prediction(self):
        matches_i1 = make_synthetic_season(60, seed=1)
        matches_e0 = [
            {
                **m,
                "id": m["id"] + 1000,
                "league_code": "E0",
                "home_team": "Arsenal" if m["home_team"] == "Inter" else f"E0_{m['home_team']}",
                "away_team": "Liverpool" if m["away_team"] == "Milan" else f"E0_{m['away_team']}",
            }
            for m in make_synthetic_season(60, seed=2)
        ]
        predictor = MatchPredictor(league_strengths={"I1": 0.04, "E0": 0.12}).fit(matches_i1 + matches_e0)
        p_cup = predictor.predict("Arsenal", "Milan", match_league_code="UCL")
        self.assertAlmostEqual(p_cup.prob_home + p_cup.prob_draw + p_cup.prob_away, 1.0, places=3)

    def test_walk_forward_tuner(self):
        matches = make_synthetic_season(160, seed=7)
        ranked = tune_league_parameters(
            matches,
            league_code="I1",
            half_life_grid=(150.0, 180.0),
            xg_weight_grid=(0.60,),
            min_ev_grid=(0.035, 0.045),
            warmup_matches=120,
            retrain_every=20,
        )
        self.assertEqual(len(ranked), 4)
        self.assertGreaterEqual(ranked[0].score, ranked[-1].score)

    def test_radar_reasons_and_weekly_pool_enrichment(self):
        finished = [
            {"id": i, "match_date": f"2026-02-0{i}", "home_team": "Milan", "away_team": "Lecce", "home_goals": 0, "away_goals": 1, "home_xg": 2.4, "away_xg": 0.4}
            for i in range(1, 5)
        ]
        scheduled = [
            {"id": 10, "league_code": "I1", "match_date": "2026-03-15", "home_team": "Milan", "away_team": "Lecce", "sharp_home": 1.65, "sharp_draw": 3.8, "sharp_away": 5.5},
            {"id": 11, "league_code": "E0", "match_date": "2026-03-15", "home_team": "Arsenal", "away_team": "Everton", "sharp_home": 1.90, "sharp_draw": 3.5, "sharp_away": 4.2},
        ]
        candidates = [
            BetCandidate(10, "I1", "2026-03-15", "Milan", "Lecce", "1X2", "HOME", 1.85, 0.62, 0.147, 1.65, 2.1, 0.7),
            BetCandidate(11, "E0", "2026-03-15", "Arsenal", "Everton", "1X2", "HOME", 1.40, 0.55, -0.23, 1.85, 1.5, 1.1),
        ]
        radar = compute_value_and_trap_radar(scheduled, candidates, finished)
        self.assertGreaterEqual(len(radar["sharp_signals"]), 1)
        self.assertGreaterEqual(len(radar["trap_alerts"]), 1)
        self.assertEqual(radar["undervalued_teams"][0]["team"], "Milan")

        reasons = generate_batch_leg_reasons(candidates, radar_data=radar)
        self.assertIn("10:1X2:HOME", reasons)

        payload = build_weekly_pool_payload(candidates, matches_summary=[{"match_id": 10}], reasons=reasons, radar=radar)
        self.assertIn("ranked_candidates", payload)
        self.assertIn("radar", payload)
        self.assertTrue(payload["ranked_candidates"][0]["reason"])

    def test_simplified_dashboard_and_channel_button(self):
        with tempfile.TemporaryDirectory() as tmp:
            summary = {
                "total_picks": 1, "settled_picks": 1, "pending_picks": 0,
                "wins": 1, "losses": 0, "win_rate_pct": 100.0,
                "total_staked_units": 2.0, "total_pnl_units": 2.1,
                "yield_pct": 105.0, "avg_clv_pct": 3.2,
                "picks": [{"pick_type": "SINGLE", "total_odds": 2.05, "min_acceptable_odds": 1.85, "expected_value": 0.10, "stake_units": 2.0, "status": "WON", "pnl_units": 2.1}],
            }
            idx = build_static_dashboard(summary, output_dir=tmp)
            html = Path(idx).read_text(encoding="utf-8")
            self.assertIn("<svg", html)
            self.assertNotIn("bankrollInput", html)

        # Verify TelegramPublisher has renamed button label
        import inspect
        src = inspect.getsource(TelegramPublisher.send_message)
        self.assertIn("Statistiche & Storico Live", src)


if __name__ == "__main__":
    unittest.main()
