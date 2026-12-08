import random
import unittest
from datetime import datetime, timedelta

from betting_agent.models.dixon_coles import DixonColesModel
from betting_agent.models.elo import EloTracker
from betting_agent.models.predictor import MatchPredictor


def make_synthetic_season(n_matches: int = 160, seed: int = 42) -> list[dict]:
    rng = random.Random(seed)
    teams = ["Inter", "Milan", "Juventus", "Napoli", "Atalanta", "Roma", "Lazio", "Bologna", "Torino", "Fiorentina"]
    strength = {t: (1.0 - i * 0.08) for i, t in enumerate(teams)}
    start = datetime(2025, 8, 20)
    matches = []
    for i in range(n_matches):
        h, a = rng.sample(teams, 2)
        lam_h = max(0.4, 1.35 * strength[h] / strength[a])
        lam_a = max(0.3, 1.05 * strength[a] / strength[h])
        hg = min(6, int(rng.expovariate(1.0 / lam_h)))
        ag = min(6, int(rng.expovariate(1.0 / lam_a)))
        dt = (start + timedelta(days=i * 2)).strftime("%Y-%m-%d")
        matches.append(
            {
                "id": i + 1,
                "league_code": "I1",
                "season": "2526",
                "match_date": dt,
                "home_team": h,
                "away_team": a,
                "status": "FINISHED",
                "home_goals": hg,
                "away_goals": ag,
                "home_xg": round(lam_h, 2),
                "away_xg": round(lam_a, 2),
                "is_proxy_xg": 0,
                "odds_home": round(max(1.25, 2.2 * strength[a] / strength[h]), 2),
                "odds_draw": 3.40,
                "odds_away": round(max(1.30, 3.1 * strength[h] / strength[a]), 2),
            }
        )
    return matches


class TestDixonColesAndElo(unittest.TestCase):
    def test_dixon_coles_probabilities(self):
        matches = make_synthetic_season(140)
        dc = DixonColesModel().fit(matches)
        pred = dc.predict("Inter", "Fiorentina")
        self.assertAlmostEqual(pred.prob_home + pred.prob_draw + pred.prob_away, 1.0, places=3)
        self.assertAlmostEqual(pred.prob_over25 + pred.prob_under25, 1.0, places=3)
        self.assertAlmostEqual(pred.prob_btts_yes + pred.prob_btts_no, 1.0, places=3)
        self.assertGreater(pred.expected_home_goals, 0.3)

    def test_elo_and_predictor(self):
        matches = make_synthetic_season(140)
        elo = EloTracker().fit_matches(matches)
        self.assertGreater(elo.get_rating("Inter"), elo.get_rating("Fiorentina") - 150)
        predictor = MatchPredictor().fit(matches)
        p = predictor.predict("Inter", "Roma")
        self.assertAlmostEqual(p.prob_home + p.prob_draw + p.prob_away, 1.0, places=3)


if __name__ == "__main__":
    unittest.main()
