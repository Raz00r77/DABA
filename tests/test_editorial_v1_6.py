import unittest

from betting_agent.agent.schemas import DeepAnalysisReport
from betting_agent.strategy.portfolio import BetCandidate, PortfolioPick
from betting_agent.telegram_pub.formatter import (
    format_no_bet_alert,
    format_pinned_welcome_message,
    format_radar_channel_message,
)


class TestEditorialV16(unittest.TestCase):
    def test_pinned_welcome_message(self):
        msg = format_pinned_welcome_message("https://raz00r77.github.io/DABA/")
        self.assertIn("KRONOS // BETTING SYNDICATE — RUNNER-01", msg)
        self.assertIn("1u = 1%", msg)
        self.assertIn("Quota Min. ADM", msg)
        self.assertIn("/schedina", msg)

    def test_radar_channel_message(self):
        radar_data = {
            "sharp_signals": [{"league": "I1", "match": "Milan - Lecce", "selection": "1X2 HOME", "odds": 1.85, "ev_pct": 12.5}],
            "trap_alerts": [{"league": "E0", "match": "Arsenal - Everton", "reason": "Favorita sopravvalutata"}],
            "undervalued_teams": [{"team": "Milan", "xg_diff": 3.4}],
            "overperforming_teams": [{"team": "Como", "xg_diff": -2.5}],
        }
        msg = format_radar_channel_message(radar_data, updated_at="2026-12-09 15:00 UTC")
        self.assertIn("RADAR SETTIMANALE", msg)
        self.assertIn("Milan - Lecce", msg)
        self.assertIn("Arsenal - Everton", msg)
        self.assertIn("Sottovalutate", msg)

    def test_no_bet_alert_message(self):
        leg = BetCandidate(1, "I2", "2026-12-12", "Pisa", "Bari", "1X2", "HOME", 1.95, 0.58, 0.131, 1.76, 1.8, 0.8)
        pick = PortfolioPick("SINGLE", [leg], 1.95, 1.76, 0.58, 0.131, 2.0, "NO_BET", "Turnover massiccio annunciato.")
        report = DeepAnalysisReport(risk_flag="NO_BET", confidence_label="BASSA", stake_multiplier=0.0, rationale_it="Turnover massiccio annunciato.")
        msg = format_no_bet_alert(pick, report)
        self.assertIn("NO-BET ALERT", msg)
        self.assertIn("Pisa vs Bari", msg)
        self.assertIn("Turnover massiccio", msg)


if __name__ == "__main__":
    unittest.main()
