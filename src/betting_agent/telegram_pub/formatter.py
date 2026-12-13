"""HTML message formatters for Telegram Channel broadcasts with clear Italian bet wording."""

from __future__ import annotations

import html
from typing import Any

from betting_agent.agent.schemas import DeepAnalysisReport
from betting_agent.strategy.portfolio import BetCandidate, PortfolioPick

DEFAULT_DISCLAIMER = (
    "⚠️ <i>Analisi statistiche a scopo informativo (+18). "
    "Nessuna garanzia di vincita. Gioca responsabilmente.</i>"
)


def humanize_leg_selection(leg: BetCandidate) -> str:
    m = leg.market.upper()
    s = leg.selection.upper()
    if m == "1X2":
        if s == "HOME":
            return f"Esito Finale: 1 (Vince {leg.home_team})"
        if s == "DRAW":
            return "Esito Finale: X (Pareggio)"
        if s == "AWAY":
            return f"Esito Finale: 2 (Vince {leg.away_team})"
    if m == "DOUBLE_CHANCE":
        if s == "1X":
            return f"Doppia Chance: 1X ({leg.home_team} vince o pareggia)"
        if s == "X2":
            return f"Doppia Chance: X2 ({leg.away_team} pareggia o vince)"
        if s == "12":
            return "Doppia Chance: 12 (Vince una delle due, no pareggio)"
    if m == "TOTALS":
        if s == "OVER_1.5":
            return "Over 1.5 Gol (almeno 2 gol totali)"
        if s == "UNDER_1.5":
            return "Under 1.5 Gol (massimo 1 gol totale)"
        if s == "OVER_2.5":
            return "Over 2.5 Gol (almeno 3 gol totali)"
        if s == "UNDER_2.5":
            return "Under 2.5 Gol (massimo 2 gol totali)"
        if s == "OVER_3.5":
            return "Over 3.5 Gol (almeno 4 gol totali)"
        if s == "UNDER_3.5":
            return "Under 3.5 Gol (massimo 3 gol totali)"
    if m == "BTTS":
        if s == "YES":
            return "GOL (segnano entrambe le squadre)"
        if s == "NO":
            return "NO GOL (almeno una squadra non segna)"
    if m == "DNB":
        if s == "HOME":
            return f"Draw No Bet: 1 ({leg.home_team} vince, rimborso se pareggio)"
        if s == "AWAY":
            return f"Draw No Bet: 2 ({leg.away_team} vince, rimborso se pareggio)"
    if m == "AH":
        if s == "HOME_-0.25":
            return f"Handicap Asiatico: {leg.home_team} -0.25"
        if s == "AWAY_+0.5":
            return f"Handicap Asiatico: {leg.away_team} +0.5"
    if m == "MULTIGOL":
        if s == "1_3":
            return "Multigol 1-3 (da 1 a 3 gol totali)"
        if s == "1_4":
            return "Multigol 1-4 (da 1 a 4 gol totali)"
        if s == "1_5":
            return "Multigol 1-5 (da 1 a 5 gol totali)"
        if s == "2_3":
            return "Multigol 2-3 (da 2 a 3 gol totali)"
        if s == "2_4":
            return "Multigol 2-4 (da 2 a 4 gol totali)"
        if s == "2_5":
            return "Multigol 2-5 (da 2 a 5 gol totali)"
    if m == "COMBO":
        if s == "1X_U3.5":
            return "Combo: 1X + Under 3.5 Gol"
        if s == "X2_U3.5":
            return "Combo: X2 + Under 3.5 Gol"
        if s == "1X_O1.5":
            return "Combo: 1X + Over 1.5 Gol"
        if s == "X2_O1.5":
            return "Combo: X2 + Over 1.5 Gol"
        if s == "1_O1.5":
            return "Combo: 1 + Over 1.5 Gol"
        if s == "2_O1.5":
            return "Combo: 2 + Over 1.5 Gol"
    return f"{leg.market} · {leg.selection}"


