"""v3.0 — Spectral Graph, Tactical Vector Space (R^5) & CP-3 Tensor residual engine tests."""

from __future__ import annotations

import math
import random
import time
import unittest
from datetime import date, timedelta

from betting_agent.backtest.simulator import run_walk_forward_backtest
from betting_agent.config import GraphTensorConfig, get_strategy_config
from betting_agent.models.graph_tensor import (
    GraphVectorTensorEngine,
    invert_matrix,
    mahalanobis,
)
from betting_agent.models.predictor import MatchPredictor


def _poisson(rng: random.Random, lam: float) -> int:
    lim = math.exp(-lam)
    k, p = 0, 1.0
    while True:
        p *= rng.random()
        if p <= lim:
            return k
        k += 1


def _odds_from(lh: float, la: float, margin: float = 1.05) -> tuple[float, float, float]:
    ph = pd = pa = 0.0
    for i in range(10):
        for j in range(10):
            p = math.exp(-lh) * lh ** i / math.factorial(i) * math.exp(-la) * la ** j / math.factorial(j)
            if i > j:
                ph += p
            elif i == j:
                pd += p
            else:
                pa += p
    return tuple(round(1.0 / (x * margin), 2) for x in (ph, pd, pa))  # type: ignore[return-value]


def make_season(seed: int, non_transitive: bool, n_teams: int = 12, rounds: int = 3) -> list[dict]:
    """Double round-robin repeated `rounds` times.

    non_transitive=True: 3 tactical styles (rock-paper-scissors); overall strength equal,
    but style A dominates B, B dominates C, C dominates A. Style shows up in shot/foul stats.
    Market odds are priced from *ratings only* (style-blind), like a naive bookmaker.
    """
    rng = random.Random(seed)
    teams = [f"T{i:02d}" for i in range(n_teams)]
    style = {t: i % 3 for i, t in enumerate(teams)}
    strength = {t: (0.0 if non_transitive else rng.gauss(0.0, 0.25)) for t in teams}
    style_profile = {0: (6.0, 3.0, 26.0, 9.0), 1: (3.5, 5.0, 20.0, 16.0), 2: (4.5, 4.0, 30.0, 12.0)}
    beats = {(0, 1), (1, 2), (2, 0)}
    fixtures = [(h, a) for h in teams for a in teams if h != a]
    out: list[dict] = []
    d0 = date(2024, 8, 1)
    mid = 0
    for r in range(rounds):
        rng.shuffle(fixtures)
        for k, (h, a) in enumerate(fixtures):
            day = d0 + timedelta(days=r * 140 + k // 6)
            base = 1.35
            lh = base * 1.12 * math.exp(strength[h] - strength[a])
            la = base / 1.12 * math.exp(strength[a] - strength[h])
            true_h, true_a = lh, la
            if non_transitive:
                if (style[h], style[a]) in beats:
                    true_h *= 1.45; true_a *= 0.70
                elif (style[a], style[h]) in beats:
                    true_h *= 0.70; true_a *= 1.45
            hg, ag = _poisson(rng, true_h), _poisson(rng, true_a)
            oh, od, oa = _odds_from(lh, la)
            ph_, pa_ = style_profile[style[h]], style_profile[style[a]]
            mid += 1
            out.append({
                "id": mid, "league_code": "I1", "match_date": day.isoformat(),
                "home_team": h, "away_team": a, "home_goals": hg, "away_goals": ag,
                "home_xg": round(true_h * rng.uniform(0.85, 1.15), 2),
                "away_xg": round(true_a * rng.uniform(0.85, 1.15), 2),
                "home_shots_on_target": round(ph_[0] + rng.gauss(0, 0.8)),
                "away_shots_on_target": round(pa_[0] + rng.gauss(0, 0.8)),
                "home_shots": round(ph_[2] / 2 + rng.gauss(0, 2)),
                "away_shots": round(pa_[2] / 2 + rng.gauss(0, 2)),
                "home_fouls": round(ph_[3] + rng.gauss(0, 2)),
                "away_fouls": round(pa_[3] + rng.gauss(0, 2)),
                "home_yellow": 2, "away_yellow": 2,
                "odds_home": oh, "odds_draw": od, "odds_away": oa,
            })
    return out


class TestLinearAlgebra(unittest.TestCase):
    def test_gauss_jordan_inverse(self) -> None:
        a = [[4.0, 1.0, 0.5, 0.0, 0.2], [1.0, 3.0, 0.3, 0.1, 0.0], [0.5, 0.3, 2.0, 0.4, 0.1],
             [0.0, 0.1, 0.4, 1.5, 0.3], [0.2, 0.0, 0.1, 0.3, 1.2]]
        inv = invert_matrix(a)
        for i in range(5):
            for j in range(5):
                v = sum(a[i][k] * inv[k][j] for k in range(5))
                self.assertAlmostEqual(v, 1.0 if i == j else 0.0, places=9)

    def test_mahalanobis_properties(self) -> None:
        inv = invert_matrix([[1.25 if i == j else 0.1 for j in range(5)] for i in range(5)])
        u, v = [1.0, 0.0, -1.0, 0.5, 0.2], [-0.5, 0.3, 0.8, 0.0, 0.0]
        self.assertAlmostEqual(mahalanobis(u, u, inv), 0.0)
        self.assertAlmostEqual(mahalanobis(u, v, inv), mahalanobis(v, u, inv))
        self.assertGreater(mahalanobis(u, v, inv), 0.0)


class TestEngine(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.season = make_season(7, non_transitive=True)
        cls.as_of = cls.season[300]["match_date"]
        cls.train = [m for m in cls.season if m["match_date"] <= cls.as_of]
        t0 = time.perf_counter()
        cls.engine = GraphVectorTensorEngine().fit(cls.train, as_of_date=cls.as_of)
        cls.fit_seconds = time.perf_counter() - t0

    def test_fit_fast_and_active(self) -> None:
        self.assertTrue(self.engine.is_fitted)
        self.assertTrue(self.engine.tensor_active)
        self.assertEqual(len(self.engine.vectors), 12)
        self.assertLess(self.fit_seconds, 1.5)

    def test_hodge_intransitivity_detected(self) -> None:
        # Equal-strength rock-paper-scissors league: large cyclic (non-gradient) share
        self.assertGreater(self.engine.intransitivity_ratio, 0.80)
        self.assertLess(max(abs(v) for v in self.engine.hodge.values()), 0.25)

    def test_tactical_analog_is_same_style(self) -> None:
        # T00 and T03 share style 0 -> nearer than T00 vs T01 (style 1)
        d_same = self.engine.tactical_distance("T00", "T03")
        d_diff = self.engine.tactical_distance("T00", "T01")
        self.assertIsNotNone(d_same)
        self.assertLess(d_same, d_diff)

    def test_style_residual_sign_and_bounds(self) -> None:
        # style 0 beats style 1: home T00 vs T01 should be shifted up; T01 vs T00 home down
        target = (date.fromisoformat(self.as_of) + timedelta(days=1)).isoformat()
        adj = self.engine.predict_adjustment("T00", "T01", match_date=target, league_code="I1")
        rev = self.engine.predict_adjustment("T01", "T00", match_date=target, league_code="I1")
        self.assertGreater(adj.delta_home, 0.0)
        self.assertLess(adj.delta_away, 0.0)
        self.assertLess(rev.delta_home, 0.0)
        for a in (adj, rev):
            self.assertLessEqual(abs(a.delta_home), 0.10 + 1e-9)
            self.assertLessEqual(abs(a.tensor_delta_home), 0.06 + 1e-9)
            self.assertLessEqual(abs(a.vector_delta_home), 0.07 + 1e-9)
            self.assertLessEqual(abs(a.graph_delta_home), 0.08 + 1e-9)

    def test_zero_leakage_future_matches_ignored(self) -> None:
        future = [dict(m, home_goals=9, away_goals=0) for m in self.season if m["match_date"] > self.as_of]
        e2 = GraphVectorTensorEngine().fit(self.train + future, as_of_date=self.as_of)
        target = (date.fromisoformat(self.as_of) + timedelta(days=1)).isoformat()
        a1 = self.engine.predict_adjustment("T00", "T01", match_date=target)
        a2 = e2.predict_adjustment("T00", "T01", match_date=target)
        self.assertEqual(a1.delta_home, a2.delta_home)
        self.assertEqual(a1.delta_away, a2.delta_away)

    def test_cold_start_neutral(self) -> None:
        e = GraphVectorTensorEngine(min_training_matches=60).fit(self.train[:20])
        self.assertFalse(e.is_fitted)
        self.assertTrue(e.predict_adjustment("T00", "T01").is_neutral)
        self.assertTrue(self.engine.predict_adjustment("T00", "UNKNOWN").is_neutral)

    def test_predictor_shadow_does_not_change_probs(self) -> None:
        base = MatchPredictor().fit(self.train, as_of_date=self.as_of)
        shadow = MatchPredictor(enable_graph_tensor=True, graph_tensor_shadow=True).fit(
            self.train, as_of_date=self.as_of)
        live = MatchPredictor(enable_graph_tensor=True).fit(self.train, as_of_date=self.as_of)
        p0 = base.predict("T00", "T01", "I1")
        p1 = shadow.predict("T00", "T01", "I1")
        p2 = live.predict("T00", "T01", "I1")
        self.assertEqual(p0.prob_home, p1.prob_home)
        self.assertIsNotNone(shadow.last_graph_tensor_adj)
        self.assertGreater(p2.expected_home_goals, p0.expected_home_goals)


class TestConfig(unittest.TestCase):
    def test_strategy_config_loads_graph_tensor(self) -> None:
        cfg = get_strategy_config()
        self.assertIsInstance(cfg.graph_tensor, GraphTensorConfig)
        self.assertAlmostEqual(
            cfg.graph_tensor.graph_weight + cfg.graph_tensor.vector_weight + cfg.graph_tensor.tensor_weight, 1.0)
        self.assertLessEqual(cfg.graph_tensor.max_log_shift, 0.10)


class TestWalkForwardGate(unittest.TestCase):
    """A/B gate: v3.0 must not degrade on standard seasons and must improve on non-transitive ones."""

    def _ab(self, season: list[dict]) -> tuple:
        kw = dict(warmup_matches=132, retrain_every=22, enable_temperature_calibration=False)
        a = run_walk_forward_backtest(season, enable_graph_tensor=False, **kw)
        b = run_walk_forward_backtest(season, enable_graph_tensor=True, **kw)
        return a, b

    def test_gate_standard_seasons_non_degrading(self) -> None:
        for seed in (11, 23):
            a, b = self._ab(make_season(seed, non_transitive=False))
            self.assertLessEqual(b.log_loss_1x2, a.log_loss_1x2 + 0.004, f"seed {seed}")
            self.assertLessEqual(b.brier_score_1x2, a.brier_score_1x2 + 0.0015, f"seed {seed}")

    def test_gate_non_transitive_improves(self) -> None:
        for seed in (5, 31):
            a, b = self._ab(make_season(seed, non_transitive=True))
            self.assertLess(b.log_loss_1x2, a.log_loss_1x2, f"seed {seed}")
            self.assertLess(b.brier_score_1x2, a.brier_score_1x2, f"seed {seed}")


if __name__ == "__main__":
    unittest.main()
