# Architettura Evolutiva & Piano di Tuning (`DABA`)

Documento vivo per tracciare l'architettura attuale, i parametri quantitativi di tuning e le evoluzioni incrementali del progetto **Deep Analysis Betting Agent** su GitHub.

---

## 1. Stato Attuale — `v1.9` (Commercial Data Readiness & Multi-League)

| Layer | Componente | Stato | Note Operative |
| :--- | :--- | :--- | :--- |
| **Database** | Neon PostgreSQL (`psycopg` + HTTP SQL API) | ✅ Attivo | 10 tabelle (`matches`, `odds_snapshots`, `predictions`, `picks` con `model_version`, `pick_legs`, `users`, `ask_usage`, ecc.) |
| **Campionati & Coppe** | Serie A (`I1`), Serie B (`I2`), Premier (`E0`), Bundesliga (`D1`), La Liga (`SP1`), Ligue 1 (`F1`), `UCL`, `UEL` | ✅ Attivo | Stagione `2627` allineata; Coppe filtrate su storico `>= 6` gare |
| **Ingestion & Scores** | Football-Data + Understat + **Proxy-xG** + Odds API `/scores` | ✅ Attivo | Chiusura risultati automatica anche per `UCL`/`UEL` + snapshot quote per bookmaker |
| **Motore ML/Stat** | Dixon-Coles + Elo + Market Shrinkage `80/20` + Guardrail (`EV <= 25%`, `min_matches >= 6`) | ✅ Attivo | `clv_pct` calcolato alla chiusura rispetto a Pinnacle/mercato |
| **Radar & AI Agent** | Value & Trap Radar + `gemini-3.5-flash-lite` | ✅ Attivo | Tag operativi batch, `/ask` RAG (cap 5/utente, 50/gruppo), Post-Mortem Lunedì, Audit Mensile |
| **Bot, Canale & Sicurezza** | Cloudflare Worker (Safe Score `9/10`) + GitHub Pages | ✅ Attivo | Secret Token webhook, whitelist `ALLOWED_CHAT_IDS`, `escapeHtml()`, `publish-pinned`, `NO-BET ALERT` |

---

## 2. Parametri di Tuning & KPI Target

### 2.1 Obiettivi Statistici di Riferimento (Prerequisiti Commerciali)
- **Campione Certificato**: `>= 300` pick chiuse tracciate con `model_version`, `clv_pct` e assenza di duplicati
- **CLV Medio (Closing Line Value)**: `> +1.5%` (indicatore primario di vantaggio reale sul mercato)
- **Yield (ROI sul turnover)**: `+3.0% / +7.0%`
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
- [x] **CLV Tracking Reale (`clv_pct`)**: calcolo automatico alla chiusura in `settle_pending_picks` contro `odds_snapshots` (Pinnacle devigged).
- [ ] **Lineup Check (`T-65m`)**: verifica formazioni ufficiali via API-Football prima del calcio d'inizio.

### `v1.3` – `v1.8` — UX Bot 1-Click, Radar, `/ask` RAG, Tag AI & Sicurezza
- [x] **Micro-giustificazioni (`reason`) + Tag Operativi (`TURNOVER_ALERT`, `WEATHER_UNDER`, `SHARP_CONFIRMED`)** in `weekly_pool.json`.
- [x] **Catena eventi estendibile** fino a 15 leg + profili `Safe`, `Smart`, `Bomba`, `SuperBomba (9)`, `Jackpot (12)`.
- [x] **Bottoni inline 1-click** (`1€ · 2€ · 5€ · 10€`) + **`/setbudget`** su Neon + **`/radar`** + **`/ask`** con cap giornaliero (`5/utente`, `50/gruppo`).
- [x] **Rubrica Radar Settimanale**, **`NO-BET ALERT`** silenziosi, **`publish-pinned`**, **Post-Mortem Lunedì** e **Audit Matematico Mensile**.
- [x] **Security Hardening (`Safe Score 9/10`)**: `X-Telegram-Bot-Api-Secret-Token`, `ALLOWED_CHAT_IDS`, `escapeHtml()`.

### `v1.9` — Commercial Data Readiness (Fondamenta Storico Certificato)
- [x] Allineamento codice stagione **`2627`** e chiusura risultati **Coppe (`UCL`/`UEL`)** via `/scores`.
- [x] **Anti-duplicazione `picks`** (`has_pending_pick`) tra run di Gio/Ven e Sab/Dom.
- [x] **`model_version` su `picks`** + breakdown **`by_pick_type` e `by_league`** in `stats.json`.

### `v2.0` — Apertura al Pubblico & Tier Free / VIP (Prossimo Milestone)
- [ ] Rotazione completa chiavi API/DB prima del lancio pubblico.
- [ ] Separazione accesso dati VIP (rimozione JSON pubblici o feed privato firmato) e link invito monouso per canale VIP.

---

## 4. Changelog Evolutivo & Esperimenti

| Data | Versione | Modifica Applicata | Esito / Note |
| :--- | :--- | :--- | :--- |
| 2026-12-09 | `v1.0` | Setup completo serverless (Neon + GitHub Actions + Cloudflare Worker + GitHub Pages + `weekly_pool.json`) | ✅ Online e verificato |
| 2026-12-09 | `v1.1–v1.4` | Espansione `E0`/`D1`/`UCL`/`UEL`, `betting-agent tune`, batch `reason`, `/radar`, UX bot 1-click, `/setbudget` su Neon, dashboard SVG | ✅ Test suite OK & Worker aggiornato |
| 2026-12-09 | `v1.4.1–v1.4.2` | Profili `superbomba` (9) e `jackpot` (12), puntata diretta `1€–10€`, `/help` verbose e giocate umanizzate | ✅ Test suite OK & Worker aggiornato |
| 2026-12-09 | `v1.5–v1.6.1` | Tag AI in `weekly_builder`, Post-Mortem Lunedì, Audit Mensile, Radar canale, `NO-BET ALERT`, `publish-pinned`, Security Hardening (`9/10`) | ✅ Test suite OK & Worker protetto |
| 2026-12-09 | `v1.7–v1.8` | `/ask` RAG su `rag_context.json` con `gemini-3.5-flash-lite`, cap giornalieri `ask_usage` su Neon (`5/50`), popolamento `odds_snapshots` & `predictions` | ✅ Test suite OK & Tabella Neon attiva |
| 2026-12-09 | `v1.9` | Commercial Data Readiness: stagione `2627`, settlement `/scores` (Coppe), anti-duplicazione `picks`, CLV reale automatico, `model_version` & breakdown per lega/tipo | ✅ Test suite OK & Neon migrato |
| 2026-12-09 | `v1.9.1` | Guardrail anti-cold-start (`min_team_matches >= 6`), Market Shrinkage `80/20`, cap `EV <= +25%`, cap quote per gamba (`2.10`/`2.60`/`3.50`) e attivazione `La Liga (SP1)` + `Ligue 1 (F1)` | ✅ Test suite OK & Push main |
