import tempfile
import unittest
from pathlib import Path

from betting_agent.agent.deep_analyst import analyze_pick_with_agent
from betting_agent.config import get_strategy_config
from betting_agent.dashboard_gen.build import build_static_dashboard
from betting_agent.models.predictor import MatchPrediction
from betting_agent.strategy.portfolio import build_portfolio, extract_candidates
from betting_agent.telegram_pub.formatter import format_pick_message, format_settlement_recap


class TestPortfolioAgentTelegram(unittest.TestCase):
    def test_portfolio_agent_and_formatter(self):
        cfg = get_strategy_config()
        rows = [
            {
                "id": 1, "league_code": "I2", "match_date": "2026-03-10",
                "home_team": "Pisa", "away_team": "Cosenza",
                "odds_home": 2.05, "odds_draw": 3.30, "odds_away": 3.80,
                "odds_over25": 2.15, "odds_under25": 1.72,
            },
            {
                "id": 2, "league_code": "I1", "match_date": "2026-03-10",
                "home_team": "Inter", "away_team": "Lecce",
                "odds_home": 1.35, "odds_draw": 5.00, "odds_away": 8.50,
                "odds_over25": 1.75, "odds_under25": 2.10,
            },
            {
                "id": 3, "league_code": "I2", "match_date": "2026-03-10",
                "home_team": "Sassuolo", "away_team": "Reggiana",
                "odds_home": 1.65, "odds_draw": 3.70, "odds_away": 5.20,
                "odds_over25": 1.90, "odds_under25": 1.90,
            },
        ]
        preds = [
            MatchPrediction("Pisa", "Cosenza", 1.75, 0.85, 0.56, 0.25, 0.19, 0.81, 0.44, 0.75, 0.76, 0.52, 0.48, 0.78, 0.46, 0.54),
            MatchPrediction("Inter", "Lecce", 2.25, 0.55, 0.76, 0.16, 0.08, 0.92, 0.24, 0.84, 0.80, 0.62, 0.38, 0.68, 0.40, 0.60),
            MatchPrediction("Sassuolo", "Reggiana", 1.95, 0.75, 0.64, 0.22, 0.14, 0.86, 0.36, 0.78, 0.77, 0.55, 0.45, 0.74, 0.44, 0.56),
        ]

        candidates = []
        for r, p in zip(rows, preds):
            candidates.extend(extract_candidates(r, p))

        picks = build_portfolio(candidates, cfg=cfg)
        self.assertGreaterEqual(len(picks), 1)
        singles = [pk for pk in picks if pk.pick_type == "SINGLE"]
        self.assertGreaterEqual(len(singles), 1)

        report = analyze_pick_with_agent(singles[0], weather_summary="11.0°C, pioggia 4.0mm [METEO AVVERSO]")
        msg = format_pick_message(singles[0], report=report)
        self.assertIn("SINGOLA VALUE", msg)
        self.assertIn("Quota Min. ADM", msg)
        self.assertIn("Giocata:", msg)

        recap = format_settlement_recap({"wins": 10, "losses": 5, "win_rate_pct": 66.7, "total_pnl_units": 5.4, "total_staked_units": 20.0, "yield_pct": 27.0, "avg_clv_pct": 2.4, "pending_picks": 1})
        self.assertIn("REPORT TRASPARENZA", recap)

    def test_static_dashboard_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            summary = {
                "total_picks": 1, "settled_picks": 1, "pending_picks": 0,
                "wins": 1, "losses": 0, "win_rate_pct": 100.0,
                "total_staked_units": 2.0, "total_pnl_units": 2.1,
                "yield_pct": 105.0, "avg_clv_pct": 3.2,
                "picks": [{"pick_type": "SINGLE", "total_odds": 2.05, "min_acceptable_odds": 1.85, "expected_value": 0.10, "stake_units": 2.0, "status": "WON", "pnl_units": 2.1}],
            }
            idx = build_static_dashboard(summary, output_dir=tmp)
            self.assertTrue(idx.exists())
            self.assertTrue((Path(tmp) / "data" / "stats.json").exists())

    def test_telegram_publisher_normalizes_urls_and_auto_heals_http_400(self):
        from betting_agent.telegram_pub.client import TelegramPublisher, _normalize_button_url

        self.assertEqual(_normalize_button_url("kronos-runner.pages.dev"), "https://kronos-runner.pages.dev")
        self.assertEqual(_normalize_button_url("t.me/deepanalysisbetting_bot/app"), "https://t.me/deepanalysisbetting_bot/app")
        self.assertEqual(_normalize_button_url("invalid url with spaces"), "")

        # 1. Supergroup migration auto-heal
        pub = TelegramPublisher("tok", "-12345")
        calls = []

        def fake_post_migrate(method, payload):
            calls.append((method, dict(payload)))
            if len(calls) == 1:
                return (
                    {"ok": False, "description": "Bad Request: group chat was upgraded to a supergroup chat", "parameters": {"migrate_to_chat_id": -100999999}},
                    400,
                    "",
                )
            return ({"ok": True, "result": {"message_id": 77}}, 200, "")

        pub._post_json = fake_post_migrate  # type: ignore[method-assign]
        mid = pub.send_message("hello", dashboard_url="kronos-runner.pages.dev")
        self.assertEqual(mid, 77)
        self.assertEqual(pub.channel_id, "-100999999")
        self.assertEqual(calls[0][1]["reply_markup"]["inline_keyboard"][0][0]["url"], "https://kronos-runner.pages.dev")

        # 2. BUTTON_URL_INVALID auto-heal (retries without reply_markup)
        pub2 = TelegramPublisher("tok", "-100999")
        calls2 = []

        def fake_post_bad_btn(method, payload):
            calls2.append((method, dict(payload)))
            if len(calls2) == 1:
                return ({"ok": False, "description": "Bad Request: BUTTON_URL_INVALID"}, 400, "")
            return ({"ok": True, "result": {"message_id": 88}}, 200, "")

        pub2._post_json = fake_post_bad_btn  # type: ignore[method-assign]
        mid2 = pub2.send_message("hello", dashboard_url="https://example.com")
        self.assertEqual(mid2, 88)
        self.assertNotIn("reply_markup", calls2[1][1])

        # 3. Non-recoverable 400 does not raise
        pub3 = TelegramPublisher("tok", "-100999")
        pub3._post_json = lambda m, p: ({"ok": False, "description": "Bad Request: chat not found"}, 400, "")  # type: ignore[method-assign]
        self.assertIsNone(pub3.send_message("hello"))

    def test_changelog_filters_noise_and_formats_user_friendly_bulletin(self):
        from betting_agent.telegram_pub.changelog import (
            filter_noteworthy_commits,
            generate_changelog_message,
        )

        commits = [
            {"sha": "1", "author": "github-actions[bot]", "subject": "chore: update weekly slip pool", "files": ["docs/data/weekly_pool.json"]},
            {"sha": "2", "author": "Filippo", "subject": "chore(ci): tweak workflow", "files": [".github/workflows/matchday.yml"]},
            {"sha": "3", "author": "Filippo", "subject": "feat(plan): add /piano +EV allocator", "files": ["bot_webhook/cloudflare_worker.js", "docs/app/app.js"]},
            {"sha": "4", "author": "Filippo", "subject": "fix(telegram): auto-heal HTTP 400", "files": ["src/betting_agent/telegram_pub/client.py"]},
            {"sha": "5", "author": "Filippo", "subject": "test: add unit tests", "files": ["tests/test_mini_app_v2_4.py"]},
            {"sha": "6", "author": "Filippo", "subject": "feat(auth): KRONOS KV password gate (neural), /unlock", "files": ["bot_webhook/cloudflare_worker.js"]},
        ]
        kept = filter_noteworthy_commits(commits)
        self.assertEqual([c["sha"] for c in kept], ["3", "4", "6"])

        msg = generate_changelog_message(kept, gemini_api_key="")
        self.assertIn("AGGIORNAMENTO RUNNER-01", msg)
        self.assertIn("Add /piano +EV allocator", msg)
        self.assertIn("Auto-heal HTTP 400", msg)
        self.assertNotIn("weekly slip pool", msg)
        self.assertNotIn("neural", msg.lower())


if __name__ == "__main__":
    unittest.main()