def format_pick_message(
    pick: PortfolioPick,
    report: DeepAnalysisReport | None = None,
    disclaimer: str = DEFAULT_DISCLAIMER,
) -> str:
    header_map = {
        "SINGLE": "🎯 <b>SINGOLA VALUE (+EV)</b>",
        "RADDOPPIO": "⚡ <b>RADDOPPIO ANALITICO</b>",
        "SCHEDINA": "🎟 <b>SCHEDINA SMART</b>",
    }
    header = header_map.get(pick.pick_type, f"📊 <b>{html.escape(pick.pick_type)}</b>")
    ev_pct = pick.expected_value * 100.0

    lines = [header, ""]
    for idx, leg in enumerate(pick.legs, start=1):
        prefix = f"{idx}. " if len(pick.legs) > 1 else ""
        match_lbl = html.escape(f"{leg.home_team} vs {leg.away_team}")
        mkt_lbl = html.escape(humanize_leg_selection(leg))
        lines.append(
            f"{prefix}⚽ <b>{match_lbl}</b> [<code>{html.escape(leg.league_code)}</code>]\n"
            f"   ✅ <b>Giocata: {mkt_lbl}</b>\n"
            f"   🏷 Quota: <b>{leg.odds:.2f}</b> (Prob: {leg.model_prob * 100:.1f}%)"
        )

    lines.append("")
    lines.append(
        f"💰 Quota Totale: <b>{pick.total_odds:.2f}</b> | "
        f"Quota Min. ADM: <b>{pick.min_acceptable_odds:.2f}</b>"
    )
    lines.append(
        f"📈 Edge Stimato: <b>{ev_pct:+.1f}% EV</b> | "
        f"Stake: <b>{pick.stake_units:.2f}u</b> (su 100u)"
    )

    if report:
        lines.append(
            f"🛡 Rischio: <b>{html.escape(str(report.risk_flag or ''))}</b> | "
            f"Confidenza: <b>{html.escape(str(report.confidence_label or ''))}</b>"
        )
        if report.key_factors:
            lines.append("")
            lines.append("🔍 <b>Fattori Chiave:</b>")
            for f in report.key_factors:
                f_str = ", ".join(str(x) for x in f) if isinstance(f, (list, tuple)) else str(f)
                lines.append(f"• {html.escape(f_str)}")
        if report.rationale_it:
            lines.append(f"\n🧠 <i>{html.escape(str(report.rationale_it))}</i>")

    lines.append("")
    lines.append(disclaimer)
    return "\n".join(lines)


def format_settlement_recap(summary: dict[str, Any], disclaimer: str = DEFAULT_DISCLAIMER) -> str:
    lines = [
        "📊 <b>REPORT TRASPARENZA &amp; PERFORMANCE</b>",
        "",
        f"✅ Vinte: <b>{summary.get('wins', 0)}</b> | ❌ Perse: <b>{summary.get('losses', 0)}</b> "
        f"(Win Rate: <b>{summary.get('win_rate_pct', 0.0):.1f}%</b>)",
        f"💵 Profitto Netto: <b>{summary.get('total_pnl_units', 0.0):+.2f}u</b> "
        f"su {summary.get('total_staked_units', 0.0):.2f}u giocate",
        f"📈 Yield (ROI): <b>{summary.get('yield_pct', 0.0):+.2f}%</b> | "
        f"CLV Medio: <b>{summary.get('avg_clv_pct', 0.0):+.2f}%</b>",
        f"⏳ In corso: <b>{summary.get('pending_picks', 0)}</b>",
        "",
        disclaimer,
    ]
    return "\n".join(lines)


def format_post_mortem_message(
    post_mortem_text: str,
    summary: dict[str, Any],
    disclaimer: str = DEFAULT_DISCLAIMER,
) -> str:
    lines = [
        "🧠 <b>POST-MORTEM SETTIMANALE (Analisi AI &amp; Varianza xG)</b>",
        "",
        html.escape(post_mortem_text),
        "",
        f"📈 Yield Globale: <b>{summary.get('yield_pct', 0.0):+.2f}%</b> | "
        f"Win Rate: <b>{summary.get('win_rate_pct', 0.0):.1f}%</b> | "
        f"CLV Medio: <b>{summary.get('avg_clv_pct', 0.0):+.2f}%</b>",
        "",
        disclaimer,
    ]
    return "\n".join(lines)


