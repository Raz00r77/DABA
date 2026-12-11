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
    if (s === "OVER_2.5") return "Over 2.5 Gol (almeno 3 gol totali)";
    if (s === "UNDER_2.5") return "Under 2.5 Gol (massimo 2 gol totali)";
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
    if (s === "2_4") return "Multigol 2-4 (da 2 a 4 gol totali)";
  }
  if (m === "COMBO") {
    if (s === "1X_U3.5") return "Combo: 1X + Under 3.5 Gol";
    if (s === "1_O1.5") return "Combo: 1 + Over 1.5 Gol";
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
    const ms = Date.parse(String(kickoffTime));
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

function isFutureMatch(item, todayRome) {
  const d = String(item?.match_date || "").slice(0, 10);
  const maxDateRome = getRomeFutureDateStr(10);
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
  return d > todayRome;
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

function buildDynamicSlip(pool, targetLegs, profileLabel, leagueFilter = "ALL") {
  const todayRome = getRomeDateStr();
  const candidates = (pool.ranked_candidates || []).filter(
    (c) => isFutureMatch(c, todayRome) && matchesLeagueFilter(c, leagueFilter)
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

  const filterTag = leagueFilter && leagueFilter !== "ALL" ? ` · ${humanizeLeague(leagueFilter)}` : "";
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

function resolveSlip(pool, mode, customLegs, leagueFilter = "ALL") {
  const todayRome = getRomeDateStr();
  const lf = String(leagueFilter || "ALL").toUpperCase();
  const futurePoolCount = (pool.ranked_candidates || []).filter(
    (c) => isFutureMatch(c, todayRome) && matchesLeagueFilter(c, lf)
  ).length;

  if (lf === "ALL" && ["safe", "smart", "bomba", "superbomba", "jackpot"].includes(mode) && !customLegs) {
    const preset = pool.presets && pool.presets[mode];
    if (preset && preset.legs && preset.legs.length > 0 && preset.legs.every((l) => isFutureMatch(l, todayRome))) {
      return { slip: preset, mode, legsCount: preset.legs_count, leagueFilter: lf, maxAvail: Math.max(preset.legs_count, futurePoolCount) };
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
  const slip = buildDynamicSlip(pool, n, label, lf);
  return slip
    ? { slip, mode: customLegs ? "custom" : mode, legsCount: slip.legs_count, leagueFilter: lf, maxAvail: futurePoolCount }
    : null;
}

function slipKeyboard(mode, stakeEur, legsCount, maxLegs, leagueFilter = "ALL") {
  const s = Number(stakeEur);
  const lf = String(leagueFilter || "ALL").toUpperCase();
  const cap = Math.min(15, maxLegs || 15);
  const lTag = mode === "custom" ? legsCount : 0;

  const row1 = [
    { text: "🛡 Safe (2)", callback_data: `slip:safe:${s}:0:${lf}` },
    { text: "⚡ Smart (4)", callback_data: `slip:smart:${s}:0:${lf}` },
    { text: "💣 Bomba (6)", callback_data: `slip:bomba:${s}:0:${lf}` },
  ];
  const row2 = [
    { text: "🔥 SuperBomba (9)", callback_data: `slip:superbomba:${s}:0:${lf}` },
    { text: "💎 Jackpot (12)", callback_data: `slip:jackpot:${s}:0:${lf}` },
  ];
  const rows = [row1, row2];

  const adjustRow = [];
  if (legsCount > 2) {
    const prevN = legsCount - 1;
    adjustRow.push({ text: `➖ Rimuovi evento (${prevN})`, callback_data: `slip:custom:${s}:${prevN}:${lf}` });
  }
  if (legsCount < cap) {
    const nextN = Math.min(cap, legsCount + 1);
    adjustRow.push({ text: `➕ Aggiungi evento (${nextN})`, callback_data: `slip:custom:${s}:${nextN}:${lf}` });
  }
  if (adjustRow.length) {
    rows.push(adjustRow);
  }

  const lgBtn = (code, label) => ({
    text: lf === code ? `✓ ${label}` : label,
    callback_data: `slip:${mode}:${s}:${lTag}:${code}`,
  });
  rows.push([
    lgBtn("ALL", "🌍 Tutti"),
    lgBtn("IT", "🇮🇹 Italia"),
    lgBtn("EU", "🇪🇺 Esteri"),
    lgBtn("CUPS", "🏆 Coppe"),
  ]);

  rows.push([
    { text: "1€", callback_data: `slip:${mode}:1:${lTag}:${lf}` },
    { text: "2€", callback_data: `slip:${mode}:2:${lTag}:${lf}` },
    { text: "5€", callback_data: `slip:${mode}:5:${lTag}:${lf}` },
    { text: "10€", callback_data: `slip:${mode}:10:${lTag}:${lf}` },
  ]);
  rows.push([
    { text: "🛡 Conservativo", callback_data: `prof:conservativo:${s}:${lf}:0` },
    { text: "⚖️ Equilibrato", callback_data: `prof:equilibrato:${s}:${lf}:0` },
  ]);
  rows.push([
    { text: "🔥 Aggressivo", callback_data: `prof:aggressivo:${s}:${lf}:0` },
    { text: "💣 Bomba (Cut)", callback_data: `prof:bomba:${s}:${lf}:0` },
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

function resolveStrictProfileSlip(pool, profKey, leagueFilter = "ALL", customLegs = 0) {
  const todayRome = getRomeDateStr();
  const lf = String(leagueFilter || "ALL").toUpperCase();
  const cuts = getProfileCuts(pool, profKey);

  // Strictly qualified events for this profile only (zero cross-profile fallback)
  let poolLegs = ((pool.profile_singles && pool.profile_singles[profKey]) || []).filter(
    (l) => isFutureMatch(l, todayRome) && matchesLeagueFilter(l, lf)
  );
  if (!poolLegs.length && lf === "ALL") {
    const prebuilt = pool.profile_slips && pool.profile_slips[profKey];
    if (prebuilt && Array.isArray(prebuilt.legs)) {
      poolLegs = prebuilt.legs.filter((l) => isFutureMatch(l, todayRome));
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

function strictProfileKeyboard(profKey, stakeEur, leagueFilter = "ALL", legsCount = 0, maxAvail = 0) {
  const s = Number(stakeEur);
  const lf = String(leagueFilter || "ALL").toUpperCase();
  const lTag = legsCount > 0 ? legsCount : 0;
  const pBtn = (k) => {
    const m = STRICT_PROFILE_META[k];
    return { text: profKey === k ? `✓ ${m.icon} ${m.short}` : `${m.icon} ${m.short}`, callback_data: `prof:${k}:${s}:${lf}:0` };
  };
  const lgBtn = (code, label) => ({
    text: lf === code ? `✓ ${label}` : label,
    callback_data: `prof:${profKey}:${s}:${code}:0`,
  });
  const rows = [
    [pBtn("conservativo"), pBtn("equilibrato")],
    [pBtn("aggressivo"), pBtn("bomba")],
  ];

  const adjustRow = [];
  if (legsCount > 1) {
    const prevN = legsCount - 1;
    adjustRow.push({ text: `➖ Rimuovi evento (${prevN})`, callback_data: `prof:${profKey}:${s}:${lf}:${prevN}` });
  }
  if (legsCount > 0 && legsCount < Math.min(15, maxAvail)) {
    const nextN = legsCount + 1;
    adjustRow.push({ text: `➕ Aggiungi evento (${nextN})`, callback_data: `prof:${profKey}:${s}:${lf}:${nextN}` });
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
    { text: "1€", callback_data: `prof:${profKey}:1:${lf}:${lTag}` },
    { text: "2€", callback_data: `prof:${profKey}:2:${lf}:${lTag}` },
    { text: "5€", callback_data: `prof:${profKey}:5:${lf}:${lTag}` },
    { text: "10€", callback_data: `prof:${profKey}:10:${lf}:${lTag}` },
  ]);
  rows.push([{ text: "🔀 Torna a Modalità Mix", callback_data: `slip:smart:${s}:0:${lf}` }]);
  return { inline_keyboard: rows };
}

function formatStrictProfileSlip(pool, profKey, stakeEur, leagueFilter = "ALL", customLegs = 0) {
  const cuts = getProfileCuts(pool, profKey);
  const meta = STRICT_PROFILE_META[profKey] || { icon: "🎯", label: profKey.toUpperCase() };
  const resolved = resolveStrictProfileSlip(pool, profKey, leagueFilter, customLegs);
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
  }

  const catTitles = { ALL: "Tutti i Mercati", SHOTS: "🎯 Tiri in Porta", CARDS: "🟨 Cartellini & Arbitro" };
  const lfLabel = leagueFilter === "ALL" ? "Tutti i Campionati" : humanizeLeague(leagueFilter);
  const lines = [
    `🔬 <b>PLAYER &amp; TEAM PROPS — ${escapeHtml(catTitles[category] || category)}</b>`,
    `<i>Filtro: ${escapeHtml(lfLabel)} · Solo gare future · Zero chiamate API extra</i>`,
    "",
  ];

  if (!items.length) {
    lines.push("⏳ Nessun segnale Player/Team Props disponibile con questo filtro al momento.");
    lines.push("<i>Assicurati di aver eseguito l'ultimo Early Value Scan v2.1 su GitHub Actions.</i>");
  } else {
    items.slice(0, 7).forEach((s, idx) => {
      const icon = String(s.prop_type || "").includes("CARD") ? "🟨" : "🎯";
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
      [cBtn("SHOTS", "🎯 Tiri in Porta"), cBtn("CARDS", "🟨 Cartellini"), cBtn("ALL", "🔥 Tutti")],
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

function formatHelp(savedStake) {
  return (
    "⚽ <b>GUIDA COMPLETA — Deep Analysis Betting Bot</b>\n" +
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
    "📌 <b>3. ALTRI COMANDI UTILI</b>\n" +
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
    "Sei l'assistente quantitativo di Deep Analysis Betting. Rispondi in italiano chiaro (MAX 380 caratteri) " +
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

export default {
  async fetch(request, env) {
    if (request.method !== "POST") {
      return new Response("Deep Analysis Betting Group Bot Webhook OK", { status: 200 });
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

      await tgApi(env.TELEGRAM_BOT_TOKEN, "answerCallbackQuery", { callback_query_id: cq.id });

      if (data.startsWith("slip:") && chatId && msgId) {
        const [, mode, stakeStr, legsStr, lfRaw] = data.split(":");
        const stakeEur = parseStake(stakeStr, 5);
        const customLegs = parseInt(legsStr || "0", 10) || 0;
        const leagueFilter = lfRaw || "ALL";
        try {
          const pool = await fetchJson(weeklyUrl);
          const resolved = resolveSlip(pool, mode, customLegs, leagueFilter);
          if (resolved) {
            const text = formatSlip(resolved.slip, stakeEur);
            const kb = slipKeyboard(
              resolved.mode,
              stakeEur,
              resolved.legsCount,
              resolved.maxAvail,
              resolved.leagueFilter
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
              text: `⏳ Nessun evento futuro disponibile per il filtro <b>${escapeHtml(humanizeLeague(leagueFilter))}</b>.\nProva a selezionare <b>🌍 Tutti</b> qui sotto.` + DISCLAIMER,
              parse_mode: "HTML",
              reply_markup: slipKeyboard("smart", stakeEur, 2, 15, leagueFilter),
            });
          }
        } catch {}
      } else if (data.startsWith("prof:") && chatId && msgId) {
        const [, profKeyRaw, stakeStr, lfRaw, legsStr] = data.split(":");
        const profKey = normalizeStrictProfile(profKeyRaw) || "conservativo";
        const stakeEur = parseStake(stakeStr, 5);
        const leagueFilter = lfRaw || "ALL";
        const customLegs = parseInt(legsStr || "0", 10) || 0;
        try {
          const pool = await fetchJson(weeklyUrl);
          const rendered = formatStrictProfileSlip(pool, profKey, stakeEur, leagueFilter, customLegs);
          await tgApi(env.TELEGRAM_BOT_TOKEN, "editMessageText", {
            chat_id: chatId,
            message_id: msgId,
            text: rendered.text,
            parse_mode: "HTML",
            reply_markup: strictProfileKeyboard(profKey, stakeEur, leagueFilter, rendered.legsCount, rendered.maxAvail),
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

    // 2. Handle text commands
    const message = update.message;
    if (!message || !message.text) {
      return new Response("OK", { status: 200 });
    }

    // Security #2: Enforce ALLOWED_CHAT_IDS whitelist on group/supergroup/channel chats
    if (!isChatAllowed(message.chat, env)) {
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
    const cmd = parts[0].split("@")[0].toLowerCase();
    const args = parts.slice(1);

    let reply = "";
    let replyMarkup = undefined;

    try {
      if (cmd === "/start" || cmd === "/help") {
        const saved = await getUserDefaultStake(env, userId, 5);
        reply = formatHelp(saved);
        replyMarkup = {
          inline_keyboard: [
            [
              { text: "🛡 Safe (2)", callback_data: `slip:safe:${saved}:0` },
              { text: "⚡ Smart (4)", callback_data: `slip:smart:${saved}:0` },
              { text: "💣 Bomba (6)", callback_data: `slip:bomba:${saved}:0` },
            ],
            [
              { text: "🔥 SuperBomba (9)", callback_data: `slip:superbomba:${saved}:0` },
              { text: "💎 Jackpot (12)", callback_data: `slip:jackpot:${saved}:0` },
            ],
          ],
        };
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
        const numericArgs = [];

        for (const a of args) {
          const low = a.toLowerCase();
          const lfMatch = normalizeLeagueFilter(a);
          if (low === "mix" || low === "misto") {
            forceMix = true;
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
          const rendered = formatStrictProfileSlip(pool, strictProfile, stakeEur, leagueFilter, customLegs);
          reply = rendered.text;
          replyMarkup = strictProfileKeyboard(strictProfile, stakeEur, leagueFilter, rendered.legsCount, rendered.maxAvail);
        } else {
          const resolved = resolveSlip(pool, mode, customLegs, leagueFilter);
          if (!resolved) {
            reply = `⏳ Nessuna schedina futura disponibile per il filtro <b>${escapeHtml(humanizeLeague(leagueFilter))}</b> (aggiornamento: ${escapeHtml(pool.updated_at || "N/D")}).`;
            replyMarkup = slipKeyboard("smart", stakeEur, 2, 15, leagueFilter);
          } else {
            reply = formatSlip(resolved.slip, stakeEur);
            replyMarkup = slipKeyboard(
              resolved.mode,
              stakeEur,
              resolved.legsCount,
              resolved.maxAvail,
              resolved.leagueFilter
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
