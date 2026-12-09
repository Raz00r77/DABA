# Architettura Evolutiva & Piano di Tuning (`DABA`)

Documento vivo per tracciare l'architettura attuale, i parametri quantitativi di tuning e le evoluzioni incrementali del progetto **Deep Analysis Betting Agent** su GitHub.

---

## 1. Stato Attuale — `v1.3` (Multi-League, 1-Click UX & Value Radar)

| Layer | Componente | Stato | Note Operative |
| :--- | :--- | :--- | :--- |
| **Database** | Neon PostgreSQL (`psycopg` + HTTP SQL API) | ✅ Attivo | 9 tabelle + persistenza budget personale in `users` |
| **Campionati & Coppe** | Serie A (`I1`), Serie B (`I2`), Premier (`E0`), Bundesliga (`D1`), `UCL`, `UEL` | ✅ Attivo | Coppe interrogabili solo Mar–Gio (`midweek_only`) con predittore cross-lega |
| **Ingestion** | Football-Data + Understat + **Proxy-xG** | ✅ Attivo | Storico multi-lega + xG sintetico Ridge su Serie B |
| **Live Feeds** | The Odds API + API-Football + Open-Meteo + RSS | ✅ Attivo | Budget guard integrato (`500/mese` Odds API, `100/die` API-Football) |
| **Motore ML/Stat** | Dixon-Coles (time-decay + xG) + Elo + Shin Devig + `tuner.py` | ✅ Attivo | Override per lega in `strategy.yaml` + `betting-agent tune` |
| **Radar & AI Agent** | Value & Trap Radar + Gemini 2.5 Flash (1 batch call) | ✅ Attivo | Micro-giustificazioni (`reason`) + Sharp Value / Trap Alert / xG Luck |
| **Bot & Dashboard** | Cloudflare Worker 1-click + GitHub Pages (`docs/`) | ✅ Attivo | `/schedina` estendibile fino a 10 leg, `/setbudget`, `/radar`; dashboard solo Trasparenza |

---

## 2. Parametri di Tuning & KPI Target

### 2.1 Obiettivi Statistici di Riferimento
- **CLV Medio (Closing Line Value)**: `> +1.5%` (indicatore primario di vantaggio reale sul mercato)
- **Yield (ROI sul turnover)**: `+3.0% / +7.0%` su campione `>= 300` singole
- **Max Drawdown**: `< 15%` sul bankroll (base `100u`)
- **Calibrazione 1X2**: riduzione progressiva di `Brier Score` e `Log-Loss` rispetto alle quote di apertura

### 2.2 Matrice Parametri per Campionato (`config/strategy.yaml`)

| Lega | `half_life_days` | `xg_blend_weight` | `min_ev_single` | Note |
| :--- | :---: | :---: | :---: | :--- |
| `I1` (Serie A) | `180.0` | `0.65` | `0.035` | Buona copertura xG Understat |
| `I2` (Serie B) | `150.0` | `0.55` | `0.040` | Usa Proxy-xG; soglia EV più conservativa |
| `E0` (Premier League) | `180.0` | `0.70` | `0.035` | Alta efficienza quote; peso maggiore su xG |
| `D1` (Bundesliga) | `150.0` | `0.65` | `0.035` | Ritmi alti e varianza gol elevata |

---

## 3. Roadmap Evolutiva (`v1.1` → `v2.0`)

### `v1.1` — Calibrazione Separata per Lega & Auto-Tuning
- [x] **Override per lega** in `config/strategy.yaml` (`I1`, `I2`, `E0`, `D1`).
- [x] **Comando CLI `betting-agent tune`**: grid search Walk-Forward su `half_life_days`, `xg_blend_weight`, `min_ev_single`.
- [ ] **Calibrazione Isotonica / Platt Scaling**: calibrazione post-ensemble su campioni storici estesi.

### `v1.2` — Feature Contestuali Avanzate & CLV Tracking Reale
- [ ] **Feature italiane/estere**: giorni di riposo post-Coppe, distanza trasferta, pressione classifica ultime 10 giornate.
- [ ] **Modello LightGBM Contestuale**: stacking `Dixon-Coles + LightGBM` su feature storiche.
- [ ] **Auto-Snapshot Closing Line (`T-10m`)**: calcolo automatico `clv_pct` post-chiusura in `settlement.yml`.
- [ ] **Lineup Check (`T-65m`)**: verifica formazioni ufficiali via API-Football prima del calcio d'inizio.

