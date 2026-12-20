from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from betting_agent.db.store import BettingStore, MatchRecord
from betting_agent.telegram_pub.formatter import format_user_slip_settlement_message


class TestUserSlipsV23(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "test.db"
        self.store = BettingStore(str(self.db_path))
        self.store.init_schema()

    def tearDown(self) -> None:
        self.store.close()
        self.tmp.cleanup()

    def test_early_loss_closes_slip_immediately_and_formats_group_tag(self) -> None:
        m1_id = self.store.upsert_match(
            MatchRecord(
                league_code="I1",
                season="2627",
                match_date="2026-12-12",
                home_team="Milan",
                away_team="Inter",
                status="SCHEDULED",
            )
        )
        m2_id = self.store.upsert_match(
            MatchRecord(
                league_code="E0",
                season="2627",
                match_date="2026-12-13",
                home_team="Arsenal",
                away_team="Chelsea",
                status="SCHEDULED",
            )
        )
        slip_id = self.store.create_user_slip(
            telegram_user_id="123456",
            user_display_name="@filippo",
            chat_id="-4905037257",
            stake_eur=5.0,
            mode="mix",
            profile_name="smart",
            legs=[
                {
                    "match_id": m1_id,
                    "league": "I1",
                    "match_date": "2026-12-12",
                    "home_team": "Milan",
                    "away_team": "Inter",
                    "market": "1X2",
                    "selection": "HOME",
                    "odds": 2.10,
                },
                {
                    "match_id": m2_id,
                    "league": "E0",
                    "match_date": "2026-12-13",
                    "home_team": "Arsenal",
                    "away_team": "Chelsea",
                    "market": "TOTALS",
                    "selection": "OVER_2.5",
                    "odds": 1.85,
                },
            ],
        )

        self.assertEqual(self.store.get_pending_user_slip_leagues(), {"I1", "E0"})

        # Only match 1 finishes and loses (0-2); match 2 is still SCHEDULED
        self.store.update_match_result("I1", "2026-12-12", "Milan", "Inter", 0, 2)
        settled = self.store.settle_user_slips()
        self.assertEqual(len(settled), 1)
        slip = settled[0]
        self.assertEqual(slip["id"], slip_id)
        self.assertEqual(slip["status"], "LOST")
        self.assertAlmostEqual(float(slip["pnl_eur"]), -5.0, places=2)
        self.assertEqual(slip["legs"][0]["status"], "LOST")
        self.assertEqual(slip["legs"][0]["result_score"], "0-2")
        self.assertEqual(slip["legs"][1]["status"], "PENDING")

        msg = format_user_slip_settlement_message(slip)
        self.assertIn('tg://user?id=123456', msg)
        self.assertIn("@filippo", msg)
        self.assertIn("PERSA", msg)
        self.assertIn("0-2", msg)

        # After marking notified, settle_user_slips must not return it again
        self.store.mark_user_slip_notified(slip_id)
        self.assertEqual(self.store.settle_user_slips(), [])

    def test_win_with_dnb_void_recalculates_effective_odds(self) -> None:
        m1_id = self.store.upsert_match(
            MatchRecord(
                league_code="I1",
                season="2627",
                match_date="2026-12-12",
                home_team="Napoli",
                away_team="Lazio",
                status="FINISHED",
                home_goals=2,
                away_goals=0,
            )
        )
        m2_id = self.store.upsert_match(
            MatchRecord(
                league_code="I1",
                season="2627",
                match_date="2026-12-12",
                home_team="Roma",
                away_team="Fiorentina",
                status="FINISHED",
                home_goals=1,
                away_goals=1,
            )
        )
        slip_id = self.store.create_user_slip(
            telegram_user_id="999",
            user_display_name="Mario",
            chat_id="-4905037257",
            stake_eur=10.0,
            mode="profilo",
            profile_name="conservativo",
            legs=[
                {
                    "match_id": m1_id,
                    "league": "I1",
                    "match_date": "2026-12-12",
                    "home_team": "Napoli",
                    "away_team": "Lazio",
                    "market": "1X2",
                    "selection": "HOME",
                    "odds": 2.00,
                },
                {
                    "match_id": m2_id,
                    "league": "I1",
                    "match_date": "2026-12-12",
                    "home_team": "Roma",
                    "away_team": "Fiorentina",
                    "market": "DNB",
                    "selection": "HOME",
                    "odds": 1.80,
                },
            ],
        )

        settled = self.store.settle_user_slips()
        self.assertEqual(len(settled), 1)
        slip = settled[0]
        self.assertEqual(slip["id"], slip_id)
        self.assertEqual(slip["status"], "WON")
        self.assertAlmostEqual(float(slip["effective_odds"]), 2.00, places=2)
        self.assertAlmostEqual(float(slip["potential_payout"]), 20.00, places=2)
        self.assertAlmostEqual(float(slip["pnl_eur"]), 10.00, places=2)
        self.assertEqual(slip["legs"][0]["status"], "WON")
        self.assertEqual(slip["legs"][1]["status"], "VOID")

        msg = format_user_slip_settlement_message(slip)
        self.assertIn("CENTRATA", msg)
        self.assertIn("+10.00", msg)

    def test_closed_lost_slip_still_settles_remaining_legs_without_renotify(self) -> None:
        m1_id = self.store.upsert_match(
            MatchRecord(
                league_code="I1",
                season="2627",
                match_date="2026-12-12",
                home_team="Milan",
                away_team="Torino",
                status="FINISHED",
                home_goals=0,
                away_goals=2,
            )
        )
        m2_id = self.store.upsert_match(
            MatchRecord(
                league_code="I1",
                season="2627",
                match_date="2026-12-13",
                home_team="Juventus",
                away_team="Bologna",
                status="SCHEDULED",
            )
        )
        slip_id = self.store.create_user_slip(
            telegram_user_id="777",
            user_display_name="Giulia",
            chat_id="-4905037257",
            stake_eur=5.0,
            mode="mix",
            profile_name="smart",
            legs=[
                {
                    "match_id": m1_id,
                    "league": "I1",
                    "match_date": "2026-12-12",
                    "home_team": "Milan",
                    "away_team": "Torino",
                    "market": "1X2",
                    "selection": "HOME",
                    "odds": 1.60,
                },
                {
                    "match_id": m2_id,
                    "league": "I1",
                    "match_date": "2026-12-13",
                    "home_team": "Juventus",
                    "away_team": "Bologna",
                    "market": "1X2",
                    "selection": "HOME",
                    "odds": 1.70,
                },
            ],
        )

        # First settle: leg 1 loses -> slip closes as LOST, leg 2 still PENDING
        first = self.store.settle_user_slips()
        self.assertEqual(len(first), 1)
        self.assertEqual(first[0]["status"], "LOST")
        self.assertEqual(first[0]["legs"][1]["status"], "PENDING")
        self.store.mark_user_slip_notified(slip_id)

        # Next day: leg 2 finishes with fuzzy ±1 day date + alias via update_match_result
        updated = self.store.update_match_result("I1", "2026-12-14", "Juventus FC", "Bologna FC", 3, 1)
        self.assertGreaterEqual(updated, 1)

        # Second settle: must update leg 2 to WON (3-1), keep slip LOST, and NOT re-notify
        second = self.store.settle_user_slips()
        self.assertEqual(len(second), 0)
        legs = [
            dict(r)
            for r in self.store._exec(
                "SELECT status, result_score FROM user_slip_legs WHERE slip_id = ? ORDER BY id ASC",
                (slip_id,),
            ).fetchall()
        ]
        self.assertEqual(legs[0]["status"], "LOST")
        self.assertEqual(legs[0]["result_score"], "0-2")
        self.assertEqual(legs[1]["status"], "WON")
        self.assertEqual(legs[1]["result_score"], "3-1")

    def test_fuzzy_alias_and_date_shift_settles_leg_without_match_id(self) -> None:
        self.store.upsert_match(
            MatchRecord(
                league_code="I1",
                season="2627",
                match_date="2026-12-14",
                home_team="Milan",
                away_team="Inter",
                status="FINISHED",
                home_goals=2,
                away_goals=1,
            )
        )
        slip_id = self.store.create_user_slip(
            telegram_user_id="888",
            user_display_name="Luca",
            chat_id="-4905037257",
            stake_eur=10.0,
            mode="mix",
            profile_name="safe",
            legs=[
                {
                    "match_id": None,
                    "league": "I1",
                    "match_date": "2026-12-13",
                    "home_team": "AC Milan",
                    "away_team": "Inter Milan",
                    "market": "1X2",
                    "selection": "HOME",
                    "odds": 2.40,
                }
            ],
        )
        settled = self.store.settle_user_slips()
        self.assertEqual(len(settled), 1)
        self.assertEqual(settled[0]["id"], slip_id)
        self.assertEqual(settled[0]["status"], "WON")
        self.assertEqual(settled[0]["legs"][0]["result_score"], "2-1")

    def test_fetch_stadium_weather_returns_none_on_ssl_timeout(self) -> None:
        import urllib.error
        from unittest.mock import patch

        from betting_agent.ingestion.weather import fetch_stadium_weather

        with (
            patch(
                "betting_agent.ingestion.weather.urllib.request.urlopen",
                side_effect=urllib.error.URLError("The handshake operation timed out"),
            ),
            patch("betting_agent.ingestion.weather.time.sleep"),
        ):
            res = fetch_stadium_weather("Milan", timeout=1.0, retries=2)
        self.assertIsNone(res)


if __name__ == "__main__":
    unittest.main()
