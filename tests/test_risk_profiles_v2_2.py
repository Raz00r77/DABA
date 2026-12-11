"""Unit tests for v2.2 Risk Profiles Engine (4 strict profiles + mix mode + best-pick-per-match)."""

from __future__ import annotations

import unittest

from betting_agent.config import get_strategy_config
from betting_agent.models.predictor import MatchPrediction
from betting_agent.strategy.portfolio import BetCandidate, extract_candidates
from betting_agent.strategy.profiles import (
    build_strict_profile_slip,
    filter_candidates_by_profile,
    normalize_profile_name,
    select_best_pick_for_match,
)
from betting_agent.strategy.weekly_builder import build_weekly_pool_payload


def _cand(
    match_id: int,
    league: str,
    home: str,
    away: str,
    market: str,
    selection: str,
    odds: float,
    prob: float,
    ev: float,
    match_date: str = "2099-05-10",
) -> BetCandidate:
    return BetCandidate(
        match_id=match_id,
        league_code=league,
        match_date=match_date,
        home_team=home,
        away_team=away,
        market=market,
        selection=selection,
        odds=odds,
        model_prob=prob,
        ev=ev,
        min_odds=round(1.0 / max(0.01, prob), 2),
        expected_home_goals=1.6,
        expected_away_goals=1.1,
    )


