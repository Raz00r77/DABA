import json
import tempfile
import unittest
from pathlib import Path

from betting_agent.agent.deep_analyst import generate_batch_leg_insights, generate_weekly_post_mortem
from betting_agent.cli import cmd_monthly_audit
from betting_agent.db.store import BettingStore, MatchRecord
from betting_agent.strategy.portfolio import BetCandidate
from betting_agent.strategy.weekly_builder import build_weekly_pool_payload
from betting_agent.telegram_pub.formatter import format_monthly_audit_message, format_post_mortem_message
from tests.test_dixon_coles_and_elo import make_synthetic_season


class TestAiAuditV15(unittest.TestCase):
    def test_operational_tags_and_weekly_builder_filtering(self):
        c1 = BetCandidate(1, "I1", "2026-03-14", "Inter", "Lecce", "1X2", "HOME", 1.55, 0.70, 0.085, 1.48, 2.2, 0.6)
        c2 = BetCandidate(2, "I2", "2026-03-14", "Pisa", "Bari", "1X2", "HOME", 1.75, 0.64, 0.120, 1.60, 1.9, 0.8)
        c3 = BetCandidate(3, "E0", "2026-03-14", "Arsenal", "Everton", "1X2", "HOME", 1.50, 0.69, 0.035, 1.48, 2.1, 0.7)

        radar_data = {"match_badges": {"1": "💎 SHARP VALUE"}}
        weather_by_match = {2: "10.0°C, pioggia 5.0mm [METEO AVVERSO]"}
        insights = generate_batch_leg_insights([c1, c2, c3], radar_data=radar_data, weather_by_match=weather_by_match)

        self.assertIn("SHARP_CONFIRMED", insights["1:1X2:HOME"]["tags"])
        self.assertIn("WEATHER_UNDER", insights["2:1X2:HOME"]["tags"])

        # Force TURNOVER_ALERT on match 2 and verify safe preset excludes it
        tags_map = {k: v["tags"] for k, v in insights.items()}
        tags_map["2:1X2:HOME"] = ["TURNOVER_ALERT"]
        reasons = {k: v["reason"] for k, v in insights.items()}

        payload = build_weekly_pool_payload([c1, c2, c3], reasons=reasons, radar=radar_data, tags_map=tags_map)
        safe_legs = payload["presets"]["safe"]["legs"]
        safe_ids = [leg["match_id"] for leg in safe_legs]
        self.assertNotIn(2, safe_ids)
        self.assertIn(1, safe_ids)

    def test_post_mortem_and_monthly_audit(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "audit.db"
            store = BettingStore(db_path)
            # Seed synthetic Serie A season for monthly audit Walk-Forward check
            for row in make_synthetic_season(150, seed=11):
                store.upsert_match(
                    MatchRecord(
                        league_code=row["league_code"],
                        season=row["season"],
                        match_date=row["match_date"],
                        home_team=row["home_team"],
                        away_team=row["away_team"],
                        status="FINISHED",
                        home_goals=row["home_goals"],
                        away_goals=row["away_goals"],
                        home_xg=row["home_xg"],
                        away_xg=row["away_xg"],
                        odds_home=row["odds_home"],
                        odds_draw=row["odds_draw"],
                        odds_away=row["odds_away"],
                    )
                )

            # Seed one lost pick caused by xG variance (home_xg=2.4 vs away_xg=0.4, lost 0-1)
            m_id = store.upsert_match(
                MatchRecord(
                    league_code="I1", season="2526", match_date="2026-03-20",
                    home_team="Milan", away_team="Lecce", status="FINISHED",
                    home_goals=0, away_goals=1, home_xg=2.4, away_xg=0.4,
                    odds_home=1.65, odds_draw=3.8, odds_away=5.2,
                )
            )
            store.save_pick(
                pick_type="SINGLE", total_odds=1.65, min_acceptable_odds=1.55,
                model_prob=0.64, expected_value=0.056, stake_units=2.0,
                risk_flag="OK", rationale="xG edge",
                legs=[{"match_id": m_id, "market": "1X2", "selection": "HOME", "odds": 1.65, "model_prob": 0.64}],
            )
            store.settle_pending_picks()

            recent = store.get_recent_settled_picks_with_legs(days=7)
            self.assertEqual(len(recent), 1)
            summary = store.get_performance_summary()

            pm_text = generate_weekly_post_mortem(recent, summary)
            self.assertIn("varianza xG", pm_text)
            pm_msg = format_post_mortem_message(pm_text, summary)
            self.assertIn("POST-MORTEM SETTIMANALE", pm_msg)

            out_dir = Path(tmp) / "docs"
            audit = cmd_monthly_audit(store, output_dir=str(out_dir), publish=False)
            self.assertIn("I1", audit["leagues"])
            audit_json = out_dir / "data" / "monthly_audit.json"
            self.assertTrue(audit_json.exists())
            loaded = json.loads(audit_json.read_text(encoding="utf-8"))
            self.assertIn("I1", loaded["leagues"])
            audit_msg = format_monthly_audit_message(audit)
            self.assertIn("AUDIT MATEMATICO MENSILE", audit_msg)
            store.close()


if __name__ == "__main__":
    unittest.main()
