"""Unified CLI for local runs and GitHub Actions serverless workflows."""

from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from betting_agent.agent.deep_analyst import (
    analyze_pick_with_agent,
    generate_batch_leg_insights,
    generate_weekly_post_mortem,
)
from betting_agent.backtest.simulator import run_walk_forward_backtest
from betting_agent.backtest.tuner import tune_league_parameters
from betting_agent.backtest.validator import format_validation_markdown, run_real_data_validation
from betting_agent.config import get_env_settings, get_leagues_config, get_strategy_config
from betting_agent.dashboard_gen.build import build_static_dashboard
from betting_agent.db.store import BettingStore, MatchRecord, infer_season_code
from betting_agent.ingestion.api_football import ApiFootballClient
from betting_agent.ingestion.football_data import fetch_football_data_season
from betting_agent.ingestion.odds_api import TheOddsApiClient
from betting_agent.ingestion.proxy_xg import ProxyXGModel
from betting_agent.ingestion.rss_news import fetch_team_news_snippets
from betting_agent.ingestion.team_names import normalize_team_name
from betting_agent.ingestion.understat import fetch_understat_season_bundle
from betting_agent.ingestion.weather import fetch_stadium_weather
from betting_agent.models.devig import compute_ev, min_acceptable_odds
from betting_agent.models.predictor import (
    MatchPredictor,
    apply_contextual_matchup,
    apply_key_absence_delta,
    apply_market_shrinkage,
)
from betting_agent.models.props_model import (
    build_referee_profiles,
    build_team_department_metrics,
    generate_match_props_and_profile,
)
from betting_agent.models.radar import compute_steam_divergence, compute_value_and_trap_radar
from betting_agent.models.residual_ml import ResidualAlphaModel
from betting_agent.strategy.meta_allocator import MetaAllocator
from betting_agent.strategy.portfolio import BetCandidate, build_portfolio, extract_candidates
from betting_agent.strategy.rag_context import build_rag_context, save_rag_context
from betting_agent.strategy.weekly_builder import build_weekly_pool_payload, save_weekly_pool
from betting_agent.telegram_pub.changelog import (
    collect_git_commits,
    filter_noteworthy_commits,
    generate_changelog_message,
    get_head_sha,
)
from betting_agent.telegram_pub.client import TelegramPublisher
from betting_agent.telegram_pub.formatter import (
    format_monthly_audit_message,
    format_no_bet_alert,
    format_pick_message,
    format_pinned_welcome_message,
    format_post_mortem_message,
    format_radar_channel_message,
    format_settlement_recap,
    format_user_slip_settlement_message,
)


def _deduplicate_scheduled_matches(scheduled: list[dict]) -> list[dict]:
    """Keep at most one row per (league_code, match_date, home_team, away_team), preferring non-'live' season and latest id."""
    best: dict[tuple[str, str, str, str], dict] = {}
    for m in scheduled:
        key = (
            str(m.get("league_code", "")).upper(),
            str(m.get("match_date", ""))[:10],
            str(m.get("home_team", "")).strip().lower(),
            str(m.get("away_team", "")).strip().lower(),
        )
        prev = best.get(key)
        if prev is None:
            best[key] = m
            continue
        cur_score = (1 if str(m.get("season") or "") != "live" else 0, int(m.get("id") or 0))
        prev_score = (1 if str(prev.get("season") or "") != "live" else 0, int(prev.get("id") or 0))
        if cur_score > prev_score:
            best[key] = m
    return list(best.values())


def cmd_init_db(store: BettingStore) -> None:
    store.init_schema()
    print(f"Database initialized at: {store.db_path}")


def cmd_ingest_history(store: BettingStore, current_only: bool = False) -> None:
    leagues = get_leagues_config(only_enabled=True)
    total_matches = 0
    all_tactics: list[dict] = []
    total_players = 0
    for lg in leagues:
        if not lg.seasons_to_fetch or not lg.football_data_code:
            continue
        seasons = [lg.seasons_to_fetch[-1]] if current_only else lg.seasons_to_fetch
        for season in seasons:
            try:
                records = fetch_football_data_season(lg.football_data_code, season)
            except Exception as exc:
                print(f"[WARN] Football-Data {lg.code} {season}: {exc}")
                continue

            if lg.has_real_xg and lg.understat_slug:
                try:
                    xg_rows, tac_rows, player_rows = fetch_understat_season_bundle(
                        lg.understat_slug, lg.code, season
                    )
                    xg_map = {(x.match_date, x.home_team, x.away_team): x for x in xg_rows}
                    for r in records:
                        hit = xg_map.get((r.match_date, r.home_team, r.away_team))
                        if hit:
                            r.home_xg = hit.home_xg
                            r.away_xg = hit.away_xg
                            r.is_proxy_xg = False
                    all_tactics.extend(tac_rows)
                    for pl in player_rows:
                        store.upsert_player_stats(pl, commit=False)
                        total_players += 1
                except Exception as exc:
                    print(f"[WARN] Understat {lg.code} {season}: {exc}")

            total_matches += store.bulk_upsert_matches(records)
            print(f"[OK] Ingested {len(records)} matches for {lg.name} ({season})")

    # Train Proxy-xG on real xG matches (or goal-calibrated shot stats) and heal missing/legacy proxy-xG rows
    all_matches = store.get_matches(status="FINISHED")
    proxy = ProxyXGModel().fit(all_matches)
    imputed = 0
    for m in all_matches:
        if m.get("home_xg") is None or bool(m.get("is_proxy_xg")):
            pred_xg = proxy.predict_match(m)
            if pred_xg:
                store.update_match_proxy_xg(m["id"], pred_xg[0], pred_xg[1])
                imputed += 1

    # Refresh referee discipline profiles & team department ratings
    ref_profiles = build_referee_profiles(all_matches)
    for rp in ref_profiles:
        store.upsert_referee_profile(rp, commit=False)
    dept_metrics = build_team_department_metrics(all_matches, understat_tactics=all_tactics)
    for dm in dept_metrics:
        store.upsert_team_tactical_metrics(dm, commit=False)

    store.conn.commit()
    print(
        f"[DONE] Total ingested: {total_matches} | Proxy-xG: {imputed} | "
        f"Refs: {len(ref_profiles)} | Team tactics: {len(dept_metrics)} | Players: {total_players}"
    )


