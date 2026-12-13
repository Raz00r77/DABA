# Architettura Evolutiva & Piano di Tuning (`DABA`)

Documento vivo per tracciare l'architettura attuale, i parametri quantitativi di tuning e le evoluzioni incrementali del progetto **Deep Analysis Betting Agent** su GitHub.

---

## 1. Stato Attuale — `v2.0` (Quant Alpha Pack & Commercial Data Readiness)

| Layer | Componente | Stato | Note Operative |
| :--- | :--- | :--- | :--- |
| **Database** | Neon PostgreSQL (`psycopg` + HTTP SQL API) | ✅ Attivo | 12+ tabelle (`matches`, `odds_snapshots`, `predictions`, `picks`, `pick_legs`, `users`, `ask_usage`, `user_slips`, `user_slip_legs`, props) |
| **Campionati & Coppe** | Serie A (`I1`), Serie B (`I2`), Premier (`E0`), **Championship (`E1`)**, Bundesliga (`D1`), La Liga (`SP1`), Ligue 1 (`F1`), **Eredivisie (`N1`)**, **Liga Portugal (`P1`)**, **Pro League (`B1`)**, `UCL`, `UEL` | ✅ Attivo | 10 campionati + 2 coppe (`>= 6` gare); finestra `+1h` kickoff fino a `+7gg` |
| **Ingestion & Scores** | Football-Data + Understat + **Proxy-xG Arricchito** + Odds API `/scores` + **API-Football Injuries** | ✅ Attivo | Proxy-xG (`sot_ratio`, `opp_sot`, `meteo`); controllo assenze su top pick con budget guard 100/day |
| **Motore Quantitativo (`v2.5`)** | **Asymmetric Dixon-Coles** + Elo + **OOF Calibration** + **Bayesian H2H + Reparti/Arbitro** + Shrinkage `80/20` (**Matrice 9×9 coerente**) + **Uncertainty Kelly** | ✅ Attivo | Half-life `150g`/`240g`; H2H (`±7%`); mismatch SoT/PPDA & arbitro; marcatori `PLAYER_GOAL` |
| **Mercati Derivati & Steam** | `1X2`, `DC`, **`DNB`**, `BTTS (GG/NG)`, `O/U 1.5·2.5·3.5`, `Multigol 1-3·1-4·1-5·2-3·2-4·2-5`, `Combo` + **Odds Velocity Steam** | ✅ Attivo | Nessuna forzatura/cap artificiale; pricing bivariato ancorato al mercato senza data leakage |
| **Meta-Allocation & AI** | **CLV Bayesian Meta-Allocator** + Radar + `gemini-3.5-flash-lite` | ✅ Attivo | Meta-allocator neutro sotto 30 pick, adattivo sopra; `/ask` RAG, Post-Mortem Lunedì, Audit Mensile |
| **Bot, Canale & Sicurezza** | Cloudflare Worker (Safe Score `9/10`) + **Telegram Mini App** (`docs/app/`) | ✅ Attivo | Webhook secret, whitelist `ALLOWED_CHAT_IDS`, REST API con verifica HMAC `initData`, deep-link gruppi + `setChatMenuButton` |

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

### `v2.0` — Quant Alpha Pack (4 Fasi Completate)
- [x] **Fase 1 (Calibrazione & Asymmetric DC)**: `attack_half_life_days=150`, `defense_half_life_days=240`, regimi early-season (`<6` gare) & end-season (`Apr-Mag`), `TemperatureCalibrator` Out-of-Fold e `Uncertainty-Adjusted Kelly` (`z=0.50`).
- [x] **Fase 2 (Proxy-xG Arricchito & Mercati Derivati)**: `ProxyXGModel` con `sot_ratio`, `opp_sot`, `is_heavy_weather`; matrice `9x9` estesa a `DNB`, `AH (-0.25/+0.5)`, `MULTIGOL (1-3/2-4)` e `COMBO (1X+U3.5, 1+O1.5)` + umanizzazione italiana.
- [x] **Fase 3 (Residual ML, Steam Divergence & Lineup Shock)**: `ResidualAlphaModel` (`y - P_market`, `enabled: false` per default gate), `get_odds_velocity()` & blocco `STEAM_AGAINST`, controllo budget-guarded `/injuries` via API-Football sui top pick.
- [x] **Fase 4 (CLV Meta-Allocator)**: adattamento bayesiano di `min_ev` e `stake_multiplier` per `(lega, mercato)` attivo sopra `30` pick chiuse.

