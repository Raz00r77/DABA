import unittest
from pathlib import Path

from betting_agent.config import get_strategy_config
from betting_agent.ingestion.proxy_xg import ProxyXGModel
from betting_agent.models.dixon_coles import DixonColesModel
from betting_agent.models.predictor import MatchPredictor, apply_key_absence_delta
from betting_agent.models.radar import compute_value_and_trap_radar
from betting_agent.strategy.portfolio import BetCandidate, extract_candidates
from betting_agent.strategy.weekly_builder import build_weekly_pool_payload
from tests.test_dixon_coles_and_elo import make_synthetic_season

ROOT = Path(__file__).resolve().parents[1]


class TestDabaV4Evolution(unittest.TestCase):
    def test_priority1_topdown_sharp_and_vig_metrics(self) -> None:
        matches = make_synthetic_season(120, seed=17)
        predictor = MatchPredictor().fit(matches)
        pred = predictor.predict("Inter", "Milan")

        match_row = {
            "id": 901,
            "league_code": "I1",
            "match_date": "2026-12-28",
            "home_team": "Inter",
            "away_team": "Milan",
            "odds_home": 1.95,
            "odds_draw": 3.40,
            "odds_away": 4.10,
            "odds_over25": 1.85,
            "odds_under25": 1.95,
            "sharp_home": 1.80,
            "sharp_draw": 3.55,
            "sharp_away": 4.50,
        }
        cands = extract_candidates(match_row, pred)
        home_1x2 = next(c for c in cands if c.market == "1X2" and c.selection == "HOME")
        o15 = next(c for c in cands if c.market == "TOTALS" and c.selection == "OVER_1.5")

        self.assertIsNotNone(home_1x2.sharp_fair_odds)
        self.assertIsNotNone(home_1x2.sharp_edge_pct)
        self.assertGreater(home_1x2.sharp_edge_pct, 0.0)  # Soft 1.95 > Sharp 1.80
        self.assertIsNotNone(home_1x2.market_vig_pct)
        self.assertLess(home_1x2.market_vig_pct, o15.market_vig_pct)  # Main 1X2 has lower vig than derived O1.5

        radar = compute_value_and_trap_radar([match_row], cands, matches)
        self.assertGreaterEqual(len(radar["sharp_signals"]), 1)
        self.assertIn("sharp_fair_odds", radar["sharp_signals"][0])
        self.assertIn("market_vig_pct", radar["sharp_signals"][0])

    def test_priority2_regularized_key_absence_delta_cap(self) -> None:
        matches = make_synthetic_season(120, seed=19)
        predictor = MatchPredictor().fit(matches)
        pred = predictor.predict("Inter", "Milan")

        # Neutral when no KEY_INJURY / TURNOVER_ALERT
        same_pred, meta_none = apply_key_absence_delta(pred, ["MOTIVATION_HIGH"], home_affected=True)
        self.assertIsNone(meta_none)
        self.assertEqual(same_pred.expected_home_goals, pred.expected_home_goals)

        # Capped at <= 0.20 xG even when both KEY_INJURY and TURNOVER_ALERT are active
        adj_pred, meta = apply_key_absence_delta(
            pred,
            ["KEY_INJURY", "TURNOVER_ALERT"],
            home_affected=True,
            away_affected=False,
            reason_hint="Inter senza bomber titolare",
            max_xg_delta=0.20,
        )
        self.assertIsNotNone(meta)
        self.assertLessEqual(abs(meta["delta_home"]), 0.201)
        self.assertEqual(meta["delta_away"], 0.0)
        self.assertLess(adj_pred.expected_home_goals, pred.expected_home_goals)
        self.assertAlmostEqual(adj_pred.prob_home + adj_pred.prob_draw + adj_pred.prob_away, 1.0, places=4)
        self.assertGreater(adj_pred.uncertainty, pred.uncertainty)

    def test_priority3_official_vs_watchlist_separation(self) -> None:
        cfg = get_strategy_config()
        official = BetCandidate(1, "I1", "2026-12-29", "Inter", "Lecce", "1X2", "HOME", 1.85, 0.59, 0.0915, 1.73, 2.0, 0.7, market_vig_pct=4.5)
        watchlist = BetCandidate(2, "E0", "2026-12-29", "Brighton", "Fulham", "1X2", "HOME", 2.65, 0.46, 0.06, 2.22, 1.6, 1.2, market_vig_pct=4.8)

        payload = build_weekly_pool_payload(
            [official, watchlist],
            cfg=cfg,
            xg_adjustments={"1": {"delta_home": -0.14, "delta_away": 0.0, "tags": ["KEY_INJURY"], "reason": "Test"}},
        )
        self.assertEqual(len(payload["singles"]), 1)
        self.assertEqual(payload["singles"][0]["match_id"], 1)
        self.assertEqual(payload["singles"][0]["signal_tier"], "OFFICIAL")
        self.assertEqual(payload["singles"][0]["vig_tier"], "LOW")
        self.assertIn("xg_adjustment", payload["singles"][0])

        self.assertEqual(len(payload["watchlist_candidates"]), 1)
        self.assertEqual(payload["watchlist_candidates"][0]["match_id"], 2)
        self.assertEqual(payload["watchlist_candidates"][0]["signal_tier"], "WATCHLIST")

    def test_priority4_miniapp_copilot_and_book_check_present(self) -> None:
        html = (ROOT / "docs" / "app" / "index.html").read_text(encoding="utf-8")
        js = (ROOT / "docs" / "app" / "app.js").read_text(encoding="utf-8")
        self.assertIn("dockCopilotPanel", html)
        self.assertIn("btnToggleCopilot", html)
        self.assertIn("personalEdgeBox", html)
        self.assertIn("watchlistSection", html)
        for sym in (
            "evaluateBookmakerOdds",
            "renderBookCheckRow",
            "analyzeSlipCopilot",
            "replaceWeakestLeg",
            "computePersonalEdgeProfile",
            "renderWatchlistSection",
            "getMarketFamily",
            "marketFamilyFilterBar",
        ):
            self.assertIn(sym, js if sym != "marketFamilyFilterBar" else html)

    def test_v41_proxy_xg_unbiased_and_dc_safeguard(self) -> None:
        # 1. ProxyXG default prior stays realistic (~2.74 goals/match on typical box score)
        px = ProxyXGModel()
        px.weights = px._default_prior_weights()
        pair = px.predict_match({
            "home_shots": 14, "away_shots": 11,
            "home_shots_on_target": 5, "away_shots_on_target": 4,
            "home_corners": 5, "away_corners": 4,
            "home_goals": 1, "away_goals": 1,
        })
        self.assertIsNotNone(pair)
        tot_px = pair[0] + pair[1]
        self.assertGreaterEqual(tot_px, 2.30)
        self.assertLessEqual(tot_px, 3.15)

        # 2. Goal-calibrated fallback with >= 30 matches (zero goal leakage: weights[4] == 0.0)
        synth = []
        for i in range(40):
            synth.append({
                "home_shots": 12 + (i % 5), "away_shots": 9 + (i % 4),
                "home_shots_on_target": 4 + (i % 3), "away_shots_on_target": 3 + (i % 2),
                "home_corners": 5, "away_corners": 4,
                "home_goals": 1 + (1 if i % 3 == 0 else 0),
                "away_goals": 1 + (1 if i % 4 == 0 else 0),
                "home_xg": None, "away_xg": None, "is_proxy_xg": 0,
            })
        px2 = ProxyXGModel().fit(synth)
        self.assertEqual(px2.weights[4], 0.0)

        # 3. DixonColesModel mean-preserving xG safeguard resists +45% corrupted legacy proxy-xG
        base_matches = make_synthetic_season(120, seed=42)
        corrupted = []
        for m in base_matches:
            mc = dict(m)
            mc["home_xg"] = round(float(m["home_goals"]) * 1.45 + 0.25, 2)
            mc["away_xg"] = round(float(m["away_goals"]) * 1.45 + 0.20, 2)
            corrupted.append(mc)
        dc_clean = DixonColesModel().fit(base_matches)
        dc_corr = DixonColesModel().fit(corrupted)
        mean_real = sum(m["home_goals"] + m["away_goals"] for m in base_matches) / len(base_matches)
        self.assertLess(abs((dc_corr.avg_home_rate + dc_corr.avg_away_rate) - mean_real), 0.35)
        self.assertLess(abs((dc_corr.avg_home_rate + dc_corr.avg_away_rate) - (dc_clean.avg_home_rate + dc_clean.avg_away_rate)), 0.35)

    def test_v41_family_diverse_match_alternatives(self) -> None:
        cfg = get_strategy_config()
        # Same match with 4 OVER/BTTS options scoring higher than UNDER/OUTCOME/MG_COMBO
        cands = [
            BetCandidate(10, "I1", "2026-12-29", "Inter", "Milan", "TOTALS", "OVER_2.5", 1.85, 0.59, 0.091, 1.72, 1.5, 1.2),
            BetCandidate(10, "I1", "2026-12-29", "Inter", "Milan", "BTTS", "YES", 1.80, 0.60, 0.080, 1.70, 1.5, 1.2),
            BetCandidate(10, "I1", "2026-12-29", "Inter", "Milan", "TOTALS", "OVER_3.5", 2.90, 0.38, 0.102, 2.68, 1.5, 1.2),
            BetCandidate(10, "I1", "2026-12-29", "Inter", "Milan", "TOTALS", "UNDER_2.5", 2.00, 0.51, 0.020, 1.98, 1.5, 1.2),
            BetCandidate(10, "I1", "2026-12-29", "Inter", "Milan", "1X2", "HOME", 2.05, 0.50, 0.025, 2.02, 1.5, 1.2),
            BetCandidate(10, "I1", "2026-12-29", "Inter", "Milan", "MULTIGOL", "2_4", 1.60, 0.63, 0.008, 1.61, 1.5, 1.2),
        ]
        payload = build_weekly_pool_payload(cands, cfg=cfg)
        alts = payload["match_alternatives"]["10"]
        self.assertEqual(len(alts), 5)
        mkts_sels = {(a["market"], a["selection"]) for a in alts}
        self.assertIn(("TOTALS", "UNDER_2.5"), mkts_sels)
        self.assertIn(("1X2", "HOME"), mkts_sels)
        self.assertIn(("MULTIGOL", "2_4"), mkts_sels)


if __name__ == "__main__":
    unittest.main()