def cmd_backtest(store: BettingStore, league_code: str = "ALL") -> None:
    cfg = get_strategy_config()
    matches = store.get_matches(status="FINISHED")
    res = run_walk_forward_backtest(
        matches,
        league_code=league_code,
        min_ev=cfg.value_filter.min_ev_single,
        kelly_fraction=cfg.portfolio.kelly_fraction,
        max_stake_pct=cfg.portfolio.max_stake_single_pct,
    )
    print(f"=== Walk-Forward Backtest ({res.league_code}) ===")
    print(f"Matches evaluated : {res.total_matches_evaluated}")
    print(f"Total bets        : {res.total_bets} (W: {res.wins} / L: {res.losses}, WR: {res.win_rate_pct}%)")
    print(f"Staked / PnL      : {res.total_staked_units}u / {res.total_pnl_units:+.2f}u")
    print(f"Yield (ROI)       : {res.yield_pct:+.2f}%")
    print(f"Avg CLV           : {res.avg_clv_pct:+.2f}%")
    print(f"Brier / Log-Loss  : {res.brier_score_1x2} / {res.log_loss_1x2}")
    print(f"Max Drawdown      : {res.max_drawdown_pct:.2f}% | Final Bankroll: {res.final_bankroll_units:.2f}u")


def cmd_tune(store: BettingStore, league_code: str = "ALL") -> None:
    matches = store.get_matches(status="FINISHED")
    ranked = tune_league_parameters(matches, league_code=league_code)
    print(f"=== Walk-Forward Parameter Tuning ({league_code}) ===")
    for idx, r in enumerate(ranked[:5], start=1):
        bt = r.backtest
        print(
            f"#{idx} score={r.score:.3f} | hl={r.half_life_days:.0f}d xg_w={r.xg_blend_weight:.2f} "
            f"min_ev={r.min_ev_single:.3f} -> bets={bt.total_bets} yield={bt.yield_pct:+.2f}% "
            f"clv={bt.avg_clv_pct:+.2f}% logloss={bt.log_loss_1x2:.4f} dd={bt.max_drawdown_pct:.1f}%"
        )


