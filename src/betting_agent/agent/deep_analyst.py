"""Gemini 2.5 Flash Deep Analysis Agent with deterministic quantitative guardrail."""

from __future__ import annotations

import json
from typing import Any

from betting_agent.agent.schemas import DeepAnalysisReport
from betting_agent.strategy.portfolio import BetCandidate, PortfolioPick


def analyze_pick_with_agent(
    pick: PortfolioPick,
    weather_summary: str | None = None,
    news_snippets: list[str] | None = None,
    injuries_summary: list[str] | None = None,
    gemini_api_key: str = "",
    model_name: str = "gemini-3.5-flash-lite",
) -> DeepAnalysisReport:
    """Run qualitative validation via Gemini Flash (free tier) or deterministic fallback."""
    news_snippets = news_snippets or []
    injuries_summary = injuries_summary or []

    if gemini_api_key:
        try:
            from google import genai  # type: ignore

            client = genai.Client(api_key=gemini_api_key)
            legs_desc = [
                {
                    "match": f"{leg.home_team} - {leg.away_team}",
                    "league": leg.league_code,
                    "market": f"{leg.market} {leg.selection}",
                    "odds": leg.odds,
                    "model_prob": leg.model_prob,
                    "ev_pct": round(leg.ev * 100, 2),
                    "xg_expected": f"{leg.expected_home_goals:.2f} - {leg.expected_away_goals:.2f}",
                }
                for leg in pick.legs
            ]
            prompt = (
                "Sei un analista quantitativo calcistico esperto su Serie A e Serie B.\n"
                "Valuta questa giocata già filtrata dal modello matematico (+EV). "
                "NON inventare probabilità: verifica solo se news, infortuni o meteo creano rischi nascosti.\n"
                "Rispondi ESCLUSIVAMENTE in JSON valido con chiavi: "
                "risk_flag ('OK'|'REDUCE_STAKE'|'NO_BET'), "
                "confidence_label ('ALTA'|'MEDIA'|'BASSA'), "
                "stake_multiplier (1.0|0.5|0.0), "
                "key_factors (lista max 3 stringhe brevi in italiano), "
                "rationale_it (testo chiaro e sintetico max 350 caratteri in italiano).\n\n"
                f"PICK: {json.dumps({'type': pick.pick_type, 'total_odds': pick.total_odds, 'ev_pct': round(pick.expected_value * 100, 2), 'legs': legs_desc}, ensure_ascii=False)}\n"
                f"METEO: {weather_summary or 'Non disponibile'}\n"
                f"INFORTUNI: {injuries_summary or ['Nessun dato extra']}\n"
                f"NEWS: {news_snippets or ['Nessuna news critica']}\n"
            )
            resp = client.models.generate_content(model=model_name, contents=prompt)
            raw_text = (resp.text or "").strip()
            if raw_text.startswith("```"):
                raw_text = raw_text.strip("`").replace("json\n", "", 1).strip()
            data: dict[str, Any] = json.loads(raw_text)
            return DeepAnalysisReport(
                risk_flag=str(data.get("risk_flag", "OK")),
                confidence_label=str(data.get("confidence_label", "MEDIA")),
                stake_multiplier=float(data.get("stake_multiplier", 1.0)),
                key_factors=list(data.get("key_factors", []))[:3],
                rationale_it=str(data.get("rationale_it", "")),
            )
        except Exception:
            pass

    # Deterministic fallback when API key is absent or offline
    risk_flag = "OK"
    mult = 1.0
    factors: list[str] = []

    ev_pct = round(pick.expected_value * 100, 1)
    factors.append(f"Valore matematico stimato: +{ev_pct}% EV (Quota min: {pick.min_acceptable_odds:.2f})")

    if len(pick.legs) == 1:
        leg = pick.legs[0]
        factors.append(f"xG attesi modello: {leg.expected_home_goals:.2f} - {leg.expected_away_goals:.2f}")

    if weather_summary and "METEO AVVERSO" in weather_summary:
        factors.append(f"Allerta meteo: {weather_summary}")
        if any(l.market == "TOTALS" and "OVER" in l.selection for l in pick.legs):
            risk_flag = "REDUCE_STAKE"
            mult = 0.5

    if injuries_summary:
        factors.append(f"Segnalate {len(injuries_summary)} assenze da monitorare")

    conf = "ALTA" if pick.expected_value >= 0.06 and risk_flag == "OK" else ("MEDIA" if risk_flag == "OK" else "BASSA")
    rationale = (
        f"Segnale quantitativo +{ev_pct}% EV su {pick.pick_type.lower()} "
        f"con probabilità stimata {pick.model_prob * 100:.1f}%."
    )
    if risk_flag == "REDUCE_STAKE":
        rationale += " Stake dimezzato per condizioni meteo avverse."

    return DeepAnalysisReport(
        risk_flag=risk_flag,
        confidence_label=conf,
        stake_multiplier=mult,
        key_factors=factors[:3],
        rationale_it=rationale,
    )


