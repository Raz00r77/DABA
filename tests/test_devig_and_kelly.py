import unittest

from betting_agent.models.devig import compute_clv_pct, compute_ev, devig, min_acceptable_odds
from betting_agent.strategy.kelly import fractional_kelly_stake, full_kelly_fraction


class TestDevigAndKelly(unittest.TestCase):
    def test_shin_and_power_sum_to_one(self):
        odds = [1.85, 3.50, 4.40]
        p_shin = devig(odds, method="shin")
        p_pow = devig(odds, method="power")
        self.assertAlmostEqual(sum(p_shin), 1.0, places=6)
        self.assertAlmostEqual(sum(p_pow), 1.0, places=6)
        self.assertGreater(p_shin[0], p_shin[1])
        self.assertGreater(p_shin[1], p_shin[2])

    def test_ev_and_min_odds(self):
        ev = compute_ev(0.55, 2.00)
        self.assertAlmostEqual(ev, 0.10, places=6)
        min_q = min_acceptable_odds(0.55, ev_buffer=0.02)
        self.assertAlmostEqual(min_q, 1.85, places=2)
        self.assertGreater(compute_clv_pct(2.10, 0.50), 0.0)

    def test_kelly_bounds(self):
        self.assertEqual(full_kelly_fraction(0.40, 2.00), 0.0)
        f = fractional_kelly_stake(0.60, 2.10, kelly_fraction=0.25, max_stake_pct=0.03)
        self.assertGreater(f, 0.0)
        self.assertLessEqual(f, 0.03)


if __name__ == "__main__":
    unittest.main()
