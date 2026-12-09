import math
import random
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from betting_agent.backtest.simulator import run_walk_forward_backtest
from betting_agent.backtest.tuner import summarize_meta_allocation_shadow
from betting_agent.config import MetaAllocationConfig, get_strategy_config
from betting_agent.db.store import BettingStore, MatchRecord
from betting_agent.ingestion.proxy_xg import ProxyXGModel
from betting_agent.models.dixon_coles import DixonColesModel
from betting_agent.models.predictor import (
    BinaryTemperatureCalibrator,
    MatchPredictor,
    TemperatureCalibrator,
    apply_market_shrinkage,
    compute_prediction_uncertainty,
)
from betting_agent.models.radar import compute_steam_divergence, compute_value_and_trap_radar
from betting_agent.models.residual_ml import ResidualAlphaModel
from betting_agent.strategy.kelly import fractional_kelly_stake, uncertainty_adjusted_ev
from betting_agent.strategy.meta_allocator import MetaAllocator
from betting_agent.strategy.portfolio import BetCandidate
from betting_agent.telegram_pub.formatter import humanize_leg_selection


def _make_synthetic_season(n_matches: int = 300, seed: int = 42) -> list[dict]:
    rng = random.Random(seed)
    teams = [
        ("Inter", 0.55), ("Milan", 0.35), ("Juventus", 0.38), ("Napoli", 0.42),
        ("Roma", 0.25), ("Lazio", 0.22), ("Atalanta", 0.32), ("Bologna", 0.15),
        ("Fiorentina", 0.14), ("Torino", 0.02), ("Genoa", -0.08), ("Udinese", -0.10),
        ("Cagliari", -0.22), ("Verona", -0.24), ("Lecce", -0.26), ("Empoli", -0.28),
        ("Parma", -0.30), ("Como", -0.32), ("Venezia", -0.38), ("Monza", -0.35),
    ]
    base_dt = datetime(2025, 8, 18)
    matches: list[dict] = []
    match_id = 1
    for i in range(n_matches):
        h_idx = rng.randrange(len(teams))
        a_idx = rng.randrange(len(teams))
        while a_idx == h_idx:
            a_idx = rng.randrange(len(teams))
        h_name, h_str = teams[h_idx]
        a_name, a_str = teams[a_idx]
        dt = base_dt + timedelta(days=(i * 270) // max(1, n_matches))
        # Simulate xG & Poisson-like goals
        lam = math.exp(0.25 + h_str - a_str * 0.5)
        mu = math.exp(-0.05 + a_str - h_str * 0.5)
        hg = sum(1 for _ in range(6) if rng.random() < min(0.85, lam / 6.0))
        ag = sum(1 for _ in range(6) if rng.random() < min(0.85, mu / 6.0))
        # True-ish odds with ~5% vig + slight noise
        p_h = max(0.12, min(0.78, 0.42 + 0.25 * (h_str - a_str)))
        p_d = max(0.15, min(0.32, 0.28 - 0.08 * abs(h_str - a_str)))
        p_a = max(0.10, 1.0 - p_h - p_d)
        noise = rng.uniform(0.95, 1.05)
        oh = round(max(1.22, min(8.5, (1.0 / p_h) * 0.95 * noise)), 2)
        od = round(max(2.60, min(5.5, (1.0 / p_d) * 0.95)), 2)
        oa = round(max(1.25, min(9.0, (1.0 / p_a) * 0.95 / noise)), 2)
        matches.append(
            {
                "id": match_id,
                "league_code": "I1",
                "season": "2526",
                "match_date": dt.strftime("%Y-%m-%d"),
                "home_team": h_name,
                "away_team": a_name,
                "status": "FINISHED",
                "home_goals": hg,
                "away_goals": ag,
                "home_xg": round(max(0.2, lam + rng.gauss(0, 0.25)), 2),
                "away_xg": round(max(0.2, mu + rng.gauss(0, 0.25)), 2),
                "odds_home": oh,
                "odds_draw": od,
                "odds_away": oa,
                "sharp_home": round(oh * 0.99, 2),
                "sharp_draw": round(od * 0.99, 2),
                "sharp_away": round(oa * 0.99, 2),
            }
        )
        match_id += 1
    return matches


class TestQuantAlphaV20(unittest.TestCase):
    def test_strategy_config_v2_fields_loaded(self) -> None:
        get_strategy_config.cache_clear()
        cfg = get_strategy_config()
        self.assertEqual(cfg.model.attack_half_life_days, 150.0)
        self.assertEqual(cfg.model.defense_half_life_days, 240.0)
        self.assertTrue(cfg.model.enable_temperature_calibration)
        self.assertEqual(cfg.model.uncertainty_penalty_z, 0.50)
        self.assertFalse(cfg.residual_ml.enabled)
        self.assertTrue(cfg.residual_ml.shadow_mode)
        self.assertEqual(cfg.residual_ml.min_samples, 200)
        self.assertFalse(cfg.meta_allocation.enabled)
        self.assertTrue(cfg.meta_allocation.shadow_mode)
        self.assertEqual(cfg.meta_allocation.min_samples, 200)
        self.assertEqual(cfg.league_overrides["I2"]["attack_half_life_days"], 130.0)
        self.assertEqual(cfg.league_overrides["I2"]["defense_half_life_days"], 210.0)

    def test_asymmetric_dixon_coles_and_season_regimes(self) -> None:
        matches = _make_synthetic_season(120, seed=7)
        dc = DixonColesModel(attack_half_life_days=150.0, defense_half_life_days=240.0).fit(matches)
        pred_early = dc.predict("UnknownFC", "Inter", match_date="2025-09-01")
        pred_late = dc.predict("Inter", "Milan", match_date="2026-05-10")
        self.assertGreater(pred_early.prob_home + pred_early.prob_draw + pred_early.prob_away, 0.99)
        self.assertAlmostEqual(pred_late.prob_dnb_home + pred_late.prob_dnb_away, 1.0, places=3)
        self.assertGreaterEqual(pred_late.prob_multigol_1_3, 0.0)
        self.assertLessEqual(pred_late.prob_multigol_1_3, 1.0)
        self.assertLessEqual(pred_late.prob_combo_1x_u35, pred_late.prob_1x + 1e-4)

    def test_temperature_calibrator_reduces_overconfidence(self) -> None:
        rng = random.Random(123)
        probs = []
        outcomes = []
        for _ in range(150):
            # True probs moderate, model artificially sharpened (overconfident)
            p_true = (0.45, 0.27, 0.28)
            r = rng.random()
            y = 0 if r < p_true[0] else (1 if r < p_true[0] + p_true[1] else 2)
            probs.append((0.72, 0.14, 0.14))
            outcomes.append(y)

        cal = TemperatureCalibrator().fit(probs, outcomes)
        self.assertGreater(cal.temperature, 1.1)
        ch, cd, ca = cal.calibrate(0.72, 0.14, 0.14)
        self.assertLess(ch, 0.72)
        self.assertAlmostEqual(ch + cd + ca, 1.0, places=5)

        ou_probs = [0.78] * 80
        ou_outcomes = [1 if i % 2 == 0 else 0 for i in range(80)]
        ou_cal = BinaryTemperatureCalibrator().fit(ou_probs, ou_outcomes)
        self.assertGreater(ou_cal.temperature, 1.1)
        p_o, p_u = ou_cal.calibrate(0.78)
        self.assertLess(p_o, 0.78)
        self.assertAlmostEqual(p_o + p_u, 1.0, places=5)

    def test_uncertainty_adjusted_kelly_reduces_stake(self) -> None:
        unc_low = compute_prediction_uncertainty((0.55, 0.25, 0.20), (0.54, 0.25, 0.21), min_team_games=12)
        unc_high = compute_prediction_uncertainty((0.70, 0.15, 0.15), (0.40, 0.30, 0.30), min_team_games=4)
        self.assertGreater(unc_high, unc_low)

        ev_base = uncertainty_adjusted_ev(0.58, 2.00, uncertainty=0.0, z_penalty=0.5)
        ev_pen = uncertainty_adjusted_ev(0.58, 2.00, uncertainty=unc_high, z_penalty=0.5)
        self.assertLess(ev_pen, ev_base)

        s_base = fractional_kelly_stake(0.58, 2.00, uncertainty=0.0, uncertainty_penalty_z=0.5)
        s_pen = fractional_kelly_stake(0.58, 2.00, uncertainty=unc_high, uncertainty_penalty_z=0.5)
        self.assertLess(s_pen, s_base)

    def test_derived_market_humanization_and_enriched_proxy_xg(self) -> None:
        pxg = ProxyXGModel()
        # Legacy 5-arg signature still works
        val = pxg.predict_one(12, 5, 6, 2, True)
        self.assertGreater(val, 0.1)

        # Match dict with weather & opp_sot
        pair = pxg.predict_match(
            {
                "home_shots": 15,
                "away_shots": 8,
                "home_shots_on_target": 7,
                "away_shots_on_target": 2,
                "home_corners": 6,
                "away_corners": 3,
                "home_goals": 2,
                "away_goals": 0,
                "is_heavy_weather": True,
            }
        )
        self.assertIsNotNone(pair)

        leg_dnb = BetCandidate(1, "I1", "2026-10-01", "Inter", "Milan", "DNB", "HOME", 1.55, 0.68, 0.05, 1.48, 1.9, 1.0)
        leg_mg = BetCandidate(1, "I1", "2026-10-01", "Inter", "Milan", "MULTIGOL", "1_3", 1.45, 0.72, 0.04, 1.40, 1.9, 1.0)
        self.assertIn("Draw No Bet", humanize_leg_selection(leg_dnb))
        self.assertIn("Multigol 1-3", humanize_leg_selection(leg_mg))

    def test_residual_ml_bounded_shifts(self) -> None:
        matches = _make_synthetic_season(200, seed=99)
        res_model = ResidualAlphaModel(min_training_matches=100).fit(matches[:180])
        self.assertTrue(res_model.is_fitted)

        predictor = MatchPredictor(enable_temperature_calibration=True).fit(matches[:180])
        raw_pred = predictor.predict("Inter", "Monza", match_date=matches[185]["match_date"])
        adj_pred = res_model.adjust_prediction(raw_pred, matches[185], matches[:180], max_shift=0.04)
        self.assertAlmostEqual(adj_pred.prob_home + adj_pred.prob_draw + adj_pred.prob_away, 1.0, places=4)
        self.assertLessEqual(abs(adj_pred.prob_home - raw_pred.prob_home), 0.08)

    def test_odds_velocity_and_steam_divergence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = BettingStore(Path(tmp) / "test.db")
            m_id = store.upsert_match(
                MatchRecord(
                    league_code="I1",
                    season="2627",
                    match_date="2026-11-01",
                    home_team="Napoli",
                    away_team="Roma",
                    status="SCHEDULED",
                    odds_home=2.10,
                    odds_draw=3.30,
                    odds_away=3.60,
                    sharp_home=2.05,
                    sharp_draw=3.25,
                    sharp_away=3.55,
                )
            )
            store.save_odds_snapshots(
                m_id,
                {"pinnacle": {"home": 1.85, "draw": 3.45, "away": 4.40}},
                captured_at="2026-10-30T10:00:00Z",
            )
            store.save_odds_snapshots(
                m_id,
                {"pinnacle": {"home": 2.20, "draw": 3.20, "away": 3.30}},
                captured_at="2026-11-01T10:00:00Z",
            )
            vel = store.get_odds_velocity(m_id)
            self.assertEqual(vel[("1X2", "HOME")]["direction"], "STEAM_AGAINST")
            self.assertEqual(vel[("1X2", "AWAY")]["direction"], "STEAM_FOR")

            c_home = BetCandidate(m_id, "I1", "2026-11-01", "Napoli", "Roma", "1X2", "HOME", 2.20, 0.50, 0.10, 2.04, 1.6, 1.1)
            c_away = BetCandidate(m_id, "I1", "2026-11-01", "Napoli", "Roma", "1X2", "AWAY", 3.30, 0.34, 0.12, 3.00, 1.6, 1.1)
            steam = compute_steam_divergence([c_home, c_away], {m_id: vel})
            self.assertIn((m_id, "1X2", "HOME"), steam["blocked_keys"])
            self.assertEqual(len(steam["steam_boosts"]), 1)

            radar = compute_value_and_trap_radar([], [c_home, c_away], [], velocity_by_match={m_id: vel})
            self.assertEqual(radar["match_badges"].get(str(m_id)), "⛔ STEAM AGAINST")
            store.close()

    def test_meta_allocator_neutral_and_bayesian_adaptation(self) -> None:
        cfg = MetaAllocationConfig(enabled=True, min_samples=30, min_settled_picks=30, neg_clv_ev_bump=0.015, pos_clv_stake_boost=1.15)
        small = MetaAllocator(records=[{"league_code": "I2", "market": "1X2", "clv_pct": -5.0}] * 10, cfg=cfg)
        adj_small = small.get_adjustment("I2", "1X2")
        self.assertEqual(adj_small.ev_delta, 0.0)
        self.assertEqual(adj_small.stake_multiplier, 1.0)

        records = (
            [{"league_code": "I2", "market": "1X2", "clv_pct": -3.5}] * 15
            + [{"league_code": "E0", "market": "1X2", "clv_pct": 4.2}] * 20
        )
        ma = MetaAllocator(records=records, cfg=cfg)
        adj_bad = ma.get_adjustment("I2", "1X2")
        adj_good = ma.get_adjustment("E0", "1X2")
        self.assertEqual(adj_bad.ev_delta, 0.015)
        self.assertEqual(adj_bad.stake_multiplier, 0.75)
        self.assertGreater(adj_good.stake_multiplier, 1.0)

        shadow_cfg = MetaAllocationConfig(enabled=False, shadow_mode=True, min_samples=200, min_settled_picks=200)
        class _DummyStore:
            def get_settled_clv_records(self):
                return records
        diag = summarize_meta_allocation_shadow(_DummyStore(), shadow_cfg)
        self.assertFalse(diag["enabled"])
        self.assertTrue(diag["shadow_mode"])
        self.assertEqual(diag["adjustments"]["I2"]["1X2"]["ev_delta"], 0.015)

    def test_walk_forward_v20_gate_benchmark(self) -> None:
        matches = _make_synthetic_season(260, seed=2026)
        base = run_walk_forward_backtest(
            matches,
            league_code="I1",
            warmup_matches=100,
            retrain_every=30,
        )
        v20 = run_walk_forward_backtest(
            matches,
            league_code="I1",
            warmup_matches=100,
            retrain_every=30,
            attack_half_life_days=150.0,
            defense_half_life_days=240.0,
            enable_temperature_calibration=True,
            market_shrinkage_weight=0.20,
            uncertainty_penalty_z=0.50,
            enable_residual_ml=False,
        )
        self.assertGreater(v20.total_matches_evaluated, 100)
        self.assertTrue(math.isfinite(v20.log_loss_1x2))
        self.assertTrue(math.isfinite(v20.log_loss_ou25))
        self.assertTrue(math.isfinite(v20.brier_score_1x2))
        self.assertLessEqual(v20.log_loss_1x2, base.log_loss_1x2 + 0.03)
