import unittest
from pathlib import Path

from betting_agent.config import get_strategy_config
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
        ):
            self.assertIn(sym, js)


if __name__ == "__main__":
    unittest.main()