class TestRiskProfilesV22(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg = get_strategy_config()

    def test_config_loads_mix_default_and_four_profiles(self) -> None:
        self.assertEqual(self.cfg.default_operating_mode, "mix")
        for key in ("conservativo", "equilibrato", "aggressivo", "bomba"):
            self.assertIn(key, self.cfg.risk_profiles)
        self.assertAlmostEqual(self.cfg.risk_profiles["conservativo"].max_odds, 1.50, places=2)
        self.assertAlmostEqual(self.cfg.risk_profiles["equilibrato"].max_odds, 2.20, places=2)
        self.assertAlmostEqual(self.cfg.risk_profiles["aggressivo"].max_odds, 3.50, places=2)
        self.assertAlmostEqual(self.cfg.risk_profiles["bomba"].max_odds, 5.00, places=2)
        self.assertTrue(self.cfg.risk_profiles["bomba"].require_calibrated_league)
        self.assertIsNone(normalize_profile_name("mix"))
        self.assertEqual(normalize_profile_name("value"), "aggressivo")

    def test_conservativo_strict_cuts_and_risk_tag_exclusion(self) -> None:
        cands = [
            _cand(1, "I1", "Inter", "Empoli", "DOUBLE_CHANCE", "1X", 1.35, 0.78, 0.053),
            _cand(2, "I1", "Milan", "Lecce", "1X2", "HOME", 1.55, 0.70, 0.085),  # odds > 1.50 -> rejected
            _cand(3, "I1", "Napoli", "Monza", "DOUBLE_CHANCE", "1X", 1.30, 0.78, 0.002),  # ev < 0.005 -> rejected
            _cand(4, "I1", "Roma", "Como", "DOUBLE_CHANCE", "1X", 1.40, 0.76, 0.064),  # tagged TURNOVER_ALERT -> rejected
        ]
        tags_map = {"4:DOUBLE_CHANCE:1X": ["TURNOVER_ALERT"]}
        res = filter_candidates_by_profile(cands, "conservativo", cfg=self.cfg, tags_map=tags_map)
        self.assertEqual(len(res), 1)
        self.assertEqual(res[0].match_id, 1)

    def test_extract_candidates_derives_over15_under35_and_multigol(self) -> None:
        match_row = {
            "id": 42,
            "league_code": "I1",
            "match_date": "2099-05-10",
            "home_team": "Inter",
            "away_team": "Bologna",
            "odds_home": 1.70,
            "odds_draw": 3.70,
            "odds_away": 5.00,
            "odds_over25": 1.90,
            "odds_under25": 1.90,
        }
        pred = MatchPrediction(
            home_team="Inter",
            away_team="Bologna",
            expected_home_goals=1.75,
            expected_away_goals=0.95,
            prob_home=0.58,
            prob_draw=0.24,
            prob_away=0.18,
            prob_1x=0.82,
            prob_x2=0.42,
            prob_12=0.76,
            prob_over15=0.79,
            prob_over25=0.52,
            prob_under25=0.48,
            prob_under35=0.74,
            prob_btts_yes=0.51,
            prob_btts_no=0.49,
            prob_multigol_1_3=0.71,
            prob_multigol_2_4=0.62,
        )
        cands = extract_candidates(match_row, pred)
        keys = {(c.market, c.selection) for c in cands}
        self.assertIn(("TOTALS", "OVER_1.5"), keys)
        self.assertIn(("TOTALS", "UNDER_3.5"), keys)
        self.assertIn(("MULTIGOL", "1_3"), keys)
        self.assertIn(("MULTIGOL", "2_4"), keys)
        self.assertIn(("DOUBLE_CHANCE", "12"), keys)

    def test_bomba_enforces_calibrated_league_and_odds_cap(self) -> None:
        cands = [
            _cand(10, "I1", "Torino", "Juventus", "1X2", "DRAW", 3.40, 0.32, 0.088),  # valid calibrated
            _cand(11, "UCL", "Benfica", "OFI Crete", "1X2", "AWAY", 4.20, 0.27, 0.134),  # uncalibrated cup -> rejected
            _cand(12, "I1", "Genoa", "Atalanta", "1X2", "HOME", 5.80, 0.20, 0.160),  # odds > 5.00 -> rejected
            _cand(13, "E0", "Fulham", "Arsenal", "1X2", "DRAW", 3.80, 0.29, 0.102),  # valid calibrated
            _cand(14, "D1", "Mainz", "Bayern", "1X2", "DRAW", 4.10, 0.26, 0.066),  # valid calibrated
        ]
        filtered = filter_candidates_by_profile(cands, "bomba", cfg=self.cfg)
        self.assertEqual({c.match_id for c in filtered}, {10, 13, 14})
        slip = build_strict_profile_slip(cands, "bomba", cfg=self.cfg)
        self.assertIsNotNone(slip)
        assert slip is not None
        self.assertEqual(slip["legs_count"], 3)
        self.assertTrue(all(3.00 <= l["odds"] <= 5.00 for l in slip["legs"]))

    def test_select_best_pick_for_match_strict_no_fallback(self) -> None:
        cands = [
            # Match 100 has both conservativo (1X @ 1.38) and equilibrato (1 @ 1.85)
            _cand(100, "I1", "Milan", "Fiorentina", "DOUBLE_CHANCE", "1X", 1.38, 0.76, 0.049),
            _cand(100, "I1", "Milan", "Fiorentina", "1X2", "HOME", 1.85, 0.58, 0.073),
            # Match 200 has ONLY equilibrato odds (2.05), NO conservativo market <= 1.50
            _cand(200, "I1", "Lazio", "Bologna", "1X2", "HOME", 2.05, 0.52, 0.066),
            # Match 300 is in uncalibrated cup UCL
            _cand(300, "UCL", "Real Madrid", "Porto", "1X2", "DRAW", 4.10, 0.27, 0.107),
        ]

        # Match 100 under conservativo -> selects 1X @ 1.38 (NOT 1 @ 1.85)
        r1 = select_best_pick_for_match(cands, 100, "conservativo", cfg=self.cfg)
        self.assertTrue(r1["found"])
        self.assertEqual(r1["pick"]["market"], "DOUBLE_CHANCE")
        self.assertLessEqual(r1["pick"]["odds"], 1.50)

        # Match 200 under conservativo -> NOT FOUND, NO fallback to equilibrato
        r2 = select_best_pick_for_match(cands, "Lazio", "conservativo", cfg=self.cfg)
        self.assertFalse(r2["found"])
        self.assertIsNone(r2["pick"])
        self.assertIn("Nessun fallback", r2["reason"])

        # Match 300 under bomba -> rejected due to uncalibrated league UCL
        r3 = select_best_pick_for_match(cands, 300, "bomba", cfg=self.cfg)
        self.assertFalse(r3["found"])
        self.assertIsNone(r3["pick"])
        self.assertIn("lega calibrata", r3["reason"])

    def test_weekly_pool_preserves_mix_and_includes_strict_profiles(self) -> None:
        cands = [
            _cand(1, "I1", "Inter", "Empoli", "DOUBLE_CHANCE", "1X", 1.32, 0.80, 0.056),
            _cand(2, "I1", "Napoli", "Monza", "DOUBLE_CHANCE", "1X", 1.40, 0.75, 0.050),
            _cand(3, "E0", "Arsenal", "Wolves", "1X2", "HOME", 1.75, 0.61, 0.067),
            _cand(4, "D1", "Dortmund", "Augsburg", "1X2", "HOME", 1.90, 0.56, 0.064),
            _cand(5, "SP1", "Betis", "Getafe", "1X2", "HOME", 2.40, 0.45, 0.080),
        ]
        payload = build_weekly_pool_payload(cands, cfg=self.cfg)
        # Mix mode preserved
        self.assertEqual(payload["default_mode"], "mix")
        self.assertIn("presets", payload)
        self.assertIn("singles", payload)
        self.assertIn("ranked_candidates", payload)
        # Strict profiles present
        self.assertIn("profiles_config", payload)
        self.assertIn("profile_slips", payload)
        self.assertIn("profile_singles", payload)
        self.assertIn("match_profile_picks", payload)
        self.assertIsNotNone(payload["profile_slips"]["conservativo"])
        self.assertTrue(all(l["odds"] <= 1.50 for l in payload["profile_slips"]["conservativo"]["legs"]))
        # Bomba has < 3 legs in this fixture -> None (no fallback)
        self.assertIsNone(payload["profile_slips"]["bomba"])
        # Match 5 (odds 2.40) has no conservativo pick -> found=False
        self.assertFalse(payload["match_profile_picks"]["5"]["conservativo"]["found"])
        self.assertTrue(payload["match_profile_picks"]["5"]["aggressivo"]["found"])

    def test_v222_expanded_leagues_min_matches_and_kickoff_window(self) -> None:
        from datetime import datetime, timedelta, timezone
        from betting_agent.config import get_leagues_config

        enabled_codes = {lg.code for lg in get_leagues_config(only_enabled=True)}
        for code in ("E1", "N1", "P1", "B1"):
            self.assertIn(code, enabled_codes)
            self.assertIn(code, self.cfg.league_overrides)

        # Model minimum sample constraint remains strictly at 6 matches
        self.assertEqual(self.cfg.model.min_team_matches, 6)
        self.assertAlmostEqual(self.cfg.min_kickoff_hours, 1.0)
        self.assertEqual(self.cfg.max_days_ahead, 10)

        now_utc = datetime(2026, 12, 11, 14, 0, tzinfo=timezone.utc)
        today_str = now_utc.strftime("%Y-%m-%d")
        min_ko_iso = (now_utc + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        max_date_str = (now_utc + timedelta(days=10)).strftime("%Y-%m-%d")

        # Match 10: same day, kickoff +2h -> MUST BE INCLUDED
        # Match 11: same day, kickoff +30m -> MUST BE EXCLUDED (< 1h)
        # Match 12: +25 days ahead -> MUST BE EXCLUDED (> 10d)
        c10 = _cand(10, "E1", "Leeds", "Burnley", "1X2", "HOME", 1.85, 0.58, 0.073)
        c10.match_date = today_str
        c10.kickoff_time = (now_utc + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ")

        c11 = _cand(11, "N1", "Ajax", "Utrecht", "1X2", "HOME", 1.80, 0.60, 0.080)
        c11.match_date = today_str
        c11.kickoff_time = (now_utc + timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M:%SZ")

        c12 = _cand(12, "P1", "Porto", "Braga", "1X2", "HOME", 1.90, 0.56, 0.064)
        c12.match_date = (now_utc + timedelta(days=25)).strftime("%Y-%m-%d")
        c12.kickoff_time = (now_utc + timedelta(days=25)).strftime("%Y-%m-%dT20:00:00Z")

        payload = build_weekly_pool_payload(
            [c10, c11, c12],
            min_match_date=today_str,
            max_match_date=max_date_str,
            min_kickoff_iso=min_ko_iso,
            kickoff_times={10: c10.kickoff_time, 11: c11.kickoff_time, 12: c12.kickoff_time},
            cfg=self.cfg,
        )
        ranked_ids = {c["match_id"] for c in payload["ranked_candidates"]}
        self.assertEqual(ranked_ids, {10})


if __name__ == "__main__":
    unittest.main()
