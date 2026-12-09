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

function buildDynamicSlip(pool, targetLegs, profileLabel) {
  const candidates = pool.ranked_candidates || [];
  if (!candidates.length) return null;

  const n = Math.max(2, Math.min(15, Math.min(targetLegs, candidates.length)));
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

  return {
    profile: profileLabel || `CATENA PERSONALIZZATA (${n} Eventi)`,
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

function resolveSlip(pool, mode, customLegs) {
  if (["safe", "smart", "bomba", "superbomba", "jackpot"].includes(mode) && !customLegs) {
    if (pool.presets && pool.presets[mode]) {
      return { slip: pool.presets[mode], mode, legsCount: pool.presets[mode].legs_count };
    }
  }
  const fallbackLegs = { safe: 2, smart: 4, bomba: 6, superbomba: 9, jackpot: 12 };
  const n = customLegs || fallbackLegs[mode] || 4;
  const slip = buildDynamicSlip(pool, n, `CATENA PERSONALIZZATA (${n} Eventi)`);
  return slip ? { slip, mode: "custom", legsCount: slip.legs_count } : null;
}

function slipKeyboard(mode, stakeEur, legsCount, maxLegs) {
  const s = Number(stakeEur);
  const cap = Math.min(15, maxLegs || 15);
  const nextN = Math.min(cap, legsCount + 1);
  const row1 = [
    { text: "🛡 Safe (2)", callback_data: `slip:safe:${s}:0` },
    { text: "⚡ Smart (4)", callback_data: `slip:smart:${s}:0` },
    { text: "💣 Bomba (6)", callback_data: `slip:bomba:${s}:0` },
  ];
  const row2 = [
    { text: "🔥 SuperBomba (9)", callback_data: `slip:superbomba:${s}:0` },
    { text: "💎 Jackpot (12)", callback_data: `slip:jackpot:${s}:0` },
  ];
  const rows = [row1, row2];
  if (legsCount < cap) {
    rows.push([{ text: `➕ Aggiungi evento (${nextN} partite)`, callback_data: `slip:custom:${s}:${nextN}` }]);
  }
  rows.push([
    { text: "1€", callback_data: `slip:${mode}:1:${mode === "custom" ? legsCount : 0}` },
    { text: "2€", callback_data: `slip:${mode}:2:${mode === "custom" ? legsCount : 0}` },
    { text: "5€", callback_data: `slip:${mode}:5:${mode === "custom" ? legsCount : 0}` },
    { text: "10€", callback_data: `slip:${mode}:10:${mode === "custom" ? legsCount : 0}` },
  ]);
  return { inline_keyboard: rows };
}

function formatSlip(slip, stakeEur) {
  const stake = Number(stakeEur);
  const potentialWin = (stake * Number(slip.total_odds)).toFixed(2);
  const netProfit = (stake * (Number(slip.total_odds) - 1)).toFixed(2);
  const evPct = (Number(slip.expected_value) * 100).toFixed(1);

  const lines = [
    `🎟 <b>SCHEDINA PRONTA — ${escapeHtml(slip.profile)}</b>`,
    `📌 <b>${slip.legs_count} eventi</b> selezionati (max 1 giocata per partita)`,
    "",
  ];

  slip.legs.forEach((leg, i) => {
    const badgeStr = leg.badge ? ` · ${escapeHtml(leg.badge)}` : "";
    const humanPick = humanizeSelection(leg);
    const reasonLine = leg.reason ? `\n   💬 <i>${escapeHtml(leg.reason)}</i>` : "";
    lines.push(
      `${i + 1}. ⚽ <b>${escapeHtml(leg.match)}</b> [<code>${escapeHtml(leg.league)}</code> · ${escapeHtml(leg.match_date)}]${badgeStr}\n` +
        `   ✅ <b>Giocata: ${humanPick}</b>\n` +
        `   🏷 Quota: <b>${Number(leg.odds).toFixed(2)}</b> (Min ADM: ${Number(leg.min_odds).toFixed(2)}) · Prob: ${(leg.model_prob * 100).toFixed(0)}% · xG: <code>${escapeHtml(leg.xg)}</code>` +
        reasonLine
    );
  });

  lines.push("");
  lines.push("━━━━━━━━━━━━━━━━━━━━");
  lines.push(
    `💰 <b>Quota Totale: ${Number(slip.total_odds).toFixed(2)}</b> (Quota Min. ADM: ${Number(slip.min_acceptable_odds).toFixed(2)})`
  );
  lines.push(
    `💵 <b>Puntata: ${stake.toFixed(2)} €</b> → 🏆 <b>Vincita Potenziale: ${potentialWin} €</b> (+${netProfit} € netti)`
  );
  lines.push(
    `📊 Prob. Combinata: <b>${(slip.combined_prob * 100).toFixed(1)}%</b> | Valore Statistico (EV): <b>${evPct >= 0 ? "+" : ""}${evPct}%</b>`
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

function formatHelp(savedStake) {
  return (
    "⚽ <b>GUIDA COMPLETA — Deep Analysis Betting Bot</b>\n" +
    "<i>Campionati coperti: Serie A, Serie B, Premier League, Bundesliga, Champions &amp; Europa League</i>\n\n" +
    "━━━━━━━━━━━━━━━━━━━━\n" +
    "🎟 <b>1. GENERARE SCHEDINE (1-Click)</b>\n" +
    "• <code>/schedina</code> — Genera la schedina <b>Smart</b> con la tua puntata predefinita (<b>" +
    savedStake.toFixed(2) +
    " €</b>).\n" +
    "• <code>/schedina 5 smart</code> — Schedina Smart puntando <b>5 €</b> esatti.\n" +
    "• <code>/schedina 2 superbomba</code> — Multipla da <b>9 eventi</b> puntando <b>2 €</b>.\n" +
    "• <code>/schedina 1 jackpot</code> — Multipla gigante da <b>12 eventi</b> puntando <b>1 €</b>.\n" +
    "• <code>/schedina 5 8</code> — Catena personalizzata da <b>8 eventi</b> con puntata <b>5 €</b>.\n" +
    "💡 Sotto ogni schedina puoi cambiare profilo, cliccare <b>➕ Aggiungi evento</b> (fino a 15) o cambiare puntata al volo (<b>1€ · 2€ · 5€ · 10€</b>).\n\n" +
    "⚙️ <b>2. PROFILI DISPONIBILI</b>\n" +
    "• 🛡 <b>Safe</b> (2 eventi · alta probabilità)\n" +
    "• ⚡ <b>Smart</b> (4 eventi · equilibrio quota/valore +EV)\n" +
    "• 💣 <b>Bomba</b> (6 eventi · moltiplicatore medio-alto)\n" +
    "• 🔥 <b>SuperBomba</b> (9 eventi · alto moltiplicatore)\n" +
    "• 💎 <b>Jackpot</b> (12 eventi · multipla gigante)\n\n" +
    "📌 <b>3. ALTRI COMANDI UTILI</b>\n" +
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

function getRomeDateStr() {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "Europe/Rome",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date());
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
        const [, mode, stakeStr, legsStr] = data.split(":");
        const stakeEur = parseStake(stakeStr, 5);
        const customLegs = parseInt(legsStr || "0", 10) || 0;
        try {
          const pool = await fetchJson(weeklyUrl);
          const resolved = resolveSlip(pool, mode, customLegs);
          if (resolved) {
            const text = formatSlip(resolved.slip, stakeEur);
            const kb = slipKeyboard(
              resolved.mode,
              stakeEur,
              resolved.legsCount,
              (pool.ranked_candidates || []).length
            );
            await tgApi(env.TELEGRAM_BOT_TOKEN, "editMessageText", {
              chat_id: chatId,
              message_id: msgId,
              text,
              parse_mode: "HTML",
              reply_markup: kb,
            });
          }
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
        let customLegs = 0;
        const numericArgs = [];

        for (const a of args) {
          const low = a.toLowerCase();
          if (["safe", "smart", "bomba", "superbomba", "jackpot"].includes(low)) {
            mode = low;
          } else if (/^\d+(leg|eventi|e)$/i.test(low)) {
            customLegs = Math.max(2, Math.min(15, parseInt(low, 10)));
            mode = "custom";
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
        }

        const pool = await fetchJson(weeklyUrl);
        const resolved = resolveSlip(pool, mode, customLegs);
        if (!resolved) {
          reply = `⏳ Nessuna schedina disponibile al momento (aggiornamento: ${escapeHtml(pool.updated_at || "N/D")}).`;
        } else {
          reply = formatSlip(resolved.slip, stakeEur);
          replyMarkup = slipKeyboard(
            resolved.mode,
            stakeEur,
            resolved.legsCount,
            (pool.ranked_candidates || []).length
          );
        }
      } else if (cmd === "/radar") {
        const pool = await fetchJson(weeklyUrl);
        reply = formatRadar(pool);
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
        const stakeEur = args[0] ? parseStake(args[0], 5) : await getUserDefaultStake(env, userId, 5);
        const pool = await fetchJson(weeklyUrl);
        if (!pool.singles || pool.singles.length === 0) {
          reply = "⏳ Nessuna singola +EV sopra soglia per i match di questa settimana.";
        } else {
          const lines = [`🎯 <b>MIGLIORI SINGOLE VALUE (+EV)</b> (Puntata: ${stakeEur.toFixed(2)} €)`, ""];
          pool.singles.forEach((s, i) => {
            const win = (stakeEur * Number(s.odds)).toFixed(2);
            const reasonLine = s.reason ? `\n   💬 <i>${escapeHtml(s.reason)}</i>` : "";
            lines.push(
              `${i + 1}. ⚽ <b>${escapeHtml(s.match)}</b> [<code>${escapeHtml(s.league)}</code>]\n` +
                `   ✅ <b>Giocata: ${humanizeSelection(s)}</b>\n` +
                `   🏷 Quota: <b>${s.odds}</b> (Min ADM: ${s.min_odds}) · EV: <b>+${(s.ev * 100).toFixed(1)}%</b>\n` +
                `   💵 Puntata: <b>${stakeEur.toFixed(2)} €</b> → Vincita pot.: <b>${win} €</b>` +
                reasonLine
            );
          });
          reply = lines.join("\n") + DISCLAIMER;
        }
      } else if (cmd === "/partite") {
        const pool = await fetchJson(weeklyUrl);
        if (!pool.matches || pool.matches.length === 0) {
          reply = "⏳ Palinsesto settimanale non ancora caricato.";
        } else {
          const lines = ["📋 <b>MATCH DELLA SETTIMANA (Modello Quantitativo)</b>", ""];
          pool.matches.slice(0, 14).forEach((m) => {
            lines.push(
              `• [<code>${escapeHtml(m.league)}</code>] <b>${escapeHtml(m.match)}</b> (${escapeHtml(m.match_date)})\n` +
                `  xG: <code>${escapeHtml(m.xg)}</code> | 1: ${m.prob_1}% · X: ${m.prob_x}% · 2: ${m.prob_2}% · Over 2.5: ${m.prob_over25}%`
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
