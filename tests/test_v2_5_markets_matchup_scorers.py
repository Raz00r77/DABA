from __future__ import annotations

import math
import random
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from betting_agent.backtest.simulator import run_walk_forward_backtest
from betting_agent.db.store import BettingStore, _evaluate_leg
from betting_agent.models.dixon_coles import compute_bivariate_markets
from betting_agent.models.predictor import MatchPredictor, apply_contextual_matchup, apply_market_shrinkage
from betting_agent.models.props_model import generate_match_props_and_profile
from betting_agent.strategy.portfolio import extract_candidates


def _make_matches(n: int = 220, seed: int = 2026) -> list[dict]:
    rng = random.Random(seed)
    teams = ["Inter", "Milan", "Juventus", "Napoli", "Atalanta", "Roma", "Lazio", "Bologna", "Fiorentina", "Monza"]
    strength = {t: (len(teams) - idx) * 0.12 for idx, t in enumerate(teams)}
    start = datetime(2026, 8, 15)
    out = []
    for i in range(n):
        ht = teams[i % len(teams)]
        at = teams[(i * 3 + 1) % len(teams)]
        if ht == at:
            at = teams[(i + 2) % len(teams)]
        lh = math.exp(0.22 + strength[ht] - strength[at])
        la = math.exp(-0.05 + strength[at] - strength[ht])
        # Deterministic pseudo-Poisson draws via uniform sum
        hg = sum(1 for _ in range(5) if rng.random() < min(0.85, lh / 5.0))
        ag = sum(1 for _ in range(5) if rng.random() < min(0.85, la / 5.0))
        dt = (start + timedelta(days=i)).strftime("%Y-%m-%d")
        grid = compute_bivariate_markets(lh, la, rho=-0.08)
        out.append(
            {
                "id": i + 1,
                "league_code": "I1",
                "season": "2627",
                "match_date": dt,
                "home_team": ht,
                "away_team": at,
                "status": "FINISHED",
                "home_goals": hg,
                "away_goals": ag,
                "home_xg": round(lh, 2),
                "away_xg": round(la, 2),
                "odds_home": round(1.0 / max(0.08, grid["prob_home"] * 1.05), 2),
                "odds_draw": round(1.0 / max(0.08, grid["prob_draw"] * 1.05), 2),
                "odds_away": round(1.0 / max(0.08, grid["prob_away"] * 1.05), 2),
                "odds_over25": round(1.0 / max(0.10, grid["prob_over25"] * 1.05), 2),
                "odds_under25": round(1.0 / max(0.10, grid["prob_under25"] * 1.05), 2),
            }
        )
    return out


