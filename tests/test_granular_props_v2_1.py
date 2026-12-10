import json
import tempfile
import unittest
from pathlib import Path

from betting_agent.db.store import BettingStore, MatchRecord
from betting_agent.ingestion.football_data import parse_football_data_csv
from betting_agent.ingestion.understat import (
    parse_understat_players_data,
    parse_understat_teams_data,
)
from betting_agent.models.props_model import (
    build_referee_profiles,
    build_team_department_metrics,
    generate_match_props_and_profile,
)
from betting_agent.strategy.portfolio import BetCandidate
from betting_agent.strategy.weekly_builder import build_weekly_pool_payload


class TestGranularPropsV21(unittest.TestCase):
    def test_football_data_parses_fouls_reds_and_referee(self) -> None:
        csv_text = (
            "Date,HomeTeam,AwayTeam,FTHG,FTAG,HS,AS,HST,AST,HC,AC,HF,AF,HY,AY,HR,AR,Referee,B365H,B365D,B365A\n"
            "10/11/2026,Inter,Milan,2,1,16,9,7,3,6,4,11,15,2,4,0,1,D. Orsato,2.10,3.40,3.50\n"
        )
        rows = parse_football_data_csv(csv_text, league_code="I1", season="2627")
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual(r.home_fouls, 11)
        self.assertEqual(r.away_fouls, 15)
        self.assertEqual(r.home_red, 0)
        self.assertEqual(r.away_red, 1)
        self.assertEqual(r.referee, "D. Orsato")

    def test_understat_teams_and_players_parsers(self) -> None:
        teams_payload = {
            "106": {
                "title": "Inter",
                "history": [
                    {"ppda": {"att": 180, "def": 20}, "deep": 9},
                    {"ppda": {"att": 160, "def": 20}, "deep": 11},
                ],
            }
        }
        players_payload = [
            {
                "player_name": "Lautaro Martinez",
                "team_title": "Inter",
                "position": "F",
                "games": "12",
                "time": "990",
                "shots": "44",
                "xG": "7.2",
                "yellow_cards": "2",
                "red_cards": "0",
            }
        ]
        html = (
            "<html><script>"
            "var teamsData = JSON.parse('" + json.dumps(teams_payload).replace('"', '\\"') + "');"
            "var playersData = JSON.parse('" + json.dumps(players_payload).replace('"', '\\"') + "');"
            "</script></html>"
        )
        tac = parse_understat_teams_data(html, league_code="I1", season="2627")
        self.assertEqual(len(tac), 1)
        self.assertEqual(tac[0]["team_name"], "Inter")
        self.assertAlmostEqual(tac[0]["ppda"], 8.5, places=1)
        self.assertAlmostEqual(tac[0]["deep_completions"], 10.0, places=1)

        pls = parse_understat_players_data(html, league_code="I1", season="2627")
        self.assertEqual(len(pls), 1)
        self.assertEqual(pls[0]["player_name"], "Lautaro Martinez")
        self.assertGreater(pls[0]["shots_per90"], 3.5)
        self.assertGreater(pls[0]["sot_per90"], 1.2)
        self.assertTrue(pls[0]["is_regular_starter"])

    def test_db_granular_tables_and_props_pipeline(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = BettingStore(Path(tmp) / "granular.db")
            finished = []
            for i in range(12):
                ref = "M. Guida" if i % 2 == 0 else "D. Massa"
                hy = 4 if ref == "M. Guida" else 1
                ay = 4 if ref == "M. Guida" else 1
                m_id = store.upsert_match(
                    MatchRecord(
                        league_code="I1",
                        season="2627",
                        match_date=f"2026-10-{10 + i:02d}",
                        home_team="Inter" if i % 2 == 0 else "Napoli",
                        away_team="Napoli" if i % 2 == 0 else "Inter",
                        status="FINISHED",
                        home_goals=2,
                        away_goals=1,
                        home_xg=2.1,
                        away_xg=1.0,
                        home_shots=16,
                        away_shots=10,
                        home_shots_on_target=6,
                        away_shots_on_target=5,
                        home_fouls=13,
                        away_fouls=15,
                        home_yellow=hy,
                        away_yellow=ay,
                        home_red=0,
                        away_red=0,
                        referee=ref,
                    )
                )
                self.assertGreater(m_id, 0)
            finished = store.get_matches(status="FINISHED")

            refs = build_referee_profiles(finished)
            for rp in refs:
                store.upsert_referee_profile(rp, commit=False)
            depts = build_team_department_metrics(
                finished,
                understat_tactics=[{"team_name": "Inter", "league_code": "I1", "season": "2627", "ppda": 7.8, "deep_completions": 10.5}],
            )
            for dm in depts:
                store.upsert_team_tactical_metrics(dm, commit=False)

            store.upsert_player_stats(
                {
                    "player_name": "Lautaro Martinez",
                    "team_name": "Inter",
                    "league_code": "I1",
                    "season": "2627",
                    "position": "F",
                    "appearances": 12,
                    "minutes_played": 990,
                    "shots_per90": 4.1,
                    "sot_per90": 1.65,
                    "xg_per90": 0.65,
                    "fouls_committed_per90": 1.4,
                    "fouls_drawn_per90": 1.8,
                    "yellow_per90": 0.40,
                    "red_per90": 0.0,
                    "is_regular_starter": True,
                }
            )
            store.conn.commit()

            sched_id = store.upsert_match(
                MatchRecord(
                    league_code="I1",
                    season="2627",
                    match_date="2026-12-20",
                    home_team="Inter",
                    away_team="Napoli",
                    status="SCHEDULED",
                    referee="M. Guida",
                    odds_home=1.85,
                    odds_draw=3.50,
                    odds_away=4.30,
                )
            )
            sched_row = [m for m in store.get_matches(status="SCHEDULED") if m["id"] == sched_id][0]
            ref_map = store.get_referee_profiles()
            dept_map = store.get_team_tactical_metrics()
            inter_pl = store.get_players_for_team("Inter")

            out = generate_match_props_and_profile(
                match_row=sched_row,
                home_metrics=dept_map.get("Inter"),
                away_metrics=dept_map.get("Napoli"),
                home_players=inter_pl,
                away_players=[],
                referee_profile=ref_map.get("M. Guida"),
                pred_summary={"p1": 54.0, "px": 25.0, "p2": 21.0, "po25": 58.0},
            )
            signals = out["signals"]
            dossier = out["dossier"]

            self.assertGreaterEqual(len(signals), 3)
            prop_types = {s["prop_type"] for s in signals}
            self.assertIn("TEAM_SOT", prop_types)
            self.assertIn("PLAYER_SOT", prop_types)
            self.assertIn("MATCH_CARDS", prop_types)
            self.assertEqual(dossier["referee"]["name"], "M. Guida")
            self.assertGreater(dossier["departments"]["home"]["attack"], 50.0)

            saved_cnt = store.save_prop_signals(signals)
            self.assertEqual(saved_cnt, len(signals))

            payload = build_weekly_pool_payload(
                candidates=[
                    BetCandidate(sched_id, "I1", "2026-12-20", "Inter", "Napoli", "1X2", "HOME", 1.85, 0.58, 0.073, 1.75, 2.0, 1.1)
                ],
                props_signals=signals,
                match_dossiers={str(sched_id): dossier},
            )
            self.assertIn("props", payload)
            self.assertGreater(len(payload["props"]["all"]), 0)
            self.assertIn(str(sched_id), payload["dossiers"])
            store.close()