#### Benchmark Walk-Forward Gate (`300` match sintetici, `warmup=100`, `retrain=25`)
| Versione | Match Valutati | Bet | Log-Loss 1X2 | Log-Loss O/U 2.5 | Brier Score | CLV Medio | Yield | Max Drawdown |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `v1.9.1` Baseline | 200 | 138 | `0.9545` | `0.6819` | `0.1882` | `-5.06%` | `+14.99%` | `12.60%` |
| `v2.0.1` Core (`shadow_mode=true`) | 200 | 83 | **`0.9514`** | `0.6841` | **`0.1875`** | **`-3.65%`** | **`+15.83%`** | **`9.15%`** |
| `v2.0.1` + `Residual ML` | 200 | 79 | `0.9520` | `0.6841` | `0.1876` | `-3.86%` | `+18.63%` | `8.40%` |

*Decisione Gate*: `v2.0.1` Core migliora strettamente **Log-Loss 1X2**, **Brier Score**, **CLV**, **Yield** e riduce il **Max Drawdown** rispetto a `v1.9.1`, mantenendo stabile il **Log-Loss O/U 2.5** (`0.6841` con `BinaryTemperatureCalibrator` regolarizzato in `[1.0, 1.80]`). Sia `residual_ml` che `meta_allocation` restano in **Shadow Mode** (`enabled: false`, `shadow_mode: true`, `min_samples: 200`) con log diagnostici `[SHADOW]` su `cli.py` e `tuner.py` senza alterare gli stake reali finché Neon non raggiunge `>= 200` campioni live.

#### Suite di Validazione su Dati Reali (`betting-agent validate-model` + `.github/workflows/real_backtest.yml`)
- Confronto cronologico A/B/C per singola lega e aggregato: **Market Baseline (Shin-devig)** vs **`v1.9.1`** vs **`v2.0.1`** (+ **`Shadow Residual ML`** opzionale), esportato in `docs/data/backtest_report.json` e su `$GITHUB_STEP_SUMMARY`.
- **Prima verifica locale (Serie A `I1` reale, 760 match `2425`+`2526` da Football-Data, warmup 150, solo stdlib senza `scipy`/Understat xG)**:
  - Market Baseline `Log-Loss 1X2`: `0.9683` | `v1.9.1`: `0.9989` (CLV `-5.14%`) | **`v2.0.1`**: **`0.9951`** (CLV **`-5.00%`**) -> **PASS vs v1.9.1**, evidenziando l'importanza di eseguire la validazione completa su GitHub Actions + Neon (con `scipy` L-BFGS-B, Understat xG + Proxy-xG e tutte e 6 le leghe).

### `v2.2` — 4 Profili di Rischio con Cut Soglie + Modalità `mix` + Best-Pick per Singola Partita
- [x] **Configurazione centralizzata** (`config/strategy.yaml` + `RiskProfileConfig` in `config.py`): modalità predefinita `mix` + 4 profili configurabili (`conservativo` cap `1.50`, `equilibrato` `1.45–2.20`, `aggressivo` `2.00–3.50`, `bomba` `3.00–5.00` con `require_calibrated_league: true`).
- [x] **Motore Profili Rigidi (`src/betting_agent/strategy/profiles.py`)**: `filter_candidates_by_profile`, `build_strict_profile_slip`, `select_best_pick_for_match` (zero fallback se nessun mercato rispetta i cut del profilo attivo) + `DOUBLE_CHANCE 12` proxy odds in `portfolio.py`.
- [x] **Pipeline & Bot Interattivo**: `weekly_pool.json` esteso con `profiles_config`, `profile_slips`, `profile_singles` e `match_profile_picks` (mantenendo 100% compatibilità `mix`); bot Telegram aggiornato con `/schedina <profilo>`, `/singole <profilo>`, `/match <squadra> <profilo>`, 4° tab **`🏆 Giocata`** nel Dossier Match e pulsanti switcher `Mix ↔ Profili`.