ALLOWED_OPERATIONAL_TAGS = (
    "TURNOVER_ALERT",
    "WEATHER_UNDER",
    "MOTIVATION_HIGH",
    "KEY_INJURY",
    "SHARP_CONFIRMED",
)


def _candidate_key(c: BetCandidate) -> str:
    return f"{c.match_id}:{c.market}:{c.selection}"


def _deterministic_leg_reason(c: BetCandidate, badge: str = "") -> str:
    ev_pct = c.ev * 100.0
    xg_tot = c.expected_home_goals + c.expected_away_goals
    prefix = f"{badge} · " if badge else ""
    if c.market == "TOTALS":
        return (
            f"{prefix}xG tot attesi {xg_tot:.2f} ({c.expected_home_goals:.1f}-{c.expected_away_goals:.1f}), "
            f"prob {c.model_prob*100:.0f}% (EV {ev_pct:+.1f}%)"
        )
    return (
        f"{prefix}xG {c.expected_home_goals:.1f}-{c.expected_away_goals:.1f}, "
        f"prob {c.model_prob*100:.0f}% vs quota {c.odds:.2f} (EV {ev_pct:+.1f}%)"
    )


def _deterministic_tags(
    c: BetCandidate,
    badge: str = "",
    weather_summary: str | None = None,
) -> list[str]:
    tags: list[str] = []
    if "SHARP" in badge:
        tags.append("SHARP_CONFIRMED")
    if weather_summary and "METEO AVVERSO" in weather_summary:
        tags.append("WEATHER_UNDER")
    return tags


def generate_batch_leg_insights(
    candidates: list[BetCandidate],
    radar_data: dict[str, Any] | None = None,
    weather_by_match: dict[int, str] | None = None,
    gemini_api_key: str = "",
    model_name: str = "gemini-3.5-flash-lite",
    max_batch: int = 18,
) -> dict[str, dict[str, Any]]:
    """Generate concise reasons AND structured operational tags in 1 single batch Gemini call + fallback."""
    if not candidates:
        return {}

    badges: dict[str, str] = (radar_data or {}).get("match_badges", {})
    weather_by_match = weather_by_match or {}
    top = sorted(candidates, key=lambda x: (x.ev + 0.25 * x.model_prob), reverse=True)[:max_batch]
    insights: dict[str, dict[str, Any]] = {}

    if gemini_api_key and top:
        try:
            from google import genai  # type: ignore

            client = genai.Client(api_key=gemini_api_key)
            items = [
                {
                    "key": _candidate_key(c),
                    "match": f"{c.home_team}-{c.away_team}",
                    "league": c.league_code,
                    "pick": f"{c.market} {c.selection}",
                    "odds": c.odds,
                    "prob_pct": round(c.model_prob * 100, 1),
                    "ev_pct": round(c.ev * 100, 1),
                    "xg": f"{c.expected_home_goals:.2f}-{c.expected_away_goals:.2f}",
                    "badge": badges.get(str(c.match_id), ""),
                    "weather": weather_by_match.get(c.match_id, ""),
                }
                for c in top
            ]
            prompt = (
                "Sei un analista quantitativo calcistico. Per ciascuna selezione qui sotto, "
                "produci una micro-giustificazione chiara in italiano (max 90 caratteri) e tag operativi.\n"
                f"Tag ammessi (lista vuota se nessuno): {list(ALLOWED_OPERATIONAL_TAGS)}.\n"
                'Rispondi ESCLUSIVAMENTE in JSON: { "key": { "reason": "...", "tags": ["..."] } }.\n\n'
                f"DATI: {json.dumps(items, ensure_ascii=False)}"
            )
            resp = client.models.generate_content(model=model_name, contents=prompt)
            raw_text = (resp.text or "").strip()
            if raw_text.startswith("```"):
                raw_text = raw_text.strip("`").replace("json\n", "", 1).strip()
            parsed = json.loads(raw_text)
            if isinstance(parsed, dict):
                for k, v in parsed.items():
                    if isinstance(v, dict) and isinstance(v.get("reason"), str) and v["reason"].strip():
                        raw_tags = v.get("tags") or []
                        valid_tags = [
                            str(t) for t in raw_tags if str(t) in ALLOWED_OPERATIONAL_TAGS
                        ]
                        insights[str(k)] = {
                            "reason": v["reason"].strip()[:120],
                            "tags": valid_tags,
                        }
        except Exception:
            pass

    for c in candidates:
        k = _candidate_key(c)
        badge = badges.get(str(c.match_id), "")
        w_sum = weather_by_match.get(c.match_id)
        det_tags = _deterministic_tags(c, badge=badge, weather_summary=w_sum)
        if k not in insights:
            insights[k] = {
                "reason": _deterministic_leg_reason(c, badge=badge),
                "tags": det_tags,
            }
        else:
            existing = set(insights[k]["tags"])
            for t in det_tags:
                if t not in existing:
                    insights[k]["tags"].append(t)

    return insights


