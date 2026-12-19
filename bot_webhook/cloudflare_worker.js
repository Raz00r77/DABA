/**
 * Zero-cost Serverless Telegram Group & Private Bot Webhook (Cloudflare Workers).
 *
 * - Security: Verifies `X-Telegram-Bot-Api-Secret-Token`, enforces `ALLOWED_CHAT_IDS` for groups,
 *   and escapes all dynamic strings with `escapeHtml()`.
 * - ZERO external sports/odds/AI API calls on user queries (reads GitHub Pages JSON).
 * - Direct stake sizing in EUR (1€, 2€, 5€, 10€ quick buttons or custom `/schedina 5 smart`).
 * - Persists user default stake in Neon PostgreSQL `users` table via Neon HTTP SQL API.
 */

const DISCLAIMER =
  "\n\n⚠️ <i>Analisi statistiche (+18). Nessuna garanzia di vincita. Gioca responsabilmente.</i>";

const DEFAULT_MINI_APP_URL = "https://kronos-runner.pages.dev/";
const DEFAULT_BOT_USERNAME = "deepanalysisbetting_bot";

function getMiniAppButton(isPrivate, env, label = "⚡ Apri Terminale RUNNER-01") {
  const appUrl = env.MINI_APP_URL || DEFAULT_MINI_APP_URL;
  if (isPrivate) {
    return { text: label, web_app: { url: appUrl } };
  }
  const directUrl = String(env.MINIAPP_DIRECT_URL || "").trim();
  if (directUrl) {
    return { text: label, url: directUrl };
  }
  const botUser = env.BOT_USERNAME || DEFAULT_BOT_USERNAME;
  return { text: label, url: `https://t.me/${botUser}?start=app` };
}

function isCleanGroupMode(env) {
  return String(env?.CLEAN_GROUP_MODE ?? "true").trim().toLowerCase() !== "false";
}

function getMiniAppStartLink(env, startParam = "") {
  const base =
    String(env?.MINIAPP_DIRECT_URL || "").trim() ||
    `https://t.me/${env?.BOT_USERNAME || DEFAULT_BOT_USERNAME}/app`;
  const sp = String(startParam || "").trim();
  if (!sp) return base;
  const sep = base.includes("?") ? "&" : "?";
  return `${base}${sep}startapp=${encodeURIComponent(sp)}`;
}

const CLEAN_GROUP_CMDS = new Set([
  "/schedina",
  "/piano",
  "/plan",
  "/mieschedine",
  "/tracker",
  "/bilancio",
  "/setbudget",
]);

function buildCleanGroupRedirect(cmd, env) {
  const botUser = env?.BOT_USERNAME || DEFAULT_BOT_USERNAME;
  const map = {
    "/schedina": {
      title: "🎟 Costruttore Schedine",
      desc: "Per mantenere il gruppo pulito e proteggere le tue puntate, configura la schedina in privato o nella Mini App.",
      startApp: "builder",
      privateStart: "schedina",
    },
    "/piano": {
      title: "🎯 Piano di Allocazione +EV",
      desc: "Per mantenere il gruppo pulito e gestire il tuo budget in privato, genera il piano nella Mini App o col bot.",
      startApp: "piano",
      privateStart: "piano",
    },
    "/plan": {
      title: "🎯 Piano di Allocazione +EV",
      desc: "Per mantenere il gruppo pulito e gestire il tuo budget in privato, genera il piano nella Mini App o col bot.",
      startApp: "piano",
      privateStart: "piano",
    },
    "/mieschedine": {
      title: "📋 Le mie Schedine",
      desc: "Le tue schedine salvate e le tue puntate sono private: consultale in Mini App o in chat privata.",
      startApp: "slips",
      privateStart: "mieschedine",
    },
    "/tracker": {
      title: "📋 Le mie Schedine",
      desc: "Le tue schedine salvate e le tue puntate sono private: consultale in Mini App o in chat privata.",
      startApp: "slips",
      privateStart: "mieschedine",
    },
    "/bilancio": {
      title: "📊 Bilancio Personale",
      desc: "Il tuo bilancio, ROI e storico personale sono visibili solo a te in Mini App o in chat privata.",
      startApp: "kpi",
      privateStart: "bilancio",
    },
    "/setbudget": {
      title: "💼 Puntata Predefinita",
      desc: "Imposta il tuo budget personale in privato o direttamente dalla Mini App.",
      startApp: "builder",
      privateStart: "setbudget",
    },
  };
  const cfg = map[cmd] || map["/schedina"];
  return {
    text:
      `<b>${cfg.title}</b>\n` +
      `<i>${cfg.desc}</i>\n` +
      `📤 Quando hai salvato una schedina, puoi condividerla nel gruppo senza esporre gli importi.`,
    replyMarkup: {
      inline_keyboard: [
        [{ text: "⚡ Apri in Mini App", url: getMiniAppStartLink(env, cfg.startApp) }],
        [{ text: "💬 Configura in Chat Privata", url: `https://t.me/${botUser}?start=${cfg.privateStart}` }],
      ],
    },
  };
}

async function resolveGroupShareChatId(env, userId) {
  const ch = String(env?.TELEGRAM_CHANNEL_ID || "").trim();
  if (ch.startsWith("-")) return ch;
  const fallback = await resolveNotifyChatId(env, userId);
  return fallback && String(fallback).startsWith("-") ? String(fallback) : null;
}

function formatSharedGroupSlipMessage(slip, legs, displayName = "") {
  const prof = escapeHtml(String(slip?.profile_name || slip?.mode || "mix").toUpperCase());
  const odds = Number(slip?.effective_odds || slip?.total_odds || 1);
  const author = escapeHtml(String(displayName || "Membro Syndicate").trim() || "Membro Syndicate");
  const lines = [
    `🎟 <b>SCHEDINA CONDIVISA</b> · ${author}`,
    `🏷 <b>${prof}</b> · ${legs.length} eventi · Quota Totale <b>${odds.toFixed(2)}</b>`,
    "━━━━━━━━━━━━━━━━━━━━",
  ];
  legs.forEach((lg, idx) => {
    const dtStr = formatDateIt(lg.match_date, lg.kickoff_time);
    const dtTag = dtStr ? ` (${escapeHtml(dtStr)})` : "";
    const sel = escapeHtml(shortSelection(lg.market, lg.selection));
    lines.push(
      `${idx + 1}. <b>${escapeHtml(lg.home_team)} - ${escapeHtml(lg.away_team)}</b>${dtTag} → <code>${sel}</code> @ <b>${Number(lg.odds).toFixed(2)}</b>`
    );
  });
  return lines.join("\n") + DISCLAIMER;
}

function constantTimeEqual(a, b) {
  const sa = String(a ?? "");
  const sb = String(b ?? "");
  const maxLen = Math.max(sa.length, sb.length);
  let diff = sa.length ^ sb.length;
  for (let i = 0; i < maxLen; i++) {
    diff |= (sa.charCodeAt(i) || 0) ^ (sb.charCodeAt(i) || 0);
  }
  return diff === 0;
}

function isUserWhitelistedById(userId, env) {
  if (!userId) return false;
  const uid = String(userId).trim();
  const pools = [env.ADMIN_USER_IDS, env.ALLOWED_CHAT_IDS]
    .map((v) => String(v || "").trim())
    .filter(Boolean)
    .join(",");
  if (!pools) return false;
  const ids = pools.split(",").map((s) => s.trim()).filter(Boolean);
  return ids.includes(uid);
}

async function isUserAuthorized(env, userId) {
  const expectedPwd = String(env.BOT_ACCESS_PASSWORD || "").trim();
  if (!expectedPwd) {
    return { authorized: true, reason: "open", passwordRequired: false };
  }
  if (!userId) {
    return { authorized: false, reason: "missing_user", passwordRequired: true };
  }
  if (isUserWhitelistedById(userId, env)) {
    return { authorized: true, reason: "whitelist", passwordRequired: true };
  }
  if (env.KRONOS_AUTH_KV && typeof env.KRONOS_AUTH_KV.get === "function") {
    try {
      const rec = await env.KRONOS_AUTH_KV.get(`auth_user:${userId}`, { type: "json" });
      if (rec && rec.authorized === true) {
        return {
          authorized: true,
          reason: "kv",
          unlocked_at: rec.unlocked_at || null,
          passwordRequired: true,
        };
      }
    } catch {}
  }
  return { authorized: false, reason: "locked", passwordRequired: true };
}

async function authorizeUserInKv(env, userId, source = "bot") {
  if (!userId) return false;
  if (!env.KRONOS_AUTH_KV || typeof env.KRONOS_AUTH_KV.put !== "function") {
    return false;
  }
  const payload = {
    authorized: true,
    unlocked_at: new Date().toISOString(),
    source,
  };
  await env.KRONOS_AUTH_KV.put(`auth_user:${userId}`, JSON.stringify(payload));
  return true;
}

const ACCESS_DENIED_MSG =
  "🔒 <b>ACCESSO NEGATO</b> — Inserisci il codice di sicurezza con <code>/unlock &lt;password&gt;</code> per attivare <b>RUNNER-01</b>.";

