import json
import tempfile
import unittest
from pathlib import Path

from betting_agent.backtest.validator import (
    compute_market_baseline,
    format_validation_markdown,
    run_real_data_validation,
)
from betting_agent.cli import cmd_validate_model
from betting_agent.config import get_strategy_config
from betting_agent.db.store import BettingStore, MatchRecord
from tests.test_dixon_coles_and_elo import make_synthetic_season


class TestRealValidation(unittest.TestCase):
    def test_market_baseline_and_multi_league_validation(self) -> None:
        cfg = get_strategy_config()
        i1 = make_synthetic_season(140, seed=11)
        e0 = [{**m, "id": m["id"] + 1000, "league_code": "E0"} for m in make_synthetic_season(140, seed=22)]
        combined = i1 + e0

        mkt = compute_market_baseline(i1, league_code="I1", warmup_matches=60)
        self.assertEqual(mkt["evaluated"], 80)
        self.assertGreater(mkt["log_loss_1x2"], 0.0)
        self.assertGreater(mkt["brier_score_1x2"], 0.0)

        report = run_real_data_validation(
            combined,
            cfg=cfg,
            league_codes=["I1", "E0"],
            warmup_matches=60,
            retrain_every=30,
            include_shadow=True,
        )
        self.assertIn(report["verdict"], ("PASS", "REVIEW"))
        self.assertIn("I1", report["leagues"])
        self.assertIn("E0", report["leagues"])
        self.assertIn("v2_0_1_shadow_resml", report["leagues"]["I1"])
        self.assertEqual(report["aggregate"]["v2_0_1"]["evaluated"], 160)

        md = format_validation_markdown(report)
        self.assertIn("Walk-Forward Validation Report", md)
        self.assertIn("**TOTALE**", md)

    def test_cmd_validate_model_writes_json_and_summary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "val.db"
            store = BettingStore(db_path)
            for m in make_synthetic_season(130, seed=33):
                store.upsert_match(
                    MatchRecord(
                        league_code="I1",
                        season="2526",
                        match_date=m["match_date"],
                        home_team=m["home_team"],
                        away_team=m["away_team"],
                        status="FINISHED",
                        home_goals=m["home_goals"],
                        away_goals=m["away_goals"],
                        home_xg=m["home_xg"],
                        away_xg=m["away_xg"],
                        odds_home=m["odds_home"],
                        odds_draw=m["odds_draw"],
                        odds_away=m["odds_away"],
                        sharp_home=m.get("sharp_home"),
                        sharp_draw=m.get("sharp_draw"),
                        sharp_away=m.get("sharp_away"),
                    )
                )
            out_dir = Path(tmp) / "docs"
            sum_file = Path(tmp) / "summary.md"
            report = cmd_validate_model(
                store,
                league_code="I1",
                output_dir=str(out_dir),
                summary_md_path=str(sum_file),
                warmup_matches=60,
                retrain_every=30,
                include_shadow=False,
            )
            store.close()

            json_file = out_dir / "data" / "backtest_report.json"
            self.assertTrue(json_file.exists())
            self.assertTrue(sum_file.exists())
            loaded = json.loads(json_file.read_text(encoding="utf-8"))
            self.assertEqual(loaded["verdict"], report["verdict"])
            self.assertIn("I1", loaded["leagues"])
