"""Compact JSON-Grounded RAG context builder (~15-30 KB) for /ask queries."""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def build_rag_context(
    finished_matches: list[dict[str, Any]],
    scheduled_matches: list[dict[str, Any]] | None = None,
    window: int = 5,
    max_teams: int = 80,
) -> dict[str, Any]:
    """Summarize recent team form, avg goals/xG, and last 3 results for scheduled teams."""
    ordered = sorted(
        [
            m for m in finished_matches
            if m.get("home_goals") is not None and m.get("away_goals") is not None
        ],
        key=lambda x: (str(x["match_date"]), int(x.get("id") or 0)),
    )

    team_games: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for m in ordered:
        hg = int(m["home_goals"])
        ag = int(m["away_goals"])
        hxg = float(m["home_xg"]) if m.get("home_xg") is not None else None
        axg = float(m["away_xg"]) if m.get("away_xg") is not None else None
        ht = str(m["home_team"])
        at = str(m["away_team"])
        dt = str(m["match_date"])[:10]

        res_h = "W" if hg > ag else ("D" if hg == ag else "L")
        res_a = "W" if ag > hg else ("D" if hg == ag else "L")
        xg_txt = f" (xG {hxg:.1f}-{axg:.1f})" if hxg is not None and axg is not None else ""
        score_line = f"{dt}: {ht} {hg}-{ag} {at}{xg_txt}"

        team_games[ht].append({"res": res_h, "gf": hg, "ga": ag, "xgf": hxg, "xga": axg, "line": score_line})
        team_games[at].append({"res": res_a, "gf": ag, "ga": hg, "xgf": axg, "xga": hxg, "line": score_line})

    scheduled_teams: list[str] = []
    for sm in scheduled_matches or []:
        scheduled_teams.append(str(sm.get("home_team", "")))
        scheduled_teams.append(str(sm.get("away_team", "")))

    if scheduled_teams:
        target_teams = list(dict.fromkeys([t for t in scheduled_teams if t in team_games]))[:max_teams]
    else:
        target_teams = sorted(team_games.keys())[:max_teams]

    teams_summary: dict[str, dict[str, Any]] = {}
    for team in target_teams:
        recent = team_games[team][-window:]
        if not recent:
            continue
        n = len(recent)
        xgf_vals = [g["xgf"] for g in recent if g["xgf"] is not None]
        xga_vals = [g["xga"] for g in recent if g["xga"] is not None]
        teams_summary[team] = {
            "form": "".join(g["res"] for g in recent),
            "avg_gf": round(sum(g["gf"] for g in recent) / n, 2),
            "avg_ga": round(sum(g["ga"] for g in recent) / n, 2),
            "avg_xgf": round(sum(xgf_vals) / len(xgf_vals), 2) if xgf_vals else None,
            "avg_xga": round(sum(xga_vals) / len(xga_vals), 2) if xga_vals else None,
            "last3": [g["line"] for g in recent[-3:]],
        }

    return {
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "teams_count": len(teams_summary),
        "teams": teams_summary,
    }


def save_rag_context(payload: dict[str, Any], output_dir: str | Path = "docs") -> Path:
    data_dir = Path(output_dir) / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    out_path = data_dir / "rag_context.json"
    out_path.write_text(
        json.dumps(payload, separators=(",", ":"), ensure_ascii=False),
        encoding="utf-8",
    )
    return out_path