### `v3.0` — Spectral Graph, Tactical Vector Space ($\mathbb{R}^5$) & CP-3 Tensor Residual Engine
- [x] **Motore residuale `src/betting_agent/models/graph_tensor.py`** (100% stdlib, deterministico, zero leakage): non sostituisce Dixon-Coles/Elo/H2H, applica solo $\lambda' = \lambda \cdot e^{\Delta}$ con $|\Delta| \le 0.10$.
  - **Pilastro 1 — Grafo spettrale**: HodgeRank (Gauss-Seidel sul Laplaciano, 40 iter) sul flusso dei residui + indice di intransitività + HITS smorzato ($d=0.85$) sul grafo di dominanza. Cap `±0.08`.
  - **Pilastro 2 — Spazio tattico $\mathbb{R}^5$**: vettori (volume SoT, SoT concessi, ritmo tiri, fisicità falli+cartellini, finalizzazione gol−xG), distanza di Mahalanobis esatta con $(\Sigma + 0.25I)^{-1}$ via Gauss-Jordan, regressione kernel gaussiana dei residui contro avversari tatticamente simili (solo match `< target_date`). Cap `±0.07`.
  - **Pilastro 3 — Tensore CP rango 3** (attaccante × difensore × contesto casa/trasferta/coppa), SGD con L2, 8 epoche, seed fisso. Cap `±0.06`.
- [x] Wiring: `GraphTensorConfig` (`config.py` + `graph_tensor:` in `strategy.yaml`), `MatchPredictor(enable_graph_tensor, graph_tensor_shadow)`, `run_walk_forward_backtest(enable_graph_tensor=...)`, log `[GRAPH-TENSOR v3.0 LIVE|SHADOW]` in `run-analysis`, colonna A/B **v3.0 vs v2.x** in `validate-model` (`v3_verdict`).
- [x] Stato: **Shadow Mode** (`enabled: false`, `shadow_mode: true`) finché il Real Backtest su Neon non restituisce `v3_verdict = PASS` (gate: ΔLog-Loss ≤ +0.001, ΔBrier ≤ +0.0005, ΔCLV ≥ −0.10).

#### Benchmark Walk-Forward Gate v3.0 (5 seed × 2 scenari, 396 match/stagione, `warmup=132`, `retrain=22`)
| Scenario | ΔLog-Loss 1X2 medio | ΔBrier medio | ΔLog-Loss O/U 2.5 | Esito |
| :--- | :---: | :---: | :---: | :---: |
| Stagione standard (forze transitive) | `+0.0003` (range `-0.0004…+0.0009`) | `+0.00004` | `+0.0005` | Neutro ✅ |
| Stagione non-transitiva (stili sasso-carta-forbice) | **`-0.0069`** (range `-0.0059…-0.0078`) | **`-0.0017`** | `-0.0003` | Migliora ✅ |
| Fixture `I1` (suite test) v2.x → v3.0 | `0.7926 → 0.7897` | `0.1513 → 0.1507` | CLV `-7.51% → -7.18%` | PASS ✅ |