def cmd_run_analysis(store: BettingStore, publish: bool = False, publish_radar: bool = False) -> None:
    env = get_env_settings()
    cfg = get_strategy_config()
    leagues = get_leagues_config(only_enabled=True)

    # 1. Fetch live odds if API key is present (midweek_only cups fetched only Tue-Thu UTC)
    utc_weekday = datetime.now(timezone.utc).weekday()  # 0=Mon, 1=Tue, 2=Wed, 3=Thu
    snapshotted_match_ids: set[int] = set()
    kickoff_by_match_id: dict[int, str] = {}
    total_odds_snapshots = 0
    if env.the_odds_api_key:
        odds_client = TheOddsApiClient(api_key=env.the_odds_api_key, store=store)
        for lg in leagues:
            if lg.midweek_only and utc_weekday not in (1, 2, 3):
                print(f"[SKIP ODDS] {lg.name} ({lg.code}) is midweek_only (weekday={utc_weekday})")
                continue
            try:
                quotes = odds_client.fetch_league_odds(lg.odds_api_key, lg.code)
                league_snapshots: list[tuple[int, dict[str, dict[str, float]]]] = []
                for q in quotes:
                    m_id = store.upsert_match(
                        MatchRecord(
                            league_code=lg.code,
                            season=infer_season_code(q.commence_time[:10]),
                            match_date=q.commence_time[:10],
                            home_team=q.home_team,
                            away_team=q.away_team,
                            status="SCHEDULED",
                            odds_home=q.best_home,
                            odds_draw=q.best_draw,
                            odds_away=q.best_away,
                            odds_over25=q.best_over25,
                            odds_under25=q.best_under25,
                            sharp_home=q.sharp_home,
                            sharp_draw=q.sharp_draw,
                            sharp_away=q.sharp_away,
                        )
                    )
                    if q.commence_time:
                        kickoff_by_match_id[m_id] = str(q.commence_time)
                    if q.bookmaker_quotes:
                        league_snapshots.append((m_id, q.bookmaker_quotes))
                    snapshotted_match_ids.add(m_id)
                total_odds_snapshots += store.save_odds_snapshots_batch(league_snapshots)
            except Exception as exc:
                print(f"[WARN] Odds fetch failed for {lg.code}: {exc}")

    # 1b. Optional budget-guarded API-Football upcoming fixtures for fixture_id + referee
    has_af_key = isinstance(env.api_football_key, str) and bool(env.api_football_key.strip())
    if has_af_key:
        af_client = ApiFootballClient(env.api_football_key, store=store)
        cur_year = datetime.now(timezone.utc).year
        season_year = cur_year if datetime.now(timezone.utc).month >= 7 else cur_year - 1
        for lg in get_leagues_config(only_enabled=True):
            if not lg.api_football_id:
                continue
            try:
                fixtures = af_client.fetch_upcoming_fixtures(lg.api_football_id, season_year, next_n=10)
                for fx in fixtures:
                    f_info = fx.get("fixture") or {}
                    t_info = fx.get("teams") or {}
                    fid = f_info.get("id")
                    f_date = str(f_info.get("date") or "")[:10]
                    ref = str(f_info.get("referee") or "").split(",")[0].strip() or None
                    ht = normalize_team_name(str((t_info.get("home") or {}).get("name") or ""))
                    at = normalize_team_name(str((t_info.get("away") or {}).get("name") or ""))
                    if fid and f_date and ht and at:
                        store.update_match_fixture_meta(
                            lg.code, f_date, ht, at, external_fixture_id=str(fid), referee=ref
                        )
            except Exception as exc:
                print(f"[WARN] API-Football fixtures failed for {lg.code}: {exc}")

    # 2. Fit quantitative model on finished matches
    finished = store.get_matches(status="FINISHED")
    scheduled = _deduplicate_scheduled_matches(store.get_matches(status="SCHEDULED"))
    if not scheduled:
        print("No scheduled matches with odds found.")
        return

    ref_profiles_map = store.get_referee_profiles()
    if not ref_profiles_map and finished:
        ref_profiles_map = {r["referee_name"]: r for r in build_referee_profiles(finished)}
    team_metrics_map = store.get_team_tactical_metrics()
    if not team_metrics_map and finished:
        team_metrics_map = {t["team_name"]: t for t in build_team_department_metrics(finished)}

    league_strengths = {lg.code: lg.league_strength for lg in get_leagues_config(only_enabled=False)}
    global_predictor = MatchPredictor(
        half_life_days=cfg.model.dixon_coles_half_life_days,
        attack_half_life_days=cfg.model.attack_half_life_days,
        defense_half_life_days=cfg.model.defense_half_life_days,
        xg_blend_weight=cfg.model.xg_blend_weight,
        league_strengths=league_strengths,
        enable_temperature_calibration=cfg.model.enable_temperature_calibration,
        enable_graph_tensor=cfg.graph_tensor.enabled or cfg.graph_tensor.shadow_mode,
        graph_tensor_shadow=not cfg.graph_tensor.enabled,
        graph_tensor_weights=(
            cfg.graph_tensor.graph_weight,
            cfg.graph_tensor.vector_weight,
            cfg.graph_tensor.tensor_weight,
        ),
        graph_tensor_max_shift=cfg.graph_tensor.max_log_shift,
        graph_tensor_min_matches=cfg.graph_tensor.min_training_matches,
    ).fit(finished)
    if global_predictor.graph_tensor is not None:
        gt_diag = global_predictor.graph_tensor.diagnostics()
        gt_mode = "LIVE" if cfg.graph_tensor.enabled else "SHADOW"
        print(
            f"[GRAPH-TENSOR v3.0 {gt_mode}] fitted={gt_diag['fitted']} n={gt_diag['n_training']} "
            f"teams={gt_diag['teams']} intransitivity={gt_diag['intransitivity_ratio']:.3f} "
            f"tensor={gt_diag['tensor_active']} hodge_top3={gt_diag['hodge_top3']}"
        )

    # Fit dedicated per-league predictors for domestic leagues with >= 80 finished matches
    predictors_by_league: dict[str, MatchPredictor] = {}
    scheduled_leagues = sorted({str(m.get("league_code") or "").upper() for m in scheduled})
    for lg_code in scheduled_leagues:
        if not lg_code or lg_code in ("UCL", "UEL"):
            continue
        lg_finished = [m for m in finished if str(m.get("league_code") or "").upper() == lg_code]
        if len(lg_finished) < 80:
            continue
        ovr = cfg.league_overrides.get(lg_code, {})
        predictors_by_league[lg_code] = MatchPredictor(
            half_life_days=float(ovr.get("half_life_days", cfg.model.dixon_coles_half_life_days)),
            attack_half_life_days=float(ovr.get("attack_half_life_days", cfg.model.attack_half_life_days)),
            defense_half_life_days=float(ovr.get("defense_half_life_days", cfg.model.defense_half_life_days)),
            xg_blend_weight=float(ovr.get("xg_blend_weight", cfg.model.xg_blend_weight)),
            league_strengths=league_strengths,
            enable_temperature_calibration=cfg.model.enable_temperature_calibration,
            enable_graph_tensor=cfg.graph_tensor.enabled or cfg.graph_tensor.shadow_mode,
            graph_tensor_shadow=not cfg.graph_tensor.enabled,
            graph_tensor_weights=(
                cfg.graph_tensor.graph_weight,
                cfg.graph_tensor.vector_weight,
                cfg.graph_tensor.tensor_weight,
            ),
            graph_tensor_max_shift=cfg.graph_tensor.max_log_shift,
            graph_tensor_min_matches=cfg.graph_tensor.min_training_matches,
        ).fit(lg_finished)
    if predictors_by_league:
        print(f"[PER-LEAGUE FIT] Fitted dedicated predictors for: {sorted(predictors_by_league.keys())}")

    residual_model: ResidualAlphaModel | None = None
    residual_shadow = (not cfg.residual_ml.enabled) and cfg.residual_ml.shadow_mode
    if cfg.residual_ml.enabled or residual_shadow:
        residual_model = ResidualAlphaModel(
            min_training_matches=min(cfg.residual_ml.min_samples, cfg.residual_ml.min_training_matches),
        ).fit(finished)

    all_candidates: list[BetCandidate] = []
    matches_summary: list[dict] = []
    all_prop_signals: list[dict] = []
    match_dossiers: dict[str, dict] = {}
    predictions_to_save: list[tuple[int, Any]] = []
    preds_by_match_id: dict[int, Any] = {}
    scheduled_by_id = {int(m["id"]): m for m in scheduled}
    scheduled_ids = list(scheduled_by_id.keys())

    # Batch synthetic snapshots for scheduled matches not just snapshotted from live odds
    missing_snap_items: list[tuple[int, dict[str, dict[str, float]]]] = []
    for m in scheduled:
        m_id = int(m["id"])
        if m_id in snapshotted_match_ids:
            continue
        synthetic: dict[str, dict[str, float]] = {}
        best_map = {
            k: float(m[col])
            for col, k in (
                ("odds_home", "home"),
                ("odds_draw", "draw"),
                ("odds_away", "away"),
                ("odds_over25", "over25"),
                ("odds_under25", "under25"),
            )
            if m.get(col) and float(m[col]) > 1.0
        }
        if best_map:
            synthetic["market_best"] = best_map
        sharp_map = {
            k: float(m[col])
            for col, k in (
                ("sharp_home", "home"),
                ("sharp_draw", "draw"),
                ("sharp_away", "away"),
            )
            if m.get(col) and float(m[col]) > 1.0
        }
        if sharp_map:
            synthetic["pinnacle"] = sharp_map
        if synthetic:
            missing_snap_items.append((m_id, synthetic))
    if missing_snap_items:
        total_odds_snapshots += store.save_odds_snapshots_batch(missing_snap_items)

    velocity_by_match = store.get_odds_velocities_bulk(scheduled_ids)
    scheduled_teams = [str(m["home_team"]) for m in scheduled] + [str(m["away_team"]) for m in scheduled]
    players_by_team = store.get_players_by_teams(scheduled_teams, min_minutes=180)

    for m in scheduled:
        m_id = int(m["id"])
        lg_code = str(m["league_code"]).upper()
        predictor = predictors_by_league.get(lg_code, global_predictor)

        if not predictor.has_sufficient_history(
            str(m["home_team"]),
            str(m["away_team"]),
            min_matches=cfg.model.min_team_matches,
        ):
            print(f"[SKIP COLD-START] Insufficient history for {m['home_team']} vs {m['away_team']} ({m['league_code']})")
            continue

        raw_pred = predictor.predict(
            m["home_team"],
            m["away_team"],
            match_league_code=str(m["league_code"]),
            match_date=str(m["match_date"]),
        )
        ref_name = str(m.get("referee") or "").strip()
        ref_prof = ref_profiles_map.get(ref_name) if ref_name else None
        h_metrics = team_metrics_map.get(str(m["home_team"]))
        a_metrics = team_metrics_map.get(str(m["away_team"]))
        raw_pred = apply_contextual_matchup(
            raw_pred,
            home_metrics=h_metrics,
            away_metrics=a_metrics,
            referee_profile=ref_prof,
            rho=predictor.dc.rho,
        )
        if residual_model is not None and residual_model.is_fitted:
            if cfg.residual_ml.enabled:
                raw_pred = residual_model.adjust_prediction(
                    raw_pred,
                    m,
                    finished,
                    max_shift=cfg.residual_ml.max_shift,
                )
            elif residual_shadow:
                dh, dd, da = residual_model.predict_residuals(
                    m, finished, max_shift=cfg.residual_ml.max_shift
                )
                print(
                    f"[SHADOW RESIDUAL_ML] {m['home_team']} vs {m['away_team']}: "
                    f"delta=({dh:+.4f}, {dd:+.4f}, {da:+.4f}) [not applied]"
                )
        lg_ovr = cfg.league_overrides.get(str(m.get("league_code", "")), {})
        shrink_w = float(lg_ovr.get("market_shrinkage_weight", cfg.model.market_shrinkage_weight))
        pred = apply_market_shrinkage(
            raw_pred,
            m,
            market_weight=shrink_w,
        )
        preds_by_match_id[m_id] = pred
        predictions_to_save.append((m_id, pred))

        extracted = extract_candidates(m, pred, ev_buffer=cfg.value_filter.min_ev_min_odds_buffer)
        ko_str = kickoff_by_match_id.get(m_id, "")
        for cand in extracted:
            cand.kickoff_time = ko_str
        all_candidates.extend(extracted)
        raw_fair = [
            ("MG_HOME", "1_2", "MG Casa 1-2", pred.prob_home_mg_1_2),
            ("MG_HOME", "1_3", "MG Casa 1-3", pred.prob_home_mg_1_3),
            ("MG_HOME", "2_3", "MG Casa 2-3", pred.prob_home_mg_2_3),
            ("MG_AWAY", "1_2", "MG Ospite 1-2", pred.prob_away_mg_1_2),
            ("MG_AWAY", "1_3", "MG Ospite 1-3", pred.prob_away_mg_1_3),
            ("MG_AWAY", "0_1", "MG Ospite 0-1", pred.prob_away_mg_0_1),
            ("SUM_GOALS", "0_1", "Somma Gol 0-1", pred.prob_sum_goals_0_1),
            ("SUM_GOALS", "2_3", "Somma Gol 2-3", pred.prob_sum_goals_2_3),
            ("SUM_GOALS", "4_PLUS", "Somma Gol 4+", pred.prob_sum_goals_4_plus),
        ]
        # Keep top 3 balanced fair markets (38%-84% prob) with +7% ADM safety margin (never mixed into real EV/Kelly)
        fair_markets_list = [
            {
                "market": mk,
                "selection": sel,
                "label": lbl,
                "model_prob": round(float(pr), 4),
                "min_adm_odds": round((1.0 / max(0.05, float(pr))) * 1.07, 2),
                "is_fair_only": True,
            }
            for mk, sel, lbl, pr in sorted(raw_fair, key=lambda x: x[3], reverse=True)
            if 0.38 <= float(pr) <= 0.84
        ][:3]
        # Build best_model_pick & real_options for League Explorer (zero extra API calls)
        real_options_list: list[dict[str, Any]] = []
        best_model_pick: dict[str, Any]
        if extracted:
            scored_ext = sorted(
                extracted,
                key=lambda c: (0 if float(c.odds) >= 1.15 else 1, -(float(c.ev) + 0.12 * float(c.model_prob))),
            )
            seen_opt: set[tuple[str, str]] = set()
            for c in scored_ext:
                ok_key = (c.market, c.selection)
                if ok_key in seen_opt:
                    continue
                seen_opt.add(ok_key)
                real_options_list.append(
                    {
                        "match_id": m_id,
                        "league": str(m["league_code"]),
                        "match_date": str(m["match_date"]),
                        "kickoff_time": ko_str,
                        "match": f"{m['home_team']} - {m['away_team']}",
                        "market": c.market,
                        "selection": c.selection,
                        "odds": round(float(c.odds), 2),
                        "min_odds": round(float(c.min_odds), 2),
                        "model_prob": round(float(c.model_prob), 4),
                        "ev": round(float(c.ev), 4),
                        "xg": f"{pred.expected_home_goals:.2f}-{pred.expected_away_goals:.2f}",
                        "has_real_odds": True,
                    }
                )
                if len(real_options_list) >= 3:
                    break
            best_model_pick = dict(real_options_list[0])
        else:
            stat_opts = [
                ("1X2", "HOME", float(pred.prob_home)),
                ("1X2", "DRAW", float(pred.prob_draw)),
                ("1X2", "AWAY", float(pred.prob_away)),
                ("DOUBLE_CHANCE", "1X", float(pred.prob_1x)),
                ("DOUBLE_CHANCE", "X2", float(pred.prob_x2)),
                ("TOTALS", "OVER_2.5", float(pred.prob_over25)),
                ("TOTALS", "UNDER_2.5", float(pred.prob_under25)),
            ]
            bal_opts = [o for o in stat_opts if 0.42 <= o[2] <= 0.85]
            mk, sel, p_val = max(bal_opts if bal_opts else stat_opts, key=lambda x: x[2])
            p_safe = max(0.05, p_val)
            best_model_pick = {
                "match_id": m_id,
                "league": str(m["league_code"]),
                "match_date": str(m["match_date"]),
                "kickoff_time": ko_str,
                "match": f"{m['home_team']} - {m['away_team']}",
                "market": mk,
                "selection": sel,
                "odds": None,
                "fair_odds": round(1.0 / p_safe, 2),
                "min_odds": round((1.0 / p_safe) * 1.07, 2),
                "model_prob": round(p_val, 4),
                "ev": None,
                "xg": f"{pred.expected_home_goals:.2f}-{pred.expected_away_goals:.2f}",
                "has_real_odds": False,
            }
        match_sum = {
            "match_id": m_id,
            "league": str(m["league_code"]),
            "match_date": str(m["match_date"]),
            "kickoff_time": ko_str,
            "match": f"{m['home_team']} - {m['away_team']}",
            "xg": f"{pred.expected_home_goals:.2f}-{pred.expected_away_goals:.2f}",
            "prob_1": round(pred.prob_home * 100, 1),
            "prob_x": round(pred.prob_draw * 100, 1),
            "prob_2": round(pred.prob_away * 100, 1),
            "prob_over25": round(pred.prob_over25 * 100, 1),
            "fair_markets": fair_markets_list,
            "best_model_pick": best_model_pick,
            "real_options": real_options_list,
        }
        matches_summary.append(match_sum)

        h_players = players_by_team.get(str(m["home_team"]), [])
        a_players = players_by_team.get(str(m["away_team"]), [])
        props_out = generate_match_props_and_profile(
            match_row=m,
            home_metrics=h_metrics,
            away_metrics=a_metrics,
            home_players=h_players,
            away_players=a_players,
            referee_profile=ref_prof,
            pred_summary={
                "p1": match_sum["prob_1"],
                "px": match_sum["prob_x"],
                "p2": match_sum["prob_2"],
                "po25": match_sum["prob_over25"],
            },
            expected_home_goals=pred.expected_home_goals,
            expected_away_goals=pred.expected_away_goals,
        )
        for sig in props_out["signals"]:
            sig["kickoff_time"] = ko_str
        props_out["dossier"]["kickoff_time"] = ko_str
        all_prop_signals.extend(props_out["signals"])
        match_dossiers[str(m_id)] = props_out["dossier"]
    total_predictions = store.save_predictions_batch(predictions_to_save, model_version="v2.0")
    saved_props = store.save_prop_signals(all_prop_signals, model_version="v2.1")
    print(
        f"[DB TRACKING] Populated {total_odds_snapshots} odds_snapshots, "
        f"{total_predictions} predictions & {saved_props} prop_signals"
    )

    steam_info = compute_steam_divergence(all_candidates, velocity_by_match) if velocity_by_match else {"blocked_keys": set()}
    blocked_keys = steam_info["blocked_keys"]
    filtered_candidates = [
        c for c in all_candidates
        if (c.match_id, c.market.upper(), c.selection.upper()) not in blocked_keys
    ]

    # Value & Trap Radar + 1 single batch call for micro-justifications & operational tags
    radar_data = compute_value_and_trap_radar(
        scheduled,
        filtered_candidates,
        finished,
        velocity_by_match=velocity_by_match,
    )
    weather_by_match: dict[int, str] = {}
    candidate_match_ids = {c.match_id for c in filtered_candidates}
    weather_targets = [m for m in scheduled if int(m["id"]) in candidate_match_ids]
    if weather_targets:
        def _fetch_w(match_row: dict) -> tuple[int, str | None]:
            try:
                w = fetch_stadium_weather(str(match_row["home_team"]))
                return int(match_row["id"]), (w.summary if w else None)
            except Exception:
                return int(match_row["id"]), None

        with ThreadPoolExecutor(max_workers=min(6, len(weather_targets))) as pool:
            for mid, summary in pool.map(_fetch_w, weather_targets):
                if summary:
                    weather_by_match[mid] = summary

    insights = generate_batch_leg_insights(
        filtered_candidates,
        radar_data=radar_data,
        weather_by_match=weather_by_match,
        gemini_api_key=env.gemini_api_key,
        model_name=cfg.agent.model_name,
    )
    leg_reasons = {k: v["reason"] for k, v in insights.items()}
    tags_map = {k: v["tags"] for k, v in insights.items()}

    # Apply regularized key-absence xG delta (±0.20 cap) ONLY on confirmed KEY_INJURY / TURNOVER_ALERT
    xg_adjustments: dict[str, dict[str, Any]] = {}
    tags_by_mid: dict[int, set[str]] = {}
    reason_by_mid: dict[int, str] = {}
    for k_str, t_list in tags_map.items():
        if not t_list:
            continue
        try:
            mid_k = int(str(k_str).split(":", 1)[0])
        except ValueError:
            continue
        tags_by_mid.setdefault(mid_k, set()).update(t_list)
        if mid_k not in reason_by_mid and leg_reasons.get(k_str):
            reason_by_mid[mid_k] = leg_reasons[k_str]

    for mid_k, m_tags in tags_by_mid.items():
        if not ({"KEY_INJURY", "TURNOVER_ALERT"} & m_tags):
            continue
        base_pred = preds_by_match_id.get(mid_k)
        if base_pred is None:
            continue
        r_hint = reason_by_mid.get(mid_k, "")
        r_low = r_hint.lower()
        h_aff = base_pred.home_team.lower() in r_low
        a_aff = base_pred.away_team.lower() in r_low
        adj_pred, adj_meta = apply_key_absence_delta(
            base_pred,
            m_tags,
            home_affected=h_aff,
            away_affected=a_aff,
            reason_hint=r_hint,
            max_xg_delta=0.20,
        )
        if adj_meta:
            xg_adjustments[str(mid_k)] = adj_meta
            for c in filtered_candidates:
                if c.match_id == mid_k:
                    new_p = adj_pred.get_market_prob(c.market, c.selection)
                    if new_p > 0.0:
                        c.model_prob = round(new_p, 4)
                        c.ev = round(compute_ev(new_p, c.odds), 4)
                        c.min_odds = min_acceptable_odds(new_p, ev_buffer=cfg.value_filter.min_ev_min_odds_buffer)
                        c.expected_home_goals = adj_pred.expected_home_goals
                        c.expected_away_goals = adj_pred.expected_away_goals
                        c.uncertainty = adj_pred.uncertainty

    # Save pre-computed weekly pool for zero-API-cost Telegram group bot queries
    # Include matches starting >= 1 hour from now and within max_days_ahead (e.g. 10 days)
    now_utc = datetime.now(timezone.utc)
    today_str = now_utc.strftime("%Y-%m-%d")
    min_kickoff_iso = (now_utc + timedelta(hours=cfg.min_kickoff_hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
    max_date_str = (now_utc + timedelta(days=cfg.max_days_ahead)).strftime("%Y-%m-%d")
    weekly_payload = build_weekly_pool_payload(
        filtered_candidates,
        matches_summary=matches_summary,
        reasons=leg_reasons,
        radar=radar_data,
        tags_map=tags_map,
        min_match_date=today_str if env.the_odds_api_key else None,
        props_signals=all_prop_signals,
        match_dossiers=match_dossiers,
        cfg=cfg,
        max_match_date=max_date_str if env.the_odds_api_key else None,
        min_kickoff_iso=min_kickoff_iso if env.the_odds_api_key else None,
        kickoff_times=kickoff_by_match_id,
        xg_adjustments=xg_adjustments,
    )
    pool_path = save_weekly_pool(weekly_payload, output_dir="docs")
    rag_payload = build_rag_context(finished, scheduled)
    rag_path = save_rag_context(rag_payload, output_dir="docs")
    print(f"[WEEKLY POOL] Saved {len(matches_summary)} matches & {len(weekly_payload['presets'])} presets to {pool_path} (+ {rag_path})")

    publisher = TelegramPublisher(env.telegram_bot_token, env.telegram_channel_id)
    if publish and publish_radar and (
        radar_data.get("sharp_signals")
        or radar_data.get("trap_alerts")
        or radar_data.get("undervalued_teams")
    ):
        radar_msg = format_radar_channel_message(radar_data, updated_at=weekly_payload["updated_at"])
        publisher.send_message(radar_msg, dashboard_url=env.dashboard_url)

    meta_alloc = MetaAllocator.from_store(store, cfg=cfg.meta_allocation)
    active_meta = meta_alloc if cfg.meta_allocation.enabled else None
    if (not cfg.meta_allocation.enabled) and cfg.meta_allocation.shadow_mode:
        shadow_leagues = sorted({c.league_code for c in filtered_candidates})
        shadow_notes = [
            f"{lg}:{meta_alloc.get_adjustment(lg, '1X2', allow_shadow=True).shrunk_clv_pct:+.2f}%"
            for lg in shadow_leagues
        ]
        print(
            f"[SHADOW META_ALLOC] settled={meta_alloc.total_settled}/{cfg.meta_allocation.min_samples} "
            f"| preview=({', '.join(shadow_notes) or 'none'}) [not applied]"
        )
    if env.the_odds_api_key:
        portfolio_candidates = [
            c for c in filtered_candidates
            if str(c.match_date)[:10] <= max_date_str
            and (
                (c.kickoff_time and c.kickoff_time >= min_kickoff_iso)
                or (not c.kickoff_time and str(c.match_date)[:10] >= today_str)
            )
        ]
    else:
        portfolio_candidates = filtered_candidates
    portfolio = build_portfolio(portfolio_candidates, cfg=cfg, meta_allocator=active_meta)
    if not portfolio:
        print("No +EV picks met the strict threshold today.")
        return

    api_football = ApiFootballClient(env.api_football_key, store=store) if has_af_key else None
    injuries_checked = 0
    no_bet_published = 0
    for pick in portfolio[: cfg.agent.max_candidates_per_run]:
        primary_leg = pick.legs[0]
        weather_summary = weather_by_match.get(primary_leg.match_id)
        if weather_summary is None:
            try:
                weather = fetch_stadium_weather(primary_leg.home_team)
                weather_summary = weather.summary if weather else None
            except Exception as exc:
                print(f"[WARN] Weather fetch failed for {primary_leg.home_team}: {exc}")
                weather_summary = None
        try:
            news = fetch_team_news_snippets([primary_leg.home_team, primary_leg.away_team])
        except Exception as exc:
            print(f"[WARN] News fetch failed for {primary_leg.home_team} vs {primary_leg.away_team}: {exc}")
            news = []
        injuries_summary: list[str] = []
        match_meta = scheduled_by_id.get(primary_leg.match_id, {})
        ext_fid = match_meta.get("external_fixture_id")
        if api_football and ext_fid and injuries_checked < 3:
            try:
                raw_inj = api_football.fetch_injuries(int(ext_fid))
                injuries_checked += 1
                for item in raw_inj[:5]:
                    player_name = ((item.get("player") or {}).get("name")) or ""
                    reason = ((item.get("player") or {}).get("reason")) or ""
                    team_name = ((item.get("team") or {}).get("name")) or ""
                    if player_name:
                        injuries_summary.append(f"{player_name} ({team_name}: {reason})")
                raw_lineups = api_football.fetch_lineups(int(ext_fid))
                for lu in raw_lineups[:2]:
                    t_name = ((lu.get("team") or {}).get("name")) or ""
                    formation = lu.get("formation") or ""
                    if t_name and formation:
                        injuries_summary.append(f"Formazione confermata {t_name}: {formation}")
            except Exception:
                pass

        report = analyze_pick_with_agent(
            pick=pick,
            weather_summary=weather_summary,
            news_snippets=news,
            injuries_summary=injuries_summary,
            gemini_api_key=env.gemini_api_key,
            model_name=cfg.agent.model_name,
        )
        if report.risk_flag == "NO_BET":
            print(f"[SKIP] Agent flagged NO_BET on {primary_leg.home_team} vs {primary_leg.away_team}")
            if publish and no_bet_published < 2:
                publisher.send_message(
                    format_no_bet_alert(pick, report),
                    disable_notification=True,
                )
                no_bet_published += 1
            continue
        if report.risk_flag == "REDUCE_STAKE":
            pick.stake_units = round(pick.stake_units * report.stake_multiplier, 2)

        leg_payloads = [
            {
                "match_id": leg.match_id,
                "market": leg.market,
                "selection": leg.selection,
                "odds": leg.odds,
                "model_prob": leg.model_prob,
            }
            for leg in pick.legs
        ]
        if store.has_pending_pick(pick.pick_type, leg_payloads):
            print(f"[SKIP DUP] Pending {pick.pick_type} already exists for {primary_leg.home_team} vs {primary_leg.away_team}")
            continue

        pick_id = store.save_pick(
            pick_type=pick.pick_type,
            total_odds=pick.total_odds,
            min_acceptable_odds=pick.min_acceptable_odds,
            model_prob=pick.model_prob,
            expected_value=pick.expected_value,
            stake_units=pick.stake_units,
            risk_flag=report.risk_flag,
            rationale=report.rationale_it,
            legs=leg_payloads,
            model_version="v2.0",
        )
        msg = format_pick_message(pick, report=report)
        print(f"[PICK #{pick_id}] {pick.pick_type} @ {pick.total_odds} (EV {pick.expected_value*100:+.1f}%)")
        if publish:
            msg_id = publisher.send_message(msg, dashboard_url=env.dashboard_url)
            if msg_id:
                store.update_pick_telegram_message_id(pick_id, msg_id)


def cmd_settle(store: BettingStore, publish: bool = False) -> None:
    env = get_env_settings()
    pending_leagues = store.get_pending_pick_leagues() | store.get_pending_user_slip_leagues()
    if env.the_odds_api_key and pending_leagues:
        odds_client = TheOddsApiClient(api_key=env.the_odds_api_key, store=store, reserve_credits=10)
        league_map = {lg.code: lg for lg in get_leagues_config(only_enabled=False)}
        for lg_code in sorted(pending_leagues):
            lg = league_map.get(lg_code)
            if not lg or not lg.odds_api_key:
                continue
            try:
                completed = odds_client.fetch_league_scores(lg.odds_api_key, lg_code, days_from=3)
                updated_cnt = 0
                for rec in completed:
                    updated = store.update_match_result(
                        rec.league_code,
                        rec.match_date,
                        rec.home_team,
                        rec.away_team,
                        int(rec.home_goals or 0),
                        int(rec.away_goals or 0),
                    )
                    if updated == 0:
                        store.upsert_match(rec)
                    else:
                        updated_cnt += updated
                print(f"[SETTLE SCORES] {lg_code}: completed={len(completed)} updated={updated_cnt}")
            except Exception as exc:
                print(f"[WARN] Scores fetch failed for {lg_code}: {exc}")

    res = store.settle_pending_picks()
    summary = store.get_performance_summary()
    print(f"[SETTLE] Won: {res['won']} | Lost: {res['lost']} | Yield: {summary['yield_pct']:+.2f}% | CLV: {summary['avg_clv_pct']:+.2f}%")
    if publish and (res["won"] > 0 or res["lost"] > 0):
        publisher = TelegramPublisher(env.telegram_bot_token, env.telegram_channel_id)
        publisher.send_message(format_settlement_recap(summary), dashboard_url=env.dashboard_url)

    settled_user_slips = store.settle_user_slips()
    print(f"[USER SLIPS SETTLE] Settled slips ready to notify: {len(settled_user_slips)}")
    if publish and env.telegram_bot_token and settled_user_slips:
        for slip in settled_user_slips:
            target_chat = str(slip.get("chat_id") or env.telegram_channel_id or "").strip()
            if not target_chat:
                continue
            try:
                slip_pub = TelegramPublisher(env.telegram_bot_token, target_chat)
                msg_id = slip_pub.send_message(format_user_slip_settlement_message(slip))
                if msg_id is not None:
                    store.mark_user_slip_notified(int(slip["id"]))
            except Exception as exc:
                print(f"[WARN] Failed to notify user_slip #{slip['id']}: {exc}")


def cmd_build_dashboard(store: BettingStore, output_dir: str = "docs") -> None:
    summary = store.get_performance_summary()
    index_path = build_static_dashboard(summary, output_dir=output_dir)
    finished = store.get_matches(status="FINISHED")
    scheduled = store.get_matches(status="SCHEDULED")
    rag_path = save_rag_context(build_rag_context(finished, scheduled), output_dir=output_dir)
    print(f"[DASHBOARD] Built static dashboard at {index_path} (+ {rag_path})")


def cmd_post_mortem(store: BettingStore, days: int = 7, publish: bool = False) -> None:
    env = get_env_settings()
    cfg = get_strategy_config()
    settled = store.get_recent_settled_picks_with_legs(days=days)
    summary = store.get_performance_summary()
    text = generate_weekly_post_mortem(
        settled_picks=settled,
        summary=summary,
        gemini_api_key=env.gemini_api_key,
        model_name=cfg.agent.model_name,
    )
    print(f"[POST-MORTEM] {text}")
    if publish and settled:
        publisher = TelegramPublisher(env.telegram_bot_token, env.telegram_channel_id)
        publisher.send_message(
            format_post_mortem_message(text, summary),
            dashboard_url=env.dashboard_url,
        )


def cmd_monthly_audit(
    store: BettingStore,
    output_dir: str = "docs",
    publish: bool = False,
) -> dict:
    """Zero-AI monthly mathematical audit comparing live Yield/CLV and Walk-Forward optimal params."""
    summary = store.get_performance_summary()
    matches = store.get_matches(status="FINISHED")
    leagues = [lg for lg in get_leagues_config(only_enabled=True) if not lg.is_cup]

    league_audit: dict[str, dict] = {}
    for lg in leagues:
        ranked = tune_league_parameters(
            matches,
            league_code=lg.code,
            half_life_grid=(150.0, 180.0),
            xg_weight_grid=(0.55, 0.65),
            min_ev_grid=(0.035, 0.045),
            warmup_matches=120,
            retrain_every=30,
        )
        if not ranked or ranked[0].backtest.total_matches_evaluated == 0:
            continue
        best = ranked[0]
        league_audit[lg.code] = {
            "best_half_life_days": best.half_life_days,
            "best_xg_blend_weight": best.xg_blend_weight,
            "best_min_ev_single": best.min_ev_single,
            "log_loss_1x2": best.backtest.log_loss_1x2,
            "brier_score_1x2": best.backtest.brier_score_1x2,
            "yield_pct": best.backtest.yield_pct,
            "avg_clv_pct": best.backtest.avg_clv_pct,
        }

    report = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "live_settled_picks": summary["settled_picks"],
        "live_yield_pct": summary["yield_pct"],
        "live_avg_clv_pct": summary["avg_clv_pct"],
        "live_win_rate_pct": summary["win_rate_pct"],
        "leagues": league_audit,
    }
    data_dir = Path(output_dir) / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    out_file = data_dir / "monthly_audit.json"
    out_file.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[MONTHLY AUDIT] Saved audit report to {out_file}")

    if publish:
        env = get_env_settings()
        publisher = TelegramPublisher(env.telegram_bot_token, env.telegram_channel_id)
        publisher.send_message(
            format_monthly_audit_message(report),
            dashboard_url=env.dashboard_url,
        )
    return report


def cmd_publish_pinned() -> None:
    env = get_env_settings()
    publisher = TelegramPublisher(env.telegram_bot_token, env.telegram_channel_id)
    msg = format_pinned_welcome_message(env.dashboard_url)
    msg_id = publisher.send_message(msg, dashboard_url=env.dashboard_url)
    if msg_id:
        pinned = publisher.pin_message(msg_id, disable_notification=True)
        print(f"[PINNED] Sent welcome message #{msg_id} | pinned={pinned}")
    else:
        print("[WARN] Could not send pinned welcome message (check TELEGRAM_BOT_TOKEN/CHANNEL_ID).")


def cmd_validate_model(
    store: BettingStore,
    league_code: str = "ALL",
    output_dir: str = "docs",
    summary_md_path: str | None = None,
    warmup_matches: int = 150,
    retrain_every: int = 25,
    include_shadow: bool = False,
) -> dict:
    """Run real-data Walk-Forward A/B/C validation (Market vs v1.9.1 vs v2.0.1)."""
    cfg = get_strategy_config()
    finished = store.get_matches(status="FINISHED")
    league_codes = None if league_code.upper() == "ALL" else [league_code.upper()]
    report = run_real_data_validation(
        matches=finished,
        cfg=cfg,
        league_codes=league_codes,
        warmup_matches=warmup_matches,
        retrain_every=retrain_every,
        include_shadow=include_shadow,
    )
    data_dir = Path(output_dir) / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    out_file = data_dir / "backtest_report.json"
    out_file.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    md = format_validation_markdown(report)
    print(md)
    print(f"\n[VALIDATE] Saved backtest report to {out_file}")
    if summary_md_path:
        sp = Path(summary_md_path)
        sp.parent.mkdir(parents=True, exist_ok=True)
        with sp.open("a", encoding="utf-8") as fh:
            fh.write(md + "\n")
    return report


def cmd_publish_changelog(
    days: int = 7,
    publish: bool = False,
    state_file: str = "docs/data/last_changelog_sha.txt",
    force: bool = False,
) -> bool:
    """Summarize noteworthy user-facing updates and publish to Telegram channel/group."""
    env = get_env_settings()
    sp = Path(state_file)
    since_sha = sp.read_text(encoding="utf-8").strip() if (sp.exists() and not force) else None
    raw_commits = collect_git_commits(since_sha=since_sha, days=days)
    noteworthy = filter_noteworthy_commits(raw_commits)

    if not noteworthy:
        print("[CHANGELOG] Nessun aggiornamento degno di nota per gli utenti dall'ultimo invio. Skip.")
        return False

    msg = generate_changelog_message(noteworthy, gemini_api_key=env.gemini_api_key)
    print(f"[CHANGELOG] Trovati {len(noteworthy)} aggiornamenti degni di nota.")
    print(msg)

    if publish:
        publisher = TelegramPublisher(env.telegram_bot_token, env.telegram_channel_id)
        mid = publisher.send_message(msg, dashboard_url=env.dashboard_url)
        if mid is not None:
            head_sha = get_head_sha()
            if head_sha:
                sp.parent.mkdir(parents=True, exist_ok=True)
                sp.write_text(head_sha + "\n", encoding="utf-8")
            print(f"[CHANGELOG] Pubblicato su Telegram (message_id={mid}) e salvato SHA {head_sha[:7]}.")
            return True
        print("[CHANGELOG WARN] Invio Telegram non riuscito; last_changelog_sha.txt non aggiornato.")
        return False
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="betting-agent", description="Deep Analysis Betting Agent CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init-db", help="Initialize database schema")
    ih = sub.add_parser("ingest-history", help="Download historical data & impute Proxy-xG")
    ih.add_argument("--current-only", action="store_true", help="Only fetch the latest/current season per league")

    bt = sub.add_parser("backtest", help="Run chronological Walk-Forward backtest")
    bt.add_argument("--league", default="ALL", help="League code (I1, I2, E0, D1, or ALL)")

    tn = sub.add_parser("tune", help="Run Walk-Forward grid search to tune league parameters")
    tn.add_argument("--league", default="ALL", help="League code (I1, I2, E0, D1, or ALL)")

    an = sub.add_parser("run-analysis", help="Run quantitative + AI analysis on upcoming matches")
    an.add_argument("--publish", action="store_true", help="Publish picks to Telegram channel")
    an.add_argument("--publish-radar", action="store_true", help="Also publish Weekly Value & Trap Radar post")

    sub.add_parser("publish-pinned", help="Send and pin the channel welcome/guide message")

    cl = sub.add_parser("publish-changelog", help="Summarize noteworthy user-facing updates and post to Telegram")
    cl.add_argument("--days", type=int, default=7, help="Fallback lookback days if no state file (default: 7)")
    cl.add_argument("--publish", action="store_true", help="Publish changelog to Telegram channel/group")
    cl.add_argument("--state-file", default="docs/data/last_changelog_sha.txt", help="Last published commit SHA file")
    cl.add_argument("--force", action="store_true", help="Ignore state file and summarize last --days")

    st = sub.add_parser("settle", help="Settle pending picks and optionally post recap")
    st.add_argument("--publish", action="store_true", help="Publish settlement recap to Telegram")

    db_cmd = sub.add_parser("build-dashboard", help="Build static GitHub Pages dashboard")
    db_cmd.add_argument("--out", default="docs", help="Output directory (default: docs)")

    pm = sub.add_parser("post-mortem", help="Generate weekly AI post-mortem on settled picks")
    pm.add_argument("--days", type=int, default=7, help="Lookback days (default: 7)")
    pm.add_argument("--publish", action="store_true", help="Publish post-mortem to Telegram channel")

    ma = sub.add_parser("monthly-audit", help="Run zero-AI monthly math audit & Walk-Forward check")
    ma.add_argument("--out", default="docs", help="Output directory (default: docs)")
    ma.add_argument("--publish", action="store_true", help="Publish monthly audit summary to Telegram")

    vm = sub.add_parser("validate-model", help="Run Real-Data Walk-Forward A/B/C validation")
    vm.add_argument("--league", default="ALL", help="League code (I1, I2, E0, D1, SP1, F1, or ALL)")
    vm.add_argument("--out", default="docs", help="Output directory (default: docs)")
    vm.add_argument("--summary-md", default=None, help="Optional Markdown file to append summary table")
    vm.add_argument("--warmup", type=int, default=150, help="Warmup matches per league (default: 150)")
    vm.add_argument("--retrain", type=int, default=25, help="Retrain cadence in matches (default: 25)")
    vm.add_argument("--include-shadow", action="store_true", help="Include Shadow Residual ML benchmark")

    args = parser.parse_args(argv)
    if args.command == "publish-changelog":
        cmd_publish_changelog(
            days=args.days,
            publish=args.publish,
            state_file=args.state_file,
            force=args.force,
        )
        return 0
    env = get_env_settings()
    store = BettingStore(env.database_url)
    try:
        if args.command == "init-db":
            cmd_init_db(store)
        elif args.command == "ingest-history":
            cmd_ingest_history(store, current_only=args.current_only)
        elif args.command == "backtest":
            cmd_backtest(store, league_code=args.league)
        elif args.command == "tune":
            cmd_tune(store, league_code=args.league)
        elif args.command == "run-analysis":
            cmd_run_analysis(store, publish=args.publish, publish_radar=args.publish_radar)
        elif args.command == "publish-pinned":
            cmd_publish_pinned()
        elif args.command == "settle":
            cmd_settle(store, publish=args.publish)
        elif args.command == "build-dashboard":
            cmd_build_dashboard(store, output_dir=args.out)
        elif args.command == "post-mortem":
            cmd_post_mortem(store, days=args.days, publish=args.publish)
        elif args.command == "monthly-audit":
            cmd_monthly_audit(store, output_dir=args.out, publish=args.publish)
        elif args.command == "validate-model":
            cmd_validate_model(
                store,
                league_code=args.league,
                output_dir=args.out,
                summary_md_path=args.summary_md,
                warmup_matches=args.warmup,
                retrain_every=args.retrain,
                include_shadow=args.include_shadow,
            )
    finally:
        store.close()
    return 0


def app() -> None:
    sys.exit(main())


if __name__ == "__main__":
    app()
