import unittest

from betting_agent.ingestion.football_data import parse_football_data_csv
from betting_agent.ingestion.odds_api import parse_odds_api_payload
from betting_agent.ingestion.proxy_xg import ProxyXGModel
from betting_agent.ingestion.team_names import normalize_team_name
from betting_agent.ingestion.understat import parse_understat_html


class TestIngestionAndProxyXG(unittest.TestCase):
    def test_team_normalization(self):
        self.assertEqual(normalize_team_name("FC Internazionale Milano"), "Inter")
        self.assertEqual(normalize_team_name("Hellas Verona"), "Verona")
        self.assertEqual(normalize_team_name("US Sassuolo"), "Sassuolo")

    def test_football_data_csv_parser(self):
        csv_data = (
            "Div,Date,HomeTeam,AwayTeam,FTHG,FTAG,HS,AS,HST,AST,HC,AC,B365H,B365D,B365A,PSH,PSD,PSA\n"
            "I2,18/08/2025,Pisa,Spezia,2,1,14,9,6,3,7,4,2.10,3.20,3.60,2.15,3.25,3.70\n"
        )
        rows = parse_football_data_csv(csv_data, league_code="I2", season="2526")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].match_date, "2025-08-18")
        self.assertEqual(rows[0].home_team, "Pisa")
        self.assertEqual(rows[0].home_goals, 2)
        self.assertEqual(rows[0].sharp_home, 2.15)

    def test_understat_parser(self):
        html = """<script>var datesData = JSON.parse('[{"isResult":true,"datetime":"2025-08-24 18:30:00","h":{"title":"AC Milan"},"a":{"title":"Torino"},"xG":{"h":"1.85","a":"0.74"}}]');</script>"""
        rows = parse_understat_html(html)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].home_team, "Milan")
        self.assertAlmostEqual(rows[0].home_xg, 1.85, places=2)

    def test_odds_api_parser(self):
        payload = [
            {
                "home_team": "Inter Milan",
                "away_team": "AS Roma",
                "commence_time": "2025-09-01T18:45:00Z",
                "bookmakers": [
                    {
                        "key": "pinnacle",
                        "markets": [
                            {
                                "key": "h2h",
                                "outcomes": [
                                    {"name": "Inter Milan", "price": 1.75},
                                    {"name": "Draw", "price": 3.80},
                                    {"name": "AS Roma", "price": 4.90},
                                ],
                            }
                        ],
                    }
                ],
            }
        ]
        quotes = parse_odds_api_payload(payload, league_code="I1")
        self.assertEqual(len(quotes), 1)
        self.assertEqual(quotes[0].home_team, "Inter")
        self.assertEqual(quotes[0].sharp_home, 1.75)

    def test_proxy_xg_training_and_prediction(self):
        train_rows = [
            {"home_xg": 1.9, "away_xg": 0.6, "is_proxy_xg": 0, "home_shots": 16, "away_shots": 7, "home_shots_on_target": 6, "away_shots_on_target": 2, "home_corners": 7, "away_corners": 3, "home_goals": 2, "away_goals": 0}
            for _ in range(12)
        ]
        model = ProxyXGModel().fit(train_rows)
        pred = model.predict_match({"home_shots": 15, "away_shots": 6, "home_shots_on_target": 5, "away_shots_on_target": 2, "home_corners": 6, "away_corners": 2, "home_goals": 2, "away_goals": 0})
        self.assertIsNotNone(pred)
        self.assertGreater(pred[0], pred[1])


if __name__ == "__main__":
    unittest.main()