### `v2.3` — Apertura al Pubblico & Tier Free / VIP (Prossimo Milestone)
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
| 2026-12-09 | `v2.0` | **Quant Alpha Pack**: Asymmetric DC, OOF Temperature Scaling, Uncertainty Kelly, Proxy-xG v2, `DNB`/mercati derivati, `ResidualAlphaModel` (OFF gate), Odds Steam Filter, Injures Check, CLV Meta-Allocator | ✅ 42/42 test OK & Gate migliorato |
| 2026-12-09 | `v2.0.1` | **Shadow Mode Alignment**: `residual_ml` e `meta_allocation` entrambi `enabled: false` + `shadow_mode: true` (`min_samples: 200`), `attack/defense_half_life_days` in `league_overrides`, `BinaryTemperatureCalibrator` O/U 2.5 regolarizzato, `fetch_lineups` budget-guarded, `summarize_meta_allocation_shadow` | ✅ 42/42 test OK & Push main |
| 2026-12-10 | `v2.0.2` | **UX Bot & Dedup Fix**: deduplicazione per chiave logica di partita, solo gare future (`match_date > oggi`), pulsante `➖ Rimuovi evento`, schedina discorsiva e filtro campionati (`Tutti/Italia/Esteri/Coppe`) | ✅ 44/44 test OK & Worker live |
| 2026-12-10 | `v2.0.3` | **Real-Data Walk-Forward Validation Suite**: `validator.py`, comando CLI `validate-model`, workflow 1-click `.github/workflows/real_backtest.yml` con report su `$GITHUB_STEP_SUMMARY` e `docs/data/backtest_report.json` | ✅ 46/46 test OK & Bench Serie A (`PASS` vs `v1.9.1`) |
| 2026-12-10 | `v2.1` | **Granular Metrics, Player Props & Interactive Explorer**: tabelle `referee_profiles`, `team_tactical_metrics`, `player_season_stats`, `prop_signals`; parser FD (`HF`/`AF`/`HR`/`AR`/`Referee`) & Understat (`teamsData`/`playersData`); `props_model.py` (`TEAM_SOT`, `PLAYER_SOT`, `MATCH_CARDS`, `PLAYER_CARD`); nuovi comandi bot `/props` e `/match` interattivo | ✅ 49/49 test OK & Worker live |
| 2026-12-10 | `v2.2` | **4 Risk Profiles Engine & Best-Pick-Per-Match**: modalità `mix` (default) + 4 profili rigidi (`conservativo`, `equilibrato`, `aggressivo`, `bomba`) in `config/strategy.yaml` e `strategy/profiles.py` senza fallback; `select_best_pick_for_match`; `weekly_pool.json` esteso + bot `/schedina <profilo>`, `/singole <profilo>` e `/match <squadra> <profilo>` | ✅ 54/54 test OK & Worker live |
| 2026-12-10 | `v2.2.1` | **Expanded Market Proxies & Profile Tuning**: quote proxy ancorate al mercato (`Over 1.5`, `Under 3.5`, `Multigol 1-3/2-4`, `DC/DNB` vig `0.98`), cut EV calibrati (`+0.5%`/`+1.0%`/`+2.5%`/`+3.5%`, `min_legs: 1`), pool `profile_singles` fino a 15 eventi e pulsanti `➖ Rimuovi` / `➕ Aggiungi` anche in modalità Profilo | ✅ 55/55 test OK & Worker live |
| 2026-12-11 | `v2.2.2` | **Pool Expansion & Time-Window Cut (`min_team_matches: 6` invariato)**: aggiunte 4 leghe Proxy-xG (`E1` Championship, `N1` Eredivisie, `P1` Liga Portugal, `B1` Pro League), cut temporale intelligente `kickoff >= +1h` (fallback data se orario assente) e orizzonte massimo `max_days_ahead: 10` su backend + Cloudflare Worker (`daba-telegram-bot`) | ✅ 56/56 test OK & Worker live |
| 2026-12-11 | `v2.3` | **Personal Bet Tracker & Pipeline Speedup**: tabelle `user_slips` & `user_slip_legs` su Neon, pulsante 1-click `📌 Salva` sotto ogni schedina, comandi `/mieschedine` (KPI, tab Aperte/Chiuse, paginazione, vista dettaglio, elimina) e `/bilancio`, auto-settlement in `betting-agent settle` con chiusura immediata al primo evento perso e notifica di gruppo con tag utente; finestra `max_days_ahead: 7`; batch DB inserts (`executemany`) + `--current-only` su `ingest-history` | ✅ 58/58 test OK & Worker live |
| 2026-12-13 | `v2.4` | **Telegram Mini App MVP & Settlement Fix**: frontend mobile-first `docs/app/` su GitHub Pages (Costruttore Mix/Profili, Bet Tracker con barre `🟩/🟥/🟧/🟨/⬜`, Bilancio KPI + curva PnL SVG, Radar), REST API su Cloudflare Worker (`/api/me/bootstrap`, `/api/me/slips`, `/api/me/budget`) con verifica crittografica HMAC `WebApp.initData`, comando `/app` + deep-link gruppi + `setChatMenuButton`, vista Carosello 1-a-1 in `/mieschedine` e fix `THE_ODDS_API_KEY` + cron 3x/die su `settlement.yml` | ✅ 61/61 test OK & Live |
| 2026-12-13 | `v2.5` | **Coherent 9×9 Pricing, Extended Markets, H2H/Context xG & Goalscorers**: ricalcolo matrice bivariata post-shrinkage; sblocco `Under 1.5`, `Over 3.5`, `BTTS`, `Multigol 1-4/1-5/2-3/2-5` e `Combo` (`X2+U3.5`, `1X/X2+O1.5`, `2+O1.5`) + auto-settlement su Neon (senza cap forzati); Bayesian H2H (`±7%` zero-leakage) + `apply_contextual_matchup` (reparti SoT/PPDA + arbitro); mercato Marcatori (`PLAYER_GOAL`) su `/props`, `/match` e Mini App | ✅ 66/66 test OK & Live |
| 2026-12-13 | `v3.0` | **Spectral Graph + Vector Space $\mathbb{R}^5$ + CP-3 Tensor**: `graph_tensor.py` pure-stdlib (HodgeRank/HITS, Mahalanobis kernel H2H, tensore residuo low-rank), shift log-xG limitato a `±0.10`, A/B v3.0 nel validatore real-data; attivo in **Shadow Mode** in attesa del verdict su Neon | ✅ 78/78 test OK, gate sintetico PASS |