def format_monthly_audit_message(
    audit_report: dict[str, Any],
    disclaimer: str = DEFAULT_DISCLAIMER,
) -> str:
    lines = [
        f"🔬 <b>AUDIT MATEMATICO MENSILE</b> ({html.escape(str(audit_report.get('generated_at', '')))})",
        "",
        f"📊 Live Yield: <b>{audit_report.get('live_yield_pct', 0.0):+.2f}%</b> | "
        f"CLV Medio: <b>{audit_report.get('live_avg_clv_pct', 0.0):+.2f}%</b>",
        "",
        "⚙️ <b>Parametri Ottimali Walk-Forward per Lega:</b>",
    ]
    for lg_code, info in (audit_report.get("leagues") or {}).items():
        lines.append(
            f"• <code>{html.escape(lg_code)}</code>: "
            f"half_life=<b>{info['best_half_life_days']:.0f}g</b>, "
            f"xg_w=<b>{info['best_xg_blend_weight']:.2f}</b>, "
            f"min_ev=<b>{info['best_min_ev_single']:.3f}</b> "
            f"(LogLoss {info['log_loss_1x2']:.4f}, Yield sim. {info['yield_pct']:+.1f}%)"
        )
    lines.extend(["", disclaimer])
    return "\n".join(lines)


def format_pinned_welcome_message(dashboard_url: str) -> str:
    return (
        "📌 <b>BENVENUTI IN KRONOS // BETTING SYNDICATE — RUNNER-01</b>\n"
        "<i>Analisi quantitative + AI su 10 Campionati Europei &amp; Coppe (UCL/UEL)</i>\n\n"
        "1️⃣ <b>Accesso Sicuro</b>: sblocca il terminale una tantum con <code>/unlock &lt;password&gt;</code>.\n"
        "2️⃣ <b>Unità (1u = 1%) &amp; Quota Min. ADM</b>: ogni giocata indica stake e quota minima per mantenere vantaggio statistico (+EV).\n"
        "3️⃣ <b>Terminale &amp; Comandi</b>: usa <code>/app</code> per la Mini App visuale, oppure <code>/schedina</code>, <code>/mieschedine</code>, <code>/radar</code> e <code>/help</code>.\n\n"
        f"📊 <b>Statistiche &amp; Storico Live:</b> {html.escape(dashboard_url)}\n"
        + DEFAULT_DISCLAIMER
    )


def format_radar_channel_message(
    radar_data: dict[str, Any],
    updated_at: str = "",
    disclaimer: str = DEFAULT_DISCLAIMER,
) -> str:
    lines = [
        "📡 <b>RADAR SETTIMANALE — VALUE &amp; TRAP ALERT</b>",
        f"<i>Aggiornato: {html.escape(updated_at)}</i>" if updated_at else "",
        "",
    ]
    sharps = radar_data.get("sharp_signals") or []
    lines.append("💎 <b>Sharp Money vs Quote EU/ADM:</b>")
    if sharps:
        for s in sharps[:4]:
            lines.append(
                f"• [<code>{html.escape(str(s.get('league', '')))}</code>] "
                f"<b>{html.escape(str(s.get('match', '')))}</b> → "
                f"<b>{html.escape(str(s.get('selection', '')))}</b> @ {s.get('odds')} (EV +{s.get('ev_pct')}%)"
            )
    else:
        lines.append("• Nessuna discrepanza sharp rilevata.")

    traps = radar_data.get("trap_alerts") or []
    lines.append("\n⚠️ <b>Trap Alert (Favorite sopravvalutate):</b>")
    if traps:
        for t in traps[:4]:
            lines.append(
                f"• [<code>{html.escape(str(t.get('league', '')))}</code>] "
                f"<b>{html.escape(str(t.get('match', '')))}</b> — {html.escape(str(t.get('reason', '')))}"
            )
    else:
        lines.append("• Nessuna trappola evidente sul palinsesto.")

    under = radar_data.get("undervalued_teams") or []
    over = radar_data.get("overperforming_teams") or []
    if under or over:
        lines.append("\n📊 <b>Indice xG Luck (ultime 6 gare):</b>")
        if under:
            lines.append(
                "📈 <i>Sottovalutate (xG &gt;&gt; Gol):</i> "
                + ", ".join(f"{html.escape(u['team'])} (+{u['xg_diff']} xG)" for u in under[:4])
            )
        if over:
            lines.append(
                "📉 <i>Over-performing (rischio calo):</i> "
                + ", ".join(f"{html.escape(o['team'])} ({o['xg_diff']} xG)" for o in over[:4])
            )

    lines.extend(["", disclaimer])
    return "\n".join(line for line in lines if line is not None)


