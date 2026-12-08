"""Static Dashboard & Telegram Mini App generator for GitHub Pages (zero cost)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def build_static_dashboard(
    summary: dict[str, Any],
    output_dir: str | Path = "docs",
) -> Path:
    """Generate docs/index.html and docs/data/stats.json for GitHub Pages."""
    out = Path(output_dir)
    data_dir = out / "data"
    data_dir.mkdir(parents=True, exist_ok=True)

    picks = summary.get("picks", [])
    recent_picks = picks[-30:][::-1]

    # Build cumulative equity curve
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
        "equity_curve": equity,
        "recent_picks": recent_picks,
    }

    (data_dir / "stats.json").write_text(
        json.dumps(stats_payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    html_content = f"""<!DOCTYPE html>
<html lang="it">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Deep Analysis Betting Agent — Dashboard</title>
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
    .card {{ background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 16px; }}
    .label {{ color: var(--muted); font-size: 0.8rem; text-transform: uppercase; }}
    .val {{ font-size: 1.45rem; font-weight: 700; margin-top: 6px; }}
    .pos {{ color: var(--green); }} .neg {{ color: var(--red); }}
    input {{ background: #0f162b; border: 1px solid var(--border); color: var(--text); padding: 8px 12px; border-radius: 8px; width: 140px; }}
    table {{ width: 100%; border-collapse: collapse; margin-top: 12px; font-size: 0.9rem; }}
    th, td {{ text-align: left; padding: 10px 8px; border-bottom: 1px solid var(--border); }}
    th {{ color: var(--muted); font-weight: 600; }}
    .badge {{ padding: 3px 8px; border-radius: 999px; font-size: 0.75rem; font-weight: 600; background: #1e293b; }}
    .WON {{ color: var(--green); }} .LOST {{ color: var(--red); }} .PENDING {{ color: var(--accent); }}
  </style>
</head>
<body>
  <div class="container">
    <h1>⚽ Deep Analysis Betting Agent</h1>
    <div class="sub">Serie A &amp; Serie B · Aggiornato: {stats_payload["updated_at"]}</div>

    <div class="grid">
      <div class="card"><div class="label">Yield (ROI)</div><div class="val {'pos' if stats_payload['yield_pct'] >= 0 else 'neg'}">{stats_payload['yield_pct']:+.2f}%</div></div>
      <div class="card"><div class="label">Profitto Netto</div><div class="val {'pos' if stats_payload['total_pnl_units'] >= 0 else 'neg'}">{stats_payload['total_pnl_units']:+.2f}u</div></div>
      <div class="card"><div class="label">Win Rate</div><div class="val">{stats_payload['win_rate_pct']:.1f}%</div></div>
      <div class="card"><div class="label">CLV Medio</div><div class="val">{stats_payload['avg_clv_pct']:+.2f}%</div></div>
    </div>

    <div class="card" style="margin-bottom:20px;">
      <div class="label">Calcolatore Bankroll Personale</div>
      <p style="color:var(--muted); font-size:0.9rem;">Inserisci il tuo bankroll totale (€) per convertire le unità (su base 100u) in importo esatto:</p>
      <label>Bankroll (€): <input type="number" id="bankrollInput" value="500" min="10" step="10" /></label>
      <span id="unitValue" style="margin-left:12px; color:var(--accent); font-weight:600;">1u = 5.00 €</span>
    </div>

    <div class="card">
      <div class="label">Storico Recente Pick</div>
      <table>
        <thead>
          <tr><th>Tipo</th><th>Quota</th><th>Min ADM</th><th>EV%</th><th>Stake</th><th>Esito</th><th>P&amp;L</th></tr>
        </thead>
        <tbody id="picksBody"></tbody>
      </table>
    </div>
  </div>

  <script>
    const picks = {json.dumps(recent_picks, ensure_ascii=False)};
    const input = document.getElementById('bankrollInput');
    const unitLbl = document.getElementById('unitValue');
    const tbody = document.getElementById('picksBody');

    function render() {{
      const bk = Math.max(10, parseFloat(input.value || '500'));
      const unitEur = bk / 100.0;
      unitLbl.textContent = `1u = ${{unitEur.toFixed(2)}} €`;
      tbody.innerHTML = picks.map(p => {{
        const eur = (p.stake_units * unitEur).toFixed(2);
        const ev = (p.expected_value * 100).toFixed(1);
        return `<tr>
          <td><span class="badge">${{p.pick_type}}</span></td>
          <td>${{Number(p.total_odds).toFixed(2)}}</td>
          <td>${{Number(p.min_acceptable_odds).toFixed(2)}}</td>
          <td>+${{ev}}%</td>
          <td>${{Number(p.stake_units).toFixed(2)}}u (${{eur}} €)</td>
          <td class="${{p.status}}">${{p.status}}</td>
          <td>${{Number(p.pnl_units).toFixed(2)}}u</td>
        </tr>`;
      }}).join('') || '<tr><td colspan="7" style="color:var(--muted)">Nessuna giocata registrata.</td></tr>';
    }}
    input.addEventListener('input', render);
    render();
  </script>
</body>
</html>"""

    index_path = out / "index.html"
    index_path.write_text(html_content, encoding="utf-8")
    return index_path
