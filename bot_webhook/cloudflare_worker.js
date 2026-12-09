/**
 * Zero-cost Serverless Telegram Group & Private Bot Webhook (Cloudflare Workers).
 *
 * - ZERO external sports/odds/AI API calls on user queries (reads GitHub Pages JSON).
 * - Persists user personal budget in Neon PostgreSQL `users` table via Neon HTTP SQL API.
 * - Supports 1-click inline keyboards (`Safe`, `Smart`, `Bomba`, `➕ Aggiungi evento`, quick budgets)
 *   and `/radar` (Value & Trap Radar).
 */

const DISCLAIMER =
  "\n\n⚠️ <i>Analisi statistiche (+18). Nessuna garanzia di vincita. Gestisci sempre il bankroll.</i>";

function parseBudget(raw, fallback = 100) {
  const n = parseFloat(raw);
  if (isNaN(n) || n < 10) return fallback;
  return Math.min(n, 100000);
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

async function getUserBudget(env, userId, fallback = 100) {
  if (!userId || !env.DATABASE_URL) return fallback;
  const data = await neonQuery(
    env,
    "SELECT bankroll_eur FROM users WHERE telegram_user_id = $1 LIMIT 1",
    [Number(userId)]
  );
  const val = data?.rows?.[0]?.bankroll_eur;
  return val ? parseBudget(val, fallback) : fallback;
}

async function saveUserBudget(env, userId, username, amount) {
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
    profile: profileLabel || `CATENA ${n} EVENTI`,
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

function resolveSlip(pool, mode, budget, customLegs) {
  if (["safe", "smart", "bomba", "superbomba", "jackpot"].includes(mode) && !customLegs) {
    if (pool.presets && pool.presets[mode]) {
      return { slip: pool.presets[mode], mode, legsCount: pool.presets[mode].legs_count };
    }
  }
  const fallbackLegs = { safe: 2, smart: 4, bomba: 6, superbomba: 9, jackpot: 12 };
  const n = customLegs || fallbackLegs[mode] || 4;
  const slip = buildDynamicSlip(pool, n, `CATENA ${n} EVENTI`);
  return slip ? { slip, mode: "custom", legsCount: slip.legs_count } : null;
}

function slipKeyboard(mode, budget, legsCount, maxLegs) {
  const b = Math.round(budget);
  const cap = Math.min(15, maxLegs || 15);
  const nextN = Math.min(cap, legsCount + 1);
  const row1 = [
    { text: "🛡 Safe", callback_data: `slip:safe:${b}:0` },
    { text: "⚡ Smart", callback_data: `slip:smart:${b}:0` },
    { text: "💣 Bomba", callback_data: `slip:bomba:${b}:0` },
  ];
  const row2 = [
    { text: "🔥 SuperBomba (9)", callback_data: `slip:superbomba:${b}:0` },
    { text: "💎 Jackpot (12)", callback_data: `slip:jackpot:${b}:0` },
  ];
  const rows = [row1, row2];
  if (legsCount < cap) {
    rows.push([{ text: `➕ Aggiungi evento (${nextN} leg)`, callback_data: `slip:custom:${b}:${nextN}` }]);
  }
  rows.push([
    { text: "50€", callback_data: `slip:${mode}:50:${mode === "custom" ? legsCount : 0}` },
    { text: "100€", callback_data: `slip:${mode}:100:${mode === "custom" ? legsCount : 0}` },
    { text: "250€", callback_data: `slip:${mode}:250:${mode === "custom" ? legsCount : 0}` },
    { text: "500€", callback_data: `slip:${mode}:500:${mode === "custom" ? legsCount : 0}` },
  ]);
  return { inline_keyboard: rows };
}

function formatSlip(slip, budget) {
  const stakeEur = (budget * slip.recommended_stake_pct).toFixed(2);
  const potentialWin = (parseFloat(stakeEur) * slip.total_odds).toFixed(2);
  const evPct = (slip.expected_value * 100).toFixed(1);

  const lines = [`🎟 <b>SCHEDINA SETTIMANALE — ${slip.profile}</b>`, ""];

  slip.legs.forEach((leg, i) => {
    const badgeStr = leg.badge ? ` ${leg.badge}` : "";
    const reasonLine = leg.reason ? `\n   💡 <i>${leg.reason}</i>` : "";
    lines.push(
      `${i + 1}. ⚽ <b>${leg.match}</b> [<code>${leg.league}</code> · ${leg.match_date}]${badgeStr}\n` +
        `   📌 <b>${leg.market} ${leg.selection}</b> @ <b>${Number(leg.odds).toFixed(2)}</b> ` +
        `(Prob ${(leg.model_prob * 100).toFixed(0)}% · xG ${leg.xg})` +
        reasonLine
    );
  });

  lines.push("");
  lines.push(
    `💰 Quota Totale: <b>${Number(slip.total_odds).toFixed(2)}</b> | ` +
      `Quota Min. ADM: <b>${Number(slip.min_acceptable_odds).toFixed(2)}</b>`
  );
  lines.push(
    `📈 EV Stimato: <b>${evPct >= 0 ? "+" : ""}${evPct}%</b> | ` +
      `Prob. Combinata: <b>${(slip.combined_prob * 100).toFixed(1)}%</b>`
  );
  lines.push(
    `💵 Puntata (su ${budget.toFixed(0)} €): <b>${stakeEur} €</b> (${slip.recommended_stake_units}u) ` +
      `→ Vincita pot.: <b>${potentialWin} €</b>`
  );

  return lines.join("\n") + DISCLAIMER;
}

function formatRadar(pool) {
  const radar = pool.radar || {};
  const lines = [
    "📡 <b>VALUE &amp; TRAP RADAR</b>",
    `<i>Aggiornato: ${pool.updated_at || "N/D"}</i>`,
    "",
  ];

  const sharps = radar.sharp_signals || [];
  lines.push("💎 <b>Sharp Money vs Quote EU/ADM:</b>");
  if (sharps.length) {
    sharps.slice(0, 4).forEach((s) => {
      const edge = s.sharp_edge_pct !== null && s.sharp_edge_pct !== undefined ? ` · Sharp ${s.sharp_edge_pct > 0 ? "+" : ""}${s.sharp_edge_pct}%` : "";
      lines.push(`• [<code>${s.league}</code>] <b>${s.match}</b> → <b>${s.selection}</b> @ ${s.odds} (EV +${s.ev_pct}%${edge})`);
    });
  } else {
    lines.push("• Nessuna discrepanza sharp rilevata al momento.");
  }

  const traps = radar.trap_alerts || [];
  lines.push("\n⚠️ <b>Trap Alert (Favorite sopravvalutate):</b>");
  if (traps.length) {
    traps.slice(0, 4).forEach((t) => {
      lines.push(`• [<code>${t.league}</code>] <b>${t.match}</b> (${t.selection}) — ${t.reason}`);
    });
  } else {
    lines.push("• Nessuna trappola evidente sul palinsesto.");
  }

  const under = radar.undervalued_teams || [];
  const over = radar.overperforming_teams || [];
  if (under.length || over.length) {
    lines.push("\n📊 <b>Indice xG Luck / Regressione (ultime 6):</b>");
    if (under.length) {
      lines.push("📈 <i>Sottovalutate (xG &gt;&gt; Gol):</i> " + under.map((u) => `${u.team} (+${u.xg_diff} xG)`).join(", "));
    }
    if (over.length) {
      lines.push("📉 <i>Over-performing (rischio calo):</i> " + over.map((o) => `${o.team} (${o.xg_diff} xG)`).join(", "));
    }
  }

  return lines.join("\n") + DISCLAIMER;
}

async function fetchJson(url) {
  const res = await fetch(url, { cf: { cacheTtl: 180, cacheEverything: true } });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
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

    const update = await request.json();
    const weeklyUrl = env.WEEKLY_POOL_URL || "https://raz00r77.github.io/DABA/data/weekly_pool.json";
    const statsUrl = env.STATS_JSON_URL || "https://raz00r77.github.io/DABA/data/stats.json";
    const dashUrl = env.DASHBOARD_URL || "https://raz00r77.github.io/DABA/";

    // 1. Handle 1-click inline button callbacks
    if (update.callback_query) {
      const cq = update.callback_query;
      const data = String(cq.data || "");
      const chatId = cq.message?.chat?.id;
      const msgId = cq.message?.message_id;

      await tgApi(env.TELEGRAM_BOT_TOKEN, "answerCallbackQuery", { callback_query_id: cq.id });

      if (data.startsWith("slip:") && chatId && msgId) {
        const [, mode, budgetStr, legsStr] = data.split(":");
        const budget = parseBudget(budgetStr, 100);
        const customLegs = parseInt(legsStr || "0", 10) || 0;
        try {
          const pool = await fetchJson(weeklyUrl);
          const resolved = resolveSlip(pool, mode, budget, customLegs);
          if (resolved) {
            const text = formatSlip(resolved.slip, budget);
            const kb = slipKeyboard(
              resolved.mode,
              budget,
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
        } catch {
          // ignore stale callback
        }
      }
      return new Response("OK", { status: 200 });
    }

    // 2. Handle text commands
    const message = update.message;
    if (!message || !message.text) {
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
        const saved = await getUserBudget(env, userId, 100);
        reply =
          "⚽ <b>Deep Analysis Betting Bot</b>\n" +
          "<i>Serie A, Serie B, Premier League, Bundesliga &amp; Coppe Europee</i>\n\n" +
          "Comandi rapidi (0 chiamate API per query):\n" +
          "• <code>/schedina [budget] [safe|smart|bomba|superbomba|jackpot|N]</code> — Schedina 1-click (fino a 15 leg)\n" +
          `• <code>/setbudget [euro]</code> — Salva il tuo bankroll su Neon (attuale: <b>${saved.toFixed(0)} €</b>)\n` +
          "• <code>/radar</code> — Sharp Money, Trap Alert &amp; Indice xG Luck\n" +
          "• <code>/settimana [budget]</code> — Piano settimanale multi-importo\n" +
          "• <code>/singole [budget]</code> — Migliori Singole Value (+EV)\n" +
          "• <code>/partite</code> — Match della settimana con xG e probabilità\n" +
          "• <code>/stats</code> — Yield, Win Rate e CLV live";
        replyMarkup = {
          inline_keyboard: [
            [
              { text: "🛡 Safe", callback_data: `slip:safe:${Math.round(saved)}:0` },
              { text: "⚡ Smart", callback_data: `slip:smart:${Math.round(saved)}:0` },
              { text: "💣 Bomba", callback_data: `slip:bomba:${Math.round(saved)}:0` },
            ],
            [
              { text: "🔥 SuperBomba (9)", callback_data: `slip:superbomba:${Math.round(saved)}:0` },
              { text: "💎 Jackpot (12)", callback_data: `slip:jackpot:${Math.round(saved)}:0` },
            ],
          ],
        };
      } else if (cmd === "/setbudget") {
        const amount = parseFloat(args[0]);
        if (isNaN(amount) || amount < 10 || amount > 100000) {
          reply = "⚠️ Usa: <code>/setbudget 300</code> (importo tra 10 € e 100.000 €).";
        } else {
          const ok = await saveUserBudget(env, userId, username, amount);
          const unit = (amount / 100).toFixed(2);
          reply = ok
            ? `✅ Budget personale salvato su Neon: <b>${amount.toFixed(0)} €</b> (1.00u = <b>${unit} €</b>).\nOra puoi usare <code>/schedina</code> o <code>/settimana</code> senza riscriverlo!`
            : `💼 Budget impostato per la sessione: <b>${amount.toFixed(0)} €</b> (1u = ${unit} €).`;
        }
      } else if (cmd === "/schedina") {
        let budget = await getUserBudget(env, userId, 100);
        let mode = "smart";
        let customLegs = 0;

        for (const a of args) {
          const low = a.toLowerCase();
          if (["safe", "smart", "bomba", "superbomba", "jackpot"].includes(low)) {
            mode = low;
          } else if (!isNaN(parseFloat(a))) {
            const val = parseFloat(a);
            if (val >= 2 && val <= 15 && Number.isInteger(val) && args.length >= 2) {
              customLegs = val;
              mode = "custom";
            } else if (val >= 16) {
              budget = parseBudget(val, budget);
            } else if (val >= 2 && val <= 15 && Number.isInteger(val)) {
              customLegs = val;
              mode = "custom";
            }
          }
        }

        const pool = await fetchJson(weeklyUrl);
        const resolved = resolveSlip(pool, mode, budget, customLegs);
        if (!resolved) {
          reply = `⏳ Nessuna schedina disponibile al momento (aggiornamento: ${pool.updated_at || "N/D"}).`;
        } else {
          reply = formatSlip(resolved.slip, budget);
          replyMarkup = slipKeyboard(
            resolved.mode,
            budget,
            resolved.legsCount,
            (pool.ranked_candidates || []).length
          );
        }
      } else if (cmd === "/radar") {
        const pool = await fetchJson(weeklyUrl);
        reply = formatRadar(pool);
      } else if (cmd === "/settimana") {
        const budget = args[0] ? parseBudget(args[0], 100) : await getUserBudget(env, userId, 100);
        const pool = await fetchJson(weeklyUrl);
        const lines = [
          `📅 <b>PIANO SETTIMANALE STRUTTURATO</b> (Budget: <b>${budget.toFixed(0)} €</b>)`,
          `<i>Aggiornato: ${pool.updated_at} · Match analizzati: ${pool.matches_count}</i>`,
          "",
        ];
        if (pool.singles && pool.singles.length > 0) {
          const top = pool.singles[0];
          const eur = (budget * top.recommended_stake_pct).toFixed(2);
          lines.push(
            `🎯 <b>1. Singola Core (+EV)</b> — Puntata: <b>${eur} €</b> (${top.recommended_stake_units}u)\n` +
              `   • ${top.match}: <b>${top.market} ${top.selection}</b> @ ${top.odds} (EV +${(top.ev * 100).toFixed(1)}%)\n` +
              (top.reason ? `   💡 <i>${top.reason}</i>` : "")
          );
        }
        for (const key of ["safe", "smart", "bomba", "superbomba", "jackpot"]) {
          const s = pool.presets && pool.presets[key];
          if (!s) continue;
          const eur = (budget * s.recommended_stake_pct).toFixed(2);
          const legList = s.legs.map((l) => `${l.match} (${l.selection})`).join(" + ");
          lines.push(
            `\n🎟 <b>${s.profile}</b> — Puntata: <b>${eur} €</b> (${s.recommended_stake_units}u)\n` +
              `   • Quota <b>${s.total_odds}</b> · ${legList}`
          );
        }
        reply = lines.join("\n") + DISCLAIMER;
        replyMarkup = {
          inline_keyboard: [
            [
              { text: "🛡 Safe", callback_data: `slip:safe:${Math.round(budget)}:0` },
              { text: "⚡ Smart", callback_data: `slip:smart:${Math.round(budget)}:0` },
              { text: "💣 Bomba", callback_data: `slip:bomba:${Math.round(budget)}:0` },
            ],
            [
              { text: "🔥 SuperBomba (9)", callback_data: `slip:superbomba:${Math.round(budget)}:0` },
              { text: "💎 Jackpot (12)", callback_data: `slip:jackpot:${Math.round(budget)}:0` },
            ],
          ],
        };
      } else if (cmd === "/singole") {
        const budget = args[0] ? parseBudget(args[0], 100) : await getUserBudget(env, userId, 100);
        const pool = await fetchJson(weeklyUrl);
        if (!pool.singles || pool.singles.length === 0) {
          reply = "⏳ Nessuna singola +EV sopra soglia per i match di questa settimana.";
        } else {
          const lines = [`🎯 <b>MIGLIORI SINGOLE VALUE (+EV)</b> (Budget: ${budget.toFixed(0)} €)`, ""];
          pool.singles.forEach((s, i) => {
            const eur = (budget * s.recommended_stake_pct).toFixed(2);
            const reasonLine = s.reason ? `\n   💡 <i>${s.reason}</i>` : "";
            lines.push(
              `${i + 1}. ⚽ <b>${s.match}</b> [<code>${s.league}</code>]\n` +
                `   📌 <b>${s.market} ${s.selection}</b> @ <b>${s.odds}</b> (Min ADM: ${s.min_odds})\n` +
                `   📈 EV: <b>+${(s.ev * 100).toFixed(1)}%</b> | Stake: <b>${eur} €</b> (${s.recommended_stake_units}u)` +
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
              `• [<code>${m.league}</code>] <b>${m.match}</b> (${m.match_date})\n` +
                `  xG: <code>${m.xg}</code> | 1: ${m.prob_1}% · X: ${m.prob_x}% · 2: ${m.prob_2}% · O2.5: ${m.prob_over25}%`
            );
          });
          reply = lines.join("\n");
        }
      } else if (cmd === "/stats") {
        const stats = await fetchJson(statsUrl);
        reply =
          `📊 <b>STATISTICHE LIVE</b> (${stats.updated_at})\n\n` +
          `✅ Vinte: <b>${stats.wins}</b> | ❌ Perse: <b>${stats.losses}</b>\n` +
          `🎯 Win Rate: <b>${stats.win_rate_pct}%</b>\n` +
          `💵 Profitto: <b>${stats.total_pnl_units >= 0 ? "+" : ""}${stats.total_pnl_units}u</b>\n` +
          `📈 Yield (ROI): <b>${stats.yield_pct >= 0 ? "+" : ""}${stats.yield_pct}%</b>\n` +
          `⚖️ CLV Medio: <b>${stats.avg_clv_pct >= 0 ? "+" : ""}${stats.avg_clv_pct}%</b>\n\n` +
          `🌐 Dashboard: ${dashUrl}`;
      } else if (cmd === "/bankroll") {
        const amount = args[0] ? parseBudget(args[0], 500) : await getUserBudget(env, userId, 500);
        const unit = (amount / 100).toFixed(2);
        reply =
          `💼 <b>Gestione Bankroll (${amount.toFixed(0)} €)</b>\n\n` +
          `• 1.00u = <b>${unit} €</b>\n` +
          `• Singola Core (2.0u) = <b>${(amount * 0.02).toFixed(2)} €</b>\n` +
          `• Schedina SAFE (2.0u) = <b>${(amount * 0.02).toFixed(2)} €</b>\n` +
          `• Schedina SMART (1.0u) = <b>${(amount * 0.01).toFixed(2)} €</b>\n` +
          `• Schedina BOMBA (0.4u) = <b>${(amount * 0.004).toFixed(2)} €</b>\n` +
          `• SUPERBOMBA 9 leg (0.2u) = <b>${(amount * 0.002).toFixed(2)} €</b>\n` +
          `• JACKPOT 12 leg (0.1u) = <b>${(amount * 0.001).toFixed(2)} €</b>`;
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
