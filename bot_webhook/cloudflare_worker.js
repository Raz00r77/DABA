/**
 * Zero-cost Serverless Telegram Group & Private Bot Webhook (Cloudflare Workers).
 *
 * ZERO external paid/rate-limited API calls on user queries!
 * Reads only pre-computed static JSON snapshots served by GitHub Pages:
 *  - WEEKLY_POOL_URL (e.g. https://raz00r77.github.io/DABA/data/weekly_pool.json)
 *  - STATS_JSON_URL  (e.g. https://raz00r77.github.io/DABA/data/stats.json)
 *  - DASHBOARD_URL   (e.g. https://raz00r77.github.io/DABA/)
 *  - TELEGRAM_BOT_TOKEN
 */

const DISCLAIMER =
  "\n\n⚠️ <i>Analisi statistiche (+18). Nessuna garanzia di vincita. Gestisci sempre il bankroll.</i>";

function parseBudget(raw, fallback = 100) {
  const n = parseFloat(raw);
  if (isNaN(n) || n < 10) return fallback;
  return Math.min(n, 100000);
}

function formatSlip(slip, budget) {
  const stakeEur = (budget * slip.recommended_stake_pct).toFixed(2);
  const potentialWin = (parseFloat(stakeEur) * slip.total_odds).toFixed(2);
  const evPct = (slip.expected_value * 100).toFixed(1);

  const lines = [
    `🎟 <b>SCHEDINA SETTIMANALE — ${slip.profile}</b>`,
    "",
  ];

  slip.legs.forEach((leg, i) => {
    lines.push(
      `${i + 1}. ⚽ <b>${leg.match}</b> [<code>${leg.league}</code> · ${leg.match_date}]\n` +
        `   📌 <b>${leg.market} ${leg.selection}</b> @ <b>${Number(leg.odds).toFixed(2)}</b> ` +
        `(Prob ${(leg.model_prob * 100).toFixed(0)}% · xG ${leg.xg})`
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
    `💵 Puntata Consigliata (su ${budget.toFixed(0)} €): ` +
      `<b>${stakeEur} €</b> (${slip.recommended_stake_units}u) → Vincita pot.: <b>${potentialWin} €</b>`
  );

  return lines.join("\n") + DISCLAIMER;
}

async function fetchJson(url) {
  const res = await fetch(url, { cf: { cacheTtl: 180, cacheEverything: true } });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

export default {
  async fetch(request, env) {
    if (request.method !== "POST") {
      return new Response("Deep Analysis Betting Group Bot Webhook OK", { status: 200 });
    }

    const update = await request.json();
    const message = update.message;
    if (!message || !message.text) {
      return new Response("OK", { status: 200 });
    }

    const chatId = message.chat.id;
    const rawText = message.text.trim();
    if (!rawText.startsWith("/")) {
      return new Response("OK", { status: 200 });
    }

    const parts = rawText.split(/\s+/);
    const cmd = parts[0].split("@")[0].toLowerCase(); // handles /schedina@BotName in groups
    const args = parts.slice(1);

    const weeklyUrl =
      env.WEEKLY_POOL_URL || "https://raz00r77.github.io/DABA/data/weekly_pool.json";
    const statsUrl =
      env.STATS_JSON_URL || "https://raz00r77.github.io/DABA/data/stats.json";
    const dashUrl = env.DASHBOARD_URL || "https://raz00r77.github.io/DABA/";

    let reply = "";

    try {
      if (cmd === "/start" || cmd === "/help") {
        reply =
          "⚽ <b>Deep Analysis Betting Bot (Serie A &amp; B)</b>\n\n" +
          "Comandi disponibili nel gruppo (zero spreco API, dati aggiornati settimanalmente):\n" +
          "• <code>/schedina [budget] [safe|smart|bomba]</code>\n" +
          "   Es: <code>/schedina 200 smart</code> oppure <code>/schedina 500 safe</code>\n" +
          "• <code>/settimana [budget]</code> — Piano settimanale completo diviso per fasce d'importo\n" +
          "• <code>/singole [budget]</code> — Migliori Singole Value (+EV) della settimana\n" +
          "• <code>/partite</code> — Match della settimana con xG e probabilità modello\n" +
          "• <code>/bankroll [euro]</code> — Suddivisione unità sul tuo budget\n" +
          "• <code>/stats</code> — Rendimento trasparente (Yield, Win Rate, CLV)";
      } else if (cmd === "/schedina") {
        // Accept either `/schedina 200 safe` or `/schedina safe 200` or `/schedina`
        let budget = 100;
        let profile = "smart";
        for (const a of args) {
          const low = a.toLowerCase();
          if (["safe", "smart", "bomba"].includes(low)) {
            profile = low;
          } else if (!isNaN(parseFloat(a))) {
            budget = parseBudget(a, 100);
          }
        }
        const pool = await fetchJson(weeklyUrl);
        const slip = pool.presets && pool.presets[profile];
        if (!slip) {
          reply =
            `⏳ Nessuna schedina <b>${profile.toUpperCase()}</b> disponibile al momento ` +
            `(ultimo aggiornamento: ${pool.updated_at || "N/D"}). Prova <code>/settimana</code> o <code>/singole</code>.`;
        } else {
          reply = formatSlip(slip, budget);
        }
      } else if (cmd === "/settimana") {
        const budget = parseBudget(args[0], 100);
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
              `   • ${top.match}: <b>${top.market} ${top.selection}</b> @ ${top.odds} (EV +${(top.ev * 100).toFixed(1)}%)`
          );
        }
        for (const key of ["safe", "smart", "bomba"]) {
          const s = pool.presets && pool.presets[key];
          if (!s) continue;
          const eur = (budget * s.recommended_stake_pct).toFixed(2);
          const legList = s.legs.map((l) => `${l.match} (${l.selection})`).join(" + ");
          lines.push(
            `\n🎟 <b>${s.profile}</b> — Puntata: <b>${eur} €</b> (${s.recommended_stake_units}u)\n` +
              `   • Quota <b>${s.total_odds}</b> · ${legList}`
          );
        }
        lines.push(
          `\n💡 Usa <code>/schedina ${budget.toFixed(0)} safe</code>, <code>smart</code> o <code>bomba</code> per i dettagli completi.`
        );
        reply = lines.join("\n") + DISCLAIMER;
      } else if (cmd === "/singole") {
        const budget = parseBudget(args[0], 100);
        const pool = await fetchJson(weeklyUrl);
        if (!pool.singles || pool.singles.length === 0) {
          reply = "⏳ Nessuna singola +EV sopra soglia per i match di questa settimana.";
        } else {
          const lines = [
            `🎯 <b>MIGLIORI SINGOLE VALUE (+EV)</b> (Budget: ${budget.toFixed(0)} €)`,
            "",
          ];
          pool.singles.forEach((s, i) => {
            const eur = (budget * s.recommended_stake_pct).toFixed(2);
            lines.push(
              `${i + 1}. ⚽ <b>${s.match}</b> [<code>${s.league}</code>]\n` +
                `   📌 <b>${s.market} ${s.selection}</b> @ <b>${s.odds}</b> (Min ADM: ${s.min_odds})\n` +
                `   📈 EV: <b>+${(s.ev * 100).toFixed(1)}%</b> | Stake: <b>${eur} €</b> (${s.recommended_stake_units}u)`
            );
          });
          reply = lines.join("\n") + DISCLAIMER;
        }
      } else if (cmd === "/partite") {
        const pool = await fetchJson(weeklyUrl);
        if (!pool.matches || pool.matches.length === 0) {
          reply = "⏳ Palinsesto settimanale non ancora caricato.";
        } else {
          const lines = [`📋 <b>MATCH DELLA SETTIMANA (Modello Quantitativo)</b>`, ""];
          pool.matches.slice(0, 12).forEach((m) => {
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
        const amount = parseBudget(args[0], 500);
        const unit = (amount / 100).toFixed(2);
        reply =
          `💼 <b>Gestione Bankroll (${amount.toFixed(0)} €)</b>\n\n` +
          `• 1.00u = <b>${unit} €</b>\n` +
          `• Singola Core (2.0u) = <b>${(amount * 0.02).toFixed(2)} €</b>\n` +
          `• Schedina SAFE (2.0u) = <b>${(amount * 0.02).toFixed(2)} €</b>\n` +
          `• Schedina SMART (1.0u) = <b>${(amount * 0.01).toFixed(2)} €</b>\n` +
          `• Schedina BOMBA (0.4u) = <b>${(amount * 0.004).toFixed(2)} €</b>`;
      } else {
        return new Response("OK", { status: 200 });
      }
    } catch (err) {
      reply =
        "⚠️ Dati settimanali non ancora pubblicati su GitHub Pages. " +
        "Esegui il workflow <b>Early Value Scan</b> su GitHub Actions per generare il primo pool.";
    }

    await fetch(`https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/sendMessage`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        chat_id: chatId,
        text: reply,
        parse_mode: "HTML",
        reply_to_message_id: message.message_id,
      }),
    });

    return new Response("OK", { status: 200 });
  },
};