def format_no_bet_alert(
    pick: PortfolioPick,
    report: DeepAnalysisReport,
    disclaimer: str = DEFAULT_DISCLAIMER,
) -> str:
    leg = pick.legs[0]
    match_lbl = html.escape(f"{leg.home_team} vs {leg.away_team}")
    reason = html.escape(report.rationale_it or "Rischio esogeno rilevato su news/meteo/formazioni.")
    return (
        "🛡 <b>NO-BET ALERT — PROTEZIONE BANKROLL</b>\n\n"
        f"⚽ <b>{match_lbl}</b> [<code>{html.escape(leg.league_code)}</code>]\n"
        f"❌ Segnale quantitativo (+{pick.expected_value * 100:.1f}% EV) <b>scartato</b> dall'agente AI.\n"
        f"🧠 <i>{reason}</i>\n\n"
        + disclaimer
    )


def format_user_slip_settlement_message(slip: dict[str, Any]) -> str:
    """Format group notification for a settled user_slip, tagging the owner."""
    slip_id = int(slip["id"])
    status = str(slip.get("status", "LOST")).upper()
    uid = str(slip.get("telegram_user_id") or "").strip()
    display_name = html.escape(str(slip.get("user_display_name") or "Utente").strip() or "Utente")
    mention = f'<a href="tg://user?id={html.escape(uid)}">{display_name}</a>' if uid else display_name

    profile_lbl = html.escape(str(slip.get("profile_name") or slip.get("mode") or "mix").upper())
    stake = float(slip.get("stake_eur") or 0.0)
    eff_odds = float(slip.get("effective_odds") or slip.get("total_odds") or 1.0)
    payout = float(slip.get("potential_payout") or 0.0)
    pnl = float(slip.get("pnl_eur") or 0.0)
    legs = slip.get("legs") or []

    won_cnt = sum(1 for lg in legs if str(lg.get("status", "")).upper() == "WON")
    lost_cnt = sum(1 for lg in legs if str(lg.get("status", "")).upper() == "LOST")
    total_cnt = len(legs)

    if status == "WON":
        header = f"🎉 <b>SCHEDINA #{slip_id} CENTRATA!</b> · {mention}"
        verdict = f"🏆 Incasso: <b>{payout:.2f} €</b> (Netto: <b>{pnl:+.2f} €</b> · Quota eff.: <b>{eff_odds:.2f}</b>)"
    elif status == "VOID":
        header = f"⚪ <b>SCHEDINA #{slip_id} RIMBORSATA (VOID)</b> · {mention}"
        verdict = f"💵 Rimborso integrale: <b>{stake:.2f} €</b> (Netto: <b>0.00 €</b>)"
    else:
        header = f"❌ <b>SCHEDINA #{slip_id} PERSA</b> · {mention}"
        verdict = f"💸 Puntata: <b>{stake:.2f} €</b> · Esito: <b>{pnl:+.2f} €</b> (Presi: {won_cnt}/{total_cnt}, Persi: {lost_cnt})"

    lines = [
        header,
        f"🎯 Profilo: <b>{profile_lbl}</b> · Puntata: <b>{stake:.2f} €</b>",
        "",
    ]
    icon_map = {"WON": "✅", "LOST": "❌", "VOID": "⚪", "PENDING": "⏳"}
    for idx, lg in enumerate(legs, start=1):
        st = str(lg.get("status") or "PENDING").upper()
        ic = icon_map.get(st, "⏳")
        ht = html.escape(str(lg.get("home_team") or ""))
        at = html.escape(str(lg.get("away_team") or ""))
        mkt = html.escape(str(lg.get("market") or ""))
        sel = html.escape(str(lg.get("selection") or ""))
        odds = float(lg.get("odds") or 1.0)
        score = str(lg.get("result_score") or "").strip()
        score_str = f" (<b>{html.escape(score)}</b>)" if score else ""
        lines.append(f"{idx}. {ic} <b>{ht} - {at}</b>{score_str} · <code>{mkt} {sel}</code> @ <b>{odds:.2f}</b>")

    lines.append("")
    lines.append(verdict)
    lines.append("<i>Usa /mieschedine per KPI, bilancio e storico completo.</i>")
    return "\n".join(lines)
