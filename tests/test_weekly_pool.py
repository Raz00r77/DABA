import json
import tempfile
import unittest
from pathlib import Path

from betting_agent.config import get_strategy_config
from betting_agent.strategy.portfolio import BetCandidate, build_portfolio
from betting_agent.strategy.weekly_builder import build_weekly_pool_payload, save_weekly_pool


class TestWeeklyPoolBuilder(unittest.TestCase):
    def test_min_match_date_excludes_today_and_past_and_supports_40_candidates(self):
        candidates = [
            BetCandidate(1, "UCL", "2026-12-09", "Real Betis", "Como", "1X2", "AWAY", 1.86, 0.64, 0.19, 1.58, 1.4, 2.3),
            BetCandidate(2, "UEL", "2026-12-10", "Milan", "Sunderland", "1X2", "HOME", 1.83, 0.68, 0.24, 1.50, 2.4, 0.9),
        ]
        # Add 22 future candidates across leagues
        for i in range(3, 25):
            lg = "I1" if i % 2 == 0 else "E0"
            candidates.append(
                BetCandidate(i, lg, f"2026-12-{11 + (i % 5):02d}", f"Home{i}", f"Away{i}", "1X2", "HOME", 1.75, 0.62, 0.085, 1.65, 1.8, 0.9)
            )
        payload = build_weekly_pool_payload(candidates, min_match_date="2026-12-11")
        for leg in payload["ranked_candidates"]:
            self.assertGreaterEqual(leg["match_date"][:10], "2026-12-11")
        for s in payload["singles"]:
            self.assertGreaterEqual(s["match_date"][:10], "2026-12-11")
        for slip in payload["presets"].values():
            if slip:
                for leg in slip["legs"]:
                    self.assertGreaterEqual(leg["match_date"][:10], "2026-12-11")
        self.assertGreater(len(payload["ranked_candidates"]), 16)

    def test_dedup_same_fixture_with_distinct_match_ids(self):
        # Simulate duplicate DB rows (e.g. season='live' id=101 vs season='2627' id=202)
        candidates = [
            BetCandidate(101, "UEL", "2026-12-10", "Milan", "Sunderland", "1X2", "HOME", 1.83, 0.68, 0.244, 1.50, 2.44, 0.88),
            BetCandidate(202, "UEL", "2026-12-10", "Milan", "Sunderland", "1X2", "HOME", 1.82, 0.68, 0.238, 1.49, 2.44, 0.88),
            BetCandidate(301, "I1", "2026-12-12", "Cagliari", "Venezia", "TOTALS", "OVER_2.5", 2.14, 0.57, 0.22, 1.78, 1.74, 1.68),
            BetCandidate(302, "I1", "2026-12-12", "Cagliari", "Venezia", "TOTALS", "OVER_2.5", 2.10, 0.57, 0.197, 1.78, 1.74, 1.68),
            BetCandidate(401, "E0", "2026-12-12", "Fulham", "Brentford", "1X2", "HOME", 2.20, 0.52, 0.144, 1.95, 1.74, 1.54),
        ]
        payload = build_weekly_pool_payload(candidates, matches_summary=[])
        for name, slip in payload["presets"].items():
            if not slip:
                continue
            matches = [leg["match"] for leg in slip["legs"]]
            self.assertEqual(len(matches), len(set(matches)), f"Duplicate fixture name in {name}: {matches}")
        single_matches = [s["match"] for s in payload["singles"]]
        self.assertEqual(len(single_matches), len(set(single_matches)))
        ranked_matches = [r["match"] for r in payload["ranked_candidates"]]
        self.assertEqual(len(ranked_matches), len(set(ranked_matches)))

        cfg = get_strategy_config()
        picks = build_portfolio(candidates, cfg=cfg)
        single_picks = [p.legs[0].home_team for p in picks if p.pick_type == "SINGLE"]
        self.assertEqual(len(single_picks), len(set(single_picks)))

    def test_weekly_pool_presets_and_no_duplicate_matches(self):
        candidates = [
            BetCandidate(1, "I1", "2026-03-14", "Inter", "Lecce", "1X2", "HOME", 1.50, 0.72, 0.08, 1.42, 2.2, 0.6),
            BetCandidate(1, "I1", "2026-03-14", "Inter", "Lecce", "TOTALS", "OVER_2.5", 1.80, 0.60, 0.08, 1.70, 2.2, 0.6),
            BetCandidate(2, "I2", "2026-03-14", "Sassuolo", "Cosenza", "1X2", "HOME", 1.65, 0.66, 0.089, 1.55, 1.9, 0.7),
            BetCandidate(3, "I2", "2026-03-15", "Pisa", "Bari", "DOUBLE_CHANCE", "1X", 1.45, 0.73, 0.058, 1.40, 1.5, 0.9),
            BetCandidate(4, "I1", "2026-03-15", "Napoli", "Empoli", "1X2", "HOME", 1.55, 0.67, 0.038, 1.52, 2.0, 0.8),
            BetCandidate(5, "I2", "2026-03-15", "Spezia", "Modena", "TOTALS", "UNDER_2.5", 1.75, 0.61, 0.067, 1.67, 1.1, 0.9),
            BetCandidate(6, "I1", "2026-03-16", "Atalanta", "Genoa", "1X2", "HOME", 1.60, 0.65, 0.04, 1.57, 2.1, 0.9),
            BetCandidate(7, "E0", "2026-03-16", "Arsenal", "Fulham", "1X2", "HOME", 1.55, 0.67, 0.038, 1.52, 2.0, 0.8),
            BetCandidate(8, "E0", "2026-03-16", "Liverpool", "Everton", "1X2", "HOME", 1.50, 0.69, 0.035, 1.48, 2.2, 0.7),
            BetCandidate(9, "D1", "2026-03-16", "Bayern Munich", "Mainz", "1X2", "HOME", 1.45, 0.72, 0.044, 1.42, 2.5, 0.8),
            BetCandidate(10, "D1", "2026-03-16", "Leverkusen", "Augsburg", "1X2", "HOME", 1.52, 0.68, 0.033, 1.50, 2.1, 0.8),
            BetCandidate(11, "I1", "2026-03-16", "Milan", "Verona", "1X2", "HOME", 1.58, 0.65, 0.027, 1.57, 1.9, 0.8),
            BetCandidate(12, "I2", "2026-03-16", "Palermo", "Mantova", "DOUBLE_CHANCE", "1X", 1.38, 0.74, 0.021, 1.38, 1.6, 0.9),
        ]
        payload = build_weekly_pool_payload(candidates, matches_summary=[{"match_id": i} for i in range(1, 13)])
        self.assertIn("safe", payload["presets"])
        self.assertIn("smart", payload["presets"])
        self.assertIn("bomba", payload["presets"])
        self.assertIn("superbomba", payload["presets"])
        self.assertIn("jackpot", payload["presets"])
        self.assertEqual(payload["presets"]["superbomba"]["legs_count"], 9)
        self.assertEqual(payload["presets"]["jackpot"]["legs_count"], 12)
        self.assertGreaterEqual(len(payload["singles"]), 3)

        # Ensure no duplicate match_id within any preset slip
        for name, slip in payload["presets"].items():
            ids = [leg["match_id"] for leg in slip["legs"]]
            self.assertEqual(len(ids), len(set(ids)), f"Duplicate match in {name}")

        with tempfile.TemporaryDirectory() as tmp:
            out = save_weekly_pool(payload, output_dir=tmp)
            self.assertTrue(out.exists())
            loaded = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(loaded["matches_count"], 12)

    def test_matches_enriched_with_best_model_pick_and_active_leagues(self) -> None:
        cands = [
            BetCandidate(
                match_id=101,
                league_code="I1",
                match_date="2026-12-27",
                home_team="Inter",
                away_team="Como",
                market="1X2",
                selection="HOME",
                odds=1.55,
                model_prob=0.70,
                ev=0.085,
                min_odds=1.45,
                expected_home_goals=2.1,
                expected_away_goals=0.7,
            )
        ]
        summary = [
            {"match_id": 101, "league": "I1", "match_date": "2026-12-27", "match": "Inter - Como", "xg": "2.10-0.70", "prob_1": 70.0, "prob_x": 19.0, "prob_2": 11.0, "prob_over25": 58.0},
            {"match_id": 202, "league": "SP1", "match_date": "2026-12-27", "match": "Real Madrid - Getafe", "xg": "2.40-0.50", "prob_1": 78.0, "prob_x": 15.0, "prob_2": 7.0, "prob_over25": 61.0},
        ]
        payload = build_weekly_pool_payload(cands, matches_summary=summary)
        self.assertEqual(payload["active_leagues"], ["I1", "SP1"])
        by_id = {m["match_id"]: m for m in payload["matches"]}
        self.assertTrue(by_id[101]["is_top_pick"])
        self.assertTrue(by_id[101]["best_model_pick"]["has_real_odds"])
        self.assertEqual(by_id[101]["best_model_pick"]["odds"], 1.55)
        self.assertFalse(by_id[202]["is_top_pick"])
        self.assertFalse(by_id[202]["best_model_pick"]["has_real_odds"])
        self.assertIsNone(by_id[202]["best_model_pick"]["odds"])
        self.assertIsNone(by_id[202]["best_model_pick"]["ev"])
        self.assertGreater(by_id[202]["best_model_pick"]["fair_odds"], 1.0)


if __name__ == "__main__":
    unittest.main()