### `v1.3` — UX Bot 1-Click, Micro-Giustificazioni & Value Radar
- [x] **Micro-giustificazioni (`reason`)** in `weekly_pool.json` (1 sola chiamata batch Gemini + fallback Python).
- [x] **Catena eventi estendibile** (`ranked_candidates` fino a 10 eventi, `/schedina 200 8`, bottone `➕ Aggiungi evento`).
- [x] **Bottoni inline 1-click** (`Safe`, `Smart`, `Bomba`, budget rapidi) + **`/setbudget`** persistito su Neon `users`.
- [x] **Value & Trap Radar (`/radar`)**: Sharp Money vs Soft Odds, Trap Alert sulle favorite senza xG e Indice xG Luck / Regressione.
- [x] **Dashboard semplificata** a sola Trasparenza (`docs/index.html` con SVG Equity Curve) e bottone canale `"📊 Statistiche & Storico Live"`.

### `v1.4` — Espansione Campionati & Coppe Europee
- [x] Attivazione **Premier League (`E0`)** e **Bundesliga (`D1`)** in `config/leagues.yaml`.
- [x] Supporto **Champions League (`UCL`)** ed **Europa League (`UEL`)** con predittore cross-lega e fetch quote solo Mar–Gio (`midweek_only`).
- [ ] Attivazione futura `SP1` (La Liga) e `F1` (Ligue 1).

### `v2.0` — Gestione Accessi Free / VIP
- [ ] Tier `FREE` vs `VIP` in `users` e link di invito monouso automatici per canale VIP.

---

## 4. Changelog Evolutivo & Esperimenti

| Data | Versione | Modifica Applicata | Esito / Note |
| :--- | :--- | :--- | :--- |
| 2026-12-09 | `v1.0` | Setup completo serverless (Neon + GitHub Actions + Cloudflare Worker + GitHub Pages + `weekly_pool.json`) | ✅ Online e verificato |
| 2026-12-09 | `v1.1–v1.4` | Espansione `E0`/`D1`/`UCL`/`UEL`, `betting-agent tune`, batch `reason`, `/radar`, UX bot 1-click, `/setbudget` su Neon, dashboard SVG | ✅ Test suite OK & Worker aggiornato |
| 2026-12-09 | `v1.4.1` | Aggiunti profili high-multiplier `superbomba` (9 leg, 0.2u) e `jackpot` (12 leg, 0.1u) + catena bot estendibile fino a 15 leg | ✅ Test suite OK & Worker aggiornato |
| 2026-12-09 | `v1.4.2` | Fix puntata diretta in € (`/schedina`, bottoni `1€ · 2€ · 5€ · 10€`), `/help` dettagliato e verbalizzazione chiara delle giocate (`Esito Finale`, `Doppia Chance`, `Over/Under`, `GOL/NO GOL`) | ✅ Test suite OK & Worker aggiornato |
| 2026-12-09 | `v1.5` | Tag operativi AI (`TURNOVER_ALERT`, `WEATHER_UNDER`, `SHARP_CONFIRMED`) integrati in `weekly_builder`, Post-Mortem Settimanale (Lunedì, 1 call AI) e Audit Matematico Mensile (0 AI calls) in `weekly_audit.yml` | ✅ Test suite OK & Workflow attivo |
| 2026-12-09 | `v1.6` | Rubrica Radar Settimanale sul canale (`--publish-radar` Gio/Ven), avvisi silenziosi `NO-BET ALERT` e comando `publish-pinned` con `pinChatMessage` | ✅ Test suite OK & Push main |
| 2026-12-09 | `v1.6.1` | Security Hardening (Safe Score 9/10): `X-Telegram-Bot-Api-Secret-Token`, whitelist `ALLOWED_CHAT_IDS` e `escapeHtml()` nel Worker + messaggio fissato attivo | ✅ Test suite OK & Worker protetto |
| 2026-12-09 | `v1.7` | Comando `/ask <domanda>` (JSON-Grounded RAG su `rag_context.json`, `weekly_pool.json` e `stats.json` via Gemini 2.5 Flash) + `setMyCommands` aggiornato | ✅ Test suite OK & Worker aggiornato |
| 2026-12-09 | `v1.7.1` | Aggiornato modello Gemini a `gemini-3.5-flash-lite` (fix HTTP 404 su `gemini-2.5-flash`) su Worker e pipeline Python | ✅ Verificato HTTP 200 & Worker ridistribuito |
| 2026-12-09 | `v1.8` | Cap giornaliero `/ask` su Neon (`ask_usage`: 5/utente, 50/gruppo con contatore residuo) + popolamento automatico `odds_snapshots` e `predictions` in `run-analysis` | ✅ Test suite OK, Tabella Neon & Worker attivi |
