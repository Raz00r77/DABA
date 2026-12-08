import json
import tempfile
import unittest
from pathlib import Path

from betting_agent.strategy.portfolio import BetCandidate
from betting_agent.strategy.weekly_builder import build_weekly_pool_payload, save_weekly_pool


class TestWeeklyPoolBuilder(unittest.TestCase):
    def test_weekly_pool_presets_and_no_duplicate_matches(self):
        candidates = [
            BetCandidate(1, "I1", "2026-03-14", "Inter", "Lecce", "1X2", "HOME", 1.50, 0.72, 0.08, 1.42, 2.2, 0.6),
            BetCandidate(1, "I1", "2026-03-14", "Inter", "Lecce", "TOTALS", "OVER_2.5", 1.80, 0.60, 0.08, 1.70, 2.2, 0.6),
            BetCandidate(2, "I2", "2026-03-14", "Sassuolo", "Cosenza", "1X2", "HOME", 1.65, 0.66, 0.089, 1.55, 1.9, 0.7),
            BetCandidate(3, "I2", "2026-03-15", "Pisa", "Bari", "DOUBLE_CHANCE", "1X", 1.45, 0.73, 0.058, 1.40, 1.5, 0.9),
            BetCandidate(4, "I1", "2026-03-15", "Napoli", "Empoli", "1X2", "HOME", 1.55, 0.67, 0.038, 1.52, 2.0, 0.8),
            BetCandidate(5, "I2", "2026-03-15", "Spezia", "Modena", "TOTALS", "UNDER_2.5", 1.75, 0.61, 0.067, 1.67, 1.1, 0.9),
            BetCandidate(6, "I1", "2026-03-16", "Atalanta", "Genoa", "1X2", "HOME", 1.60, 0.65, 0.04, 1.57, 2.1, 0.9),
        ]
        payload = build_weekly_pool_payload(candidates, matches_summary=[{"match_id": i} for i in range(1, 7)])
        self.assertIn("safe", payload["presets"])
        self.assertIn("smart", payload["presets"])
        self.assertIn("bomba", payload["presets"])
        self.assertGreaterEqual(len(payload["singles"]), 3)

        # Ensure no duplicate match_id within any preset slip
        for name, slip in payload["presets"].items():
            ids = [leg["match_id"] for leg in slip["legs"]]
            self.assertEqual(len(ids), len(set(ids)), f"Duplicate match in {name}")

        with tempfile.TemporaryDirectory() as tmp:
            out = save_weekly_pool(payload, output_dir=tmp)
            self.assertTrue(out.exists())
            loaded = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(loaded["matches_count"], 6)


if __name__ == "__main__":
    unittest.main()
