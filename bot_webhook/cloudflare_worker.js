/**
 * Zero-cost Serverless Telegram Bot Webhook for Cloudflare Workers.
 * Reads pre-computed stats.json from GitHub Pages (no 24/7 server needed).
 *
 * Environment Variables required in Cloudflare Worker:
 * - TELEGRAM_BOT_TOKEN
 * - STATS_JSON_URL (e.g. https://<user>.github.io/<repo>/data/stats.json)
 * - DASHBOARD_URL  (e.g. https://<user>.github.io/<repo>/)
 */

export default {
  async fetch(request, env) {
    if (request.method !== "POST") {
      return new Response("Deep Analysis Betting Bot Webhook OK", { status: 200 });
    }

    const update = await request.json();
    const message = update.message;
    if (!message || !message.text) {
      return new Response("OK", { status: 200 });
    }

    const chatId = message.chat.id;
    const text = message.text.trim();

    let reply = "";
    if (text.startsWith("/start") || text.startsWith("/help")) {
      reply =
        "⚽ <b>Deep Analysis Betting Bot</b>\n\n" +
        "Comandi disponibili:\n" +
        "• /stats — Performance live (Yield, Win Rate, CLV)\n" +
        "• /bankroll 500 — Calcola il valore di 1 unità sul tuo budget\n" +
        "• /dashboard — Apri la dashboard interattiva";
    } else if (text.startsWith("/stats")) {
      const res = await fetch(env.STATS_JSON_URL);
      const stats = await res.json();
      reply =
        `📊 <b>STATISTICHE LIVE</b> (${stats.updated_at})\n\n` +
        `✅ Vinte: <b>${stats.wins}</b> | ❌ Perse: <b>${stats.losses}</b>\n` +
        `🎯 Win Rate: <b>${stats.win_rate_pct}%</b>\n` +
        `💵 Profitto: <b>${stats.total_pnl_units >= 0 ? "+" : ""}${stats.total_pnl_units}u</b>\n` +
        `📈 Yield (ROI): <b>${stats.yield_pct >= 0 ? "+" : ""}${stats.yield_pct}%</b>\n` +
        `⚖️ CLV Medio: <b>${stats.avg_clv_pct >= 0 ? "+" : ""}${stats.avg_clv_pct}%</b>`;
    } else if (text.startsWith("/bankroll")) {
      const parts = text.split(/\s+/);
      const amount = parseFloat(parts[1] || "500");
      if (isNaN(amount) || amount < 10) {
        reply = "⚠️ Usa: <code>/bankroll 500</code> (importo minimo 10 €).";
      } else {
        const unit = (amount / 100).toFixed(2);
        reply =
          `💼 <b>Gestione Bankroll (${amount.toFixed(0)} €)</b>\n\n` +
          `• 1.00u = <b>${unit} €</b>\n` +
          `• Singola standard (1.5u) = <b>${(amount * 0.015).toFixed(2)} €</b>\n` +
          `• Raddoppio (1.25u) = <b>${(amount * 0.0125).toFixed(2)} €</b>\n` +
          `• Schedina Smart (0.5u) = <b>${(amount * 0.005).toFixed(2)} €</b>`;
      }
    } else if (text.startsWith("/dashboard")) {
      reply = `📊 Apri la Dashboard & Calcolatore Stake:\n${env.DASHBOARD_URL}`;
    } else {
      return new Response("OK", { status: 200 });
    }

    await fetch(`https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/sendMessage`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        chat_id: chatId,
        text: reply,
        parse_mode: "HTML",
      }),
    });

    return new Response("OK", { status: 200 });
  },
};