function escapeHtml(val) {
  return String(val ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

function isChatAllowed(chat, env) {
  if (!chat) return false;
  if (chat.type === "private") return true;
  const raw = String(env.ALLOWED_CHAT_IDS || "").trim();
  if (!raw) return true;
  const allowed = raw.split(",").map((s) => s.trim()).filter(Boolean);
  return allowed.includes(String(chat.id));
}

function parseStake(raw, fallback = 5) {
  const cleaned = String(raw || "").replace("€", "").replace(",", ".").trim();
  const n = parseFloat(cleaned);
  if (isNaN(n) || n < 0.5) return fallback;
  return Math.min(n, 50000);
}

function humanizeSelection(leg) {
  const m = String(leg.market || "").toUpperCase();
  const s = String(leg.selection || "").toUpperCase();
  const matchStr = String(leg.match || "");
  const [homeRaw, awayRaw] = matchStr.split(" - ");
  const home = escapeHtml((homeRaw || "Casa").trim());
  const away = escapeHtml((awayRaw || "Ospite").trim());

  if (m === "1X2") {
    if (s === "HOME") return `Esito Finale: 1 (Vince ${home})`;
    if (s === "DRAW") return "Esito Finale: X (Pareggio)";
    if (s === "AWAY") return `Esito Finale: 2 (Vince ${away})`;
  }
  if (m === "DOUBLE_CHANCE") {
    if (s === "1X") return `Doppia Chance: 1X (${home} vince o pareggia)`;
    if (s === "X2") return `Doppia Chance: X2 (${away} pareggia o vince)`;
    if (s === "12") return "Doppia Chance: 12 (Vince una delle due, no pareggio)";
  }
  if (m === "TOTALS") {
    if (s === "OVER_1.5") return "Over 1.5 Gol (almeno 2 gol totali)";
    if (s === "UNDER_1.5") return "Under 1.5 Gol (massimo 1 gol totale)";
    if (s === "OVER_2.5") return "Over 2.5 Gol (almeno 3 gol totali)";
    if (s === "UNDER_2.5") return "Under 2.5 Gol (massimo 2 gol totali)";
    if (s === "OVER_3.5") return "Over 3.5 Gol (almeno 4 gol totali)";
    if (s === "UNDER_3.5") return "Under 3.5 Gol (massimo 3 gol totali)";
  }
  if (m === "BTTS") {
    if (s === "YES") return "GOL (segnano entrambe le squadre)";
    if (s === "NO") return "NO GOL (almeno una squadra non segna)";
  }
  if (m === "DNB") {
    if (s === "HOME") return `Draw No Bet: 1 (${home} vince, rimborso se pareggio)`;
    if (s === "AWAY") return `Draw No Bet: 2 (${away} vince, rimborso se pareggio)`;
  }
  if (m === "AH") {
    if (s === "HOME_-0.25") return `Handicap Asiatico: ${home} -0.25`;
    if (s === "AWAY_+0.5") return `Handicap Asiatico: ${away} +0.5`;
  }
  if (m === "MULTIGOL") {
    if (s === "1_3") return "Multigol 1-3 (da 1 a 3 gol totali)";
    if (s === "1_4") return "Multigol 1-4 (da 1 a 4 gol totali)";
    if (s === "1_5") return "Multigol 1-5 (da 1 a 5 gol totali)";
    if (s === "2_3") return "Multigol 2-3 (da 2 a 3 gol totali)";
    if (s === "2_4") return "Multigol 2-4 (da 2 a 4 gol totali)";
    if (s === "2_5") return "Multigol 2-5 (da 2 a 5 gol totali)";
  }
  if (m === "COMBO") {
    if (s === "1X_U3.5") return "Combo: 1X + Under 3.5 Gol";
    if (s === "X2_U3.5") return "Combo: X2 + Under 3.5 Gol";
    if (s === "1X_O1.5") return "Combo: 1X + Over 1.5 Gol";
    if (s === "X2_O1.5") return "Combo: X2 + Over 1.5 Gol";
    if (s === "1_O1.5") return "Combo: 1 + Over 1.5 Gol";
    if (s === "2_O1.5") return "Combo: 2 + Over 1.5 Gol";
  }
  return escapeHtml(`${leg.market} ${leg.selection}`);
}

function getNeonSqlUrl(connStr) {
  if (!connStr) return null;
  try {
    const cleaned = connStr.replace(/^postgresql:\/\//, "https://").replace(/^postgres:\/\//, "https://");
    const u = new URL(cleaned);
    return `https://${u.hostname}/sql`;
  } catch {
    return null;
  }
}

async function neonQuery(env, query, params = []) {
  const url = getNeonSqlUrl(env.DATABASE_URL);
  if (!url) return null;
  try {
    const res = await fetch(url, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "Neon-Connection-String": env.DATABASE_URL,
      },
      body: JSON.stringify({ query, params }),
    });
    if (!res.ok) return null;
    return await res.json();
  } catch {
    return null;
  }
}

async function getUserDefaultStake(env, userId, fallback = 5) {
  if (!userId || !env.DATABASE_URL) return fallback;
  const data = await neonQuery(
    env,
    "SELECT bankroll_eur FROM users WHERE telegram_user_id = $1 LIMIT 1",
    [Number(userId)]
  );
  const val = data?.rows?.[0]?.bankroll_eur;
  return val ? parseStake(val, fallback) : fallback;
}

async function saveUserDefaultStake(env, userId, username, amount) {
  if (!userId || !env.DATABASE_URL) return false;
  const nowIso = new Date().toISOString();
  const data = await neonQuery(
    env,
    `INSERT INTO users (telegram_user_id, username, tier, bankroll_eur, created_at)
     VALUES ($1, $2, 'FREE', $3, $4)
     ON CONFLICT (telegram_user_id) DO UPDATE SET
       username = COALESCE(EXCLUDED.username, users.username),
       bankroll_eur = EXCLUDED.bankroll_eur`,
    [Number(userId), username || null, Number(amount), nowIso]
  );
  return Boolean(data);
}

// ── User Slips Bet Tracker (Neon PostgreSQL · v2.3) ─────────────────────────
let _userSlipsSchemaReady = false;

async function ensureUserSlipsSchema(env) {
  if (_userSlipsSchemaReady || !env.DATABASE_URL) return;
  await neonQuery(
    env,
    `CREATE TABLE IF NOT EXISTS user_slips (
      id SERIAL PRIMARY KEY,
      telegram_user_id TEXT NOT NULL,
      user_display_name TEXT NOT NULL DEFAULT '',
      chat_id TEXT NOT NULL,
      created_at TEXT NOT NULL,
      mode TEXT NOT NULL DEFAULT 'mix',
      profile_name TEXT NOT NULL DEFAULT 'mix',
      stake_eur DOUBLE PRECISION NOT NULL,
      total_odds DOUBLE PRECISION NOT NULL,
      effective_odds DOUBLE PRECISION NOT NULL,
      potential_payout DOUBLE PRECISION NOT NULL,
      pnl_eur DOUBLE PRECISION NOT NULL DEFAULT 0.0,
      status TEXT NOT NULL DEFAULT 'OPEN',
      settled_at TEXT,
      notified_at TEXT
    )`
  );
  await neonQuery(
    env,
    `CREATE TABLE IF NOT EXISTS user_slip_legs (
      id SERIAL PRIMARY KEY,
      slip_id INTEGER NOT NULL REFERENCES user_slips(id) ON DELETE CASCADE,
      match_id INTEGER,
      league_code TEXT NOT NULL DEFAULT '',
      match_date TEXT NOT NULL DEFAULT '',
      home_team TEXT NOT NULL,
      away_team TEXT NOT NULL,
      market TEXT NOT NULL,
      selection TEXT NOT NULL,
      odds DOUBLE PRECISION NOT NULL,
      kickoff_time TEXT NOT NULL DEFAULT '',
      status TEXT NOT NULL DEFAULT 'PENDING',
      result_score TEXT
    )`
  );
  await neonQuery(
    env,
    `ALTER TABLE user_slip_legs ADD COLUMN IF NOT EXISTS kickoff_time TEXT NOT NULL DEFAULT ''`
  );
  _userSlipsSchemaReady = true;
}

function parseLegTeams(leg) {
  if (leg.home_team && leg.away_team) {
    return { home: String(leg.home_team), away: String(leg.away_team) };
  }
  const raw = String(leg.match || "");
  if (raw.includes(" - ")) {
    const [h, ...rest] = raw.split(" - ");
    return { home: h.trim(), away: rest.join(" - ").trim() };
  }
  if (raw.includes(" vs ")) {
    const [h, ...rest] = raw.split(" vs ");
    return { home: h.trim(), away: rest.join(" vs ").trim() };
  }
  return { home: raw.trim(), away: "" };
}

async function saveUserSlip(env, { userId, displayName, chatId, mode, profileName, stakeEur, legs }) {
  if (!userId || !env.DATABASE_URL || !Array.isArray(legs) || !legs.length) return null;
  await ensureUserSlipsSchema(env);
  let totalOdds = 1.0;
  for (const lg of legs) {
    totalOdds *= Math.max(1.01, Number(lg.odds) || 1.01);
  }
  totalOdds = Number(totalOdds.toFixed(2));
  const stake = Number(Math.max(0.5, Number(stakeEur) || 5).toFixed(2));
  const payout = Number((stake * totalOdds).toFixed(2));
  const nowIso = new Date().toISOString();

  const ins = await neonQuery(
    env,
    `INSERT INTO user_slips (
      telegram_user_id, user_display_name, chat_id, created_at,
      mode, profile_name, stake_eur, total_odds, effective_odds,
      potential_payout, pnl_eur, status
    ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, 0.0, 'OPEN')
    RETURNING id`,
    [
      String(userId),
      String(displayName || "Utente"),
      String(chatId),
      nowIso,
      String(mode || "mix"),
      String(profileName || mode || "mix"),
      stake,
      totalOdds,
      totalOdds,
      payout,
    ]
  );
  const slipId = Number(ins?.rows?.[0]?.id || 0);
  if (!slipId) return null;

  const placeholders = [];
  const params = [];
  let idx = 1;
  for (const lg of legs) {
    const { home, away } = parseLegTeams(lg);
    placeholders.push(
      `($${idx}, $${idx + 1}, $${idx + 2}, $${idx + 3}, $${idx + 4}, $${idx + 5}, $${idx + 6}, $${idx + 7}, $${idx + 8}, $${idx + 9}, 'PENDING')`
    );
    params.push(
      slipId,
      lg.match_id != null ? Number(lg.match_id) : null,
      String(lg.league || lg.league_code || ""),
      String(lg.match_date || "").slice(0, 10),
      home,
      away,
      String(lg.market || ""),
      String(lg.selection || ""),
      Number((Number(lg.odds) || 1.01).toFixed(3)),
      String(lg.kickoff_time || "")
    );
    idx += 10;
  }
  await neonQuery(
    env,
    `INSERT INTO user_slip_legs (
      slip_id, match_id, league_code, match_date,
      home_team, away_team, market, selection, odds, kickoff_time, status
    ) VALUES ${placeholders.join(", ")}`,
    params
  );
  return { id: slipId, totalOdds, payout, stake, legsCount: legs.length };
}

async function getUserSlipsKpi(env, userId) {
  const empty = {
    openCount: 0,
    wonCount: 0,
    lostCount: 0,
    voidCount: 0,
    settledCount: 0,
    winRate: 0,
    openExposure: 0,
    settledStaked: 0,
    totalStaked: 0,
    netPnl: 0,
    roiPct: 0,
    byProfile: [],
  };
  if (!userId || !env.DATABASE_URL) return empty;
  await ensureUserSlipsSchema(env);
  const agg = await neonQuery(
    env,
    `SELECT status,
            COUNT(*)::int AS cnt,
            COALESCE(SUM(stake_eur), 0)::float AS staked,
            COALESCE(SUM(pnl_eur), 0)::float AS pnl
     FROM user_slips
     WHERE telegram_user_id = $1
     GROUP BY status`,
    [String(userId)]
  );
  const kpi = { ...empty, byProfile: [] };
  for (const r of agg?.rows || []) {
    const st = String(r.status || "").toUpperCase();
    const cnt = Number(r.cnt || 0);
    const staked = Number(r.staked || 0);
    const pnl = Number(r.pnl || 0);
    kpi.totalStaked += staked;
    if (st === "OPEN") {
      kpi.openCount += cnt;
      kpi.openExposure += staked;
    } else if (st === "WON") {
      kpi.wonCount += cnt;
      kpi.settledStaked += staked;
      kpi.netPnl += pnl;
    } else if (st === "LOST") {
      kpi.lostCount += cnt;
      kpi.settledStaked += staked;
      kpi.netPnl += pnl;
    } else if (st === "VOID") {
      kpi.voidCount += cnt;
    }
  }
  kpi.settledCount = kpi.wonCount + kpi.lostCount + kpi.voidCount;
  const decided = kpi.wonCount + kpi.lostCount;
  kpi.winRate = decided > 0 ? (kpi.wonCount / decided) * 100 : 0;
  kpi.roiPct = kpi.settledStaked > 0 ? (kpi.netPnl / kpi.settledStaked) * 100 : 0;

  const profRes = await neonQuery(
    env,
    `SELECT profile_name,
            COUNT(*)::int AS total,
            SUM(CASE WHEN status = 'OPEN' THEN 1 ELSE 0 END)::int AS open_cnt,
            SUM(CASE WHEN status = 'WON' THEN 1 ELSE 0 END)::int AS won_cnt,
            SUM(CASE WHEN status = 'LOST' THEN 1 ELSE 0 END)::int AS lost_cnt,
            COALESCE(SUM(CASE WHEN status IN ('WON','LOST') THEN stake_eur ELSE 0 END), 0)::float AS settled_staked,
            COALESCE(SUM(CASE WHEN status IN ('WON','LOST') THEN pnl_eur ELSE 0 END), 0)::float AS net_pnl
     FROM user_slips
     WHERE telegram_user_id = $1
     GROUP BY profile_name
     ORDER BY total DESC`,
    [String(userId)]
  );
  kpi.byProfile = (profRes?.rows || []).map((r) => {
    const won = Number(r.won_cnt || 0);
    const lost = Number(r.lost_cnt || 0);
    const staked = Number(r.settled_staked || 0);
    const pnl = Number(r.net_pnl || 0);
    return {
      profile: String(r.profile_name || "mix").toUpperCase(),
      total: Number(r.total || 0),
      open: Number(r.open_cnt || 0),
      won,
      lost,
      winRate: won + lost > 0 ? (won / (won + lost)) * 100 : 0,
      pnl,
      roi: staked > 0 ? (pnl / staked) * 100 : 0,
    };
  });
  return kpi;
}

async function listUserSlipsPage(env, userId, tab = "open", page = 0, pageSize = 5) {
  if (!userId || !env.DATABASE_URL) return { items: [], total: 0, page: 0, totalPages: 1 };
  await ensureUserSlipsSchema(env);
  const whereStatus = tab === "closed" ? "status IN ('WON', 'LOST', 'VOID')" : "status = 'OPEN'";
  const cntRes = await neonQuery(
    env,
    `SELECT COUNT(*)::int AS cnt FROM user_slips WHERE telegram_user_id = $1 AND ${whereStatus}`,
    [String(userId)]
  );
  const total = Number(cntRes?.rows?.[0]?.cnt || 0);
  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  const safePage = Math.max(0, Math.min(Number(page) || 0, totalPages - 1));
  const offset = safePage * pageSize;

  const listRes = await neonQuery(
    env,
    `SELECT s.*,
            (SELECT COUNT(*)::int FROM user_slip_legs l WHERE l.slip_id = s.id) AS legs_total,
            (SELECT COUNT(*)::int FROM user_slip_legs l WHERE l.slip_id = s.id AND l.status = 'WON') AS legs_won,
            (SELECT COUNT(*)::int FROM user_slip_legs l WHERE l.slip_id = s.id AND l.status = 'LOST') AS legs_lost
     FROM user_slips s
     WHERE s.telegram_user_id = $1 AND ${whereStatus}
     ORDER BY s.id DESC
     LIMIT $2 OFFSET $3`,
    [String(userId), pageSize, offset]
  );
  return { items: listRes?.rows || [], total, page: safePage, totalPages };
}

async function getUserSlipDetail(env, userId, slipId) {
  if (!userId || !env.DATABASE_URL || !slipId) return null;
  await ensureUserSlipsSchema(env);
  const sRes = await neonQuery(
    env,
    `SELECT * FROM user_slips WHERE id = $1 AND telegram_user_id = $2 LIMIT 1`,
    [Number(slipId), String(userId)]
  );
  const slip = sRes?.rows?.[0];
  if (!slip) return null;
  const lRes = await neonQuery(
    env,
    `SELECT * FROM user_slip_legs WHERE slip_id = $1 ORDER BY id ASC`,
    [Number(slipId)]
  );
  return { slip, legs: lRes?.rows || [] };
}

async function deleteUserSlip(env, userId, slipId) {
  if (!userId || !env.DATABASE_URL || !slipId) return { ok: false, reason: "DB non configurato" };
  const detail = await getUserSlipDetail(env, userId, slipId);
  if (!detail) return { ok: false, reason: "Schedina non trovata." };
  if (String(detail.slip.status).toUpperCase() !== "OPEN") {
    return { ok: false, reason: "Puoi eliminare solo schedine ancora APERTE." };
  }
  const hasSettledLeg = detail.legs.some((lg) => String(lg.status).toUpperCase() !== "PENDING");
  if (hasSettledLeg) {
    return { ok: false, reason: "Uno o più eventi sono già conclusi: non eliminabile." };
  }
  await neonQuery(
    env,
    `DELETE FROM user_slips WHERE id = $1 AND telegram_user_id = $2`,
    [Number(slipId), String(userId)]
  );
  return { ok: true };
}

function formatKpiHeader(kpi) {
  const pnlSign = kpi.netPnl >= 0 ? "+" : "";
  const roiSign = kpi.roiPct >= 0 ? "+" : "";
  const pnlIcon = kpi.netPnl > 0 ? "📈" : kpi.netPnl < 0 ? "📉" : "➖";
  return (
    `📊 <b>KPI PERSONALI</b>\n` +
    `• 🟢 Aperte: <b>${kpi.openCount}</b> (Esposizione: <b>${kpi.openExposure.toFixed(2)} €</b>)\n` +
    `• 🏁 Chiuse: <b>${kpi.wonCount} ✅</b> · <b>${kpi.lostCount} ❌</b>` +
    (kpi.voidCount > 0 ? ` · ${kpi.voidCount} ⚪` : "") +
    ` | Win Rate: <b>${kpi.winRate.toFixed(1)}%</b>\n` +
    `• ${pnlIcon} Netto: <b>${pnlSign}${kpi.netPnl.toFixed(2)} €</b> | ROI: <b>${roiSign}${kpi.roiPct.toFixed(1)}%</b> | Puntato: <b>${kpi.totalStaked.toFixed(2)} €</b>`
  );
}

function formatMySlipsView(kpi, pageData, tab = "open") {
  const isClosed = tab === "closed";
  const title = isClosed ? "🏁 <b>LE MIE SCHEDINE — CHIUSE</b>" : "📋 <b>LE MIE SCHEDINE — APERTE</b>";
  const lines = [title, "", formatKpiHeader(kpi), "━━━━━━━━━━━━━━━━━━━━"];

  if (!pageData.items.length) {
    lines.push(
      isClosed
        ? "<i>Nessuna schedina chiusa finora. Appena gli eventi terminano, ti avviserò qui nel gruppo!</i>"
        : "<i>Nessuna schedina aperta al momento.\nGenera una giocata con <code>/schedina</code> e premi <b>📌 Salva / Segui questa schedina</b>!</i>"
    );
  } else {
    for (const s of pageData.items) {
      const st = String(s.status || "OPEN").toUpperCase();
      const ic = st === "WON" ? "✅" : st === "LOST" ? "❌" : st === "VOID" ? "⚪" : "🟢";
      const prof = escapeHtml(String(s.profile_name || s.mode || "mix").toUpperCase());
      const stake = Number(s.stake_eur || 0).toFixed(2);
      const odds = Number(s.effective_odds || s.total_odds || 1).toFixed(2);
      const pot = Number(s.potential_payout || 0).toFixed(2);
      const pnl = Number(s.pnl_eur || 0);
      const dt = String(s.created_at || "").slice(5, 10);
      const prog = `${Number(s.legs_won || 0)}/${Number(s.legs_total || 0)} presi`;
      if (st === "OPEN") {
        lines.push(`${ic} <b>#${s.id}</b> [${dt}] · <b>${prof}</b> · ${stake}€ @ <b>${odds}</b> → Pot. <b>${pot}€</b> (<i>${prog}</i>)`);
      } else {
        const pnlStr = `${pnl >= 0 ? "+" : ""}${pnl.toFixed(2)}€`;
        lines.push(`${ic} <b>#${s.id}</b> [${dt}] · <b>${prof}</b> · ${stake}€ @ ${odds} → <b>${pnlStr}</b> (<i>${prog}</i>)`);
      }
    }
    if (pageData.totalPages > 1) {
      lines.push(`\n<i>Pagina ${pageData.page + 1} di ${pageData.totalPages} (${pageData.total} schedine)</i>`);
    }
  }

  const rows = [];
  if (pageData.items.length) {
    lines.push("\n👇 <i>Tocca una schedina per vedere gli eventi in sintesi:</i>");
    const viewBtns = pageData.items.map((s) => ({
      text: `📋 #${s.id} (${Number(s.legs_total || 0)} ev.)`,
      callback_data: `ms:view:${s.id}:${tab}:${pageData.page}`,
    }));
    for (let i = 0; i < viewBtns.length; i += 3) {
      rows.push(viewBtns.slice(i, i + 3));
    }
  }
  if (pageData.totalPages > 1) {
    const navRow = [];
    if (pageData.page > 0) {
      navRow.push({ text: "⬅️ Prec", callback_data: `ms:${tab}:${pageData.page - 1}` });
    }
    navRow.push({ text: `Pag ${pageData.page + 1}/${pageData.totalPages}`, callback_data: `ms:${tab}:${pageData.page}` });
    if (pageData.page < pageData.totalPages - 1) {
      navRow.push({ text: "Succ ➡️", callback_data: `ms:${tab}:${pageData.page + 1}` });
    }
    rows.push(navRow);
  }
  rows.push([
    { text: tab === "open" ? `✓ 🟢 Aperte (${kpi.openCount})` : `🟢 Aperte (${kpi.openCount})`, callback_data: "ms:open:0" },
    { text: tab === "closed" ? `✓ 🏁 Chiuse (${kpi.settledCount})` : `🏁 Chiuse (${kpi.settledCount})`, callback_data: "ms:closed:0" },
    { text: "📊 Bilancio", callback_data: "ms:kpi" },
  ]);
  return { text: lines.join("\n"), replyMarkup: { inline_keyboard: rows } };
}

function formatMySlipsCarouselView(kpi, slip, legs, pageData, tab = "open", miniBtn = null) {
  const isClosed = tab === "closed";
  const pnlSign = kpi.netPnl >= 0 ? "+" : "";
  const roiSign = kpi.roiPct >= 0 ? "+" : "";
  const kpiHeader =
    `📊 <b>Aperte:</b> ${kpi.openCount} (<b>${kpi.openExposure.toFixed(2)}€</b>) · ` +
    `<b>Chiuse:</b> ${kpi.wonCount}✅/${kpi.lostCount}❌ (WR <b>${kpi.winRate.toFixed(0)}%</b>)\n` +
    `💰 <b>Netto:</b> ${pnlSign}${kpi.netPnl.toFixed(2)}€ · <b>ROI:</b> ${roiSign}${kpi.roiPct.toFixed(1)}% · <b>Puntato:</b> ${kpi.totalStaked.toFixed(2)}€`;

  if (!slip) {
    const emptyMsg = isClosed
      ? "<i>Nessuna schedina chiusa finora. Appena gli eventi terminano, ti avviserò qui nel gruppo!</i>"
      : "<i>Nessuna schedina aperta al momento.\nGenera una giocata con <code>/schedina</code> e premi <b>📌 Salva / Segui questa schedina</b>!</i>";
    const title = isClosed ? "🏁 <b>LE MIE SCHEDINE — CHIUSE</b>" : "📋 <b>LE MIE SCHEDINE — APERTE</b>";
    const emptyRows = [
      [
        { text: tab === "open" ? `✓ 🟢 Aperte (${kpi.openCount})` : `🟢 Aperte (${kpi.openCount})`, callback_data: "ms:open:0" },
        { text: tab === "closed" ? `✓ 🏁 Chiuse (${kpi.settledCount})` : `🏁 Chiuse (${kpi.settledCount})`, callback_data: "ms:closed:0" },
        { text: "📊 Bilancio", callback_data: "ms:kpi" },
      ],
    ];
    if (miniBtn) emptyRows.push([miniBtn]);
    return {
      text: `${title}\n${kpiHeader}\n━━━━━━━━━━━━━━━━━━━━\n${emptyMsg}`,
      replyMarkup: { inline_keyboard: emptyRows },
    };
  }

  const st = String(slip.status || "OPEN").toUpperCase();
  const stLabel = st === "WON" ? "✅ VINTA" : st === "LOST" ? "❌ PERSA" : st === "VOID" ? "⚪ RIMBORSATA" : "🟢 APERTA";
  const prof = escapeHtml(String(slip.profile_name || slip.mode || "mix").toUpperCase());
  const stake = Number(slip.stake_eur || 0);
  const odds = Number(slip.effective_odds || slip.total_odds || 1);
  const pot = Number(slip.potential_payout || 0);
  const pnl = Number(slip.pnl_eur || 0);

  const nowMs = Date.now();
  const states = (legs || []).map((lg) => getLegVisualState(lg, nowMs));
  const wonCnt = (legs || []).filter((lg) => String(lg.status || "").toUpperCase() === "WON").length;
  const liveCnt = states.filter((s) => s.live).length;
  const awaitCnt = states.filter((s) => s.awaiting).length;
  const progressTag =
    ` · 📊 <b>${wonCnt}/${(legs || []).length}</b>` +
    (liveCnt > 0 ? ` · 🔴 <b>${liveCnt} LIVE</b>` : "") +
    (awaitCnt > 0 ? ` · 🕒 <b>${awaitCnt} in attesa</b>` : "");

  const summaryLine = st === "OPEN"
    ? `💵 <b>${stake.toFixed(2)}€</b> @ <b>${odds.toFixed(2)}</b> → 🏆 Pot. <b>${pot.toFixed(2)}€</b>${progressTag}`
    : `💵 <b>${stake.toFixed(2)}€</b> @ <b>${odds.toFixed(2)}</b> → 💰 Netto: <b>${pnl >= 0 ? "+" : ""}${pnl.toFixed(2)}€</b>${progressTag}`;

  const lines = [
    kpiHeader,
    "━━━━━━━━━━━━━━━━━━━━",
    `🎟 <b>#${slip.id}</b> · ${stLabel} · <b>${prof}</b> · <i>(${pageData.page + 1}/${pageData.total})</i>`,
    summaryLine,
    "━━━━━━━━━━━━━━━━━━━━",
  ];

  (legs || []).forEach((lg, idx) => {
    const vs = states[idx];
    const scoreStr = lg.result_score
      ? ` (<b>${escapeHtml(String(lg.result_score))}</b>)`
      : vs.live
      ? " <i>(LIVE)</i>"
      : vs.awaiting
      ? " <i>(finita)</i>"
      : "";
    const dtStr = formatDateIt(lg.match_date, lg.kickoff_time);
    const dtTag = dtStr ? ` · <i>${escapeHtml(dtStr)}</i>` : "";
    const sel = escapeHtml(shortSelection(lg.market, lg.selection));
    lines.push(
      `${idx + 1}. <b>${escapeHtml(lg.home_team)} - ${escapeHtml(lg.away_team)}</b>${scoreStr}${dtTag} · <code>${sel}</code> @ <b>${Number(lg.odds).toFixed(2)}</b> ${vs.bar}`
    );
  });

  const rows = [];
  if (pageData.total > 1) {
    const prevIdx = (pageData.page - 1 + pageData.total) % pageData.total;
    const nextIdx = (pageData.page + 1) % pageData.total;
    rows.push([
      { text: "⬅️ Prec", callback_data: `ms:${tab}:${prevIdx}` },
      { text: `${pageData.page + 1} / ${pageData.total} · #${slip.id}`, callback_data: `ms:${tab}:${pageData.page}` },
      { text: "Succ ➡️", callback_data: `ms:${tab}:${nextIdx}` },
    ]);
  }
  const canDelete = st === "OPEN" && (legs || []).every((lg) => String(lg.status || "PENDING").toUpperCase() === "PENDING");
  const actRow = [{ text: "🔄 Aggiorna", callback_data: `ms:${tab}:${pageData.page}` }];
  if (canDelete) {
    actRow.push({ text: "🗑 Elimina", callback_data: `ms:del:${slip.id}:${tab}:${pageData.page}` });
  }
  rows.push(actRow);
  rows.push([
    { text: tab === "open" ? `✓ 🟢 Aperte (${kpi.openCount})` : `🟢 Aperte (${kpi.openCount})`, callback_data: "ms:open:0" },
    { text: tab === "closed" ? `✓ 🏁 Chiuse (${kpi.settledCount})` : `🏁 Chiuse (${kpi.settledCount})`, callback_data: "ms:closed:0" },
    { text: "📊 Bilancio", callback_data: "ms:kpi" },
  ]);
  if (miniBtn) rows.push([miniBtn]);
  return { text: lines.join("\n"), replyMarkup: { inline_keyboard: rows } };
}

async function loadMySlipsCarousel(env, userId, tab = "open", index = 0, miniBtn = null) {
  const [kpi, pageData] = await Promise.all([
    getUserSlipsKpi(env, userId),
    listUserSlipsPage(env, userId, tab, index, 1),
  ]);
  const slip = pageData.items[0] || null;
  let legs = [];
  if (slip) {
    const lRes = await neonQuery(
      env,
      `SELECT * FROM user_slip_legs WHERE slip_id = $1 ORDER BY id ASC`,
      [Number(slip.id)]
    );
    legs = lRes?.rows || [];
  }
  return formatMySlipsCarouselView(kpi, slip, legs, pageData, tab, miniBtn);
}

function shortSelection(market, selection) {
  const m = String(market || "").toUpperCase();
  const s = String(selection || "").toUpperCase();
  if (m === "1X2") return s === "HOME" ? "1" : s === "DRAW" ? "X" : s === "AWAY" ? "2" : s;
  if (m === "DOUBLE_CHANCE") return s;
  if (m === "DNB") return s === "HOME" ? "DNB 1" : s === "AWAY" ? "DNB 2" : `DNB ${s}`;
  if (m === "TOTALS") return s.replace("_", " ").replace("OVER", "Over").replace("UNDER", "Under");
  if (m === "BTTS") return s === "YES" ? "GG" : "NG";
  if (m === "MULTIGOL") return `MG ${s.replace("_", "-")}`;
  if (m === "COMBO") return s.replace("_", "+").replace("U", "Un").replace("O", "Ov");
  return `${m} ${s}`.trim();
}

function getLegVisualState(lg, nowMs = Date.now()) {
  const st = String(lg.status || "PENDING").toUpperCase();
  if (st === "WON") return { icon: "✅", bar: "🟩", live: false, awaiting: false };
  if (st === "LOST") return { icon: "❌", bar: "🟥", live: false, awaiting: false };
  if (st === "VOID") return { icon: "⚪", bar: "⬜", live: false, awaiting: false };
  const ko = String(lg.kickoff_time || "").trim();
  if (ko) {
    const koIso = /[zZ]|[+-]\d\d:?\d\d$/.test(ko) ? ko : `${ko}Z`;
    const koMs = Date.parse(koIso);
    if (!Number.isNaN(koMs)) {
      if (nowMs >= koMs && nowMs <= koMs + 135 * 60 * 1000) {
        return { icon: "🔴", bar: "🟧", live: true, awaiting: false };
      }
      if (nowMs > koMs + 135 * 60 * 1000) {
        return { icon: "🕒", bar: "🟨", live: false, awaiting: true };
      }
    }
  }
  return { icon: "⏳", bar: "⬜", live: false, awaiting: false };
}

function formatMySlipDetailView(slip, legs, backTab = "open", backPage = 0) {
  const st = String(slip.status || "OPEN").toUpperCase();
  const stLabel = st === "WON" ? "✅ VINTA" : st === "LOST" ? "❌ PERSA" : st === "VOID" ? "⚪ RIMBORSATA" : "🟢 APERTA";
  const prof = escapeHtml(String(slip.profile_name || slip.mode || "mix").toUpperCase());
  const stake = Number(slip.stake_eur || 0);
  const odds = Number(slip.effective_odds || slip.total_odds || 1);
  const pot = Number(slip.potential_payout || 0);
  const pnl = Number(slip.pnl_eur || 0);

  const nowMs = Date.now();
  const states = legs.map((lg) => getLegVisualState(lg, nowMs));
  const wonCnt = legs.filter((lg) => String(lg.status || "").toUpperCase() === "WON").length;
  const liveCnt = states.filter((s) => s.live).length;
  const awaitCnt = states.filter((s) => s.awaiting).length;
  const progressTag =
    ` · 📊 <b>${wonCnt}/${legs.length}</b>` +
    (liveCnt > 0 ? ` · 🔴 <b>${liveCnt} LIVE</b>` : "") +
    (awaitCnt > 0 ? ` · 🕒 <b>${awaitCnt} in attesa</b>` : "");

  const summaryLine = st === "OPEN"
    ? `💵 <b>${stake.toFixed(2)}€</b> @ <b>${odds.toFixed(2)}</b> → 🏆 Pot. <b>${pot.toFixed(2)}€</b>${progressTag}`
    : `💵 <b>${stake.toFixed(2)}€</b> @ <b>${odds.toFixed(2)}</b> → 💰 Netto: <b>${pnl >= 0 ? "+" : ""}${pnl.toFixed(2)}€</b>${progressTag}`;

  const lines = [
    `🎟 <b>#${slip.id}</b> · ${stLabel} · <b>${prof}</b>`,
    summaryLine,
    "━━━━━━━━━━━━━━━━━━━━",
  ];

  legs.forEach((lg, idx) => {
    const vs = states[idx];
    const scoreStr = lg.result_score
      ? ` (<b>${escapeHtml(String(lg.result_score))}</b>)`
      : vs.live
      ? " <i>(LIVE)</i>"
      : vs.awaiting
      ? " <i>(finita)</i>"
      : "";
    const dtStr = formatDateIt(lg.match_date, lg.kickoff_time);
    const dtTag = dtStr ? ` · <i>${escapeHtml(dtStr)}</i>` : "";
    const sel = escapeHtml(shortSelection(lg.market, lg.selection));
    lines.push(
      `${idx + 1}. <b>${escapeHtml(lg.home_team)} - ${escapeHtml(lg.away_team)}</b>${scoreStr}${dtTag} · <code>${sel}</code> @ <b>${Number(lg.odds).toFixed(2)}</b> ${vs.bar}`
    );
  });

  const canDelete = st === "OPEN" && legs.every((lg) => String(lg.status || "PENDING").toUpperCase() === "PENDING");
  const rows = [];
  const actRow = [{ text: "🔄 Aggiorna", callback_data: `ms:view:${slip.id}:${backTab}:${backPage}` }];
  if (canDelete) {
    actRow.push({ text: "🗑 Elimina", callback_data: `ms:del:${slip.id}:${backTab}:${backPage}` });
  }
  rows.push(actRow);
  if (st === "OPEN") {
    rows.push([{ text: "📤 Condividi nel Gruppo", callback_data: `ms:share:${slip.id}` }]);
  }
  rows.push([{ text: "🔙 Torna alla lista", callback_data: `ms:${backTab}:${backPage}` }]);
  return { text: lines.join("\n"), replyMarkup: { inline_keyboard: rows } };
}

function formatBalanceView(kpi, miniBtn = null) {
  const lines = [
    "💼 <b>BILANCIO &amp; RENDIMENTO PERSONALE</b>",
    "",
    formatKpiHeader(kpi),
    "━━━━━━━━━━━━━━━━━━━━",
  ];
  if (!kpi.byProfile.length) {
    lines.push("<i>Nessuna schedina registrata. Usa <code>/schedina</code> e premi <b>📌 Salva</b> per iniziare a tracciare il tuo rendimento!</i>");
  } else {
    lines.push("🎯 <b>Rendimento per Profilo:</b>");
    for (const p of kpi.byProfile) {
      const sign = p.pnl >= 0 ? "+" : "";
      const roiSign = p.roi >= 0 ? "+" : "";
      lines.push(
        `• <b>${escapeHtml(p.profile)}</b>: ${p.total} tot (${p.won}✅ / ${p.lost}❌ / ${p.open}🟢) · WR <b>${p.winRate.toFixed(0)}%</b> · <b>${sign}${p.pnl.toFixed(2)}€</b> (ROI ${roiSign}${p.roi.toFixed(1)}%)`
      );
    }
  }
  const rows = [
    [
      { text: `🟢 Aperte (${kpi.openCount})`, callback_data: "ms:open:0" },
      { text: `🏁 Chiuse (${kpi.settledCount})`, callback_data: "ms:closed:0" },
      { text: "✓ 📊 Bilancio", callback_data: "ms:kpi" },
    ],
  ];
  if (miniBtn) rows.push([miniBtn]);
  return { text: lines.join("\n"), replyMarkup: { inline_keyboard: rows } };
}

const LEAGUE_LABELS = {
  I1: "Serie A",
  I2: "Serie B",
  E0: "Premier League",
  D1: "Bundesliga",
  SP1: "La Liga",
  F1: "Ligue 1",
  E1: "Championship",
  N1: "Eredivisie",
  P1: "Liga Portugal",
  B1: "Pro League",
  UCL: "Champions League",
  UEL: "Europa League",
};

const LEAGUE_FILTER_GROUPS = {
  ALL: null,
  IT: ["I1", "I2"],
  EU: ["E0", "D1", "SP1", "F1", "E1", "N1", "P1", "B1"],
  CUPS: ["UCL", "UEL"],
};

const MONTHS_IT = ["Gen", "Feb", "Mar", "Apr", "Mag", "Giu", "Lug", "Ago", "Set", "Ott", "Nov", "Dic"];

function humanizeLeague(code) {
  const c = String(code || "").toUpperCase();
  return LEAGUE_LABELS[c] || c;
}

function formatDateIt(isoDate, kickoffTime = "") {
  const raw = String(isoDate || "").slice(0, 10);
  const parts = raw.split("-");
  if (parts.length !== 3) return raw;
  const mIdx = parseInt(parts[1], 10) - 1;
  const day = parseInt(parts[2], 10);
  if (isNaN(day) || mIdx < 0 || mIdx > 11) return raw;
  let dateLabel = `${day} ${MONTHS_IT[mIdx]}`;
  if (kickoffTime && String(kickoffTime).includes("T")) {
    const koRaw = String(kickoffTime).trim();
    const koIso = /[zZ]|[+-]\d\d:?\d\d$/.test(koRaw) ? koRaw : `${koRaw}Z`;
    const ms = Date.parse(koIso);
    if (!isNaN(ms)) {
      const timeStr = new Intl.DateTimeFormat("it-IT", {
        timeZone: "Europe/Rome",
        hour: "2-digit",
        minute: "2-digit",
        hour12: false,
      }).format(new Date(ms));
      dateLabel += ` ${timeStr}`;
    }
  }
  return dateLabel;
}

function isFutureMatch(item, todayRome, daysLimit = 7) {
  const d = String(item?.match_date || "").slice(0, 10);
  const maxDays = [0, 3, 5, 7].includes(Number(daysLimit)) ? Number(daysLimit) : 7;
  const maxDateRome = getRomeFutureDateStr(maxDays);
  if (d && d > maxDateRome) {
    return false;
  }
  const ko = item?.kickoff_time;
  if (ko && String(ko).includes("T")) {
    const koMs = Date.parse(String(ko));
    if (!isNaN(koMs)) {
      const minKickoffMs = Date.now() + 60 * 60 * 1000;
      return koMs >= minKickoffMs;
    }
  }
  if (!d) return true;
  return maxDays === 0 ? d === todayRome : d > todayRome;
}

function normalizeDaysLimit(raw, fallback = 7) {
  const n = parseInt(String(raw ?? ""), 10);
  return [0, 3, 5, 7].includes(n) ? n : fallback;
}

function formatDaysLabel(daysLimit) {
  const d = normalizeDaysLimit(daysLimit, 7);
  if (d === 0) return "Oggi";
  return `${d}g`;
}

function normalizeLeagueFilter(raw) {
  const s = String(raw || "").trim().toLowerCase().replace(/[^a-z0-9]/g, "");
  if (!s || s === "all" || s === "tutti" || s === "tutte") return "ALL";
  if (["it", "italia", "italiani", "serieab"].includes(s)) return "IT";
  if (["eu", "esteri", "estero", "europa"].includes(s)) return "EU";
  if (["cups", "coppe", "coppa"].includes(s)) return "CUPS";
  if (["i1", "seriea"].includes(s)) return "I1";
  if (["i2", "serieb"].includes(s)) return "I2";
  if (["e0", "premier", "premierleague", "inghilterra"].includes(s)) return "E0";
  if (["e1", "champ", "championship"].includes(s)) return "E1";
  if (["d1", "bundes", "bundesliga", "germania"].includes(s)) return "D1";
  if (["sp1", "liga", "laliga", "spagna"].includes(s)) return "SP1";
  if (["f1", "ligue1", "francia"].includes(s)) return "F1";
  if (["n1", "eredivisie", "olanda", "paesibassi"].includes(s)) return "N1";
  if (["p1", "portogallo", "ligaportugal", "primeiraliga"].includes(s)) return "P1";
  if (["b1", "belgio", "proleague", "jupiler"].includes(s)) return "B1";
  if (["ucl", "champions", "championsleague"].includes(s)) return "UCL";
  if (["uel", "europaleague"].includes(s)) return "UEL";
  return null;
}

function matchesLeagueFilter(item, filterCode) {
  const f = String(filterCode || "ALL").toUpperCase();
  if (f === "ALL") return true;
  const lg = String(item?.league || "").toUpperCase();
  if (LEAGUE_FILTER_GROUPS[f]) {
    return LEAGUE_FILTER_GROUPS[f].includes(lg);
  }
  return lg === f;
}

function humanizeConfidence(prob) {
  const p = Number(prob || 0);
  if (p >= 0.65) return "Alta solidità";
  if (p >= 0.50) return "Buon equilibrio";
  if (p >= 0.35) return "Media (quota interessante)";
  return "Speculativa";
}

function humanizeRiskLabel(combinedProb) {
  const p = Number(combinedProb || 0);
  if (p >= 0.35) return "Prudente · Alta probabilità";
  if (p >= 0.15) return "Bilanciato · Buon compromesso quota/rischio";
  if (p >= 0.04) return "Aggressivo · Moltiplicatore alto";
  return "Multipla Gigante · Puntata minima consigliata";
}

function humanizeReason(leg) {
  const raw = String(leg.reason || "").trim();
  const matchStr = String(leg.match || "");
  const [homeRaw, awayRaw] = matchStr.split(" - ");
  const home = (homeRaw || "la squadra di casa").trim();
  const away = (awayRaw || "la squadra ospite").trim();
  const m = String(leg.market || "").toUpperCase();
  const s = String(leg.selection || "").toUpperCase();
  const p = Number(leg.model_prob || 0);

  // Rewrite template-like numeric micro-reasons into natural prose
  const looksTemplate = !raw || /^(?:💎|xG|Quota)/i.test(raw) || raw.includes("prob ") || raw.includes("xG ");
  if (!looksTemplate) {
    return raw;
  }

  const sharpPrefix = raw.includes("SHARP VALUE") ? "Quota più generosa rispetto ai bookmaker sharp: " : "";
  if (m === "1X2") {
    const favored = s === "HOME" ? home : s === "AWAY" ? away : "il pareggio";
    if (s === "DRAW") {
      return `${sharpPrefix}match molto equilibrato secondo i numeri recenti, con buone probabilità di X.`;
    }
    const tone = p >= 0.62 ? "netta superiorità" : "leggero vantaggio statistico";
    return `${sharpPrefix}${favored} parte con ${tone} nei valori offensivi e difensivi recenti.`;
  }
  if (m === "DOUBLE_CHANCE") {
    const team = s === "1X" ? home : s === "X2" ? away : "una delle due squadre";
    return `${sharpPrefix}scelta prudente: ${team} ha un margine statistico solido per evitare la sconfitta.`;
  }
  if (m === "DNB") {
    const team = s === "HOME" ? home : away;
    return `${sharpPrefix}${team} è favorita dai dati e il pareggio ti garantisce il rimborso della giocata.`;
  }
  if (m === "TOTALS") {
    if (s.startsWith("OVER")) {
      return `${sharpPrefix}entrambe le squadre producono molte occasioni da gol: gara aperta e favorevole ai gol.`;
    }
    return `${sharpPrefix}ritmi attesi bloccati e difese solide: partita da pochi gol totali.`;
  }
  return `${sharpPrefix}selezione supportata dai dati statistici recenti con quota sopra la soglia di valore.`;
}

function buildDynamicSlip(pool, targetLegs, profileLabel, leagueFilter = "ALL", daysLimit = 7) {
  const todayRome = getRomeDateStr();
  const dl = normalizeDaysLimit(daysLimit, 7);
  const candidates = (pool.ranked_candidates || []).filter(
    (c) => isFutureMatch(c, todayRome, dl) && matchesLeagueFilter(c, leagueFilter)
  );
  if (!candidates.length) return null;

  const n = Math.max(1, Math.min(15, Math.min(targetLegs, candidates.length)));
  const legs = candidates.slice(0, n);

  let totOdds = 1.0;
  let totProb = 1.0;
  for (const leg of legs) {
    totOdds *= Number(leg.odds);
    totProb *= Number(leg.model_prob);
  }
  totOdds = Number(totOdds.toFixed(2));
  totProb = Number(totProb.toFixed(4));
  const ev = Number((totProb * totOdds - 1.0).toFixed(4));
  const minOdds = totProb > 0 ? Number((1.0 / totProb).toFixed(2)) : 999.0;
  const stakePct = Number(Math.max(0.001, 0.022 / Math.pow(n, 0.85)).toFixed(4));

  const filterTag =
    (leagueFilter && leagueFilter !== "ALL" ? ` · ${humanizeLeague(leagueFilter)}` : "") +
    (dl < 7 ? ` · ${formatDaysLabel(dl)}` : "");
  return {
    profile: (profileLabel || `CATENA PERSONALIZZATA (${n} Eventi)`) + filterTag,
    legs_count: legs.length,
    total_odds: totOdds,
    min_acceptable_odds: minOdds,
    combined_prob: totProb,
    expected_value: ev,
    recommended_stake_pct: stakePct,
    recommended_stake_units: Number((stakePct * 100.0).toFixed(2)),
    legs,
  };
}

function resolveSlip(pool, mode, customLegs, leagueFilter = "ALL", daysLimit = 7) {
  const todayRome = getRomeDateStr();
  const lf = String(leagueFilter || "ALL").toUpperCase();
  const dl = normalizeDaysLimit(daysLimit, 7);
  const futurePoolCount = (pool.ranked_candidates || []).filter(
    (c) => isFutureMatch(c, todayRome, dl) && matchesLeagueFilter(c, lf)
  ).length;

  if (lf === "ALL" && dl === 7 && ["safe", "smart", "bomba", "superbomba", "jackpot"].includes(mode) && !customLegs) {
    const preset = pool.presets && pool.presets[mode];
    if (preset && preset.legs && preset.legs.length > 0 && preset.legs.every((l) => isFutureMatch(l, todayRome, dl))) {
      return { slip: preset, mode, legsCount: preset.legs_count, leagueFilter: lf, daysLimit: dl, maxAvail: Math.max(preset.legs_count, futurePoolCount) };
    }
  }
  const fallbackLegs = { safe: 2, smart: 4, bomba: 6, superbomba: 9, jackpot: 12 };
  const profileNames = {
    safe: "SAFE (Raddoppio Prudente)",
    smart: "SMART (Multipla Bilanciata)",
    bomba: "BOMBA (Alto Rischio Controllato)",
    superbomba: "SUPERBOMBA (9 Eventi)",
    jackpot: "JACKPOT (12 Eventi)",
  };
  const n = customLegs || fallbackLegs[mode] || 4;
  const label = customLegs ? `CATENA PERSONALIZZATA (${Math.min(n, futurePoolCount)} Eventi)` : profileNames[mode];
  const slip = buildDynamicSlip(pool, n, label, lf, dl);
  return slip
    ? { slip, mode: customLegs ? "custom" : mode, legsCount: slip.legs_count, leagueFilter: lf, daysLimit: dl, maxAvail: futurePoolCount }
    : null;
}

function slipKeyboard(mode, stakeEur, legsCount, maxLegs, leagueFilter = "ALL", savedSlipId = null, daysLimit = 7) {
  const s = Number(stakeEur);
  const lf = String(leagueFilter || "ALL").toUpperCase();
  const dl = normalizeDaysLimit(daysLimit, 7);
  const cap = Math.min(15, maxLegs || 15);
  const lTag = mode === "custom" ? legsCount : 0;

  const trackRow = savedSlipId
    ? [{ text: `✅ Salvata (#${savedSlipId}) · Le mie schedine`, callback_data: "ms:open:0" }]
    : [{ text: "📌 Salva / Segui questa schedina", callback_data: `trk:m:${mode}:${s}:${lTag}:${lf}:${dl}` }];

  const row1 = [
    { text: "🛡 Safe (2)", callback_data: `slip:safe:${s}:0:${lf}:${dl}` },
    { text: "⚡ Smart (4)", callback_data: `slip:smart:${s}:0:${lf}:${dl}` },
    { text: "💣 Bomba (6)", callback_data: `slip:bomba:${s}:0:${lf}:${dl}` },
  ];
  const row2 = [
    { text: "🔥 SuperBomba (9)", callback_data: `slip:superbomba:${s}:0:${lf}:${dl}` },
    { text: "💎 Jackpot (12)", callback_data: `slip:jackpot:${s}:0:${lf}:${dl}` },
  ];
  const rows = [trackRow, row1, row2];

  const adjustRow = [];
  if (legsCount > 2) {
    const prevN = legsCount - 1;
    adjustRow.push({ text: `➖ Rimuovi evento (${prevN})`, callback_data: `slip:custom:${s}:${prevN}:${lf}:${dl}` });
  }
  if (legsCount < cap) {
    const nextN = Math.min(cap, legsCount + 1);
    adjustRow.push({ text: `➕ Aggiungi evento (${nextN})`, callback_data: `slip:custom:${s}:${nextN}:${lf}:${dl}` });
  }
  if (adjustRow.length) {
    rows.push(adjustRow);
  }

  const lgBtn = (code, label) => ({
    text: lf === code ? `✓ ${label}` : label,
    callback_data: `slip:${mode}:${s}:${lTag}:${code}:${dl}`,
  });
  rows.push([
    lgBtn("ALL", "🌍 Tutti"),
    lgBtn("IT", "🇮🇹 Italia"),
    lgBtn("EU", "🇪🇺 Esteri"),
    lgBtn("CUPS", "🏆 Coppe"),
  ]);

  const dtBtn = (d, label) => ({
    text: dl === d ? `✓ ${label}` : label,
    callback_data: `slip:${mode}:${s}:${lTag}:${lf}:${d}`,
  });
  rows.push([
    dtBtn(0, "🔥 Oggi"),
    dtBtn(3, "⏳ 3g"),
    dtBtn(5, "📆 5g"),
    dtBtn(7, "📅 7g"),
  ]);

  rows.push([
    { text: "1€", callback_data: `slip:${mode}:1:${lTag}:${lf}:${dl}` },
    { text: "2€", callback_data: `slip:${mode}:2:${lTag}:${lf}:${dl}` },
    { text: "5€", callback_data: `slip:${mode}:5:${lTag}:${lf}:${dl}` },
    { text: "10€", callback_data: `slip:${mode}:10:${lTag}:${lf}:${dl}` },
  ]);
  rows.push([
    { text: "🛡 Conservativo", callback_data: `prof:conservativo:${s}:${lf}:0:${dl}` },
    { text: "⚖️ Equilibrato", callback_data: `prof:equilibrato:${s}:${lf}:0:${dl}` },
  ]);
  rows.push([
    { text: "🔥 Aggressivo", callback_data: `prof:aggressivo:${s}:${lf}:0:${dl}` },
    { text: "💣 Bomba (Cut)", callback_data: `prof:bomba:${s}:${lf}:0:${dl}` },
  ]);
  return { inline_keyboard: rows };
}

const STRICT_PROFILE_META = {
  conservativo: { icon: "🛡", short: "Conservativo", label: "Conservativo (Safe · Basso Rischio)" },
  equilibrato: { icon: "⚖️", short: "Equilibrato", label: "Equilibrato (Smart · Rischio Moderato)" },
  aggressivo: { icon: "🔥", short: "Aggressivo", label: "Aggressivo (Value · Rischio Medio-Alto)" },
  bomba: { icon: "💣", short: "Bomba", label: "Bomba (High-Odds · Rischio Alto)" },
};

function normalizeStrictProfile(raw) {
  const s = String(raw || "").trim().toLowerCase();
  if (["conservativo", "prudente"].includes(s)) return "conservativo";
  if (["equilibrato", "bilanciato"].includes(s)) return "equilibrato";
  if (["aggressivo", "value"].includes(s)) return "aggressivo";
  if (["bomba", "high", "high-odds"].includes(s)) return "bomba";
  return null;
}

function getProfileCuts(pool, profKey) {
  const cfg = pool.profiles_config && pool.profiles_config[profKey];
  if (cfg) return cfg;
  const fallback = {
    conservativo: { min_odds: 1.18, max_odds: 1.50, min_ev: 0.005, min_prob: 0.62, min_legs: 1, max_legs: 3, max_stake_pct: 0.020, require_calibrated_league: false },
    equilibrato: { min_odds: 1.45, max_odds: 2.20, min_ev: 0.010, min_prob: 0.45, min_legs: 1, max_legs: 4, max_stake_pct: 0.015, require_calibrated_league: false },
    aggressivo: { min_odds: 2.00, max_odds: 3.50, min_ev: 0.025, min_prob: 0.28, min_legs: 1, max_legs: 4, max_stake_pct: 0.008, require_calibrated_league: false },
    bomba: { min_odds: 3.00, max_odds: 5.00, min_ev: 0.035, min_prob: 0.18, min_legs: 1, max_legs: 6, max_stake_pct: 0.004, require_calibrated_league: true },
  };
  return fallback[profKey] || fallback.conservativo;
}

function resolveStrictProfileSlip(pool, profKey, leagueFilter = "ALL", customLegs = 0, daysLimit = 7) {
  const todayRome = getRomeDateStr();
  const lf = String(leagueFilter || "ALL").toUpperCase();
  const dl = normalizeDaysLimit(daysLimit, 7);
  const cuts = getProfileCuts(pool, profKey);

  // Strictly qualified events for this profile only (zero cross-profile fallback)
  let poolLegs = ((pool.profile_singles && pool.profile_singles[profKey]) || []).filter(
    (l) => isFutureMatch(l, todayRome, dl) && matchesLeagueFilter(l, lf)
  );
  if (!poolLegs.length && lf === "ALL") {
    const prebuilt = pool.profile_slips && pool.profile_slips[profKey];
    if (prebuilt && Array.isArray(prebuilt.legs)) {
      poolLegs = prebuilt.legs.filter((l) => isFutureMatch(l, todayRome, dl));
    }
  }
  const maxAvail = poolLegs.length;
  if (maxAvail < cuts.min_legs) {
    return { slip: null, legsCount: 0, maxAvail };
  }

  const defaultN = Math.min(cuts.max_legs, maxAvail);
  const targetN = customLegs > 0
    ? Math.max(cuts.min_legs, Math.min(maxAvail, customLegs))
    : defaultN;
  const legs = poolLegs.slice(0, targetN);

  let totOdds = 1.0;
  let totProb = 1.0;
  for (const l of legs) {
    totOdds *= Number(l.odds);
    totProb *= Number(l.model_prob);
  }
  totOdds = Number(totOdds.toFixed(2));
  totProb = Number(totProb.toFixed(4));
  const ev = Number((totProb * totOdds - 1.0).toFixed(4));
  const minOdds = totProb > 0 ? Number((1.0 / totProb).toFixed(2)) : 999.0;
  const meta = STRICT_PROFILE_META[profKey] || { label: profKey.toUpperCase() };
  return {
    slip: {
      profile_key: profKey,
      profile: meta.label,
      mode: "profilo",
      cuts,
      legs_count: legs.length,
      total_odds: totOdds,
      min_acceptable_odds: minOdds,
      combined_prob: totProb,
      expected_value: ev,
      recommended_stake_pct: cuts.max_stake_pct,
      recommended_stake_units: Number((cuts.max_stake_pct * 100.0).toFixed(2)),
      legs,
    },
    legsCount: legs.length,
    maxAvail,
  };
}

function strictProfileKeyboard(profKey, stakeEur, leagueFilter = "ALL", legsCount = 0, maxAvail = 0, savedSlipId = null, daysLimit = 7) {
  const s = Number(stakeEur);
  const lf = String(leagueFilter || "ALL").toUpperCase();
  const dl = normalizeDaysLimit(daysLimit, 7);
  const lTag = legsCount > 0 ? legsCount : 0;
  const pBtn = (k) => {
    const m = STRICT_PROFILE_META[k];
    return { text: profKey === k ? `✓ ${m.icon} ${m.short}` : `${m.icon} ${m.short}`, callback_data: `prof:${k}:${s}:${lf}:0:${dl}` };
  };
  const lgBtn = (code, label) => ({
    text: lf === code ? `✓ ${label}` : label,
    callback_data: `prof:${profKey}:${s}:${code}:0:${dl}`,
  });
  const dtBtn = (d, label) => ({
    text: dl === d ? `✓ ${label}` : label,
    callback_data: `prof:${profKey}:${s}:${lf}:0:${d}`,
  });
  const rows = [];
  if (legsCount > 0) {
    rows.push(
      savedSlipId
        ? [{ text: `✅ Salvata (#${savedSlipId}) · Le mie schedine`, callback_data: "ms:open:0" }]
        : [{ text: "📌 Salva / Segui questa schedina", callback_data: `trk:p:${profKey}:${s}:${lf}:${lTag}:${dl}` }]
    );
  }
  rows.push([pBtn("conservativo"), pBtn("equilibrato")]);
  rows.push([pBtn("aggressivo"), pBtn("bomba")]);

  const adjustRow = [];
  if (legsCount > 1) {
    const prevN = legsCount - 1;
    adjustRow.push({ text: `➖ Rimuovi evento (${prevN})`, callback_data: `prof:${profKey}:${s}:${lf}:${prevN}:${dl}` });
  }
  if (legsCount > 0 && legsCount < Math.min(15, maxAvail)) {
    const nextN = legsCount + 1;
    adjustRow.push({ text: `➕ Aggiungi evento (${nextN})`, callback_data: `prof:${profKey}:${s}:${lf}:${nextN}:${dl}` });
  }
  if (adjustRow.length) {
    rows.push(adjustRow);
  }

  rows.push([
    lgBtn("ALL", "🌍 Tutti"),
    lgBtn("IT", "🇮🇹 Italia"),
    lgBtn("EU", "🇪🇺 Esteri"),
    lgBtn("CUPS", "🏆 Coppe"),
  ]);
  rows.push([
    dtBtn(0, "🔥 Oggi"),
    dtBtn(3, "⏳ 3g"),
    dtBtn(5, "📆 5g"),
    dtBtn(7, "📅 7g"),
  ]);
  rows.push([
    { text: "1€", callback_data: `prof:${profKey}:1:${lf}:${lTag}:${dl}` },
    { text: "2€", callback_data: `prof:${profKey}:2:${lf}:${lTag}:${dl}` },
    { text: "5€", callback_data: `prof:${profKey}:5:${lf}:${lTag}:${dl}` },
    { text: "10€", callback_data: `prof:${profKey}:10:${lf}:${lTag}:${dl}` },
  ]);
  rows.push([{ text: "🔀 Torna a Modalità Mix", callback_data: `slip:smart:${s}:0:${lf}:${dl}` }]);
  return { inline_keyboard: rows };
}

function formatStrictProfileSlip(pool, profKey, stakeEur, leagueFilter = "ALL", customLegs = 0, daysLimit = 7) {
  const cuts = getProfileCuts(pool, profKey);
  const meta = STRICT_PROFILE_META[profKey] || { icon: "🎯", label: profKey.toUpperCase() };
  const dl = normalizeDaysLimit(daysLimit, 7);
  const resolved = resolveStrictProfileSlip(pool, profKey, leagueFilter, customLegs, dl);
  const slip = resolved.slip;
  const cutLine =
    `📏 <b>Cut Profilo:</b> Quota <b>${Number(cuts.min_odds).toFixed(2)}–${Number(cuts.max_odds).toFixed(2)}</b> · ` +
    `EV ≥ <b>+${(Number(cuts.min_ev) * 100).toFixed(1)}%</b> · ` +
    `Leg <b>${cuts.min_legs}–${cuts.max_legs}</b> · Cap stake <b>${(Number(cuts.max_stake_pct) * 100).toFixed(2)}%</b>` +
    (cuts.require_calibrated_league ? " · <i>Solo leghe calibrate</i>" : "");

  if (!slip) {
    const lfTxt = leagueFilter === "ALL" ? "Tutti i campionati" : humanizeLeague(leagueFilter);
    return {
      text:
        `${meta.icon} <b>PROFILO RIGIDO — ${escapeHtml(meta.label)}</b>\n` +
        `${cutLine}\n\n` +
        `🚫 <b>Nessuna schedina qualificata</b> per il filtro <b>${escapeHtml(lfTxt)}</b>.\n` +
        `<i>Nessun evento futuro soddisfa contemporaneamente tutti i cut richiesti (minimo ${cuts.min_legs} leg). ` +
        `Per disciplina quantitativa non viene applicato alcun fallback su altri profili.</i>` +
        DISCLAIMER,
      legsCount: 0,
      maxAvail: 0,
    };
  }

  const stake = Number(stakeEur);
  const potentialWin = (stake * Number(slip.total_odds)).toFixed(2);
  const netProfit = (stake * (Number(slip.total_odds) - 1)).toFixed(2);
  const availTxt = resolved.maxAvail > slip.legs_count ? ` (su ${resolved.maxAvail} qualificati)` : "";
  const lines = [
    `${meta.icon} <b>PROFILO RIGIDO — ${escapeHtml(meta.label)}</b>`,
    cutLine,
    `📌 <b>${slip.legs_count} eventi selezionati${availTxt}</b> (solo gare future entro i cut)`,
    "",
  ];
  slip.legs.forEach((leg, i) => {
    const badgeStr = leg.badge ? ` · ${escapeHtml(leg.badge)}` : "";
    const humanPick = humanizeSelection(leg);
    const leagueName = escapeHtml(humanizeLeague(leg.league));
    const dateIt = escapeHtml(formatDateIt(leg.match_date, leg.kickoff_time));
    const conf = humanizeConfidence(leg.model_prob);
    const reasonText = escapeHtml(humanizeReason(leg));
    lines.push(
      `${i + 1}. ⚽ <b>${escapeHtml(leg.match)}</b> (${leagueName} · ${dateIt})${badgeStr}\n` +
        `   ✅ <b>Giocata: ${humanPick}</b>\n` +
        `   🏷 Quota: <b>${Number(leg.odds).toFixed(2)}</b> (min ADM: ${Number(leg.min_odds).toFixed(2)}) · EV: <b>+${(Number(leg.ev) * 100).toFixed(1)}%</b> · ${conf}\n` +
        `   💬 <i>${reasonText}</i>`
    );
  });
  lines.push("");
  lines.push("━━━━━━━━━━━━━━━━━━━━");
  lines.push(`💰 <b>Quota Totale: ${Number(slip.total_odds).toFixed(2)}</b>`);
  lines.push(`💵 <b>Con ${stake.toFixed(2)} € puoi vincere ${potentialWin} €</b> (+${netProfit} € netti)`);
  lines.push(`🎯 Prob. combinata: <b>${(Number(slip.combined_prob) * 100).toFixed(1)}%</b> | Cap stake consigliato: <b>${(Number(cuts.max_stake_pct) * 100).toFixed(2)}%</b> bankroll`);
  return {
    text: lines.join("\n") + DISCLAIMER,
    legsCount: resolved.legsCount,
    maxAvail: resolved.maxAvail,
  };
}

function formatSlip(slip, stakeEur) {
  const stake = Number(stakeEur);
  const potentialWin = (stake * Number(slip.total_odds)).toFixed(2);
  const netProfit = (stake * (Number(slip.total_odds) - 1)).toFixed(2);

  const lines = [
    `🎟 <b>SCHEDINA PRONTA — ${escapeHtml(slip.profile)}</b>`,
    `📌 <b>${slip.legs_count} partite selezionate</b> tra i prossimi turni (kickoff ≥ 1h, max 10gg)`,
    "",
  ];

  slip.legs.forEach((leg, i) => {
    const badgeStr = leg.badge ? ` · ${escapeHtml(leg.badge)}` : "";
    const humanPick = humanizeSelection(leg);
    const leagueName = escapeHtml(humanizeLeague(leg.league));
    const dateIt = escapeHtml(formatDateIt(leg.match_date, leg.kickoff_time));
    const conf = humanizeConfidence(leg.model_prob);
    const reasonText = escapeHtml(humanizeReason(leg));
    lines.push(
      `${i + 1}. ⚽ <b>${escapeHtml(leg.match)}</b> (${leagueName} · ${dateIt})${badgeStr}\n` +
        `   ✅ <b>Giocata: ${humanPick}</b>\n` +
        `   🏷 Quota: <b>${Number(leg.odds).toFixed(2)}</b> (giocabile fino a ${Number(leg.min_odds).toFixed(2)}) · Affidabilità: <b>${conf}</b>\n` +
        `   💬 <i>${reasonText}</i>`
    );
  });

  lines.push("");
  lines.push("━━━━━━━━━━━━━━━━━━━━");
  lines.push(`💰 <b>Quota Totale: ${Number(slip.total_odds).toFixed(2)}</b>`);
  lines.push(
    `💵 <b>Con ${stake.toFixed(2)} € puoi vincere ${potentialWin} €</b> (+${netProfit} € netti)`
  );
  lines.push(
    `🎯 Profilo di rischio: <b>${humanizeRiskLabel(slip.combined_prob)}</b> (prob. stimata ${(slip.combined_prob * 100).toFixed(1)}%)`
  );

  return lines.join("\n") + DISCLAIMER;
}

function formatRadar(pool) {
  const radar = pool.radar || {};
  const lines = [
    "📡 <b>VALUE &amp; TRAP RADAR</b>",
    `<i>Aggiornato: ${escapeHtml(pool.updated_at || "N/D")}</i>`,
    "",
  ];

  const sharps = radar.sharp_signals || [];
  lines.push("💎 <b>Sharp Money vs Quote EU/ADM (Valore Reale):</b>");
  if (sharps.length) {
    sharps.slice(0, 4).forEach((s) => {
      const edge = s.sharp_edge_pct !== null && s.sharp_edge_pct !== undefined ? ` · Sharp ${s.sharp_edge_pct > 0 ? "+" : ""}${s.sharp_edge_pct}%` : "";
      lines.push(
        `• [<code>${escapeHtml(s.league)}</code>] <b>${escapeHtml(s.match)}</b> → <b>${escapeHtml(s.selection)}</b> @ ${s.odds} (EV +${s.ev_pct}%${edge})`
      );
    });
  } else {
    lines.push("• Nessuna discrepanza sharp rilevata al momento.");
  }

  const traps = radar.trap_alerts || [];
  lines.push("\n⚠️ <b>Trap Alert (Favorite sopravvalutate da evitare):</b>");
  if (traps.length) {
    traps.slice(0, 4).forEach((t) => {
      lines.push(
        `• [<code>${escapeHtml(t.league)}</code>] <b>${escapeHtml(t.match)}</b> (${escapeHtml(t.selection)}) — ${escapeHtml(t.reason)}`
      );
    });
  } else {
    lines.push("• Nessuna trappola evidente sul palinsesto.");
  }

  const under = radar.undervalued_teams || [];
  const over = radar.overperforming_teams || [];
  if (under.length || over.length) {
    lines.push("\n📊 <b>Indice xG Luck / Regressione (ultime 6 gare):</b>");
    if (under.length) {
      lines.push(
        "📈 <i>Sottovalutate (creano molto ma segnano poco):</i> " +
          under.map((u) => `${escapeHtml(u.team)} (+${u.xg_diff} xG)`).join(", ")
      );
    }
    if (over.length) {
      lines.push(
        "📉 <i>Over-performing (a rischio calo):</i> " +
          over.map((o) => `${escapeHtml(o.team)} (${o.xg_diff} xG)`).join(", ")
      );
    }
  }

  return lines.join("\n") + DISCLAIMER;
}

function renderRatingBar(val) {
  const n = Math.max(1, Math.min(5, Math.round(Number(val || 50) / 20)));
  return "🟦".repeat(n) + "⬜".repeat(5 - n);
}

function formatPropsView(pool, category = "ALL", leagueFilter = "ALL") {
  const propsObj = pool.props || {};
  const todayRome = getRomeDateStr();
  let items = (propsObj.all || []).filter(
    (s) => isFutureMatch(s, todayRome) && matchesLeagueFilter(s, leagueFilter)
  );
  if (category === "SHOTS") {
    items = items.filter((s) => String(s.prop_type || "").endsWith("_SOT"));
  } else if (category === "CARDS") {
    items = items.filter((s) => String(s.prop_type || "").includes("CARD"));
  } else if (category === "GOALS") {
    items = items.filter((s) => String(s.prop_type || "") === "PLAYER_GOAL");
  }

  const catTitles = {
    ALL: "Tutti i Mercati",
    SHOTS: "🎯 Tiri in Porta",
    CARDS: "🟨 Cartellini & Arbitro",
    GOALS: "⚽ Probabili Marcatori",
  };
  const lfLabel = leagueFilter === "ALL" ? "Tutti i Campionati" : humanizeLeague(leagueFilter);
  const lines = [
    `🔬 <b>PLAYER &amp; TEAM PROPS — ${escapeHtml(catTitles[category] || category)}</b>`,
    `<i>Filtro: ${escapeHtml(lfLabel)} · Solo gare future · Zero chiamate API extra</i>`,
    "",
  ];

  if (!items.length) {
    lines.push("⏳ Nessun segnale Player/Team Props disponibile con questo filtro al momento.");
    lines.push("<i>Assicurati di aver eseguito l'ultimo Early Value Scan su GitHub Actions.</i>");
  } else {
    items.slice(0, 7).forEach((s, idx) => {
      const pt = String(s.prop_type || "");
      const icon = pt.includes("CARD") ? "🟨" : pt === "PLAYER_GOAL" ? "⚽" : "🎯";
      const probPct = (Number(s.model_prob || 0) * 100).toFixed(0);
      lines.push(
        `${idx + 1}. ${icon} <b>${escapeHtml(s.selection)}</b>\n` +
          `   ⚽ ${escapeHtml(s.match)} (${escapeHtml(humanizeLeague(s.league))} · ${escapeHtml(formatDateIt(s.match_date, s.kickoff_time))})\n` +
          `   🏷 Probabilità stimata: <b>${probPct}%</b> · Quota Min. ADM: <b>${Number(s.min_fair_odds).toFixed(2)}</b>\n` +
          `   💬 <i>${escapeHtml(s.rationale)}</i>`
      );
    });
  }
  return lines.join("\n") + DISCLAIMER;
}

function propsKeyboard(category = "ALL", leagueFilter = "ALL") {
  const cat = String(category || "ALL").toUpperCase();
  const lf = String(leagueFilter || "ALL").toUpperCase();
  const cBtn = (c, label) => ({ text: cat === c ? `✓ ${label}` : label, callback_data: `prop:${c}:${lf}` });
  const lBtn = (code, label) => ({ text: lf === code ? `✓ ${label}` : label, callback_data: `prop:${cat}:${code}` });
  return {
    inline_keyboard: [
      [cBtn("GOALS", "⚽ Marcatori"), cBtn("SHOTS", "🎯 Tiri"), cBtn("CARDS", "🟨 Cartellini"), cBtn("ALL", "🔥 Tutti")],
      [lBtn("ALL", "🌍 Tutti"), lBtn("IT", "🇮🇹 Italia"), lBtn("EU", "🇪🇺 Esteri"), lBtn("CUPS", "🏆 Coppe")],
    ],
  };
}

function formatMatchPicker(pool) {
  const todayRome = getRomeDateStr();
  const dossiers = Object.values(pool.dossiers || {}).filter((d) => isFutureMatch(d, todayRome));
  const fallbackMatches = (pool.matches || []).filter((m) => isFutureMatch(m, todayRome));
  const list = dossiers.length ? dossiers : fallbackMatches;

  if (!list.length) {
    return {
      text: "⏳ Nessun match futuro disponibile per l'analisi interattiva al momento.",
      replyMarkup: undefined,
    };
  }

  const lines = [
    "🔎 <b>RADIOGRAFIA PARTITA — Seleziona un Match</b>",
    "<i>Tocca una partita qui sotto per esplorare reparti (Attacco/Centrocampo/Difesa), tiratori e arbitro designato:</i>",
    "",
  ];
  const rows = [];
  list.slice(0, 8).forEach((m) => {
    const mId = m.match_id;
    const lg = humanizeLeague(m.league);
    const dt = formatDateIt(m.match_date, m.kickoff_time);
    lines.push(`• (${escapeHtml(lg)} · ${escapeHtml(dt)}) <b>${escapeHtml(m.match)}</b>`);
    rows.push([{ text: `⚽ ${m.match} (${lg})`, callback_data: `m:${mId}:ov` }]);
  });
  return {
    text: lines.join("\n"),
    replyMarkup: { inline_keyboard: rows },
  };
}

function formatMatchDossierTab(pool, matchId, tab = "ov", profKey = "conservativo") {
  const dossiers = pool.dossiers || {};
  const d = dossiers[String(matchId)];
  if (!d) {
    return formatMatchPicker(pool);
  }
  const activeProf = normalizeStrictProfile(profKey) || "conservativo";
  const badges = (d.badges || []).length ? `\n🏷 ${d.badges.map(escapeHtml).join(" · ")}` : "";
  const header =
    `🔎 <b>${escapeHtml(d.match)}</b> (${escapeHtml(humanizeLeague(d.league))} · ${escapeHtml(formatDateIt(d.match_date, d.kickoff_time))})` +
    badges;

  const lines = [header, ""];
  if (tab === "ov") {
    const depH = d.departments?.home || {};
    const depA = d.departments?.away || {};
    const p = d.probs || {};
    lines.push("📊 <b>CONFRONTO REPARTI (Indice 0–100)</b>");
    lines.push(
      `🏠 <b>${escapeHtml(depH.team || "Casa")}</b>\n` +
        `   Attacco: ${renderRatingBar(depH.attack)} <b>${depH.attack ?? 50}</b>\n` +
        `   Centrocampo: ${renderRatingBar(depH.midfield)} <b>${depH.midfield ?? 50}</b> (PPDA ${depH.ppda ?? 10.5})\n` +
        `   Difesa: ${renderRatingBar(depH.defense)} <b>${depH.defense ?? 50}</b>`
    );
    lines.push("");
    lines.push(
      `✈️ <b>${escapeHtml(depA.team || "Ospite")}</b>\n` +
        `   Attacco: ${renderRatingBar(depA.attack)} <b>${depA.attack ?? 50}</b>\n` +
        `   Centrocampo: ${renderRatingBar(depA.midfield)} <b>${depA.midfield ?? 50}</b> (PPDA ${depA.ppda ?? 10.5})\n` +
        `   Difesa: ${renderRatingBar(depA.defense)} <b>${depA.defense ?? 50}</b>`
    );
    if (p.p1 !== undefined) {
      lines.push(`\n⚖️ <b>Probabilità Esito:</b> 1: <b>${p.p1}%</b> · X: <b>${p.px}%</b> · 2: <b>${p.p2}%</b> | Over 2.5: <b>${p.po25}%</b>`);
    }
  } else if (tab === "sot") {
    lines.push("🎯 <b>TIRI IN PORTA — SQUADRE &amp; PROTAGONISTI</b>");
    const tProps = d.team_props || [];
    if (tProps.length) {
      tProps.forEach((tp) => {
        lines.push(
          `• <b>${escapeHtml(tp.selection)}</b> — Prob. <b>${(tp.model_prob * 100).toFixed(0)}%</b> (Min ADM: <b>${tp.min_fair_odds}</b>)`
        );
      });
    } else {
      lines.push("• Nessuna soglia squadra Over 3.5/4.5 sopra valore al momento.");
    }
    lines.push("\n👟 <b>Top Tiratori Probabili (SoT per 90'):</b>");
    const shooters = d.top_shooters || [];
    if (shooters.length) {
      shooters.forEach((sh) => {
        lines.push(
          `• <b>${escapeHtml(sh.player)}</b> (${escapeHtml(sh.team)}) — ${sh.sot_per90} SoT/90' → Over ${sh.line} stimato al <b>${(sh.prob * 100).toFixed(0)}%</b> (Min ADM: ${sh.min_fair_odds})`
        );
      });
    } else {
      lines.push("• Dati tiratori individuali in aggiornamento al prossimo ingest Understat/API-Football.");
    }
    const scorers = d.top_scorers || [];
    if (scorers.length) {
      lines.push("\n⚽ <b>Probabili Marcatori (90'):</b>");
      scorers.forEach((sc) => {
        lines.push(
          `• <b>${escapeHtml(sc.player)}</b> (${escapeHtml(sc.team)}) — ${sc.xg_per90} xG/90' → Gol al <b>${(sc.prob * 100).toFixed(0)}%</b> (Min ADM: ${sc.min_fair_odds})`
        );
      });
    }
  } else if (tab === "ref") {
    const ref = d.referee || {};
    const sev = Number(ref.severity_index || 0);
    const sevTxt = sev >= 0.55 ? "Severo 🟨" : sev <= -0.55 ? "Permissivo 🟢" : "Nella media ⚖️";
    lines.push("🟨 <b>ARBITRO &amp; DISCIPLINA MATCH</b>");
    lines.push(`👨‍⚖️ Arbitro: <b>${escapeHtml(ref.name || "Non designato")}</b> (${sevTxt})`);
    lines.push(`📊 Media storico arbitro: <b>${ref.avg_yellow ?? 4.2} gialli</b> · <b>${ref.avg_fouls ?? 24.0} falli/gara</b>`);
    lines.push(`🔥 Cartellini attesi nel match: <b>${ref.expected_match_cards ?? 4.2} gialli</b>`);
    lines.push("\n⚠️ <b>Giocatori a maggior rischio ammonizione:</b>");
    const risks = d.card_risks || [];
    if (risks.length) {
      risks.forEach((rk) => {
        lines.push(
          `• <b>${escapeHtml(rk.player)}</b> (${escapeHtml(rk.team)}) — ${rk.yellow_per90} gialli/90' → Rischio <b>${(rk.prob * 100).toFixed(0)}%</b> (Min ADM: ${rk.min_fair_odds})`
        );
      });
    } else {
      lines.push("• Nessun profilo disciplinare estremo rilevato tra i titolari probabili.");
    }
  } else if (tab === "pick") {
    const meta = STRICT_PROFILE_META[activeProf] || { icon: "🎯", label: activeProf.toUpperCase() };
    const cuts = getProfileCuts(pool, activeProf);
    const matchPicks = (pool.match_profile_picks || {})[String(matchId)] || {};
    const res = matchPicks[activeProf];
    lines.push(`${meta.icon} <b>MIGLIOR GIOCATA — Profilo ${escapeHtml(meta.label)}</b>`);
    lines.push(
      `📏 Cut: Quota <b>${Number(cuts.min_odds).toFixed(2)}–${Number(cuts.max_odds).toFixed(2)}</b> · ` +
        `EV ≥ <b>+${(Number(cuts.min_ev) * 100).toFixed(1)}%</b> · Cap stake <b>${(Number(cuts.max_stake_pct) * 100).toFixed(2)}%</b>`
    );
    lines.push("");
    if (res && res.found && res.pick) {
      const pk = res.pick;
      lines.push(`✅ <b>Giocata: ${humanizeSelection(pk)}</b>`);
      lines.push(
        `🏷 Quota: <b>${Number(pk.odds).toFixed(2)}</b> (Min ADM: <b>${Number(pk.min_odds).toFixed(2)}</b>) · ` +
          `Prob: <b>${(Number(pk.model_prob) * 100).toFixed(0)}%</b> · EV: <b>+${(Number(pk.ev) * 100).toFixed(1)}%</b>`
      );
      lines.push(`💼 Stake consigliato: <b>${(Number(pk.recommended_stake_pct || cuts.max_stake_pct) * 100).toFixed(2)}%</b> bankroll`);
      lines.push(`💬 <i>${escapeHtml(humanizeReason(pk))}</i>`);
    } else {
      const reason =
        (res && res.reason) ||
        `Nessun mercato per questa partita rispetta i cut del profilo ${activeProf.toUpperCase()}. Nessun fallback applicato.`;
      lines.push(`🚫 <b>Nessuna giocata entro soglia</b>`);
      lines.push(`<i>${escapeHtml(reason)}</i>`);
    }
  }

  const tBtn = (t, label) => ({ text: tab === t ? `✓ ${label}` : label, callback_data: `m:${matchId}:${t}` });
  const rows = [
    [tBtn("ov", "📊 Reparti"), tBtn("sot", "🎯 Tiri"), tBtn("ref", "🟨 Arbitro"), { text: tab === "pick" ? "✓ 🏆 Giocata" : "🏆 Giocata", callback_data: `m:${matchId}:pick:${activeProf}` }],
  ];
  if (tab === "pick") {
    const pBtn = (k) => {
      const m = STRICT_PROFILE_META[k];
      return { text: activeProf === k ? `✓ ${m.icon} ${m.short}` : `${m.icon} ${m.short}`, callback_data: `m:${matchId}:pick:${k}` };
    };
    rows.push([pBtn("conservativo"), pBtn("equilibrato")]);
    rows.push([pBtn("aggressivo"), pBtn("bomba")]);
  }
  rows.push([{ text: "⬅️ Altre Partite", callback_data: "m:list:0" }]);

  return {
    text: lines.join("\n") + DISCLAIMER,
    replyMarkup: { inline_keyboard: rows },
  };
}

let _commandsSynced = false;
const BOT_MENU_COMMANDS = [
  { command: "app", description: "Apri Terminale RUNNER-01 (Mini App)" },
  { command: "piano", description: "Piano +EV personalizzato (2-4 schedine)" },
  { command: "schedina", description: "Genera schedina Mix o per Profilo" },
  { command: "mieschedine", description: "Bet Tracker schedine salvate & KPI" },
  { command: "singole", description: "Migliori Singole +EV" },
  { command: "match", description: "Dossier partita, reparti e arbitro" },
  { command: "props", description: "Marcatori, Tiri in porta e Cartellini" },
  { command: "radar", description: "Value & Trap Radar sharp" },
  { command: "setbudget", description: "Salva la tua puntata predefinita (€)" },
  { command: "bilancio", description: "Riepilogo rendimento personale" },
  { command: "stats", description: "Statistiche globali del modello" },
  { command: "help", description: "Guida completa comandi RUNNER-01" },
];

async function ensureBotCommandsSynced(env) {
  if (_commandsSynced || !env?.TELEGRAM_BOT_TOKEN) return;
  _commandsSynced = true;
  try {
    await tgApi(env.TELEGRAM_BOT_TOKEN, "setMyCommands", { commands: BOT_MENU_COMMANDS });
    await tgApi(env.TELEGRAM_BOT_TOKEN, "setMyCommands", {
      commands: BOT_MENU_COMMANDS,
      scope: { type: "all_group_chats" },
    });
    await tgApi(env.TELEGRAM_BOT_TOKEN, "setMyCommands", {
      commands: BOT_MENU_COMMANDS,
      scope: { type: "all_private_chats" },
    });
  } catch {}
}

function buildBettingPlan(pool, budgetEur = 20, numSlips = 3, todayRome = null) {
  const budget = Math.max(1, Math.min(50000, Math.round(Number(budgetEur || 20) * 100) / 100));
  const nSlips = [2, 3, 4].includes(Number(numSlips)) ? Number(numSlips) : 3;
  const today = todayRome || getRomeDateStr();

  const templates = {
    2: [
      { key: "ancora", label: "🛡 Ancora (Base)", profile: "conservativo", targetLegs: 2, weight: 0.60 },
      { key: "motore", label: "⚖️ Motore +EV", profile: "equilibrato", targetLegs: 3, weight: 0.40 },
    ],
    3: [
      { key: "ancora", label: "🛡 Ancora (Base)", profile: "conservativo", targetLegs: 2, weight: 0.50 },
      { key: "motore", label: "⚖️ Motore +EV", profile: "equilibrato", targetLegs: 3, weight: 0.35 },
      { key: "booster", label: "🚀 Booster Value", profile: "aggressivo", targetLegs: 3, weight: 0.15 },
    ],
    4: [
      { key: "ancora", label: "🛡 Ancora (Base)", profile: "conservativo", targetLegs: 2, weight: 0.35 },
      { key: "motore1", label: "⚖️ Motore +EV #1", profile: "equilibrato", targetLegs: 2, weight: 0.30 },
      { key: "motore2", label: "⚖️ Motore +EV #2", profile: "equilibrato", targetLegs: 3, weight: 0.20 },
      { key: "booster", label: "🚀 Booster Value", profile: "aggressivo", targetLegs: 3, weight: 0.15 },
    ],
  };

  const slots = templates[nSlips];
  const allRanked = ((pool && pool.ranked_candidates) || []).filter((c) => isFutureMatch(c, today, 7));
  const usedMatches = new Set();

  const legMatchKey = (c) =>
    c && c.match_id != null
      ? `id:${c.match_id}`
      : `m:${String(c?.match || "").toLowerCase()}|${String(c?.match_date || "").slice(0, 10)}`;

  const built = [];
  for (const slot of slots) {
    const strictPool = ((pool && pool.profile_singles && pool.profile_singles[slot.profile]) || []).filter(
      (c) => isFutureMatch(c, today, 7) && !usedMatches.has(legMatchKey(c))
    );
    const chosen = [];
    for (const c of strictPool) {
      const mk = legMatchKey(c);
      if (usedMatches.has(mk)) continue;
      usedMatches.add(mk);
      chosen.push(c);
      if (chosen.length >= slot.targetLegs) break;
    }

    if (chosen.length < slot.targetLegs) {
      const fallback = allRanked
        .filter((c) => !usedMatches.has(legMatchKey(c)))
        .sort((a, b) => {
          if (slot.profile === "conservativo") {
            return Number(b.model_prob || 0) - Number(a.model_prob || 0);
          }
          if (slot.profile === "aggressivo") {
            return Number(b.odds || 1) * Number(b.ev || 0) - Number(a.odds || 1) * Number(a.ev || 0);
          }
          return Number(b.ev || 0) - Number(a.ev || 0);
        });
      for (const c of fallback) {
        const mk = legMatchKey(c);
        if (usedMatches.has(mk)) continue;
        if (slot.profile === "conservativo" && Number(c.odds || 0) > 1.75 && chosen.length >= 1) continue;
        usedMatches.add(mk);
        chosen.push(c);
        if (chosen.length >= slot.targetLegs) break;
      }
    }

    if (chosen.length > 0) {
      built.push({ ...slot, legs: chosen });
    }
  }

  if (!built.length) {
    return { budget, numSlips: nSlips, slips: [], totalMatches: 0, expectedReturn: 0, expectedProfit: 0, weightedEvPct: 0 };
  }

  const totalWeight = built.reduce((acc, s) => acc + s.weight, 0) || 1;
  let allocated = 0;
  const slips = built.map((s, idx) => {
    let stake = Math.max(0.5, Math.round((budget * (s.weight / totalWeight)) * 100) / 100);
    if (idx === built.length - 1) {
      stake = Math.max(0.5, Math.round((budget - allocated) * 100) / 100);
    } else {
      allocated = Math.round((allocated + stake) * 100) / 100;
    }
    let totalOdds = 1.0;
    let totalProb = 1.0;
    for (const lg of s.legs) {
      totalOdds *= Math.max(1.01, Number(lg.odds) || 1.01);
      totalProb *= Math.max(0.01, Number(lg.model_prob) || 0.5);
    }
    const payout = Math.round(stake * totalOdds * 100) / 100;
    const evPct = (totalProb * totalOdds - 1.0) * 100;
    const expRet = stake * totalProb * totalOdds;
    return {
      index: idx + 1,
      key: s.key,
      label: s.label,
      profile: s.profile,
      weightPct: Math.round((s.weight / totalWeight) * 100),
      stakeEur: stake,
      totalOdds: Math.round(totalOdds * 100) / 100,
      combinedProbPct: Math.round(totalProb * 1000) / 10,
      evPct: Math.round(evPct * 10) / 10,
      potentialPayout: payout,
      expectedReturn: expRet,
      legs: s.legs,
    };
  });

  const exactBudget = Math.round(slips.reduce((a, s) => a + s.stakeEur, 0) * 100) / 100;
  const expectedReturn = slips.reduce((a, s) => a + s.expectedReturn, 0);
  const expectedProfit = expectedReturn - exactBudget;
  const weightedEvPct = exactBudget > 0 ? (expectedProfit / exactBudget) * 100 : 0;

  return {
    budget: exactBudget,
    numSlips: slips.length,
    requestedSlips: nSlips,
    slips,
    totalMatches: usedMatches.size,
    expectedReturn: Math.round(expectedReturn * 100) / 100,
    expectedProfit: Math.round(expectedProfit * 100) / 100,
    weightedEvPct: Math.round(weightedEvPct * 10) / 10,
  };
}

function formatBettingPlanMessage(plan) {
  if (!plan || !plan.slips || !plan.slips.length) {
    return (
      "⏳ <b>Nessun piano generabile al momento</b>.\n" +
      "Non ci sono abbastanza eventi futuri +EV nel pool attuale. Riprova dopo il prossimo aggiornamento."
    );
  }
  const lines = [
    `🎯 <b>PIANO DI ALLOCAZIONE +EV (${plan.numSlips} Schedine · ${plan.budget.toFixed(2)} €)</b>`,
    `<i>${plan.totalMatches} partite distinte · 0 sovrapposizioni tra schedine</i>`,
    "",
  ];
  for (const s of plan.slips) {
    lines.push(
      `<b>${s.index}. ${s.label}</b> — <b>${s.stakeEur.toFixed(2)} €</b> (${s.weightPct}%) · Quota <b>${s.totalOdds.toFixed(2)}</b> → 🏆 <b>${s.potentialPayout.toFixed(2)} €</b> (EV ${s.evPct >= 0 ? "+" : ""}${s.evPct.toFixed(1)}%)`
    );
    for (const lg of s.legs) {
      const dt = formatDateIt(lg.match_date, lg.kickoff_time);
      lines.push(
        `   • ${escapeHtml(lg.match)} (${escapeHtml(dt)}) → <code>${escapeHtml(humanizeSelection(lg))}</code> @ <b>${Number(lg.odds).toFixed(2)}</b>`
      );
    }
    lines.push("");
  }

  const bestCover = plan.slips.find((s) => s.potentialPayout >= plan.budget);
  const coverText = bestCover
    ? `Basta centrare la <b>Schedina ${bestCover.index}</b> (${bestCover.potentialPayout.toFixed(2)} €) per coprire l'intero piano.`
    : `Centrando le prime 2 schedine chiudi il ciclo in profitto.`;

  lines.push("━━━━━━━━━━━━━━━━━━━━");
  lines.push(
    `📈 <b>Valore Atteso del Ciclo:</b> ${plan.weightedEvPct >= 0 ? "+" : ""}${plan.weightedEvPct.toFixed(1)}% (${plan.expectedProfit >= 0 ? "+" : ""}${plan.expectedProfit.toFixed(2)} € teorici)`
  );
  lines.push(`🎯 <b>Copertura:</b> ${coverText}`);
  lines.push(
    `🧭 <b>Disciplina:</b> mantieni il budget costante (mai raddoppiare dopo una perdita). Per un importo su misura scrivi <code>/piano 35</code> o <code>/piano 50 4</code>.`
  );
  lines.push(DISCLAIMER);
  return lines.join("\n");
}

function buildBettingPlanKeyboard(plan) {
  const b = Number(plan?.budget || 20);
  const n = Number(plan?.requestedSlips || plan?.numSlips || 3);
  const bStr = Number.isInteger(b) ? String(b) : b.toFixed(2);
  return {
    inline_keyboard: [
      [
        { text: `${n === 2 ? "• " : ""}2 Schedine`, callback_data: `piano:cfg:${bStr}:2` },
        { text: `${n === 3 ? "• " : ""}3 Schedine`, callback_data: `piano:cfg:${bStr}:3` },
        { text: `${n === 4 ? "• " : ""}4 Schedine`, callback_data: `piano:cfg:${bStr}:4` },
      ],
      [
        { text: `${b === 10 ? "• " : ""}10 €`, callback_data: `piano:cfg:10:${n}` },
        { text: `${b === 20 ? "• " : ""}20 €`, callback_data: `piano:cfg:20:${n}` },
        { text: `${b === 50 ? "• " : ""}50 €`, callback_data: `piano:cfg:50:${n}` },
        { text: `${b === 100 ? "• " : ""}100 €`, callback_data: `piano:cfg:100:${n}` },
      ],
      [
        { text: `💾 Salva tutto il Piano (${plan?.numSlips || n} schedine)`, callback_data: `piano:save:${bStr}:${n}` },
      ],
    ],
  };
}

function formatHelp(savedStake) {
  return (
    "⚡ <b>GUIDA COMPLETA — RUNNER-01 · KRONOS // BETTING SYNDICATE</b>\n" +
    "<i>10 Campionati (Serie A, Serie B, Premier, Championship, Bundesliga, La Liga, Ligue 1, Eredivisie, Liga Portugal, Pro League) + Champions &amp; Europa League</i>\n\n" +
    "━━━━━━━━━━━━━━━━━━━━\n" +
    "🎟 <b>1. GENERARE SCHEDINE (1-Click)</b>\n" +
    "• <code>/schedina</code> — Genera la schedina <b>Smart</b> con la tua puntata predefinita (<b>" +
    savedStake.toFixed(2) +
    " €</b>).\n" +
    "• <code>/schedina 5 smart</code> — Schedina Smart puntando <b>5 €</b> esatti.\n" +
    "• <code>/schedina 5 italia</code> o <code>/schedina 5 seriea</code> — Filtra solo campionati italiani.\n" +
    "• <code>/schedina 2 superbomba</code> — Multipla da <b>9 eventi</b> puntando <b>2 €</b>.\n" +
    "• <code>/schedina 1 jackpot</code> — Multipla gigante da <b>12 eventi</b> puntando <b>1 €</b>.\n" +
    "• <code>/schedina 5 8</code> — Catena personalizzata da <b>8 eventi</b> con puntata <b>5 €</b>.\n" +
    "💡 Sotto ogni schedina trovi i pulsanti <b>➖ Rimuovi</b> / <b>➕ Aggiungi</b> evento, il filtro campionato (<b>🌍 Tutti · 🇮🇹 Italia · 🇪🇺 Esteri · 🏆 Coppe</b>) e la puntata rapida (<b>1€ · 2€ · 5€ · 10€</b>).\n\n" +
    "⚙️ <b>2. MODALITÀ MIX vs 4 PROFILI RIGIDI (CON CUT SOGLIE)</b>\n" +
    "• 🔀 <b>Mix (default)</b>: <code>/schedina</code>, <code>safe</code>, <code>smart</code>, <code>superbomba</code>, <code>jackpot</code>.\n" +
    "• 🛡 <b>Conservativo</b>: <code>/schedina conservativo</code> (quota 1.18–1.50 · EV ≥ +0.5% · 1–3 leg)\n" +
    "• ⚖️ <b>Equilibrato</b>: <code>/schedina equilibrato</code> (quota 1.45–2.20 · EV ≥ +1.0% · 1–4 leg)\n" +
    "• 🔥 <b>Aggressivo</b>: <code>/schedina aggressivo</code> (quota 2.00–3.50 · EV ≥ +2.5% · 1–4 leg)\n" +
    "• 💣 <b>Bomba</b>: <code>/schedina bomba</code> (quota 3.00–5.00 · EV ≥ +3.5% · solo leghe calibrate)\n\n" +
    "📌 <b>3. BET TRACKER &amp; ALTRI COMANDI UTILI</b>\n" +
    "• <code>/piano 25</code> o <code>/piano 50 4</code> — <b>Piano di Allocazione +EV</b>: divide il tuo budget personalizzato su 2, 3 o 4 schedine senza partite duplicate, con salvataggio in 1 click.\n" +
    "• <code>/app</code> — <b>Terminale RUNNER-01 (Mini App)</b>: costruttore schedine visuale, Piano +EV, tracker live, bilancio KPI e Radar.\n" +
    "• <code>/unlock &lt;password&gt;</code> — Sblocca l'accesso al terminale RUNNER-01 (valido su Bot e Mini App).\n" +
    "• <code>/mieschedine</code> — <b>Bet Tracker personale</b>: schedine aperte, chiuse, KPI (Win Rate, Netto €, ROI%) e dettaglio evento per evento. Premi <b>📌 Salva</b> sotto ogni schedina per ricevere la notifica automatica nel gruppo all'esito!\n" +
    "• <code>/bilancio</code> — Riepilogo rendimento personale suddiviso per profilo.\n" +
    "• <code>/match Milan conservativo</code> — <b>Miglior giocata per singola partita</b> secondo i cut del profilo (o <code>/match Milan</code> per reparti, tiratori e arbitro).\n" +
    "• <code>/singole conservativo</code> — Migliori <b>Singole +EV</b> filtrate rigorosamente per profilo (o <code>/singole 10</code> in modalità Mix).\n" +
    "• <code>/props</code> — <b>Player &amp; Team Props</b>: Tiri in Porta, Cartellini e Arbitri con Quota Min. ADM.\n" +
    "• <code>/setbudget 5</code> — Salva la tua puntata predefinita in € (così non la riscrivi ogni volta).\n" +
    "• <code>/settimana 5</code> — Mostra tutte le schedine della settimana in un colpo solo.\n" +
    "• <code>/singole 10</code> — Migliori giocate <b>Singole +EV</b> (le più profittevoli nel lungo periodo).\n" +
    "• <code>/radar</code> — <b>Value &amp; Trap Radar</b>: quote sharp, favorite trappola e squadre sottovalutate sugli xG.\n" +
    "• <code>/ask &lt;domanda&gt;</code> — Chiedi all'AI sui dati reali (max 5/giorno, es. <code>/ask come sta il Milan?</code>).\n" +
    "• <code>/partite</code> — Elenco match della settimana con xG attesi e probabilità 1/X/2.\n" +
    "• <code>/bankroll 200</code> — Ti dice quanto puntare su ogni profilo dato un bankroll totale (es. 200 €).\n" +
    "• <code>/stats</code> — Rendimento reale e trasparente (Yield, Win Rate, CLV).\n\n" +
    "📖 <b>LEGENDA VELOCE</b>\n" +
    "• <b>Quota Min. ADM</b>: la quota minima accettabile sul tuo bookmaker (SNAI, Sisal, Bet365, ecc.) per mantenere valore.\n" +
    "• <b>EV%</b>: Expected Value (vantaggio matematico stimato rispetto al bookmaker).\n" +
    "• <b>xG</b>: Expected Goals (gol attesi stimati dal modello statistico).\n" +
    "<i>Tutte le risposte del bot usano dati pre-calcolati: 0 consumo API per le richieste del gruppo.</i>"
  );
}

async function fetchJson(url) {
  const res = await fetch(url, { cf: { cacheTtl: 180, cacheEverything: true } });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

function getRomeFutureDateStr(daysAhead = 0) {
  const target = new Date(Date.now() + Number(daysAhead || 0) * 86400 * 1000);
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "Europe/Rome",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(target);
}

function getRomeDateStr() {
  return getRomeFutureDateStr(0);
}

async function checkAndReserveAskQuota(env, userId, userLimit, globalLimit) {
  const today = getRomeDateStr();
  if (!userId || !env.DATABASE_URL) {
    return { allowed: true, reserved: false, today, userRemaining: userLimit - 1, globalRemaining: globalLimit - 1 };
  }

  const check = await neonQuery(
    env,
    `SELECT
       COALESCE((SELECT ask_count FROM ask_usage WHERE usage_date = $1 AND telegram_user_id = $2), 0)::int AS user_used,
       COALESCE((SELECT SUM(ask_count) FROM ask_usage WHERE usage_date = $1), 0)::int AS global_used`,
    [today, Number(userId)]
  );

  if (!check || !check.rows || !check.rows[0]) {
    return { allowed: true, reserved: false, today, userRemaining: userLimit - 1, globalRemaining: globalLimit - 1 };
  }

  const userUsed = Number(check.rows[0].user_used || 0);
  const globalUsed = Number(check.rows[0].global_used || 0);

  if (globalUsed >= globalLimit) {
    return {
      allowed: false,
      reason: "global",
      today,
      userRemaining: Math.max(0, userLimit - userUsed),
      globalRemaining: 0,
    };
  }
  if (userUsed >= userLimit) {
    return {
      allowed: false,
      reason: "user",
      today,
      userRemaining: 0,
      globalRemaining: Math.max(0, globalLimit - globalUsed),
    };
  }

  const inc = await neonQuery(
    env,
    `INSERT INTO ask_usage (usage_date, telegram_user_id, ask_count)
     VALUES ($1, $2, 1)
     ON CONFLICT (usage_date, telegram_user_id) DO UPDATE
       SET ask_count = ask_usage.ask_count + 1
     RETURNING ask_count`,
    [today, Number(userId)]
  );
  const newUserCount = Number(inc?.rows?.[0]?.ask_count || userUsed + 1);
  return {
    allowed: true,
    reserved: Boolean(inc),
    today,
    userRemaining: Math.max(0, userLimit - newUserCount),
    globalRemaining: Math.max(0, globalLimit - (globalUsed + 1)),
  };
}

async function rollbackAskQuota(env, today, userId) {
  if (!userId || !env.DATABASE_URL) return;
  await neonQuery(
    env,
    "UPDATE ask_usage SET ask_count = GREATEST(0, ask_count - 1) WHERE usage_date = $1 AND telegram_user_id = $2",
    [today, Number(userId)]
  );
}

async function answerAskQuery(question, userId, env, weeklyUrl, ragUrl, statsUrl) {
  if (!env.GEMINI_API_KEY) {
    return "⚠️ Chiave Gemini non configurata sul Worker.";
  }

  const userLimit = Math.max(1, parseInt(env.ASK_DAILY_USER_LIMIT || "5", 10) || 5);
  const globalLimit = Math.max(1, parseInt(env.ASK_DAILY_GLOBAL_LIMIT || "50", 10) || 50);

  const quota = await checkAndReserveAskQuota(env, userId, userLimit, globalLimit);
  if (!quota.allowed) {
    if (quota.reason === "global") {
      return (
        `⛔ <b>Limite giornaliero AI del gruppo raggiunto (${globalLimit}/${globalLimit}).</b>\n` +
        "Il contatore globale si azzera automaticamente a mezzanotte (ora italiana)."
      );
    }
    return (
      `⛔ <b>Hai utilizzato tutte le tue ${userLimit} domande /ask di oggi (0/${userLimit} residue).</b>\n` +
      "Il tuo contatore personale si azzera a mezzanotte! Nel frattempo puoi usare <code>/schedina</code>, <code>/radar</code> e <code>/partite</code> senza limiti."
    );
  }

  const [pool, rag, stats] = await Promise.all([
    fetchJson(weeklyUrl).catch(() => ({})),
    fetchJson(ragUrl).catch(() => ({ teams: {} })),
    fetchJson(statsUrl).catch(() => ({})),
  ]);

  const tokens = question
    .toLowerCase()
    .split(/[^a-z0-9]+/)
    .filter((w) => w.length >= 3);

  const allTeams = rag.teams || {};
  const matchedTeams = {};
  for (const [name, info] of Object.entries(allTeams)) {
    const low = name.toLowerCase();
    if (tokens.some((t) => low.includes(t))) {
      matchedTeams[name] = info;
    }
  }

  const allMatches = pool.matches || [];
  let matchedMatches = allMatches.filter((m) =>
    tokens.some((t) => String(m.match || "").toLowerCase().includes(t))
  );
  if (!matchedMatches.length) {
    matchedMatches = allMatches.slice(0, 6);
  }

  const contextObj = {
    stats: {
      yield_pct: stats.yield_pct,
      win_rate_pct: stats.win_rate_pct,
      avg_clv_pct: stats.avg_clv_pct,
      settled_picks: stats.settled_picks,
    },
    radar: pool.radar || {},
    matches: matchedMatches.slice(0, 8),
    teams_form: matchedTeams,
    top_singles: (pool.singles || []).slice(0, 3),
  };

  const prompt =
    "Sei RUNNER-01, l'assistente quantitativo di KRONOS // BETTING SYNDICATE. Rispondi in italiano chiaro (MAX 380 caratteri) " +
    "basandoti ESCLUSIVAMENTE sui dati JSON forniti sotto. Se un dato non è presente nel JSON, dillo chiaramente senza inventare.\n\n" +
    `DOMANDA: ${question}\n` +
    `DATI: ${JSON.stringify(contextObj)}`;

  const res = await fetch(
    `https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent?key=${env.GEMINI_API_KEY}`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        contents: [{ parts: [{ text: prompt }] }],
      }),
    }
  );
  if (!res.ok) {
    if (quota.reserved) await rollbackAskQuota(env, quota.today, userId);
    return "⚠️ Servizio AI momentaneamente non disponibile, riprova tra poco.";
  }
  const data = await res.json();
  const rawAnswer = data?.candidates?.[0]?.content?.parts?.[0]?.text || "";
  const clean = rawAnswer.trim().slice(0, 420);
  if (!clean) {
    if (quota.reserved) await rollbackAskQuota(env, quota.today, userId);
    return "⚠️ Nessuna risposta generata dai dati disponibili.";
  }
  const quotaFooter =
    `\n\n🔋 <i>Domande /ask residue oggi: <b>${quota.userRemaining}/${userLimit}</b> ` +
    `(Gruppo: ${quota.globalRemaining}/${globalLimit})</i>`;
  return `🤖 <b>AI Analyst:</b>\n${escapeHtml(clean)}${quotaFooter}${DISCLAIMER}`;
}

