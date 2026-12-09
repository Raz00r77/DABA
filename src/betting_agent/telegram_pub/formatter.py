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
        if s == "OVER_2.5":
            return "Over 2.5 Gol (almeno 3 gol totali)"
        if s == "UNDER_2.5":
            return "Under 2.5 Gol (massimo 2 gol totali)"
        if s == "UNDER_3.5":
            return "Under 3.5 Gol (massimo 3 gol totali)"
    if m == "BTTS":
        if s == "YES":
            return "GOL (segnano entrambe le squadre)"
        if s == "NO":
            return "NO GOL (almeno una squadra non segna)"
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
            f"🛡 Rischio: <b>{html.escape(report.risk_flag)}</b> | "
            f"Confidenza: <b>{html.escape(report.confidence_label)}</b>"
        )
        if report.key_factors:
            lines.append("")
            lines.append("🔍 <b>Fattori Chiave:</b>")
            for f in report.key_factors:
                lines.append(f"• {html.escape(f)}")
        if report.rationale_it:
            lines.append(f"\n🧠 <i>{html.escape(report.rationale_it)}</i>")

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