class TestV25MarketsMatchupScorers(unittest.TestCase):
    def test_bivariate_matrix_coherence_and_shrinkage_consistency(self) -> None:
        grid = compute_bivariate_markets(1.65, 1.05, rho=-0.08)
        self.assertAlmostEqual(grid["prob_over15"] + grid["prob_under15"], 1.0, places=4)
        self.assertAlmostEqual(grid["prob_over25"] + grid["prob_under25"], 1.0, places=4)
        self.assertAlmostEqual(grid["prob_over35"] + grid["prob_under35"], 1.0, places=4)
        self.assertAlmostEqual(grid["prob_btts_yes"] + grid["prob_btts_no"], 1.0, places=4)
        self.assertLessEqual(grid["prob_multigol_1_3"], grid["prob_multigol_1_4"] + 1e-5)
        self.assertLessEqual(grid["prob_multigol_1_4"], grid["prob_multigol_1_5"] + 1e-5)

        matches = _make_matches(120, seed=11)
        predictor = MatchPredictor().fit(matches)
        raw = predictor.predict("Inter", "Monza", match_league_code="I1", match_date="2026-12-20")
        # Market implies tighter low-scoring game than raw model
        market_row = {
            "id": 999,
            "league_code": "I1",
            "match_date": "2026-12-20",
            "home_team": "Inter",
            "away_team": "Monza",
            "odds_home": 1.65,
            "odds_draw": 3.70,
            "odds_away": 5.50,
            "odds_over25": 2.35,
            "odds_under25": 1.60,
        }
        shrunk = apply_market_shrinkage(raw, market_row, market_weight=0.25)
        self.assertLess(shrunk.prob_over15, raw.prob_over15)
        self.assertAlmostEqual(shrunk.prob_over15 + shrunk.prob_under15, 1.0, places=4)

        cands = extract_candidates(market_row, shrunk)
        keys = {(c.market, c.selection) for c in cands}
        for expected in (
            ("TOTALS", "OVER_1.5"),
            ("TOTALS", "UNDER_3.5"),
            ("BTTS", "YES"),
            ("BTTS", "NO"),
            ("MULTIGOL", "1_3"),
            ("MULTIGOL", "1_4"),
            ("MULTIGOL", "2_4"),
            ("MULTIGOL", "2_5"),
            ("COMBO", "1X_U3.5"),
            ("COMBO", "1X_O1.5"),
            ("COMBO", "1_O1.5"),
        ):
            self.assertIn(expected, keys, msg=f"Missing candidate {expected}")

    def test_evaluate_leg_supports_all_new_markets(self) -> None:
        self.assertTrue(_evaluate_leg("TOTALS", "UNDER_1.5", 1, 0))
        self.assertFalse(_evaluate_leg("TOTALS", "UNDER_1.5", 1, 1))
        self.assertTrue(_evaluate_leg("TOTALS", "OVER_3.5", 3, 1))
        self.assertTrue(_evaluate_leg("MULTIGOL", "1_4", 2, 2))
        self.assertFalse(_evaluate_leg("MULTIGOL", "1_4", 3, 2))
        self.assertTrue(_evaluate_leg("MULTIGOL", "1_5", 3, 2))
        self.assertTrue(_evaluate_leg("MULTIGOL", "2_3", 2, 1))
        self.assertTrue(_evaluate_leg("MULTIGOL", "2_5", 4, 1))
        self.assertTrue(_evaluate_leg("COMBO", "X2_U3.5", 1, 2))
        self.assertFalse(_evaluate_leg("COMBO", "X2_U3.5", 2, 3))
        self.assertTrue(_evaluate_leg("COMBO", "1X_O1.5", 1, 1))
        self.assertTrue(_evaluate_leg("COMBO", "X2_O1.5", 1, 2))
        self.assertTrue(_evaluate_leg("COMBO", "2_O1.5", 0, 2))
        self.assertFalse(_evaluate_leg("COMBO", "2_O1.5", 0, 1))

    def test_bayesian_h2h_zero_leakage_and_contextual_matchup(self) -> None:
        base_matches = _make_matches(140, seed=42)
        h2h_boosted = list(base_matches)
        # Historical Juve dominance over Monza prior to 2026-12-20
        for idx, dt in enumerate(("2025-10-01", "2026-03-15", "2026-10-10")):
            h2h_boosted.append(
                {
                    "id": 500 + idx,
                    "league_code": "I1",
                    "season": "2627",
                    "match_date": dt,
                    "home_team": "Juventus",
                    "away_team": "Monza",
                    "status": "FINISHED",
                    "home_goals": 4,
                    "away_goals": 0,
                    "home_xg": 3.2,
                    "away_xg": 0.4,
                }
            )
        p_base = MatchPredictor().fit(base_matches)
        p_h2h = MatchPredictor().fit(h2h_boosted)

        pred_base = p_base.predict("Juventus", "Monza", match_league_code="I1", match_date="2026-12-20")
        pred_h2h = p_h2h.predict("Juventus", "Monza", match_league_code="I1", match_date="2026-12-20")
        self.assertGreater(pred_h2h.expected_home_goals, pred_base.expected_home_goals)

        mh_prior, ma_prior = p_h2h._compute_h2h_multipliers("Juventus", "Monza", 1.8, 0.9, match_date="2026-12-20")
        self.assertGreater(mh_prior, 1.0)
        self.assertLessEqual(mh_prior, 1.07)
        self.assertLess(ma_prior, 1.0)
        self.assertGreaterEqual(ma_prior, 0.93)

        # Zero leakage: matches on or after match_date must be ignored
        mh_early, _ = p_h2h._compute_h2h_multipliers("Juventus", "Monza", 1.8, 0.9, match_date="2025-09-01")
        self.assertAlmostEqual(mh_early, 1.0, places=4)

        # Severe referee + defensive mismatch reduces goal tempo
        adj = apply_contextual_matchup(
            pred_h2h,
            home_metrics={"sot_for_90": 3.4, "sot_against_90": 3.2, "ppda": 13.0},
            away_metrics={"sot_for_90": 3.1, "sot_against_90": 3.3, "ppda": 13.5},
            referee_profile={"avg_fouls": 29.0, "severity_index": 1.3},
        )
        self.assertLess(adj.expected_home_goals, pred_h2h.expected_home_goals)
        self.assertLess(adj.expected_away_goals, pred_h2h.expected_away_goals)

    def test_player_goal_scorers_generation(self) -> None:
        out = generate_match_props_and_profile(
            match_row={
                "id": 77,
                "league_code": "I1",
                "match_date": "2026-12-20",
                "home_team": "Juventus",
                "away_team": "Monza",
            },
            home_metrics=None,
            away_metrics=None,
            home_players=[
                {
                    "player_name": "Dusan Vlahovic",
                    "minutes_played": 900,
                    "sot_per90": 1.65,
                    "xg_per90": 0.58,
                    "yellow_per90": 0.15,
                    "is_regular_starter": 1,
                }
            ],
            away_players=[],
            expected_home_goals=2.10,
            expected_away_goals=0.70,
        )
        goal_sigs = [s for s in out["signals"] if s["prop_type"] == "PLAYER_GOAL"]
        self.assertEqual(len(goal_sigs), 1)
        self.assertIn("Dusan Vlahovic", goal_sigs[0]["selection"])
        self.assertGreaterEqual(goal_sigs[0]["model_prob"], 0.45)
        self.assertEqual(len(out["dossier"]["top_scorers"]), 1)

    def test_walk_forward_backtest_gate_v25(self) -> None:
        matches = _make_matches(220, seed=99)
        res = run_walk_forward_backtest(
            matches,
            league_code="I1",
            warmup_matches=90,
            retrain_every=30,
            attack_half_life_days=150.0,
            defense_half_life_days=240.0,
            enable_temperature_calibration=True,
            market_shrinkage_weight=0.20,
            uncertainty_penalty_z=0.50,
        )
        self.assertGreater(res.total_matches_evaluated, 100)
        self.assertTrue(math.isfinite(res.log_loss_1x2))
        self.assertLess(res.log_loss_1x2, 1.15)


if __name__ == "__main__":
    unittest.main()
