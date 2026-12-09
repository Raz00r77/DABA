# Deep Analysis Betting Agent (`DABA` · 100% Serverless & Zero Cost)

Ecosistema quantitativo e AI per l'analisi calcistica avanzata su **Serie A, Serie B, Premier League, Bundesliga, La Liga, Ligue 1, Champions League ed Europa League**, collegato a un canale e gruppo Telegram senza alcun server 24/7.

## Architettura
- **Motore Matematico**: `Dixon-Coles` (con decadimento temporale + blending `xG / Proxy-xG`), `Elo Dinamico`, `Devigging Shin` e `Criterio di Kelly Frazionario`.
- **Vantaggio Serie B (`Proxy-xG`)**: modello Ridge addestrato sui dati reali xG dei top campionati per stimare la pericolosità reale (`xG`) anche in Serie B.
- **Agente AI (`gemini-3.5-flash-lite` Free Tier)**: guardrail `NO_BET` / `REDUCE_STAKE`, tag operativi e micro-giustificazioni batch, Post-Mortem settimanale del Lunedì e `/ask` RAG su `docs/data/rag_context.json` (con cap giornaliero su Neon).
- **Orchestrazione Serverless**: **GitHub Actions** + **Neon PostgreSQL** + **GitHub Pages** (Dashboard Trasparenza in `docs/`) + **Cloudflare Worker** (`bot_webhook/cloudflare_worker.js`, protetto con Secret Token e whitelist `ALLOWED_CHAT_IDS`).

## Comandi Principali CLI
```bash
cp .env.example .env
pip install -e ".[dev]"
betting-agent init-db
betting-agent ingest-history
betting-agent backtest --league I2
betting-agent tune --league I1
betting-agent run-analysis --publish --publish-radar
betting-agent settle --publish
betting-agent build-dashboard
betting-agent publish-pinned
```

## Comandi Bot Telegram (Gruppo)
`/schedina`, `/setbudget`, `/radar`, `/ask`, `/settimana`, `/singole`, `/partite`, `/bankroll`, `/stats`, `/help`.

## Evoluzione & Roadmap
Il piano di tuning dei parametri quantitativi, i requisiti di *Commercial Data Readiness* e la roadmap (`v1.1` → `v2.0`) sono tracciati in [ARCHITECTURE_EVOLUTION.md](ARCHITECTURE_EVOLUTION.md).

> ⚠️ **Disclaimer**: Analisi statistiche a scopo informativo (+18). Nessuna garanzia di vincita. Rispetta sempre la gestione del bankroll.
