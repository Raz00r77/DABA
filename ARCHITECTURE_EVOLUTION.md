# Architettura Evolutiva & Piano di Tuning (`DABA`)

Documento vivo per tracciare l'architettura attuale, i parametri quantitativi di tuning e le evoluzioni incrementali del progetto **Deep Analysis Betting Agent** su GitHub.

---

## 1. Stato Attuale — `v1.0` (Baseline Operativa)

| Layer | Componente | Stato | Note Operative |
| :--- | :--- | :--- | :--- |
| **Database** | Neon PostgreSQL (`psycopg`) + fallback SQLite | ✅ Attivo | 9 tabelle (`matches`, `picks`, `pick_legs`, `odds_snapshots`, `api_budget_log`, `users`, ecc.) |
| **Ingestion** | Football-Data + Understat + **Proxy-xG** | ✅ Attivo | Storico Serie A (`I1`) e Serie B (`I2`); xG sintetico Ridge su Serie B |
| **Live Feeds** | The Odds API + API-Football + Open-Meteo + RSS | ✅ Attivo | Budget guard integrato (`500/mese` Odds API, `100/die` API-Football) |
| **Motore ML/Stat** | Dixon-Coles (time-decay + xG) + Elo + Shin Devig | ✅ Attivo | `half_life=180gg`, `xg_blend=0.65`, `dc_weight=0.78`, `elo_weight=0.22` |
| **AI Agent** | Gemini 2.5 Flash (`deep_analyst.py`) | ✅ Attivo | Structured JSON output + guardrail `OK` / `REDUCE_STAKE` / `NO_BET` |
| **Portfolio** | Kelly Frazionario (`0.25x`) + `weekly_builder.py` | ✅ Attivo | Singole `+EV`, `safe` (2.0u), `smart` (1.0u), `bomba` (0.4u) |
| **Bot & Web** | Cloudflare Worker + GitHub Pages (`docs/`) | ✅ Attivo | **0 chiamate API** per query degli utenti nel gruppo Telegram |

---

## 2. Parametri di Tuning & KPI Target

### 2.1 Obiettivi Statistici di Riferimento
- **CLV Medio (Closing Line Value)**: `> +1.5%` (indicatore primario di vantaggio reale sul mercato)
- **Yield (ROI sul turnover)**: `+3.0% / +7.0%` su campione `>= 300` singole
- **Max Drawdown**: `< 15%` sul bankroll (base `100u`)
- **Calibrazione 1X2**: riduzione progressiva di `Brier Score` e `Log-Loss` rispetto alle quote di apertura

### 2.2 Matrice Parametri Attuali (`config/strategy.yaml`)

| Parametro | Valore `v1.0` | Range di Tuning | Impatto Atteso |
| :--- | :---: | :---: | :--- |
| `dixon_coles_half_life_days` | `180.0` | `90 – 240` | Reattività ai cambi di forma vs stabilità stima |
| `xg_blend_weight` | `0.65` | `0.50 – 0.80` | Riduzione rumore sui gol reali (cruciale in Serie B) |
| `min_ev_single` | `0.035` (+3.5%) | `0.025 – 0.06` | Compromesso tra volume giocate e qualità dell'edge |
| `kelly_fraction` | `0.25` | `0.15 – 0.33` | Controllo della volatilità e del drawdown |
| `max_daily_exposure_pct` | `0.10` (10%) | `0.06 – 0.12` | Protezione capitale nelle giornate dense |

---

## 3. Roadmap Evolutiva (Da `v1.1` a `v2.0`)

### `v1.1` — Calibrazione Separata Serie A / Serie B & Auto-Tuning
- [ ] **Split parametri per lega**: ottimizzare `half_life_days`, `xg_blend_weight` e `min_ev_single` separatamente per `I1` (Serie A) e `I2` (Serie B) tramite grid search Walk-Forward.
- [ ] **Calibrazione Isotonica / Platt Scaling**: calibrare le probabilità grezze dell'ensemble prima del calcolo EV.
- [ ] **Comando CLI `betting-agent tune`**: esegue backtest comparativo e stampa tabella metriche (Yield, CLV, Brier, MaxDD).

### `v1.2` — Feature Contestuali Avanzate & CLV Tracking Reale
- [ ] **Feature italiane**: giorni di riposo post-Coppe, distanza trasferta (Nord-Sud Serie B), motivazione classifica ultime 10 giornate.
- [ ] **Modello LightGBM Contestuale**: attivare stacking `Dixon-Coles + LightGBM` su feature storiche.
- [ ] **Auto-Snapshot Closing Line (`T-10m`)**: salvare la quota Pinnacle/EU di chiusura su Neon per calcolare automaticamente il `clv_pct` reale su ogni pick in `settlement.yml`.
- [ ] **Lineup Check (`T-65m`)**: job mirato pre-match sui soli match con pick attivi per verificare le formazioni ufficiali via API-Football.

### `v1.3` — Evoluzione Bot Gruppo & UX Utente
- [ ] **Filtri per campionato nel bot**: `/schedina 200 smart serieb` o `/schedina 200 safe seriea`.
- [ ] **Bottoni Inline Interattivi**: pulsanti sotto la risposta del bot nel gruppo (`🔄 Rigenera`, `📊 Dettaglio xG`, `💶 Cambia Budget`).
- [ ] **Profilo Bankroll Persistente**: salvare il budget personale di ogni utente nella tabella `users` su Neon (opzionale).

### `v1.4` — Espansione Campionati Esteri
- [ ] Abilitare gradualmente `E0` (Premier League), `SP1` (La Liga), `D1` (Bundesliga), `F1` (Ligue 1) in `config/leagues.yaml`.
- [ ] Ottimizzare la rotazione chiamate su The Odds API per restare sotto i `500 crediti/mese` del piano gratuito.

### `v2.0` — Gestione Accessi Free / VIP
- [ ] Attivazione tier `FREE` vs `VIP` nella tabella `users` e generazione automatica link di invito monouso per canale VIP.

---

## 4. Changelog Evolutivo & Esperimenti

| Data | Versione | Modifica Applicata | Esito / Note |
| :--- | :--- | :--- | :--- |
| 2026-12-09 | `v1.0` | Setup completo serverless (Neon + GitHub Actions + Cloudflare Worker + GitHub Pages + `weekly_pool.json`) | ✅ Online e verificato |
