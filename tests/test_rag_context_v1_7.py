import json
import tempfile
import unittest
from pathlib import Path

from betting_agent.strategy.rag_context import build_rag_context, save_rag_context
from tests.test_dixon_coles_and_elo import make_synthetic_season


class TestRagContextV17(unittest.TestCase):
    def test_build_and_save_compact_rag_context(self):
        finished = make_synthetic_season(100, seed=5)
        scheduled = [
            {"id": 999, "home_team": "Inter", "away_team": "Milan"},
        ]
        payload = build_rag_context(finished, scheduled_matches=scheduled, window=5)
        self.assertEqual(payload["teams_count"], 2)
        self.assertIn("Inter", payload["teams"])
        self.assertIn("Milan", payload["teams"])
        self.assertLessEqual(len(payload["teams"]["Inter"]["last3"]), 3)

        with tempfile.TemporaryDirectory() as tmp:
            out = save_rag_context(payload, output_dir=tmp)
            self.assertTrue(out.exists())
            raw = out.read_text(encoding="utf-8")
            self.assertLess(len(raw), 30000)
            loaded = json.loads(raw)
            self.assertEqual(loaded["teams_count"], 2)


if __name__ == "__main__":
    unittest.main()
