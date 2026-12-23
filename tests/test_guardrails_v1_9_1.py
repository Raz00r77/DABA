import unittest

from betting_agent.config import get_leagues_config, get_strategy_config
from betting_agent.models.predictor import MatchPredictor, apply_market_shrinkage
from betting_agent.models.radar import compute_value_and_trap_radar
from betting_agent.strategy.portfolio import BetCandidate, build_portfolio
from betting_agent.strategy.weekly_builder import build_weekly_pool_payload
from tests.test_dixon_coles_and_elo import make_synthetic_season


class TestGuardrailsV191(unittest.TestCase):
    def test_sp1_and_f1_enabled_and_guardrail_config(self):
        leagues = {lg.code: lg for lg in get_leagues_config(only_enabled=True)}
        self.assertIn("SP1", leagues)
        self.assertIn("F1", leagues)
        cfg = get_strategy_config()
        self.assertEqual(cfg.model.min_team_matches, 6)
        self.assertAlmostEqual(cfg.model.market_shrinkage_weight, 0.50, places=2)
        self.assertAlmostEqual(cfg.value_filter.max_ev_single, 0.12, places=2)
        self.assertAlmostEqual(cfg.value_filter.max_odds_single, 2.50, places=2)
        self.assertAlmostEqual(cfg.value_filter.min_model_prob_single, 0.50, places=2)

    def test_cold_start_history_check_and_market_shrinkage(self):
        matches = make_synthetic_season(120, seed=5)
        predictor = MatchPredictor().fit(matches)

        # Known Serie A teams pass >= 6 matches
        self.assertTrue(predictor.has_sufficient_history("Inter", "Milan", min_matches=6))
        # Unknown cup teams (e.g. OFI Crete, FC Ararat-Armenia) are rejected
        self.assertFalse(predictor.has_sufficient_history("Benfica", "OFI Crete", min_matches=6))
        self.assertFalse(predictor.has_sufficient_history("Inter", "OFI Crete", min_matches=6))

        raw_pred = predictor.predict("Inter", "Milan")
        shrunk = apply_market_shrinkage(
            raw_pred,
            {"sharp_home": 1.60, "sharp_draw": 3.90, "sharp_away": 5.80, "odds_over25": 1.75, "odds_under25": 2.05},
            market_weight=0.20,
        )
        self.assertAlmostEqual(shrunk.prob_home + shrunk.prob_draw + shrunk.prob_away, 1.0, places=4)
        self.assertAlmostEqual(shrunk.prob_over25 + shrunk.prob_under25, 1.0, places=4)
        self.assertGreater(shrunk.prob_home_mg_1_2, 0.0)
        self.assertGreater(shrunk.prob_sum_goals_2_3, 0.0)

    def test_anomalous_ev_and_high_odds_rejected(self):
        cfg = get_strategy_config()
        # Simulate the exact Benfica-OFI Crete & Ararat-NEC anomalies from cold-start
        anomalous_1 = BetCandidate(101, "UEL", "2026-12-10", "Benfica", "OFI Crete", "DOUBLE_CHANCE", "X2", 7.36, 0.53, 2.90, 1.91, 2.19, 1.78)
        anomalous_2 = BetCandidate(102, "UEL", "2026-12-10", "FC Ararat", "NEC", "1X2", "HOME", 7.50, 0.47, 2.52, 2.19, 2.19, 1.78)
        healthy_1 = BetCandidate(103, "I1", "2026-12-12", "Inter", "Lecce", "1X2", "HOME", 1.55, 0.70, 0.085, 1.46, 2.10, 0.65)
        healthy_2 = BetCandidate(104, "E0", "2026-12-12", "Arsenal", "Fulham", "1X2", "HOME", 1.60, 0.67, 0.072, 1.52, 2.00, 0.75)

        picks = build_portfolio([anomalous_1, anomalous_2, healthy_1, healthy_2], cfg=cfg)
        for pk in picks:
            for leg in pk.legs:
                self.assertNotIn(leg.match_id, (101, 102))

        pool = build_weekly_pool_payload([anomalous_1, anomalous_2, healthy_1, healthy_2])
        ranked_ids = [r["match_id"] for r in pool["ranked_candidates"]]
        self.assertNotIn(101, ranked_ids)
        self.assertNotIn(102, ranked_ids)
        self.assertIn(103, ranked_ids)

        radar = compute_value_and_trap_radar(
            [{"id": 101}, {"id": 102}, {"id": 103}],
            [anomalous_1, anomalous_2, healthy_1],
            [],
        )
        sharp_ids = [s["match_id"] for s in radar["sharp_signals"]]
        self.assertNotIn(101, sharp_ids)
        self.assertNotIn(102, sharp_ids)
        self.assertIn(103, sharp_ids)


if __name__ == "__main__":
    unittest.main()