async function tgApi(token, method, body) {
  await fetch(`https://api.telegram.org/bot${token}/${method}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

// ── Telegram Mini App REST API & HMAC initData Auth (v2.4) ───────────────────
const ALLOWED_MINI_APP_ORIGINS = new Set([
  "https://kronos-runner.pages.dev",
  "https://raz00r77.github.io",
  "http://localhost:8000",
  "http://127.0.0.1:8000",
]);

function corsHeaders(origin) {
  const allowOrigin = ALLOWED_MINI_APP_ORIGINS.has(origin) ? origin : "https://kronos-runner.pages.dev";
  return {
    "Access-Control-Allow-Origin": allowOrigin,
    "Access-Control-Allow-Methods": "GET, POST, DELETE, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type, X-Telegram-Init-Data",
    "Access-Control-Max-Age": "86400",
    Vary: "Origin",
  };
}

function jsonResponse(payload, status = 200, origin = "") {
  return new Response(JSON.stringify(payload), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      ...corsHeaders(origin),
    },
  });
}

async function verifyTelegramInitData(initDataRaw, botToken, maxAgeSeconds = 86400) {
  if (!initDataRaw || !botToken) return null;
  try {
    const params = new URLSearchParams(String(initDataRaw));
    const hash = String(params.get("hash") || "").trim().toLowerCase();
    if (!hash || !/^[0-9a-f]{64}$/.test(hash)) return null;

    const authDate = parseInt(params.get("auth_date") || "0", 10);
    if (!authDate || Math.abs(Math.floor(Date.now() / 1000) - authDate) > maxAgeSeconds) {
      return null;
    }

    const pairs = [];
    for (const [k, v] of params.entries()) {
      if (k !== "hash") pairs.push([k, v]);
    }
    pairs.sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0));
    const dataCheckString = pairs.map(([k, v]) => `${k}=${v}`).join("\n");

    const enc = new TextEncoder();
    const webAppKey = await crypto.subtle.importKey(
      "raw",
      enc.encode("WebAppData"),
      { name: "HMAC", hash: "SHA-256" },
      false,
      ["sign"]
    );
    const secretBytes = await crypto.subtle.sign("HMAC", webAppKey, enc.encode(botToken));
    const secretKey = await crypto.subtle.importKey(
      "raw",
      secretBytes,
      { name: "HMAC", hash: "SHA-256" },
      false,
      ["sign"]
    );
    const sigBytes = await crypto.subtle.sign("HMAC", secretKey, enc.encode(dataCheckString));
    const computedHex = Array.from(new Uint8Array(sigBytes))
      .map((b) => b.toString(16).padStart(2, "0"))
      .join("");

    if (computedHex.length !== hash.length) return null;
    let diff = 0;
    for (let i = 0; i < computedHex.length; i++) {
      diff |= computedHex.charCodeAt(i) ^ hash.charCodeAt(i);
    }
    if (diff !== 0) return null;

    const user = JSON.parse(params.get("user") || "null");
    if (!user || !user.id) return null;
    const displayName = user.username
      ? `@${user.username}`
      : [user.first_name, user.last_name].filter(Boolean).join(" ") || "Utente";

    return { user, displayName, authDate };
  } catch {
    return null;
  }
}

async function resolveNotifyChatId(env, userId) {
  if (env.DATABASE_URL && userId) {
    const res = await neonQuery(
      env,
      `SELECT chat_id FROM user_slips WHERE telegram_user_id = $1 AND chat_id LIKE '-%' ORDER BY id DESC LIMIT 1`,
      [String(userId)]
    );
    const found = res?.rows?.[0]?.chat_id;
    if (found) return String(found);
  }
  const allowed = String(env.ALLOWED_CHAT_IDS || "")
    .split(",")
    .map((s) => s.trim())
    .filter((s) => s.startsWith("-"));
  if (allowed.length) return allowed[0];
  return String(userId);
}

async function handleMiniAppApi(request, url, env) {
  const origin = request.headers.get("Origin") || "";
  if (request.method === "OPTIONS") {
    return new Response(null, { status: 204, headers: corsHeaders(origin) });
  }

  const path = url.pathname;
  if (request.method === "GET" && (path === "/api/public/pool" || path === "/api/public/stats")) {
    try {
      const targetUrl =
        path === "/api/public/pool"
          ? (env.WEEKLY_POOL_URL || "https://raz00r77.github.io/DABA/data/weekly_pool.json")
          : (env.STATS_JSON_URL || "https://raz00r77.github.io/DABA/data/stats.json");
      const data = await fetchJson(targetUrl);
      return jsonResponse(data, 200, origin);
    } catch {
      return jsonResponse({ ok: false, error: "Dati temporaneamente non disponibili." }, 502, origin);
    }
  }

  let bodyCache = null;
  const readJsonBody = async () => {
    if (bodyCache === null) {
      bodyCache = await request.json().catch(() => ({}));
    }
    return bodyCache;
  };

  let initDataRaw = request.headers.get("X-Telegram-Init-Data") || "";
  if (!initDataRaw && request.method === "POST") {
    const b = await readJsonBody();
    if (b && typeof b.initData === "string") {
      initDataRaw = b.initData;
    }
  }

  const auth = await verifyTelegramInitData(initDataRaw, env.TELEGRAM_BOT_TOKEN);
  if (!auth) {
    return jsonResponse(
      { ok: false, authorized: false, error: "Sessione Telegram non valida o scaduta. Riapri la Mini App da Telegram." },
      401,
      origin
    );
  }

  const userId = auth.user.id;

  try {
    // ── Auth Gate Endpoints (Cloudflare KV) ──────────────────────────────────
    if (request.method === "POST" && path === "/api/auth/status") {
      const st = await isUserAuthorized(env, userId);
      return jsonResponse(
        {
          ok: true,
          authorized: Boolean(st.authorized),
          passwordRequired: Boolean(st.passwordRequired),
          reason: st.reason || null,
          user: {
            id: userId,
            username: auth.user.username || "",
            displayName: auth.displayName,
          },
        },
        200,
        origin
      );
    }

    if (request.method === "POST" && path === "/api/auth/unlock") {
      const body = await readJsonBody();
      const expectedPwd = String(env.BOT_ACCESS_PASSWORD || "").trim();
      if (!expectedPwd) {
        return jsonResponse({ ok: true, authorized: true }, 200, origin);
      }
      const provided = String(body.password || "").trim();
      if (!provided || !constantTimeEqual(provided, expectedPwd)) {
        return jsonResponse(
          { ok: false, authorized: false, error: "Codice di sicurezza non valido." },
          403,
          origin
        );
      }
      const saved = await authorizeUserInKv(env, userId, "miniapp");
      if (!saved && !isUserWhitelistedById(userId, env)) {
        return jsonResponse(
          { ok: false, authorized: false, error: "Archivio KRONOS_AUTH_KV non collegato sul Worker." },
          500,
          origin
        );
      }
      return jsonResponse({ ok: true, authorized: true }, 200, origin);
    }

    // ── Enforce KV Authorization on all /api/me/* endpoints ──────────────────
    const authState = await isUserAuthorized(env, userId);
    if (!authState.authorized) {
      return jsonResponse(
        {
          ok: false,
          authorized: false,
          locked: true,
          error: "ACCESSO NEGATO — Inserisci il codice di sicurezza per attivare RUNNER-01.",
        },
        403,
        origin
      );
    }

    if (request.method === "GET" && path === "/api/me/bootstrap") {
      await ensureUserSlipsSchema(env);
      const [defaultStake, kpi, slipsRes] = await Promise.all([
        getUserDefaultStake(env, userId, 5),
        getUserSlipsKpi(env, userId),
        env.DATABASE_URL
          ? neonQuery(
              env,
              `SELECT * FROM user_slips WHERE telegram_user_id = $1 ORDER BY id DESC LIMIT 50`,
              [String(userId)]
            )
          : Promise.resolve({ rows: [] }),
      ]);

      const slips = slipsRes?.rows || [];
      const legsBySlip = {};
      if (slips.length && env.DATABASE_URL) {
        const slipIds = slips.map((s) => Number(s.id));
        const ph = slipIds.map((_, i) => `$${i + 1}`).join(", ");
        const legsRes = await neonQuery(
          env,
          `SELECT * FROM user_slip_legs WHERE slip_id IN (${ph}) ORDER BY id ASC`,
          slipIds
        );
        const nowMs = Date.now();
        for (const lg of legsRes?.rows || []) {
          const sid = Number(lg.slip_id);
          if (!legsBySlip[sid]) legsBySlip[sid] = [];
          legsBySlip[sid].push({
            ...lg,
            visual: getLegVisualState(lg, nowMs),
            short_selection: shortSelection(lg.market, lg.selection),
            date_it: formatDateIt(lg.match_date, lg.kickoff_time),
          });
        }
      }

      const enrichedSlips = slips.map((s) => ({
        ...s,
        legs: legsBySlip[Number(s.id)] || [],
      }));

      return jsonResponse(
        {
          ok: true,
          user: {
            id: userId,
            username: auth.user.username || "",
            displayName: auth.displayName,
          },
          defaultStake,
          kpi,
          slips: enrichedSlips,
        },
        200,
        origin
      );
    }

    if (request.method === "POST" && path === "/api/me/budget") {
      const body = await readJsonBody();
      const val = parseFloat(String(body.stakeEur ?? "").replace(",", "."));
      if (isNaN(val) || val < 0.5 || val > 50000) {
        return jsonResponse({ ok: false, error: "Importo non valido (0.50€ – 50.000€)." }, 400, origin);
      }
      const rounded = Number(val.toFixed(2));
      const ok = await saveUserDefaultStake(
        env,
        userId,
        auth.user.username || auth.user.first_name || "",
        rounded
      );
      if (!ok) {
        return jsonResponse({ ok: false, error: "Impossibile salvare il budget su Neon." }, 500, origin);
      }
      return jsonResponse({ ok: true, defaultStake: rounded }, 200, origin);
    }

    if (request.method === "POST" && path === "/api/me/slips") {
      const body = await readJsonBody();
      const rawLegs = Array.isArray(body.legs) ? body.legs : [];
      if (!rawLegs.length || rawLegs.length > 20) {
        return jsonResponse({ ok: false, error: "Seleziona tra 1 e 20 eventi validi." }, 400, origin);
      }
      for (const lg of rawLegs) {
        if (!(Number(lg?.odds) >= 1.01) || !lg?.market || !lg?.selection) {
          return jsonResponse({ ok: false, error: "Dati evento o quota non validi." }, 400, origin);
        }
      }
      const stakeEur = parseStake(body.stakeEur, 5);
      const notifyChatId = await resolveNotifyChatId(env, userId);
      const saved = await saveUserSlip(env, {
        userId,
        displayName: auth.displayName,
        chatId: notifyChatId,
        mode: String(body.mode || "mix"),
        profileName: String(body.profileName || body.mode || "mix"),
        stakeEur,
        legs: rawLegs,
      });
      if (!saved) {
        return jsonResponse({ ok: false, error: "Errore salvataggio schedina su Neon." }, 500, origin);
      }
      return jsonResponse({ ok: true, saved }, 201, origin);
    }

    if (request.method === "POST" && path === "/api/me/plan/save") {
      const body = await readJsonBody();
      const rawSlips = Array.isArray(body.slips) ? body.slips : [];
      if (!rawSlips.length || rawSlips.length > 4) {
        return jsonResponse({ ok: false, error: "Il piano deve contenere tra 1 e 4 schedine." }, 400, origin);
      }
      const notifyChatId = await resolveNotifyChatId(env, userId);
      const savedSlips = [];
      for (const s of rawSlips) {
        const legs = Array.isArray(s?.legs) ? s.legs : [];
        if (!legs.length || legs.length > 20) continue;
        const stakeEur = parseStake(s.stakeEur, 5);
        const saved = await saveUserSlip(env, {
          userId,
          displayName: auth.displayName,
          chatId: notifyChatId,
          mode: "piano",
          profileName: String(s.profileName || "piano"),
          stakeEur,
          legs,
        });
        if (saved) savedSlips.push(saved);
      }
      if (!savedSlips.length) {
        return jsonResponse({ ok: false, error: "Impossibile salvare il piano su Neon." }, 500, origin);
      }
      return jsonResponse({ ok: true, savedSlips, count: savedSlips.length }, 201, origin);
    }

    const shareMatch = path.match(/^\/api\/me\/slips\/(\d+)\/share$/);
    if (request.method === "POST" && shareMatch) {
      const slipId = parseInt(shareMatch[1], 10);
      const detail = await getUserSlipDetail(env, userId, slipId);
      if (!detail) {
        return jsonResponse({ ok: false, error: "Schedina non trovata." }, 404, origin);
      }
      const groupChatId = await resolveGroupShareChatId(env, userId);
      if (!groupChatId) {
        return jsonResponse({ ok: false, error: "Gruppo Telegram non configurato per la condivisione." }, 400, origin);
      }
      const text = formatSharedGroupSlipMessage(detail.slip, detail.legs, auth.displayName);
      await tgApi(env.TELEGRAM_BOT_TOKEN, "sendMessage", {
        chat_id: groupChatId,
        text,
        parse_mode: "HTML",
        reply_markup: {
          inline_keyboard: [[{ text: "⚡ Apri Terminale RUNNER-01", url: getMiniAppStartLink(env, "builder") }]],
        },
      });
      return jsonResponse({ ok: true, shared: true, slipId }, 200, origin);
    }

    const delMatch = path.match(/^\/api\/me\/slips\/(\d+)$/);
    if (request.method === "DELETE" && delMatch) {
      const slipId = parseInt(delMatch[1], 10);
      const res = await deleteUserSlip(env, userId, slipId);
      return jsonResponse(
        { ok: Boolean(res.ok), reason: res.reason || null },
        res.ok ? 200 : 400,
        origin
      );
    }

    return jsonResponse({ ok: false, error: "Endpoint non trovato." }, 404, origin);
  } catch {
    return jsonResponse({ ok: false, error: "Errore interno API Mini App." }, 500, origin);
  }
}

export default {
  async fetch(request, env) {
    const reqUrl = new URL(request.url);
    if (reqUrl.pathname.startsWith("/api/")) {
      return handleMiniAppApi(request, reqUrl, env);
    }

    if (request.method !== "POST") {
      return new Response("RUNNER-01 // KRONOS Betting Syndicate Webhook OK", { status: 200 });
    }

    // Security #1: Verify Telegram Webhook Secret Token header
    if (env.TELEGRAM_WEBHOOK_SECRET) {
      const hdr = request.headers.get("X-Telegram-Bot-Api-Secret-Token");
      if (hdr !== env.TELEGRAM_WEBHOOK_SECRET) {
        return new Response("Unauthorized", { status: 401 });
      }
    }

    const update = await request.json();
    const weeklyUrl = env.WEEKLY_POOL_URL || "https://raz00r77.github.io/DABA/data/weekly_pool.json";
    const statsUrl = env.STATS_JSON_URL || "https://raz00r77.github.io/DABA/data/stats.json";
    const ragUrl = env.RAG_CONTEXT_URL || "https://raz00r77.github.io/DABA/data/rag_context.json";
    const dashUrl = env.DASHBOARD_URL || "https://raz00r77.github.io/DABA/";

    // 1. Handle 1-click inline button callbacks
    if (update.callback_query) {
      const cq = update.callback_query;
      if (!isChatAllowed(cq.message?.chat, env)) {
        return new Response("Forbidden", { status: 200 });
      }
      const data = String(cq.data || "");
      const chatId = cq.message?.chat?.id;
      const msgId = cq.message?.message_id;
      const cqUserId = cq.from?.id;
      const cqAuth = await isUserAuthorized(env, cqUserId);
      if (!cqAuth.authorized) {
        await tgApi(env.TELEGRAM_BOT_TOKEN, "answerCallbackQuery", {
          callback_query_id: cq.id,
          text: "🔒 ACCESSO NEGATO — Usa /unlock <password> per attivare RUNNER-01.",
          show_alert: true,
        });
        return new Response("OK", { status: 200 });
      }
      const cqDisplayName = cq.from?.username
        ? `@${cq.from.username}`
        : [cq.from?.first_name, cq.from?.last_name].filter(Boolean).join(" ") || "Utente";

      if (data.startsWith("trk:") && chatId && msgId) {
        const [, kind, arg2, stakeStr, arg4, arg5, arg6] = data.split(":");
        const stakeEur = parseStake(stakeStr, 5);
        try {
          const pool = await fetchJson(weeklyUrl);
          let legs = [];
          let saveMode = "mix";
          let saveProfile = "mix";
          let updatedText = null;
          let updatedKb = null;

          if (kind === "m") {
            const mode = arg2 || "smart";
            const customLegs = parseInt(arg4 || "0", 10) || 0;
            const leagueFilter = arg5 || "ALL";
            const dl = normalizeDaysLimit(arg6, 7);
            const resolved = resolveSlip(pool, mode, customLegs, leagueFilter, dl);
            if (resolved?.slip?.legs?.length) {
              legs = resolved.slip.legs;
              saveMode = "mix";
              saveProfile = resolved.mode === "custom" ? `mix_${resolved.legsCount}leg` : resolved.mode;
              const saved = await saveUserSlip(env, {
                userId: cqUserId,
                displayName: cqDisplayName,
                chatId,
                mode: saveMode,
                profileName: saveProfile,
                stakeEur,
                legs,
              });
              if (saved) {
                updatedText = formatSlip(resolved.slip, stakeEur);
                updatedKb = slipKeyboard(resolved.mode, stakeEur, resolved.legsCount, resolved.maxAvail, resolved.leagueFilter, saved.id, dl);
                await tgApi(env.TELEGRAM_BOT_TOKEN, "answerCallbackQuery", {
                  callback_query_id: cq.id,
                  text: `✅ Schedina #${saved.id} salvata! Ti avviserò nel gruppo all'esito.`,
                  show_alert: false,
                });
              }
            }
          } else if (kind === "p") {
            const profKey = normalizeStrictProfile(arg2) || "conservativo";
            const leagueFilter = arg4 || "ALL";
            const customLegs = parseInt(arg5 || "0", 10) || 0;
            const dl = normalizeDaysLimit(arg6, 7);
            const resolved = resolveStrictProfileSlip(pool, profKey, leagueFilter, customLegs, dl);
            if (resolved?.slip?.legs?.length) {
              legs = resolved.slip.legs;
              saveMode = "profilo";
              saveProfile = profKey;
              const saved = await saveUserSlip(env, {
                userId: cqUserId,
                displayName: cqDisplayName,
                chatId,
                mode: saveMode,
                profileName: saveProfile,
                stakeEur,
                legs,
              });
              if (saved) {
                const rendered = formatStrictProfileSlip(pool, profKey, stakeEur, leagueFilter, customLegs, dl);
                updatedText = rendered.text;
                updatedKb = strictProfileKeyboard(profKey, stakeEur, leagueFilter, rendered.legsCount, rendered.maxAvail, saved.id, dl);
                await tgApi(env.TELEGRAM_BOT_TOKEN, "answerCallbackQuery", {
                  callback_query_id: cq.id,
                  text: `✅ Schedina #${saved.id} salvata! Ti avviserò nel gruppo all'esito.`,
                  show_alert: false,
                });
              }
            }
          }

          if (updatedText && updatedKb) {
            await tgApi(env.TELEGRAM_BOT_TOKEN, "editMessageText", {
              chat_id: chatId,
              message_id: msgId,
              text: updatedText,
              parse_mode: "HTML",
              reply_markup: updatedKb,
            });
          } else {
            await tgApi(env.TELEGRAM_BOT_TOKEN, "answerCallbackQuery", {
              callback_query_id: cq.id,
              text: "⚠️ Impossibile salvare: eventi non più disponibili o DB non raggiungibile.",
              show_alert: true,
            });
          }
        } catch {
          await tgApi(env.TELEGRAM_BOT_TOKEN, "answerCallbackQuery", {
            callback_query_id: cq.id,
            text: "⚠️ Errore durante il salvataggio della schedina.",
            show_alert: true,
          });
        }
        return new Response("OK", { status: 200 });
      }

      if (data.startsWith("ms:") && chatId && msgId) {
        const [, action, p1, p2, p3] = data.split(":");
        const miniBtn = getMiniAppButton(cq.message?.chat?.type === "private", env);
        try {
          if (action === "open" || action === "closed") {
            const idx = parseInt(p1 || "0", 10) || 0;
            const view = await loadMySlipsCarousel(env, cqUserId, action, idx, miniBtn);
            await tgApi(env.TELEGRAM_BOT_TOKEN, "answerCallbackQuery", { callback_query_id: cq.id });
            await tgApi(env.TELEGRAM_BOT_TOKEN, "editMessageText", {
              chat_id: chatId,
              message_id: msgId,
              text: view.text,
              parse_mode: "HTML",
              reply_markup: view.replyMarkup,
            });
          } else if (action === "kpi") {
            const kpi = await getUserSlipsKpi(env, cqUserId);
            const view = formatBalanceView(kpi, miniBtn);
            await tgApi(env.TELEGRAM_BOT_TOKEN, "answerCallbackQuery", { callback_query_id: cq.id });
            await tgApi(env.TELEGRAM_BOT_TOKEN, "editMessageText", {
              chat_id: chatId,
              message_id: msgId,
              text: view.text,
              parse_mode: "HTML",
              reply_markup: view.replyMarkup,
            });
          } else if (action === "view") {
            const slipId = parseInt(p1 || "0", 10) || 0;
            const backTab = p2 || "open";
            const backPage = parseInt(p3 || "0", 10) || 0;
            const detail = await getUserSlipDetail(env, cqUserId, slipId);
            if (!detail) {
              await tgApi(env.TELEGRAM_BOT_TOKEN, "answerCallbackQuery", {
                callback_query_id: cq.id,
                text: "⚠️ Schedina non trovata (solo il proprietario può aprirla).",
                show_alert: true,
              });
            } else {
              const view = formatMySlipDetailView(detail.slip, detail.legs, backTab, backPage);
              await tgApi(env.TELEGRAM_BOT_TOKEN, "answerCallbackQuery", { callback_query_id: cq.id });
              await tgApi(env.TELEGRAM_BOT_TOKEN, "editMessageText", {
                chat_id: chatId,
                message_id: msgId,
                text: view.text,
                parse_mode: "HTML",
                reply_markup: view.replyMarkup,
              });
            }
          } else if (action === "share") {
            const slipId = parseInt(p1 || "0", 10) || 0;
            const detail = await getUserSlipDetail(env, cqUserId, slipId);
            const groupChatId = await resolveGroupShareChatId(env, cqUserId);
            if (!detail || !groupChatId) {
              await tgApi(env.TELEGRAM_BOT_TOKEN, "answerCallbackQuery", {
                callback_query_id: cq.id,
                text: "⚠️ Impossibile condividere nel gruppo.",
                show_alert: true,
              });
            } else {
              const text = formatSharedGroupSlipMessage(detail.slip, detail.legs, cqDisplayName);
              await tgApi(env.TELEGRAM_BOT_TOKEN, "sendMessage", {
                chat_id: groupChatId,
                text,
                parse_mode: "HTML",
                reply_markup: {
                  inline_keyboard: [[{ text: "⚡ Apri Terminale RUNNER-01", url: getMiniAppStartLink(env, "builder") }]],
                },
              });
              await tgApi(env.TELEGRAM_BOT_TOKEN, "answerCallbackQuery", {
                callback_query_id: cq.id,
                text: `✅ Schedina #${slipId} condivisa nel gruppo!`,
              });
            }
          } else if (action === "del") {
            const slipId = parseInt(p1 || "0", 10) || 0;
            const backTab = p2 || "open";
            const backPage = parseInt(p3 || "0", 10) || 0;
            const res = await deleteUserSlip(env, cqUserId, slipId);
            await tgApi(env.TELEGRAM_BOT_TOKEN, "answerCallbackQuery", {
              callback_query_id: cq.id,
              text: res.ok ? `🗑 Schedina #${slipId} eliminata.` : `⚠️ ${res.reason}`,
              show_alert: !res.ok,
            });
            if (res.ok) {
              const view = await loadMySlipsCarousel(env, cqUserId, backTab, backPage, miniBtn);
              await tgApi(env.TELEGRAM_BOT_TOKEN, "editMessageText", {
                chat_id: chatId,
                message_id: msgId,
                text: view.text,
                parse_mode: "HTML",
                reply_markup: view.replyMarkup,
              });
            }
          }
        } catch {
          await tgApi(env.TELEGRAM_BOT_TOKEN, "answerCallbackQuery", { callback_query_id: cq.id });
        }
        return new Response("OK", { status: 200 });
      }

      await tgApi(env.TELEGRAM_BOT_TOKEN, "answerCallbackQuery", { callback_query_id: cq.id });

      if (data.startsWith("slip:") && chatId && msgId) {
        const [, mode, stakeStr, legsStr, lfRaw, daysRaw] = data.split(":");
        const stakeEur = parseStake(stakeStr, 5);
        const customLegs = parseInt(legsStr || "0", 10) || 0;
        const leagueFilter = lfRaw || "ALL";
        const dl = normalizeDaysLimit(daysRaw, 7);
        try {
          const pool = await fetchJson(weeklyUrl);
          const resolved = resolveSlip(pool, mode, customLegs, leagueFilter, dl);
          if (resolved) {
            const text = formatSlip(resolved.slip, stakeEur);
            const kb = slipKeyboard(
              resolved.mode,
              stakeEur,
              resolved.legsCount,
              resolved.maxAvail,
              resolved.leagueFilter,
              null,
              dl
            );
            await tgApi(env.TELEGRAM_BOT_TOKEN, "editMessageText", {
              chat_id: chatId,
              message_id: msgId,
              text,
              parse_mode: "HTML",
              reply_markup: kb,
            });
          } else {
            await tgApi(env.TELEGRAM_BOT_TOKEN, "editMessageText", {
              chat_id: chatId,
              message_id: msgId,
              text: `⏳ Nessun evento futuro disponibile per il filtro <b>${escapeHtml(humanizeLeague(leagueFilter))}</b> (finestra <b>${formatDaysLabel(dl)}</b>).\nProva ad allargare i filtri qui sotto.` + DISCLAIMER,
              parse_mode: "HTML",
              reply_markup: slipKeyboard("smart", stakeEur, 2, 15, leagueFilter, null, dl),
            });
          }
        } catch {}
      } else if (data.startsWith("prof:") && chatId && msgId) {
        const [, profKeyRaw, stakeStr, lfRaw, legsStr, daysRaw] = data.split(":");
        const profKey = normalizeStrictProfile(profKeyRaw) || "conservativo";
        const stakeEur = parseStake(stakeStr, 5);
        const leagueFilter = lfRaw || "ALL";
        const customLegs = parseInt(legsStr || "0", 10) || 0;
        const dl = normalizeDaysLimit(daysRaw, 7);
        try {
          const pool = await fetchJson(weeklyUrl);
          const rendered = formatStrictProfileSlip(pool, profKey, stakeEur, leagueFilter, customLegs, dl);
          await tgApi(env.TELEGRAM_BOT_TOKEN, "editMessageText", {
            chat_id: chatId,
            message_id: msgId,
            text: rendered.text,
            parse_mode: "HTML",
            reply_markup: strictProfileKeyboard(profKey, stakeEur, leagueFilter, rendered.legsCount, rendered.maxAvail, null, dl),
          });
        } catch {}
      } else if (data.startsWith("prop:") && chatId && msgId) {
        const [, category, lfRaw] = data.split(":");
        try {
          const pool = await fetchJson(weeklyUrl);
          await tgApi(env.TELEGRAM_BOT_TOKEN, "editMessageText", {
            chat_id: chatId,
            message_id: msgId,
            text: formatPropsView(pool, category || "ALL", lfRaw || "ALL"),
            parse_mode: "HTML",
            reply_markup: propsKeyboard(category || "ALL", lfRaw || "ALL"),
          });
        } catch {}
      } else if (data.startsWith("piano:") && chatId && msgId) {
        const [, action, budgetRaw, numRaw] = data.split(":");
        const budget = parseStake(budgetRaw, 20);
        const numSlips = parseInt(numRaw || "3", 10) || 3;
        try {
          const pool = await fetchJson(weeklyUrl);
          const plan = buildBettingPlan(pool, budget, numSlips);
          if (action === "save") {
            const savedIds = [];
            for (const s of plan.slips) {
              const saved = await saveUserSlip(env, {
                userId: cbUserId,
                displayName: cbDisplayName,
                chatId,
                mode: "piano",
                profileName: `piano_${s.key}`,
                stakeEur: s.stakeEur,
                legs: s.legs,
              });
              if (saved && saved.id) savedIds.push(`#${saved.id}`);
            }
            const confirmMsg = savedIds.length
              ? `✅ <b>Piano salvato su Neon!</b> (${savedIds.join(", ")}) — Tutte le schedine sono ora tracciate in <code>/mieschedine</code>.`
              : `⚠️ Impossibile salvare il piano su Neon in questo momento.`;
            await tgApi(env.TELEGRAM_BOT_TOKEN, "sendMessage", {
              chat_id: chatId,
              text: confirmMsg,
              parse_mode: "HTML",
            });
          } else {
            await tgApi(env.TELEGRAM_BOT_TOKEN, "editMessageText", {
              chat_id: chatId,
              message_id: msgId,
              text: formatBettingPlanMessage(plan),
              parse_mode: "HTML",
              reply_markup: buildBettingPlanKeyboard(plan),
            });
          }
        } catch {}
      } else if (data.startsWith("m:") && chatId && msgId) {
        const [, targetId, tab, profKey] = data.split(":");
        try {
          const pool = await fetchJson(weeklyUrl);
          const view = targetId === "list"
            ? formatMatchPicker(pool)
            : formatMatchDossierTab(pool, targetId, tab || "ov", profKey || "conservativo");
          await tgApi(env.TELEGRAM_BOT_TOKEN, "editMessageText", {
            chat_id: chatId,
            message_id: msgId,
            text: view.text,
            parse_mode: "HTML",
            reply_markup: view.replyMarkup,
          });
        } catch {}
      }
      return new Response("OK", { status: 200 });
    }

    // 2. Handle new group members welcome & text commands
    const message = update.message;
    if (!message) {
      return new Response("OK", { status: 200 });
    }

    // Security #2: Enforce ALLOWED_CHAT_IDS whitelist on group/supergroup/channel chats
    if (!isChatAllowed(message.chat, env)) {
      return new Response("OK", { status: 200 });
    }

    if (Array.isArray(message.new_chat_members) && message.new_chat_members.length > 0) {
      const humans = message.new_chat_members.filter((m) => !m.is_bot);
      if (humans.length > 0) {
        const mentions = humans
          .map((m) =>
            m.username
              ? `@${escapeHtml(m.username)}`
              : `<a href="tg://user?id=${m.id}">${escapeHtml(m.first_name || "Operatore")}</a>`
          )
          .join(", ");
        const welcomeText =
          `⚡ <b>KRONOS // BETTING SYNDICATE — Terminale RUNNER-01</b>\n\n` +
          `Benvenuto ${mentions} nel nodo di analisi quantitativa!\n\n` +
          `🔐 <b>Attivazione (una tantum):</b>\n` +
          `Invia <code>/unlock &lt;password&gt;</code> per sbloccare i comandi e la Mini App.\n\n` +
          `🎟 <b>Comandi rapidi:</b> <code>/app</code> · <code>/schedina</code> · <code>/mieschedine</code> · <code>/radar</code> · <code>/help</code>` +
          DISCLAIMER;
        await tgApi(env.TELEGRAM_BOT_TOKEN, "sendMessage", {
          chat_id: message.chat.id,
          text: welcomeText,
          parse_mode: "HTML",
          reply_markup: { inline_keyboard: [[getMiniAppButton(false, env)]] },
        });
      }
      return new Response("OK", { status: 200 });
    }

    if (!message.text) {
      return new Response("OK", { status: 200 });
    }

    const chatId = message.chat.id;
    const userId = message.from?.id;
    const username = message.from?.username || message.from?.first_name || "";
    const rawText = message.text.trim();
    if (!rawText.startsWith("/")) {
      return new Response("OK", { status: 200 });
    }

    const parts = rawText.split(/\s+/);
    let cmd = parts[0].split("@")[0].toLowerCase();
    let args = parts.slice(1);

    let reply = "";
    let replyMarkup = undefined;
    const isPrivate = message.chat?.type === "private";
    const miniBtn = getMiniAppButton(isPrivate, env);

    // Deep-link support in private chat: /start <cmd>
    if (isPrivate && cmd === "/start" && args[0]) {
      const startMap = {
        schedina: "/schedina",
        piano: "/piano",
        mieschedine: "/mieschedine",
        bilancio: "/bilancio",
        setbudget: "/setbudget",
      };
      const mapped = startMap[String(args[0]).toLowerCase()];
      if (mapped) {
        cmd = mapped;
        args = args.slice(1);
      }
    }

    try {
      // Security #3: Password unlock via Cloudflare KV (KRONOS_AUTH_KV)
      if (cmd === "/unlock" || cmd === "/auth") {
        const expectedPwd = String(env.BOT_ACCESS_PASSWORD || "").trim();
        const providedPwd = args.join(" ").trim();
        if (!expectedPwd) {
          reply = "🔓 <b>RUNNER-01</b> è già in modalità accesso aperto (nessuna password richiesta).";
          replyMarkup = { inline_keyboard: [[miniBtn]] };
        } else if (!providedPwd || !constantTimeEqual(providedPwd, expectedPwd)) {
          reply =
            "🔒 <b>CODICE ERRATO</b> — Inserisci il codice di sicurezza corretto con <code>/unlock &lt;password&gt;</code> per attivare <b>RUNNER-01</b>.";
        } else {
          const saved = await authorizeUserInKv(env, userId, "bot");
          if (saved || isUserWhitelistedById(userId, env)) {
            reply =
              "🔓 <b>ACCESSO AUTORIZZATO — RUNNER-01 ATTIVO</b>\n" +
              "<i>Profilo verificato su KRONOS // SECURITY GATE. Lo sblocco è valido sia sul Bot sia sulla Mini App.</i>\n\n" +
              "Usa <code>/schedina</code>, <code>/help</code> oppure apri direttamente il terminale qui sotto.";
            replyMarkup = { inline_keyboard: [[miniBtn]] };
          } else {
            reply =
              "⚠️ Password corretta, ma il namespace Cloudflare KV <code>KRONOS_AUTH_KV</code> non è ancora collegato al Worker.";
          }
        }
      } else {
        const userAuth = await isUserAuthorized(env, userId);
        if (!userAuth.authorized) {
          reply = ACCESS_DENIED_MSG;
        } else if (!isPrivate && isCleanGroupMode(env) && CLEAN_GROUP_CMDS.has(cmd)) {
          await ensureBotCommandsSynced(env);
          const redir = buildCleanGroupRedirect(cmd, env);
          reply = redir.text;
          replyMarkup = redir.replyMarkup;
        } else if (cmd === "/app" || (cmd === "/start" && (args[0] || "").toLowerCase() === "app")) {
          reply =
            "⚡ <b>TERMINALE RUNNER-01 — KRONOS // BETTING SYNDICATE</b>\n" +
            "Costruttore schedine visuale (Mix &amp; 4 Profili), Bet Tracker live, KPI e Radar interattivo.";
          replyMarkup = {
            inline_keyboard: [[getMiniAppButton(isPrivate, env, "⚡ Apri Terminale RUNNER-01")]],
          };
        } else if (cmd === "/start" || cmd === "/help") {
        await ensureBotCommandsSynced(env);
        const saved = await getUserDefaultStake(env, userId, 5);
        reply = formatHelp(saved);
        if (!isPrivate && isCleanGroupMode(env)) {
          const botUser = env?.BOT_USERNAME || DEFAULT_BOT_USERNAME;
          replyMarkup = {
            inline_keyboard: [
              [{ text: "⚡ Apri Terminale RUNNER-01", url: getMiniAppStartLink(env, "builder") }],
              [{ text: "🎯 Piano +EV (Mini App)", url: getMiniAppStartLink(env, "piano") }],
              [{ text: "💬 Apri Bot in Chat Privata", url: `https://t.me/${botUser}?start=schedina` }],
            ],
          };
        } else {
          replyMarkup = {
            inline_keyboard: [
              [
                { text: "🎯 Piano +EV (3 schedine)", callback_data: `piano:cfg:${Math.max(10, Math.round(saved * 4))}:3` },
              ],
              [
                { text: "🛡 Safe (2)", callback_data: `slip:safe:${saved}:0` },
                { text: "⚡ Smart (4)", callback_data: `slip:smart:${saved}:0` },
                { text: "💣 Bomba (6)", callback_data: `slip:bomba:${saved}:0` },
              ],
              [
                { text: "🔥 SuperBomba (9)", callback_data: `slip:superbomba:${saved}:0` },
                { text: "💎 Jackpot (12)", callback_data: `slip:jackpot:${saved}:0` },
              ],
              [
                { text: "📋 Le mie schedine", callback_data: "ms:open:0" },
                { text: "📊 Bilancio personale", callback_data: "ms:kpi" },
              ],
              [miniBtn],
            ],
          };
        }
      } else if (cmd === "/mieschedine" || cmd === "/tracker") {
        const initTab = (args[0] || "").toLowerCase().startsWith("chius") ? "closed" : "open";
        const view = await loadMySlipsCarousel(env, userId, initTab, 0, miniBtn);
        reply = view.text;
        replyMarkup = view.replyMarkup;
      } else if (cmd === "/bilancio") {
        const kpi = await getUserSlipsKpi(env, userId);
        const view = formatBalanceView(kpi, miniBtn);
        reply = view.text;
        replyMarkup = view.replyMarkup;
      } else if (cmd === "/setbudget") {
        const amount = parseFloat(String(args[0] || "").replace("€", "").replace(",", "."));
        if (isNaN(amount) || amount < 0.5 || amount > 50000) {
          reply = "⚠️ Usa: <code>/setbudget 5</code> per salvare la tua puntata predefinita (es. 1, 2, 5, 10 €).";
        } else {
          const ok = await saveUserDefaultStake(env, userId, username, amount);
          reply = ok
            ? `✅ Puntata predefinita salvata su Neon: <b>${amount.toFixed(2)} €</b>.\nD'ora in poi <code>/schedina</code> userà automaticamente <b>${amount.toFixed(2)} €</b>!`
            : `💼 Puntata predefinita impostata: <b>${amount.toFixed(2)} €</b>.`;
        }
      } else if (cmd === "/schedina") {
        let stakeEur = await getUserDefaultStake(env, userId, 5);
        let mode = "smart";
        let strictProfile = null;
        let forceMix = false;
        let customLegs = 0;
        let leagueFilter = "ALL";
        let daysLimit = 7;
        const numericArgs = [];

        for (const a of args) {
          const low = a.toLowerCase();
          const lfMatch = normalizeLeagueFilter(a);
          if (low === "mix" || low === "misto") {
            forceMix = true;
          } else if (low === "oggi" || low === "today") {
            daysLimit = 0;
          } else if (low === "3g" || low === "3gg" || low === "3d") {
            daysLimit = 3;
          } else if (low === "5g" || low === "5gg" || low === "5d") {
            daysLimit = 5;
          } else if (low === "7g" || low === "7gg" || low === "7d") {
            daysLimit = 7;
          } else if (low === "profilo" || low === "profile") {
            continue;
          } else if (["safe", "smart", "superbomba", "jackpot"].includes(low)) {
            mode = low;
            strictProfile = null;
          } else if (normalizeStrictProfile(low)) {
            strictProfile = normalizeStrictProfile(low);
            if (low === "bomba") mode = "bomba";
          } else if (lfMatch) {
            leagueFilter = lfMatch;
          } else if (/^\d+(leg|eventi|e)$/i.test(low)) {
            customLegs = Math.max(2, Math.min(15, parseInt(low, 10)));
            mode = "custom";
            strictProfile = null;
          } else {
            const val = parseFloat(low.replace("€", "").replace(",", "."));
            if (!isNaN(val) && val > 0) {
              numericArgs.push(val);
            }
          }
        }

        if (numericArgs.length >= 1) {
          stakeEur = parseStake(numericArgs[0], stakeEur);
        }
        if (numericArgs.length >= 2 && Number.isInteger(numericArgs[1]) && numericArgs[1] >= 2 && numericArgs[1] <= 15) {
          customLegs = numericArgs[1];
          mode = "custom";
          strictProfile = null;
        }

        const pool = await fetchJson(weeklyUrl);
        if (strictProfile && !forceMix) {
          const rendered = formatStrictProfileSlip(pool, strictProfile, stakeEur, leagueFilter, customLegs, daysLimit);
          reply = rendered.text;
          replyMarkup = strictProfileKeyboard(strictProfile, stakeEur, leagueFilter, rendered.legsCount, rendered.maxAvail, null, daysLimit);
        } else {
          const resolved = resolveSlip(pool, mode, customLegs, leagueFilter, daysLimit);
          if (!resolved) {
            reply = `⏳ Nessuna schedina futura disponibile per il filtro <b>${escapeHtml(humanizeLeague(leagueFilter))}</b> (${formatDaysLabel(daysLimit)}, aggiornamento: ${escapeHtml(pool.updated_at || "N/D")}).`;
            replyMarkup = slipKeyboard("smart", stakeEur, 2, 15, leagueFilter, null, daysLimit);
          } else {
            reply = formatSlip(resolved.slip, stakeEur);
            replyMarkup = slipKeyboard(
              resolved.mode,
              stakeEur,
              resolved.legsCount,
              resolved.maxAvail,
              resolved.leagueFilter,
              null,
              daysLimit
            );
          }
        }
      } else if (cmd === "/radar") {
        const pool = await fetchJson(weeklyUrl);
        reply = formatRadar(pool);
      } else if (cmd === "/props") {
        const pool = await fetchJson(weeklyUrl);
        let category = "ALL";
        let leagueFilter = "ALL";
        for (const a of args) {
          const low = a.toLowerCase();
          if (["tiri", "sot", "shots"].includes(low)) category = "SHOTS";
          else if (["cartellini", "gialli", "arbitri", "cards"].includes(low)) category = "CARDS";
          else {
            const lfMatch = normalizeLeagueFilter(a);
            if (lfMatch) leagueFilter = lfMatch;
          }
        }
        reply = formatPropsView(pool, category, leagueFilter);
        replyMarkup = propsKeyboard(category, leagueFilter);
      } else if (cmd === "/match") {
        const pool = await fetchJson(weeklyUrl);
        let requestedProf = null;
        const queryTokens = [];
        for (const a of args) {
          const sp = normalizeStrictProfile(a);
          if (sp && !requestedProf) {
            requestedProf = sp;
          } else {
            queryTokens.push(a);
          }
        }
        const query = queryTokens.join(" ").trim().toLowerCase();
        const todayRome = getRomeDateStr();
        const dossiers = Object.values(pool.dossiers || {}).filter((d) => isFutureMatch(d, todayRome));
        let found = null;
        if (query && dossiers.length) {
          found = dossiers.find((d) => String(d.match || "").toLowerCase().includes(query));
        }
        const view = found
          ? formatMatchDossierTab(pool, found.match_id, requestedProf ? "pick" : "ov", requestedProf || "conservativo")
          : formatMatchPicker(pool);
        reply = view.text;
        replyMarkup = view.replyMarkup;
      } else if (cmd === "/ask") {
        const question = args.join(" ").trim();
        if (!question) {
          reply = "⚠️ Scrivi una domanda dopo il comando. Es: <code>/ask come sta il Milan?</code>";
        } else {
          reply = await answerAskQuery(question, userId, env, weeklyUrl, ragUrl, statsUrl);
        }
      } else if (cmd === "/settimana") {
        const stakeEur = args[0] ? parseStake(args[0], 5) : await getUserDefaultStake(env, userId, 5);
        const pool = await fetchJson(weeklyUrl);
        const lines = [
          `📅 <b>PIANO SETTIMANALE COMPLETO</b> (Puntata base: <b>${stakeEur.toFixed(2)} €</b>)`,
          `<i>Aggiornato: ${escapeHtml(pool.updated_at)} · Match analizzati: ${pool.matches_count}</i>`,
          "",
        ];
        if (pool.singles && pool.singles.length > 0) {
          const top = pool.singles[0];
          const win = (stakeEur * Number(top.odds)).toFixed(2);
          lines.push(
            `🎯 <b>Singola Top (+EV)</b> — Puntata: <b>${stakeEur.toFixed(2)} €</b> → Vincita: <b>${win} €</b>\n` +
              `   • ${escapeHtml(top.match)}: <b>${humanizeSelection(top)}</b> @ ${top.odds}`
          );
        }
        for (const key of ["safe", "smart", "bomba", "superbomba", "jackpot"]) {
          const s = pool.presets && pool.presets[key];
          if (!s) continue;
          const win = (stakeEur * Number(s.total_odds)).toFixed(2);
          lines.push(
            `\n🎟 <b>${escapeHtml(s.profile)}</b> (${s.legs_count} eventi)\n` +
              `   • Quota <b>${s.total_odds}</b> · Puntata <b>${stakeEur.toFixed(2)} €</b> → Vincita: <b>${win} €</b>`
          );
        }
        lines.push("\n👇 <i>Tocca un profilo qui sotto per vedere la schedina completa con le giocate dettagliate:</i>");
        reply = lines.join("\n") + DISCLAIMER;
        replyMarkup = {
          inline_keyboard: [
            [
              { text: "🛡 Safe (2)", callback_data: `slip:safe:${stakeEur}:0` },
              { text: "⚡ Smart (4)", callback_data: `slip:smart:${stakeEur}:0` },
              { text: "💣 Bomba (6)", callback_data: `slip:bomba:${stakeEur}:0` },
            ],
            [
              { text: "🔥 SuperBomba (9)", callback_data: `slip:superbomba:${stakeEur}:0` },
              { text: "💎 Jackpot (12)", callback_data: `slip:jackpot:${stakeEur}:0` },
            ],
          ],
        };
      } else if (cmd === "/piano" || cmd === "/plan") {
        await ensureBotCommandsSynced(env);
        const defaultStake = await getUserDefaultStake(env, userId, 5);
        let budgetEur = Math.max(10, Math.round(defaultStake * 4 * 100) / 100);
        let numSlips = 3;
        const numericArgs = [];
        for (const a of args) {
          const val = parseFloat(String(a).replace("€", "").replace(",", "."));
          if (!isNaN(val) && val > 0) numericArgs.push(val);
        }
        if (numericArgs.length >= 1) {
          budgetEur = Math.max(1, Math.min(50000, Math.round(numericArgs[0] * 100) / 100));
        }
        if (numericArgs.length >= 2 && [2, 3, 4].includes(Math.round(numericArgs[1]))) {
          numSlips = Math.round(numericArgs[1]);
        }
        const pool = await fetchJson(weeklyUrl);
        const plan = buildBettingPlan(pool, budgetEur, numSlips);
        reply = formatBettingPlanMessage(plan);
        replyMarkup = plan.slips.length ? buildBettingPlanKeyboard(plan) : null;
      } else if (cmd === "/singole") {
        let stakeEur = await getUserDefaultStake(env, userId, 5);
        let strictProf = null;
        for (const a of args) {
          const sp = normalizeStrictProfile(a);
          if (sp) {
            strictProf = sp;
          } else {
            const val = parseFloat(String(a).replace("€", "").replace(",", "."));
            if (!isNaN(val) && val >= 0.5) stakeEur = parseStake(val, stakeEur);
          }
        }
        const pool = await fetchJson(weeklyUrl);
        const todayRome = getRomeDateStr();
        const sourceSingles = strictProf
          ? ((pool.profile_singles && pool.profile_singles[strictProf]) || [])
          : (pool.singles || []);
        const futureSingles = sourceSingles.filter((s) => isFutureMatch(s, todayRome));
        if (!futureSingles.length) {
          if (strictProf) {
            const cuts = getProfileCuts(pool, strictProf);
            reply =
              `🚫 <b>Nessuna singola qualificata per il profilo ${escapeHtml(strictProf.toUpperCase())}</b>.\n` +
              `📏 Cut richiesti: Quota ${Number(cuts.min_odds).toFixed(2)}–${Number(cuts.max_odds).toFixed(2)}, EV ≥ +${(Number(cuts.min_ev) * 100).toFixed(1)}%` +
              (cuts.require_calibrated_league ? ", solo leghe calibrate" : "") +
              ".\n<i>Nessun fallback applicato su altri profili.</i>" +
              DISCLAIMER;
          } else {
            reply = "⏳ Nessuna singola futura sopra soglia per i prossimi turni.";
          }
        } else {
          const title = strictProf
            ? `🎯 <b>SINGOLE PROFILO ${escapeHtml(strictProf.toUpperCase())}</b> (Puntata: ${stakeEur.toFixed(2)} €)`
            : `🎯 <b>MIGLIORI SINGOLE VALUE (Mix)</b> (Puntata: ${stakeEur.toFixed(2)} €)`;
          const lines = [title, ""];
          futureSingles.slice(0, 6).forEach((s, i) => {
            const win = (stakeEur * Number(s.odds)).toFixed(2);
            const reasonText = escapeHtml(humanizeReason(s));
            lines.push(
              `${i + 1}. ⚽ <b>${escapeHtml(s.match)}</b> (${escapeHtml(humanizeLeague(s.league))} · ${escapeHtml(formatDateIt(s.match_date, s.kickoff_time))})\n` +
                `   ✅ <b>Giocata: ${humanizeSelection(s)}</b>\n` +
                `   🏷 Quota: <b>${s.odds}</b> (giocabile fino a ${s.min_odds}) · Affidabilità: <b>${humanizeConfidence(s.model_prob)}</b>\n` +
                `   💵 Con <b>${stakeEur.toFixed(2)} €</b> puoi vincere <b>${win} €</b>\n` +
                `   💬 <i>${reasonText}</i>`
            );
          });
          reply = lines.join("\n") + DISCLAIMER;
        }
      } else if (cmd === "/partite") {
        const pool = await fetchJson(weeklyUrl);
        const todayRome = getRomeDateStr();
        const futureMatches = (pool.matches || []).filter((m) => isFutureMatch(m, todayRome));
        if (!futureMatches.length) {
          reply = "⏳ Nessun match futuro in palinsesto al momento.";
        } else {
          const lines = ["📋 <b>PROSSIMI MATCH IN PROGRAMMA</b>", ""];
          futureMatches.slice(0, 14).forEach((m) => {
            lines.push(
              `• (${escapeHtml(humanizeLeague(m.league))} · ${escapeHtml(formatDateIt(m.match_date, m.kickoff_time))}) <b>${escapeHtml(m.match)}</b>\n` +
                `  Probabilità 1/X/2: ${m.prob_1}% · ${m.prob_x}% · ${m.prob_2}% | Over 2.5: ${m.prob_over25}%`
            );
          });
          reply = lines.join("\n");
        }
      } else if (cmd === "/stats") {
        const stats = await fetchJson(statsUrl);
        reply =
          `📊 <b>STATISTICHE LIVE</b> (${escapeHtml(stats.updated_at)})\n\n` +
          `✅ Vinte: <b>${stats.wins}</b> | ❌ Perse: <b>${stats.losses}</b>\n` +
          `🎯 Win Rate: <b>${stats.win_rate_pct}%</b>\n` +
          `💵 Profitto: <b>${stats.total_pnl_units >= 0 ? "+" : ""}${stats.total_pnl_units}u</b>\n` +
          `📈 Yield (ROI): <b>${stats.yield_pct >= 0 ? "+" : ""}${stats.yield_pct}%</b>\n` +
          `⚖️ CLV Medio: <b>${stats.avg_clv_pct >= 0 ? "+" : ""}${stats.avg_clv_pct}%</b>\n\n` +
          `🌐 Storico Completo: ${escapeHtml(dashUrl)}`;
      } else if (cmd === "/bankroll") {
        const amount = parseStake(args[0], 200);
        const unit = (amount / 100).toFixed(2);
        reply =
          `💼 <b>Gestione Bankroll Totale (${amount.toFixed(0)} €)</b>\n` +
          `<i>Ripartizione prudenziale consigliata su 100 unità:</i>\n\n` +
          `• 1.00u = <b>${unit} €</b>\n` +
          `• 🎯 Singola Core (2.0u) = <b>${(amount * 0.02).toFixed(2)} €</b>\n` +
          `• 🛡 Safe 2 leg (2.0u) = <b>${(amount * 0.02).toFixed(2)} €</b>\n` +
          `• ⚡ Smart 4 leg (1.0u) = <b>${(amount * 0.01).toFixed(2)} €</b>\n` +
          `• 💣 Bomba 6 leg (0.4u) = <b>${(amount * 0.004).toFixed(2)} €</b>\n` +
          `• 🔥 SuperBomba 9 leg (0.2u) = <b>${(amount * 0.002).toFixed(2)} €</b>\n` +
          `• 💎 Jackpot 12 leg (0.1u) = <b>${(amount * 0.001).toFixed(2)} €</b>`;
      } else {
        return new Response("OK", { status: 200 });
      }
      }
    } catch {
      reply =
        "⚠️ Dati settimanali non ancora pubblicati su GitHub Pages. " +
        "Esegui il workflow <b>Early Value Scan</b> su GitHub Actions per generare il primo pool.";
    }

    const payload = {
      chat_id: chatId,
      text: reply,
      parse_mode: "HTML",
      reply_to_message_id: message.message_id,
    };
    if (replyMarkup) {
      payload.reply_markup = replyMarkup;
    }

    await tgApi(env.TELEGRAM_BOT_TOKEN, "sendMessage", payload);
    return new Response("OK", { status: 200 });
  },
};
