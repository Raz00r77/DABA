from __future__ import annotations

import json
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
WORKER_JS = ROOT / "bot_webhook" / "cloudflare_worker.js"
APP_DIR = ROOT / "docs" / "app"


class TestMiniAppV24(unittest.TestCase):
    def test_mini_app_files_exist_and_have_core_hooks(self) -> None:
        index_html = (APP_DIR / "index.html").read_text(encoding="utf-8")
        styles_css = (APP_DIR / "styles.css").read_text(encoding="utf-8")
        app_js = (APP_DIR / "app.js").read_text(encoding="utf-8")

        self.assertIn("telegram-web-app.js", index_html)
        self.assertIn("view-builder", index_html)
        self.assertIn("view-slips", index_html)
        self.assertIn("view-kpi", index_html)
        self.assertIn("view-radar", index_html)
        self.assertIn(".ticket-dock", styles_css)
        self.assertIn("/api/me/bootstrap", app_js)
        self.assertIn("/api/me/slips", app_js)

    def test_js_syntax_valid_for_worker_and_mini_app(self) -> None:
        for path in (WORKER_JS, APP_DIR / "app.js"):
            proc = subprocess.run(
                ["node", "--check", str(path)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(
                proc.returncode,
                0,
                msg=f"node --check failed for {path}: {proc.stderr}",
            )

    def test_verify_telegram_init_data_hmac_accepts_valid_and_rejects_bad(self) -> None:
        worker_src = WORKER_JS.read_text(encoding="utf-8")
        start = worker_src.index("async function verifyTelegramInitData(")
        end = worker_src.index("async function resolveNotifyChatId(")
        fn_src = worker_src[start:end]

        node_script = fn_src + r"""
(async () => {
  const crypto = require("node:crypto");
  const botToken = "123456:TEST_SECRET_TOKEN";
  const signInitData = (pairs) => {
    const sorted = [...pairs].sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0));
    const checkStr = sorted.map(([k, v]) => `${k}=${v}`).join("\n");
    const secret = crypto.createHmac("sha256", "WebAppData").update(botToken).digest();
    const hash = crypto.createHmac("sha256", secret).update(checkStr).digest("hex");
    const qs = new URLSearchParams([...pairs, ["hash", hash]]);
    return qs.toString();
  };

  const nowSec = Math.floor(Date.now() / 1000);
  const userJson = JSON.stringify({ id: 987654321, username: "filippo", first_name: "Filippo" });

  const validRaw = signInitData([
    ["auth_date", String(nowSec)],
    ["query_id", "AAHdF6IQAAAAAN0XohDhrOrc"],
    ["user", userJson],
  ]);
  const ok = await verifyTelegramInitData(validRaw, botToken);

  const tamperedRaw = validRaw.replace("filippo", "attacker");
  const tampered = await verifyTelegramInitData(tamperedRaw, botToken);

  const expiredRaw = signInitData([
    ["auth_date", String(nowSec - 172800)],
    ["user", userJson],
  ]);
  const expired = await verifyTelegramInitData(expiredRaw, botToken);

  console.log(JSON.stringify({ ok, tampered, expired }));
})();
"""
        proc = subprocess.run(
            ["node", "-e", node_script],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        res = json.loads(proc.stdout.strip())
        self.assertIsNotNone(res["ok"])
        self.assertEqual(res["ok"]["user"]["id"], 987654321)
        self.assertEqual(res["ok"]["displayName"], "@filippo")
        self.assertIsNone(res["tampered"])
        self.assertIsNone(res["expired"])

    def test_kronos_kv_auth_and_direct_link_hooks(self) -> None:
        index_html = (APP_DIR / "index.html").read_text(encoding="utf-8")
        styles_css = (APP_DIR / "styles.css").read_text(encoding="utf-8")
        app_js = (APP_DIR / "app.js").read_text(encoding="utf-8")
        worker_src = WORKER_JS.read_text(encoding="utf-8")

        self.assertIn("securityGate", index_html)
        self.assertIn("KRONOS // SECURITY GATE", index_html)
        self.assertIn("RUNNER-01", index_html)
        self.assertIn(".security-gate", styles_css)
        self.assertIn("/api/auth/status", app_js)
        self.assertIn("/api/auth/unlock", app_js)
        self.assertIn("start_param", app_js)
        self.assertIn("KRONOS_AUTH_KV", worker_src)
        self.assertIn("BOT_ACCESS_PASSWORD", worker_src)
        self.assertIn("MINIAPP_DIRECT_URL", worker_src)
        self.assertIn("/unlock", worker_src)

        start = worker_src.index("const DEFAULT_MINI_APP_URL")
        end = worker_src.index("function escapeHtml(")
        helpers_src = worker_src[start:end]

        node_script = helpers_src + r"""
(async () => {
  const store = new Map();
  const kv = {
    async get(k, opts) {
      const v = store.get(k);
      if (v === undefined) return null;
      return opts && opts.type === "json" ? JSON.parse(v) : v;
    },
    async put(k, v) { store.set(k, v); },
  };
  const env = {
    BOT_ACCESS_PASSWORD: "neural",
    KRONOS_AUTH_KV: kv,
    MINIAPP_DIRECT_URL: "https://t.me/KronosRunner01Bot/app",
    ALLOWED_CHAT_IDS: "-100999888",
  };
  const before = await isUserAuthorized(env, 4242);
  await authorizeUserInKv(env, 4242, "bot");
  const after = await isUserAuthorized(env, 4242);
  const badPwd = constantTimeEqual("wrong", env.BOT_ACCESS_PASSWORD);
  const goodPwd = constantTimeEqual("neural", env.BOT_ACCESS_PASSWORD);
  const grpBtn = getMiniAppButton(false, env);
  const prvBtn = getMiniAppButton(true, env);
  console.log(JSON.stringify({ before, after, badPwd, goodPwd, grpBtn, prvBtn }));
})();
"""
        proc = subprocess.run(
            ["node", "-e", node_script],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        res = json.loads(proc.stdout.strip())
        self.assertFalse(res["before"]["authorized"])
        self.assertTrue(res["after"]["authorized"])
        self.assertFalse(res["badPwd"])
        self.assertTrue(res["goodPwd"])
        self.assertEqual(res["grpBtn"]["url"], "https://t.me/KronosRunner01Bot/app")
        self.assertIn("web_app", res["prvBtn"])

    def test_derived_9x9_markets_and_betting_plan_zero_overlap(self) -> None:
        from betting_agent.models.dixon_coles import compute_bivariate_markets

        grid = compute_bivariate_markets(1.65, 1.10, rho=-0.08, max_goals=8)
        sum_total = grid["prob_sum_goals_0_1"] + grid["prob_sum_goals_2_3"] + grid["prob_sum_goals_4_plus"]
        self.assertAlmostEqual(sum_total, 1.0, places=3)
        self.assertGreater(grid["prob_home_mg_1_3"], grid["prob_home_mg_1_2"])
        self.assertGreater(grid["prob_away_mg_1_3"], grid["prob_away_mg_1_2"])
        self.assertTrue(0.0 < grid["prob_away_mg_0_1"] < 1.0)

        index_html = (APP_DIR / "index.html").read_text(encoding="utf-8")
        app_js = (APP_DIR / "app.js").read_text(encoding="utf-8")
        worker_src = WORKER_JS.read_text(encoding="utf-8")
        self.assertIn("planSection", index_html)
        self.assertIn("planBudgetInput", index_html)
        self.assertIn("btnSavePlan", index_html)
        self.assertIn("/api/me/plan/save", app_js)
        self.assertIn("fair-markets-row", app_js)
        self.assertIn("alt-pill", app_js)
        self.assertIn("buildBettingPlan", worker_src)
        self.assertIn("/api/me/plan/save", worker_src)

        # Verify buildBettingPlan logic in Node: custom budget sum + zero match overlap across slips
        start = worker_src.index("function buildBettingPlan(")
        end = worker_src.index("function formatBettingPlanMessage(")
        plan_fn = worker_src[start:end]
        node_script = (
            "function getRomeDateStr() { return '2026-12-18'; }\n"
            "function isFutureMatch() { return true; }\n"
            + plan_fn
            + r"""
const mk = (id, odds, prob, ev) => ({
  match_id: id, match: `Team${id}A - Team${id}B`, league: 'I1',
  match_date: '2026-12-20', kickoff_time: '2026-12-20T18:00:00Z',
  market: '1X2', selection: 'HOME', odds, model_prob: prob, ev, min_odds: 1.2
});
const pool = {
  profile_singles: {
    conservativo: [mk(1, 1.35, 0.78, 0.05), mk(2, 1.42, 0.74, 0.05)],
    equilibrato: [mk(1, 1.35, 0.78, 0.05), mk(3, 1.80, 0.62, 0.11), mk(4, 1.90, 0.58, 0.10), mk(5, 2.05, 0.54, 0.10)],
    aggressivo: [mk(3, 1.80, 0.62, 0.11), mk(6, 2.60, 0.44, 0.14), mk(7, 2.80, 0.41, 0.14), mk(8, 3.10, 0.37, 0.14)],
  },
  ranked_candidates: [mk(9, 1.75, 0.63, 0.10), mk(10, 2.10, 0.52, 0.09)],
};
const p3 = buildBettingPlan(pool, 37.50, 3, '2026-12-18');
const ids3 = p3.slips.flatMap(s => s.legs.map(l => l.match_id));
const p4 = buildBettingPlan(pool, 50, 4, '2026-12-18');
const ids4 = p4.slips.flatMap(s => s.legs.map(l => l.match_id));
console.log(JSON.stringify({
  b3: p3.budget, n3: p3.numSlips, total3: ids3.length, unique3: new Set(ids3).size,
  b4: p4.budget, n4: p4.numSlips, total4: ids4.length, unique4: new Set(ids4).size,
}));
"""
        )
        proc = subprocess.run(["node", "-e", node_script], capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        res = json.loads(proc.stdout.strip())
        self.assertEqual(res["b3"], 37.5)
        self.assertEqual(res["n3"], 3)
        self.assertEqual(res["total3"], res["unique3"])
        self.assertEqual(res["b4"], 50)
        self.assertEqual(res["n4"], 4)
        self.assertEqual(res["total4"], res["unique4"])

    def test_clean_group_mode_and_privacy_safe_share(self) -> None:
        app_js = (APP_DIR / "app.js").read_text(encoding="utf-8")
        styles_css = (APP_DIR / "styles.css").read_text(encoding="utf-8")
        worker_src = WORKER_JS.read_text(encoding="utf-8")

        self.assertIn('sp === "piano"', app_js)
        self.assertIn("shareSlipToGroup", app_js)
        self.assertIn("/share", app_js)
        self.assertIn("btn-share", app_js)
        self.assertIn(".btn-share", styles_css)
        self.assertIn("CLEAN_GROUP_MODE", worker_src)
        self.assertIn("ms:share:", worker_src)
        self.assertIn("/share$", worker_src)

        start = worker_src.index("const DEFAULT_MINI_APP_URL")
        end = worker_src.index("function constantTimeEqual(")
        helpers_src = worker_src[start:end]

        node_script = (
            "const DISCLAIMER = '';\n"
            "function escapeHtml(v) { return String(v ?? '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;'); }\n"
            "function formatDateIt(d, k) { return '20 Dic 18:00'; }\n"
            "function shortSelection(m, s) { return `${m} ${s}`; }\n"
            "async function resolveNotifyChatId() { return '-100123456'; }\n"
            + helpers_src
            + r"""
const envDefault = { MINIAPP_DIRECT_URL: "https://t.me/deepanalysisbetting_bot/app", BOT_USERNAME: "deepanalysisbetting_bot" };
const envOff = { ...envDefault, CLEAN_GROUP_MODE: "false" };
const redir = buildCleanGroupRedirect("/piano", envDefault);
const shareText = formatSharedGroupSlipMessage(
  { profile_name: "piano_ancora", mode: "piano", effective_odds: 3.45, stake_eur: 25.0, potential_payout: 86.25 },
  [{ home_team: "Inter", away_team: "Torino", match_date: "2026-12-20", kickoff_time: "", market: "1X2", selection: "HOME", odds: 1.55 }],
  "@filippo"
);
console.log(JSON.stringify({
  defaultOn: isCleanGroupMode(envDefault),
  canDisable: isCleanGroupMode(envOff),
  miniUrl: redir.replyMarkup.inline_keyboard[0][0].url,
  privUrl: redir.replyMarkup.inline_keyboard[1][0].url,
  shareText,
}));
"""
        )
        proc = subprocess.run(["node", "-e", node_script], capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        res = json.loads(proc.stdout.strip())
        self.assertTrue(res["defaultOn"])
        self.assertFalse(res["canDisable"])
        self.assertEqual(res["miniUrl"], "https://t.me/deepanalysisbetting_bot/app?startapp=piano")
        self.assertEqual(res["privUrl"], "https://t.me/deepanalysisbetting_bot?start=piano")
        self.assertIn("SCHEDINA CONDIVISA", res["shareText"])
        self.assertIn("@filippo", res["shareText"])
        self.assertIn("3.45", res["shareText"])
        self.assertNotIn("€", res["shareText"])
        self.assertNotIn("25.0", res["shareText"])
        self.assertNotIn("86.25", res["shareText"])

    def test_cumulative_date_window_filter_app_and_worker(self) -> None:
        app_js = (APP_DIR / "app.js").read_text(encoding="utf-8")
        worker_src = WORKER_JS.read_text(encoding="utf-8")

        app_start = app_js.index("function getRomeDateStr(")
        app_end = app_js.index("function matchesLeagueGroup(")
        app_slice = app_js[app_start:app_end]

        wk_start = worker_src.index("function isFutureMatch(")
        wk_end = worker_src.index("function normalizeDaysLimit(")
        wk_fn = worker_src[wk_start:wk_end]

        node_script = (
            app_slice
            + "\nconst appIsFuture = (() => {\n"
            + app_slice[app_slice.index("function isFutureMatch("):]
            + "\nreturn isFutureMatch;\n})();\n"
            + "function getRomeFutureDateStr(d) { return getRomeDateStr(d); }\n"
            + "const wkIsFuture = (() => {\n"
            + wk_fn
            + "\nreturn isFutureMatch;\n})();\n"
            + r"""
const today = getRomeDateStr(0);
const plus3h = new Date(Date.now() + 3 * 3600 * 1000).toISOString();
const plus3hDate = new Intl.DateTimeFormat("en-CA", { timeZone: "Europe/Rome", year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date(plus3h));
const fixtures = [
  { id: "past", match_date: getRomeDateStr(-1), kickoff_time: "" },
  { id: "today_noko", match_date: today, kickoff_time: "" },
  { id: "today_ko", match_date: plus3hDate, kickoff_time: plus3h },
  { id: "d2", match_date: getRomeDateStr(2), kickoff_time: "" },
  { id: "d4", match_date: getRomeDateStr(4), kickoff_time: "" },
  { id: "d6", match_date: getRomeDateStr(6), kickoff_time: "" },
  { id: "d9", match_date: getRomeDateStr(9), kickoff_time: "" },
];
const runFilter = (fn) => ({
  d0: fixtures.filter(f => fn(f, 0)).map(f => f.id),
  d3: fixtures.filter(f => fn(f, 3)).map(f => f.id),
  d5: fixtures.filter(f => fn(f, 5)).map(f => f.id),
  d7: fixtures.filter(f => fn(f, 7)).map(f => f.id),
});
console.log(JSON.stringify({
  app: runFilter((f, d) => appIsFuture(f, d)),
  wk: runFilter((f, d) => wkIsFuture(f, today, d)),
}));
"""
        )
        proc = subprocess.run(["node", "-e", node_script], capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        res = json.loads(proc.stdout.strip())
        for side in ("app", "wk"):
            r = res[side]
            self.assertIn("today_noko", r["d0"])
            self.assertIn("today_ko", r["d0"])
            self.assertNotIn("past", r["d7"])
            self.assertNotIn("d9", r["d7"])
            # Strict cumulative inclusion: d0 <= d3 <= d5 <= d7
            self.assertTrue(set(r["d0"]).issubset(set(r["d3"])))
            self.assertTrue(set(r["d3"]).issubset(set(r["d5"])))
            self.assertTrue(set(r["d5"]).issubset(set(r["d7"])))
            self.assertLessEqual(len(r["d0"]), len(r["d3"]))
            self.assertLessEqual(len(r["d3"]), len(r["d5"]))
            self.assertLessEqual(len(r["d5"]), len(r["d7"]))
        self.assertNotIn(".filter(isFutureMatch)", app_js)

    def test_dual_selector_builder_sliders_and_odds_cap(self) -> None:
        index_html = (APP_DIR / "index.html").read_text(encoding="utf-8")
        app_js = (APP_DIR / "app.js").read_text(encoding="utf-8")

        self.assertIn('data-bmode="builder"', index_html)
        self.assertIn("Costruttore", index_html)
        self.assertIn('data-bmode="piano"', index_html)
        self.assertIn("🎯 Piano", index_html)
        self.assertIn('id="legsCountSlider"', index_html)
        self.assertIn('id="maxOddsSlider"', index_html)
        self.assertIn('step="0.20"', index_html)
        self.assertNotIn("mixPresetsBar", index_html)
        self.assertNotIn("strictProfilesBar", index_html)
        self.assertNotIn("mixPresetsBar", app_js)
        self.assertNotIn("strictProfilesBar", app_js)

        start = app_js.index("function getLegKey(")
        end = app_js.index("function toggleLegSelection(")
        pool_fns = app_js[start:end]

        node_script = (
            "const state = { pool: null, daysFilter: 7, leagueFilter: 'ALL', search: '', targetLegs: 2, maxOddsCap: null, selectedAltByMatch: {}, selectedLegs: [] };\n"
            "function isFutureMatch() { return true; }\n"
            "function matchesDateWindow() { return true; }\n"
            "function matchesLeagueGroup() { return true; }\n"
            "function humanizeLeague(c) { return c; }\n"
            + pool_fns
            + r"""
state.pool = {
  ranked_candidates: [
    { match_id: 1, match: "Inter - Torino", league: "I1", match_date: "2026-12-22", market: "1X2", selection: "HOME", odds: 1.85, model_prob: 0.60, ev: 0.11 },
    { match_id: 2, match: "Milan - Roma", league: "I1", match_date: "2026-12-22", market: "1X2", selection: "HOME", odds: 2.10, model_prob: 0.52, ev: 0.09 },
    { match_id: 3, match: "Napoli - Parma", league: "I1", match_date: "2026-12-22", market: "TOTALS", selection: "OVER_1.5", odds: 1.25, model_prob: 0.84, ev: 0.05 },
  ],
  match_alternatives: {
    "1": [
      { match_id: 1, match: "Inter - Torino", league: "I1", match_date: "2026-12-22", market: "1X2", selection: "HOME", odds: 1.85, model_prob: 0.60, ev: 0.11 },
      { match_id: 1, match: "Inter - Torino", league: "I1", match_date: "2026-12-22", market: "DOUBLE_CHANCE", selection: "1X", odds: 1.32, model_prob: 0.80, ev: 0.056 },
    ],
  },
  profile_singles: {},
  singles: [],
};
const allCtx = getBuilderPoolContext();
state.maxOddsCap = 1.40;
const capCtx = getBuilderPoolContext();
state.targetLegs = 1;
applyBuilderDefaultSelection();
const selAfterCap = state.selectedLegs.map(l => ({ id: l.match_id, odds: l.odds }));
console.log(JSON.stringify({
  maxPoolOdds: allCtx.maxPoolOdds,
  allCount: allCtx.items.length,
  capItems: capCtx.items.map(i => ({ id: i.match_id, mkt: i.market, sel: i.selection, odds: i.odds })),
  selAfterCap,
}));
"""
        )
        proc = subprocess.run(["node", "-e", node_script], capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        res = json.loads(proc.stdout.strip())
        self.assertEqual(res["maxPoolOdds"], 2.2)
        self.assertEqual(res["allCount"], 3)
        cap_ids = {i["id"]: i for i in res["capItems"]}
        self.assertIn(1, cap_ids)
        self.assertEqual(cap_ids[1]["odds"], 1.32)
        self.assertIn(3, cap_ids)
        self.assertNotIn(2, cap_ids)
        self.assertEqual(len(res["selAfterCap"]), 1)

    def test_leagues_explorer_tabs_three_tiers_and_weekend_window(self) -> None:
        index_html = (APP_DIR / "index.html").read_text(encoding="utf-8")
        styles_css = (APP_DIR / "styles.css").read_text(encoding="utf-8")
        app_js = (APP_DIR / "app.js").read_text(encoding="utf-8")

        self.assertIn('id="view-leagues"', index_html)
        self.assertIn('id="leagueTabsBar"', index_html)
        self.assertIn('id="leaguesList"', index_html)
        self.assertIn('data-tab="leagues"', index_html)
        self.assertIn("Top Picks", index_html)
        self.assertIn("Campionati", index_html)
        self.assertIn('data-days="weekend"', index_html)
        self.assertIn('data-ldays="weekend"', index_html)
        self.assertIn("grid-template-columns: repeat(5, 1fr);", styles_css)
        self.assertIn(".league-tab-btn", styles_css)

        fn_start = app_js.index("function getLegKey(")
        fn_end = app_js.index("function getUnifiedMatchMarkets(")
        key_fn = app_js[fn_start:fn_end]

        res_start = app_js.index("function resolveMatchExplorerEntry(")
        res_end = app_js.index("function renderLeagues(")
        res_fn = app_js[res_start:res_end]

        date_start = app_js.index("function getRomeDateStr(")
        date_end = app_js.index("function matchesLeagueGroup(")
        date_fns = app_js[date_start:date_end]

        node_script = (
            "const state = { pool: null };\n"
            + date_fns
            + "\n"
            + key_fn
            + "\n"
            + res_fn
            + r"""
const pool = {
  ranked_candidates: [
    { match_id: 10, league: "I1", match_date: "2026-12-26", match: "Inter - Como", market: "1X2", selection: "HOME", odds: 1.50, min_odds: 1.35, model_prob: 0.72, ev: 0.08 },
  ],
  singles: [],
  match_alternatives: {},
  profile_singles: {},
};
const mTop = { match_id: 10, league: "I1", match_date: "2026-12-26", match: "Inter - Como", prob_1: 72, prob_x: 18, prob_2: 10, prob_over25: 60 };
const mReal = {
  match_id: 20, league: "I1", match_date: "2026-12-26", match: "Roma - Parma", prob_1: 58, prob_x: 24, prob_2: 18, prob_over25: 55,
  best_model_pick: { match_id: 20, league: "I1", match_date: "2026-12-26", match: "Roma - Parma", market: "1X2", selection: "HOME", odds: 1.65, min_odds: 1.78, model_prob: 0.58, ev: -0.043, has_real_odds: true },
};
const mFair = { match_id: 30, league: "E0", match_date: "2026-12-26", match: "Arsenal - Wolves", prob_1: 70, prob_x: 18, prob_2: 12, prob_over25: 62 };

const eTop = resolveMatchExplorerEntry(mTop, pool);
const eReal = resolveMatchExplorerEntry(mReal, pool);
const eFair = resolveMatchExplorerEntry(mFair, pool);

const today = getRomeDateStr(0);
const weekendOk = matchesDateWindow({ match_date: today, kickoff_time: "" }, "weekend");
console.log(JSON.stringify({
  top: { tier: eTop.tier, hasReal: eTop.hasRealOdds, odds: eTop.bestPick.odds },
  real: { tier: eReal.tier, hasReal: eReal.hasRealOdds, odds: eReal.bestPick.odds, ev: eReal.bestPick.ev },
  fair: { tier: eFair.tier, hasReal: eFair.hasRealOdds, odds: eFair.bestPick.odds, ev: eFair.bestPick.ev, fairOdds: eFair.bestPick.fair_odds },
  weekendBool: typeof weekendOk === "boolean",
}));
"""
        )
        proc = subprocess.run(["node", "-e", node_script], capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        res = json.loads(proc.stdout.strip())
        self.assertEqual(res["top"]["tier"], "top_pick")
        self.assertTrue(res["top"]["hasReal"])
        self.assertEqual(res["real"]["tier"], "model_real")
        self.assertTrue(res["real"]["hasReal"])
        self.assertEqual(res["real"]["odds"], 1.65)
        self.assertEqual(res["fair"]["tier"], "fair_only")
        self.assertFalse(res["fair"]["hasReal"])
        self.assertIsNone(res["fair"]["odds"])
        self.assertIsNone(res["fair"]["ev"])
        self.assertGreater(res["fair"]["fairOdds"], 1.0)
        self.assertTrue(res["weekendBool"])


if __name__ == "__main__":
    unittest.main()
