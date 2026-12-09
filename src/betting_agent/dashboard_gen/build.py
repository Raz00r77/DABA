"""Static Transparency Dashboard generator for GitHub Pages (zero cost)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _build_svg_equity_curve(equity: list[float]) -> str:
    if len(equity) < 2:
        pts = "0,60 600,60"
        stroke = "#38bdf8"
    else:
        min_v = min(equity)
        max_v = max(equity)
        span = max(1.0, max_v - min_v)
        w = 600.0
        h = 120.0
        pad = 10.0
        coords: list[str] = []
        for idx, val in enumerate(equity):
            x = (idx / (len(equity) - 1)) * w
            y = h - pad - ((val - min_v) / span) * (h - 2 * pad)
            coords.append(f"{x:.1f},{y:.1f}")
        pts = " ".join(coords)
        stroke = "#22c55e" if equity[-1] >= equity[0] else "#ef4444"

    return (
        '<svg viewBox="0 0 600 120" style="width:100%;height:120px;display:block;">'
        '<line x1="0" y1="60" x2="600" y2="60" stroke="#253052" stroke-dasharray="4 4" />'
        f'<polyline fill="none" stroke="{stroke}" stroke-width="3" points="{pts}" />'
        "</svg>"
    )


def build_static_dashboard(
    summary: dict[str, Any],
    output_dir: str | Path = "docs",
) -> Path:
    """Generate pure Transparency Dashboard docs/index.html and docs/data/stats.json."""
    out = Path(output_dir)
    data_dir = out / "data"
    data_dir.mkdir(parents=True, exist_ok=True)

    picks = summary.get("picks", [])
    recent_picks = picks[-30:][::-1]

    equity = [100.0]
    running = 100.0
    for p in picks:
        if p.get("status") in ("WON", "LOST"):
            running += float(p.get("pnl_units", 0.0))
            equity.append(round(running, 2))

    stats_payload = {
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "total_picks": summary.get("total_picks", 0),
        "settled_picks": summary.get("settled_picks", 0),
        "pending_picks": summary.get("pending_picks", 0),
        "wins": summary.get("wins", 0),
        "losses": summary.get("losses", 0),
        "win_rate_pct": summary.get("win_rate_pct", 0.0),
        "total_staked_units": summary.get("total_staked_units", 0.0),
        "total_pnl_units": summary.get("total_pnl_units", 0.0),
        "yield_pct": summary.get("yield_pct", 0.0),
        "avg_clv_pct": summary.get("avg_clv_pct", 0.0),
        "by_pick_type": summary.get("by_pick_type", {}),
        "by_league": summary.get("by_league", {}),
        "equity_curve": equity,
        "recent_picks": recent_picks,
    }

    (data_dir / "stats.json").write_text(
        json.dumps(stats_payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    svg_chart = _build_svg_equity_curve(equity)
    rows_html = "".join(
        f"<tr>"
        f"<td><span class='badge'>{p.get('pick_type', '')}</span></td>"
        f"<td>{float(p.get('total_odds', 0.0)):.2f}</td>"
        f"<td>{float(p.get('min_acceptable_odds', 0.0)):.2f}</td>"
        f"<td>+{float(p.get('expected_value', 0.0)) * 100:.1f}%</td>"
        f"<td>{float(p.get('stake_units', 0.0)):.2f}u</td>"
        f"<td class='{p.get('status', 'PENDING')}'>{p.get('status', 'PENDING')}</td>"
        f"<td>{float(p.get('pnl_units', 0.0)):+.2f}u</td>"
        f"</tr>"
        for p in recent_picks
    ) or "<tr><td colspan='7' style='color:var(--muted)'>Nessuna giocata registrata.</td></tr>"

    html_content = f"""<!DOCTYPE html>
<html lang="it">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Deep Analysis Betting Agent — Statistiche &amp; Storico Live</title>
  <style>
    :root {{
      --bg: #0b1020; --card: #141b33; --text: #eef2ff; --muted: #94a3b8;
      --accent: #38bdf8; --green: #22c55e; --red: #ef4444; --border: #253052;
    }}
    * {{ box-sizing: border-box; font-family: system-ui, -apple-system, sans-serif; }}
    body {{ margin: 0; background: var(--bg); color: var(--text); padding: 20px; }}
    .container {{ max-width: 960px; margin: 0 auto; }}
    h1 {{ font-size: 1.5rem; margin-bottom: 4px; }}
    .sub {{ color: var(--muted); font-size: 0.9rem; margin-bottom: 20px; }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 12px; margin-bottom: 20px; }}
    .card {{ background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 16px; margin-bottom: 16px; }}
    .label {{ color: var(--muted); font-size: 0.8rem; text-transform: uppercase; margin-bottom: 8px; }}
    .val {{ font-size: 1.45rem; font-weight: 700; margin-top: 4px; }}
    .pos {{ color: var(--green); }} .neg {{ color: var(--red); }}
    table {{ width: 100%; border-collapse: collapse; margin-top: 8px; font-size: 0.9rem; }}
    th, td {{ text-align: left; padding: 10px 8px; border-bottom: 1px solid var(--border); }}
    th {{ color: var(--muted); font-weight: 600; }}
    .badge {{ padding: 3px 8px; border-radius: 999px; font-size: 0.75rem; font-weight: 600; background: #1e293b; }}
    .WON {{ color: var(--green); font-weight: 600; }} .LOST {{ color: var(--red); font-weight: 600; }} .PENDING {{ color: var(--accent); }}
  </style>
</head>
<body>
  <div class="container">
    <h1>📊 Deep Analysis Betting Agent — Trasparenza Live</h1>
    <div class="sub">Serie A, Serie B, Premier, Bundesliga &amp; Coppe · Aggiornato: {stats_payload["updated_at"]}</div>

    <div class="grid">
      <div class="card"><div class="label">Yield (ROI)</div><div class="val {'pos' if stats_payload['yield_pct'] >= 0 else 'neg'}">{stats_payload['yield_pct']:+.2f}%</div></div>
      <div class="card"><div class="label">Profitto Netto</div><div class="val {'pos' if stats_payload['total_pnl_units'] >= 0 else 'neg'}">{stats_payload['total_pnl_units']:+.2f}u</div></div>
      <div class="card"><div class="label">Win Rate</div><div class="val">{stats_payload['win_rate_pct']:.1f}%</div></div>
      <div class="card"><div class="label">CLV Medio</div><div class="val">{stats_payload['avg_clv_pct']:+.2f}%</div></div>
    </div>

    <div class="card">
      <div class="label">Equity Curve (Base 100 Unità)</div>
      {svg_chart}
    </div>

    <div class="card">
      <div class="label">Storico Recente Pick</div>
      <table>
        <thead>
          <tr><th>Tipo</th><th>Quota</th><th>Min ADM</th><th>EV%</th><th>Stake</th><th>Esito</th><th>P&amp;L</th></tr>
        </thead>
        <tbody>{rows_html}</tbody>
      </table>
    </div>
  </div>
</body>
</html>"""

    index_path = out / "index.html"
    index_path.write_text(html_content, encoding="utf-8")
    return index_path
