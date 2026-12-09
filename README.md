# Deep Analysis Betting Agent (Serie A & Serie B · 100% Serverless & Zero Cost)

Ecosistema quantitativo e AI per l'analisi calcistica avanzata e la generazione ricorrente di giocate `+EV` (Singole Value, Raddoppi Analitici, Schedine Smart) su un **canale Telegram**, progettato per funzionare **senza alcun server 24/7** e a **costo zero**.

## Architettura
- **Motore Matematico**: `Dixon-Coles` (con decadimento temporale + blending `xG / Proxy-xG`), `Elo Dinamico`, `Devigging Shin` e `Criterio di Kelly Frazionario`.
- **Vantaggio Serie B (`Proxy-xG`)**: modello Ridge addestrato sui dati reali xG di Serie A per stimare la pericolosità reale (`xG`) anche in Serie B partendo dalle statistiche di tiro.
- **Agente AI (`Gemini 2.5 Flash` Free Tier)**: valida i candidati `+EV` controllando meteo stadio (`Open-Meteo`), news RSS italiane e infortuni, applicando guardrail `NO_BET` / `REDUCE_STAKE`.
- **Orchestrazione Serverless**: **GitHub Actions** + **Neon PostgreSQL** (oppure SQLite locale) + **GitHub Pages** (Dashboard & Calcolatore Bankroll) + **Cloudflare Worker** (`bot_webhook/cloudflare_worker.js`) per comandi bot interattivi.

## Setup Rapido Locale
```bash
cp .env.example .env
pip install -e ".[dev]"
betting-agent init-db
betting-agent ingest-history
betting-agent backtest --league I2
betting-agent build-dashboard
```

## Configurazione Serverless (Costo 0 €)
1. Crea un database gratuito su **Neon** (`DATABASE_URL`) e un bot su **@BotFather** (`TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHANNEL_ID`).
2. Ottieni le API key gratuite per **Google AI Studio** (`GEMINI_API_KEY`), **The Odds API** (`THE_ODDS_API_KEY`, 500 crediti/mese) e opzionalmente **API-Football** (`API_FOOTBALL_KEY`, 100 req/giorno).
3. Inserisci i secrets su GitHub (`Settings -> Secrets and variables -> Actions`) e abilita **GitHub Pages** sulla cartella `/docs`.
4. *(Opzionale)* Carica `bot_webhook/cloudflare_worker.js` su **Cloudflare Workers** (free tier) e registra il webhook su Telegram per avere `/stats`, `/bankroll` e `/dashboard` sempre attivi.

> ⚠️ **Disclaimer**: Analisi statistiche a scopo informativo (+18). Nessuna garanzia di vincita. Rispetta sempre la gestione del bankroll.

## Evoluzione & Tuning
Il piano di tuning dei parametri quantitativi e la roadmap evolutiva (`v1.1` → `v2.0`) sono tracciati in [ARCHITECTURE_EVOLUTION.md](ARCHITECTURE_EVOLUTION.md).