def generate_batch_leg_reasons(
    candidates: list[BetCandidate],
    radar_data: dict[str, Any] | None = None,
    gemini_api_key: str = "",
    model_name: str = "gemini-3.5-flash-lite",
    max_batch: int = 18,
) -> dict[str, str]:
    """Backwards-compatible wrapper returning only the reason string per candidate key."""
    insights = generate_batch_leg_insights(
        candidates=candidates,
        radar_data=radar_data,
        gemini_api_key=gemini_api_key,
        model_name=model_name,
        max_batch=max_batch,
    )
    return {k: v["reason"] for k, v in insights.items()}


def generate_weekly_post_mortem(
    settled_picks: list[dict[str, Any]],
    summary: dict[str, Any],
    gemini_api_key: str = "",
    model_name: str = "gemini-3.5-flash-lite",
) -> str:
    """1 weekly Gemini Flash call explaining wins/losses (xG variance vs model issues) + fallback."""
    if not settled_picks:
        return "Nessun pick chiuso negli ultimi 7 giorni su cui eseguire il post-mortem."

    if gemini_api_key:
        try:
            from google import genai  # type: ignore

            client = genai.Client(api_key=gemini_api_key)
            compact = [
                {
                    "type": p.get("pick_type"),
                    "odds": p.get("total_odds"),
                    "status": p.get("status"),
                    "pnl": p.get("pnl_units"),
                    "legs": [
                        {
                            "match": f"{l.get('home_team')}-{l.get('away_team')}",
                            "pick": f"{l.get('market')} {l.get('selection')}",
                            "score": f"{l.get('home_goals')}-{l.get('away_goals')}",
                            "xg": f"{l.get('home_xg')}-{l.get('away_xg')}",
                            "status": l.get("status"),
                        }
                        for l in p.get("legs", [])
                    ],
                }
                for p in settled_picks[:12]
            ]
            prompt = (
                "Sei l'analista quantitativo del canale Telegram. Scrivi un Post-Mortem settimanale "
                "onesto e trasparente in italiano (max 650 caratteri) sui pick chiusi qui sotto.\n"
                "Distingui chiaramente tra varianza xG (es. sconfitta nonostante xG favorevoli) ed errori di lettura.\n\n"
                f"SUMMARY: {json.dumps({'wins': summary.get('wins'), 'losses': summary.get('losses'), 'yield_pct': summary.get('yield_pct'), 'pnl': summary.get('total_pnl_units')})}\n"
                f"PICKS: {json.dumps(compact, ensure_ascii=False)}"
            )
            resp = client.models.generate_content(model=model_name, contents=prompt)
            txt = (resp.text or "").strip()
            if txt:
                return txt[:750]
        except Exception:
            pass

    wins = sum(1 for p in settled_picks if p.get("status") == "WON")
    losses = sum(1 for p in settled_picks if p.get("status") == "LOST")
    pnl = sum(float(p.get("pnl_units", 0.0)) for p in settled_picks)
    variance_losses = 0
    for p in settled_picks:
        if p.get("status") != "LOST":
            continue
        for l in p.get("legs", []):
            hxg = l.get("home_xg")
            axg = l.get("away_xg")
            if hxg is None or axg is None:
                continue
            sel = str(l.get("selection", ""))
            if (sel == "HOME" and float(hxg) > float(axg) + 0.5) or (sel == "AWAY" and float(axg) > float(hxg) + 0.5):
                variance_losses += 1
                break

    msg = (
        f"Bilancio ultimi 7 giorni: {wins} vinte, {losses} perse ({pnl:+.2f}u nette, "
        f"Yield globale {summary.get('yield_pct', 0.0):+.2f}%)."
    )
    if variance_losses > 0:
        msg += f" Rilevate {variance_losses} sconfitte da pura varianza xG (squadra appoggiata superiore per occasioni create)."
    return msg
