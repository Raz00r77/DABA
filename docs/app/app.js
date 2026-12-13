const API_BASE = "https://daba-telegram-bot.filippo-fy.workers.dev";
const IS_LOCAL_OR_GH = /^(localhost|127\.0\.0\.1|.*\.github\.io)$/i.test(window.location.hostname || "");
const POOL_URL = IS_LOCAL_OR_GH ? "../data/weekly_pool.json" : `${API_BASE}/api/public/pool`;
const STATS_URL = IS_LOCAL_OR_GH ? "../data/stats.json" : `${API_BASE}/api/public/stats`;

const LEAGUE_LABELS = {
  I1: "Serie A",
  I2: "Serie B",
  E0: "Premier League",
  D1: "Bundesliga",
  SP1: "La Liga",
  F1: "Ligue 1",
  E1: "Championship",
  N1: "Eredivisie",
  P1: "Liga Portugal",
  B1: "Pro League",
  UCL: "Champions League",
  UEL: "Europa League",
};

const LEAGUE_FILTER_GROUPS = {
  ALL: null,
  IT: ["I1", "I2"],
  EU: ["E0", "D1", "SP1", "F1", "E1", "N1", "P1", "B1"],
  CUPS: ["UCL", "UEL"],
};

const MONTHS_IT = ["Gen", "Feb", "Mar", "Apr", "Mag", "Giu", "Lug", "Ago", "Set", "Ott", "Nov", "Dic"];

const tg = window.Telegram && window.Telegram.WebApp ? window.Telegram.WebApp : null;

const state = {
  initData: tg && tg.initData ? tg.initData : "",
  startParam: tg && tg.initDataUnsafe && tg.initDataUnsafe.start_param ? String(tg.initDataUnsafe.start_param) : "",
  authorized: false,
  activeTab: "builder",
  builderMode: "mix", // "mix" | "profilo"
  mixPreset: "smart",
  strictProfile: "conservativo",
  leagueFilter: "ALL",
  daysFilter: 7,
  search: "",
  stakeEur: 5,
  selectedLegs: [], // array of candidate objects (max 1 per match)
  slipsTab: "open", // "open" | "closed"
  pool: null,
  stats: null,
  bootstrap: null,
  saving: false,
};

function escapeHtml(val) {
  return String(val ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function showToast(msg, isErr = false) {
  const box = document.getElementById("toastContainer");
  if (!box) return;
  const el = document.createElement("div");
  el.className = `toast${isErr ? " err" : ""}`;
  el.textContent = msg;
  box.appendChild(el);
  setTimeout(() => {
    el.remove();
  }, 3200);
}

function haptic(type = "light") {
  try {
    tg?.HapticFeedback?.impactOccurred?.(type);
  } catch {}
}

function getRomeDateStr(daysAhead = 0) {
  const target = new Date(Date.now() + Number(daysAhead || 0) * 86400 * 1000);
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "Europe/Rome",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(target);
}

function normalizeUtcIso(raw) {
  const s = String(raw || "").trim();
  if (!s) return "";
  return /[zZ]|[+-]\d\d:?\d\d$/.test(s) ? s : `${s}Z`;
}

function formatDateIt(isoDate, kickoffTime = "") {
  const raw = String(isoDate || "").slice(0, 10);
  const parts = raw.split("-");
  if (parts.length !== 3) return raw;
  const mIdx = parseInt(parts[1], 10) - 1;
  const day = parseInt(parts[2], 10);
  if (isNaN(day) || mIdx < 0 || mIdx > 11) return raw;
  let label = `${day} ${MONTHS_IT[mIdx]}`;
  if (kickoffTime && String(kickoffTime).includes("T")) {
    const ms = Date.parse(normalizeUtcIso(kickoffTime));
    if (!isNaN(ms)) {
      const t = new Intl.DateTimeFormat("it-IT", {
        timeZone: "Europe/Rome",
        hour: "2-digit",
        minute: "2-digit",
        hour12: false,
      }).format(new Date(ms));
      label += ` ${t}`;
    }
  }
  return label;
}

function isFutureMatch(item, daysLimit = 7) {
  const todayRome = getRomeDateStr(0);
  const maxDays = [0, 3, 5, 7].includes(Number(daysLimit)) ? Number(daysLimit) : 7;
  const maxDateRome = getRomeDateStr(maxDays);
  const d = String(item?.match_date || "").slice(0, 10);
  if (d && d > maxDateRome) return false;
  const ko = item?.kickoff_time;
  if (ko && String(ko).includes("T")) {
    const koMs = Date.parse(normalizeUtcIso(ko));
    if (!isNaN(koMs)) {
      return koMs >= Date.now() + 3600 * 1000;
    }
  }
  return d ? (maxDays === 0 ? d === todayRome : d > todayRome) : false;
}

function matchesLeagueGroup(item, groupCode) {
  const allowed = LEAGUE_FILTER_GROUPS[groupCode];
  if (!allowed) return true;
  return allowed.includes(String(item?.league || "").toUpperCase());
}

function shortSelection(market, selection) {
  const m = String(market || "").toUpperCase();
  const s = String(selection || "").toUpperCase();
  if (m === "1X2") return s === "HOME" ? "1" : s === "DRAW" ? "X" : s === "AWAY" ? "2" : s;
  if (m === "DOUBLE_CHANCE") return s;
  if (m === "DNB") return s === "HOME" ? "DNB 1" : s === "AWAY" ? "DNB 2" : `DNB ${s}`;
  if (m === "TOTALS") return s.replace("_", " ").replace("OVER", "Over").replace("UNDER", "Under");
  if (m === "BTTS") return s === "YES" ? "GG" : "NG";
  if (m === "MULTIGOL") return `MG ${s.replace("_", "-")}`;
  if (m === "COMBO") return s.replace("_", "+").replace("U", "Un").replace("O", "Ov");
  return `${m} ${s}`.trim();
}

function humanizeLeague(code) {
  const c = String(code || "").toUpperCase();
  return LEAGUE_LABELS[c] || c;
}

function getLegKey(leg) {
  if (leg.match_id != null) return `id:${leg.match_id}`;
  return `m:${String(leg.match || "").toLowerCase()}|${String(leg.match_date || "").slice(0, 10)}`;
}

function getBuilderPool() {
  const pool = state.pool;
  if (!pool) return [];
  let source = [];
  if (state.builderMode === "profilo") {
    source = (pool.profile_singles && pool.profile_singles[state.strictProfile]) || [];
  } else {
    const rawList = (pool.ranked_candidates && pool.ranked_candidates.length)
      ? pool.ranked_candidates
      : (pool.singles || []);
    const seen = new Set();
    for (const c of rawList) {
      const key = getLegKey(c);
      if (seen.has(key)) continue;
      seen.add(key);
      source.push(c);
    }
  }
  const q = state.search.trim().toLowerCase();
  return source.filter((c) => {
    if (!isFutureMatch(c, state.daysFilter)) return false;
    if (!matchesLeagueGroup(c, state.leagueFilter)) return false;
    if (q) {
      const hay = `${c.match || ""} ${humanizeLeague(c.league)} ${c.league || ""}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });
}

function applyBuilderDefaultSelection() {
  const avail = getBuilderPool();
  if (state.builderMode === "mix") {
    const counts = { safe: 2, smart: 4, bomba: 6, superbomba: 9, jackpot: 12 };
    const n = counts[state.mixPreset] || 4;
    state.selectedLegs = avail.slice(0, n);
  } else {
    const cuts = state.pool?.profiles_config?.[state.strictProfile];
    const maxN = Number(cuts?.max_legs || 4);
    state.selectedLegs = avail.slice(0, Math.min(maxN, avail.length));
  }
}

function toggleLegSelection(leg) {
  const key = getLegKey(leg);
  const idx = state.selectedLegs.findIndex((l) => getLegKey(l) === key);
  if (idx >= 0) {
    state.selectedLegs.splice(idx, 1);
  } else {
    if (state.selectedLegs.length >= 20) {
      showToast("Massimo 20 eventi per schedina.", true);
      return;
    }
    state.selectedLegs.push(leg);
  }
  haptic("light");
  renderBuilder();
  renderTicketDock();
  try {
    window.scrollTo({ top: 0, behavior: "smooth" });
  } catch {}
}

function renderTicketDock() {
  const dock = document.getElementById("ticketDock");
  if (!dock) return;
  const show = state.activeTab === "builder" && state.selectedLegs.length > 0;
  dock.classList.toggle("hidden", !show);
  if (!show) return;

  let totalOdds = 1.0;
  let totalProb = 1.0;
  for (const lg of state.selectedLegs) {
    totalOdds *= Math.max(1.01, Number(lg.odds) || 1.01);
    totalProb *= Math.max(0.01, Number(lg.model_prob) || 0.5);
  }
  const evPct = (totalProb * totalOdds - 1.0) * 100;
  const stake = Math.max(0.5, Number(state.stakeEur) || 5);
  const payout = stake * totalOdds;

  document.getElementById("dockLegsCount").textContent =
    state.selectedLegs.length === 1 ? "1 evento" : `${state.selectedLegs.length} eventi`;
  const evEl = document.getElementById("dockEvBadge");
  evEl.textContent = `EV ${evPct >= 0 ? "+" : ""}${evPct.toFixed(1)}%`;
  evEl.style.color = evPct >= 0 ? "var(--green)" : "var(--red)";
  document.getElementById("dockTotalOdds").textContent = totalOdds.toFixed(2);
  document.getElementById("dockPayout").textContent = `${payout.toFixed(2)} €`;

  const input = document.getElementById("stakeInput");
  if (document.activeElement !== input) {
    input.value = String(stake);
  }
  document.querySelectorAll(".stake-chip").forEach((btn) => {
    btn.classList.toggle("active", Number(btn.dataset.stake) === stake);
  });
}

function renderBuilder() {
  const isMix = state.builderMode === "mix";
  document.getElementById("mixPresetsBar").classList.toggle("hidden", !isMix);
  document.getElementById("strictProfilesBar").classList.toggle("hidden", isMix);

  const banner = document.getElementById("profileCutsBanner");
  if (!isMix && state.pool?.profiles_config?.[state.strictProfile]) {
    const c = state.pool.profiles_config[state.strictProfile];
    banner.classList.remove("hidden");
    banner.innerHTML =
      `<b>${escapeHtml(c.label)}</b><br/>` +
      `Quota: <b>${Number(c.min_odds).toFixed(2)}–${Number(c.max_odds).toFixed(2)}</b> · ` +
      `EV ≥ <b>+${(Number(c.min_ev) * 100).toFixed(1)}%</b> · ` +
      `Leg: <b>${c.min_legs}–${c.max_legs}</b>` +
      (c.require_calibrated_league ? " · Solo leghe calibrate" : "");
  } else {
    banner.classList.add("hidden");
  }

  const list = getBuilderPool();
  document.getElementById("builderCountLabel").textContent = `${list.length} eventi disponibili`;
  document.getElementById("poolUpdatedLabel").textContent = state.pool?.updated_at
    ? `Agg: ${state.pool.updated_at}`
    : "";

  const container = document.getElementById("builderList");
  if (!list.length) {
    container.innerHTML = `<div class="empty-state">Nessun evento futuro qualificato per i filtri selezionati.<br/>Prova un'altra lega o modalità.</div>`;
    renderTicketDock();
    return;
  }

  const selectedKeys = new Set(state.selectedLegs.map(getLegKey));
  container.innerHTML = list
    .map((c) => {
      const key = getLegKey(c);
      const isSel = selectedKeys.has(key);
      const evPct = (Number(c.ev || 0) * 100).toFixed(1);
      const probPct = (Number(c.model_prob || 0) * 100).toFixed(0);
      const dt = formatDateIt(c.match_date, c.kickoff_time);
      const selLbl = shortSelection(c.market, c.selection);
      return `
        <div class="pick-card${isSel ? " selected" : ""}" data-key="${escapeHtml(key)}">
          <div class="pick-head">
            <span>${escapeHtml(humanizeLeague(c.league))} · ${escapeHtml(dt)}</span>
            <span>${c.badge ? escapeHtml(c.badge) : `xG ${escapeHtml(c.xg || "-")}`}</span>
          </div>
          <div class="pick-match">
            <span>${escapeHtml(c.match)}</span>
            <span class="pick-check">${isSel ? "✓" : ""}</span>
          </div>
          <div class="pick-metrics">
            <span class="pill accent">${escapeHtml(selLbl)} @ ${Number(c.odds).toFixed(2)}</span>
            <span class="pill green">EV +${evPct}%</span>
            <span class="pill">Prob ${probPct}%</span>
            <span class="pill">Min ${Number(c.min_odds || 1).toFixed(2)}</span>
          </div>
          ${c.reason ? `<div class="pick-reason">${escapeHtml(c.reason)}</div>` : ""}
        </div>`;
    })
    .join("");

  container.querySelectorAll(".pick-card").forEach((el) => {
    el.addEventListener("click", () => {
      const key = el.dataset.key;
      const found = list.find((item) => getLegKey(item) === key);
      if (found) toggleLegSelection(found);
    });
  });

  renderTicketDock();
  try {
    window.scrollTo({ top: 0, behavior: "smooth" });
  } catch {}
}

function segClass(visual) {
  if (!visual) return "seg-wait";
  if (visual.icon === "✅") return "seg-won";
  if (visual.icon === "❌") return "seg-lost";
  if (visual.live) return "seg-live";
  if (visual.awaiting) return "seg-await";
  return "seg-wait";
}

function renderSlips() {
  const bSlips = state.bootstrap?.slips || [];
  const openSlips = bSlips.filter((s) => String(s.status).toUpperCase() === "OPEN");
  const closedSlips = bSlips.filter((s) => String(s.status).toUpperCase() !== "OPEN");

  document.getElementById("btnSlipTabOpen").textContent = `🟢 Aperte (${openSlips.length})`;
  document.getElementById("btnSlipTabClosed").textContent = `🏁 Chiuse (${closedSlips.length})`;
  const badge = document.getElementById("navOpenBadge");
  if (openSlips.length > 0) {
    badge.textContent = String(openSlips.length);
    badge.classList.remove("hidden");
  } else {
    badge.classList.add("hidden");
  }

  const container = document.getElementById("slipsList");
  if (!state.initData) {
    container.innerHTML = `<div class="empty-state">Apri la Mini App direttamente da Telegram per vedere e gestire le tue schedine salvate su Neon.</div>`;
    return;
  }

  const list = state.slipsTab === "closed" ? closedSlips : openSlips;
  if (!list.length) {
    container.innerHTML = `<div class="empty-state">${
      state.slipsTab === "closed"
        ? "Nessuna schedina ancora chiusa."
        : "Nessuna schedina aperta. Crea la tua giocata nel tab <b>Costruttore</b>!"
    }</div>`;
    return;
  }

  container.innerHTML = list
    .map((s) => {
      const st = String(s.status || "OPEN").toUpperCase();
      const pillClass = st === "WON" ? "green" : st === "LOST" ? "red" : st === "VOID" ? "" : "accent";
      const stLbl = st === "WON" ? "✅ VINTA" : st === "LOST" ? "❌ PERSA" : st === "VOID" ? "⚪ VOID" : "🟢 APERTA";
      const legs = s.legs || [];
      const wonCnt = legs.filter((lg) => String(lg.status).toUpperCase() === "WON").length;
      const canDel = st === "OPEN" && legs.every((lg) => String(lg.status || "PENDING").toUpperCase() === "PENDING");
      const pnl = Number(s.pnl_eur || 0);
      const odds = Number(s.effective_odds || s.total_odds || 1).toFixed(2);
      const stake = Number(s.stake_eur || 0).toFixed(2);
      const pot = Number(s.potential_payout || 0).toFixed(2);

      const segHtml = legs
        .map((lg) => `<div class="seg-unit ${segClass(lg.visual)}"></div>`)
        .join("");

      const legsHtml = legs
        .map((lg) => {
          const vis = lg.visual || { bar: "⬜", live: false, awaiting: false };
          const scoreTag = lg.result_score
            ? `<b>${escapeHtml(lg.result_score)}</b>`
            : vis.live
            ? `<span style="color:var(--orange)">LIVE</span>`
            : vis.awaiting
            ? `<span style="color:var(--amber)">finita</span>`
            : escapeHtml(lg.date_it || formatDateIt(lg.match_date, lg.kickoff_time));
          return `
            <div class="leg-row">
              <div class="leg-main">
                <div class="leg-teams">${escapeHtml(lg.home_team)} - ${escapeHtml(lg.away_team)}</div>
                <div class="leg-meta">${escapeHtml(humanizeLeague(lg.league_code))} · ${scoreTag}</div>
              </div>
              <div class="leg-right">
                <code>${escapeHtml(lg.short_selection || shortSelection(lg.market, lg.selection))}</code>
                @ ${Number(lg.odds).toFixed(2)} ${vis.bar}
              </div>
            </div>`;
        })
        .join("");

      return `
        <div class="slip-card">
          <div class="seg-bar">${segHtml}</div>
          <div class="slip-body">
            <div class="slip-head">
              <strong>#${s.id} · ${escapeHtml(String(s.profile_name || s.mode || "mix").toUpperCase())}</strong>
              <span class="pill ${pillClass}">${stLbl} · ${wonCnt}/${legs.length}</span>
            </div>
            <div class="slip-sub">
              <span>Puntata: <b>${stake}€</b> @ <b>${odds}</b></span>
              <span>${
                st === "OPEN"
                  ? `Pot: <b>${pot}€</b>`
                  : `Netto: <b class="${pnl >= 0 ? "pos" : "neg"}">${pnl >= 0 ? "+" : ""}${pnl.toFixed(2)}€</b>`
              }</span>
            </div>
            <div>${legsHtml}</div>
            ${
              canDel
                ? `<div class="slip-foot"><span class="leg-meta">Salvata il ${escapeHtml(String(s.created_at || "").slice(0, 10))}</span><button class="btn-del" data-del="${s.id}" type="button">🗑 Elimina</button></div>`
                : ""
            }
          </div>
        </div>`;
    })
    .join("");

  container.querySelectorAll(".btn-del").forEach((btn) => {
    btn.addEventListener("click", () => deleteSlipById(Number(btn.dataset.del)));
  });
}

function buildPnlSvg(slips) {
  const closed = [...slips]
    .filter((s) => ["WON", "LOST"].includes(String(s.status || "").toUpperCase()))
    .reverse();
  const points = [0];
  let acc = 0;
  for (const s of closed) {
    acc += Number(s.pnl_eur || 0);
    points.push(Number(acc.toFixed(2)));
  }
  if (points.length < 2) {
    return `<svg viewBox="0 0 600 130"><line x1="0" y1="65" x2="600" y2="65" stroke="#18274a" stroke-dasharray="4 4"/><polyline fill="none" stroke="#00e5ff" stroke-width="3" points="0,65 600,65"/></svg>`;
  }
  const minV = Math.min(...points);
  const maxV = Math.max(...points);
  const span = Math.max(1, maxV - minV);
  const coords = points.map((v, i) => {
    const x = (i / (points.length - 1)) * 600;
    const y = 118 - ((v - minV) / span) * 106;
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  });
  const stroke = points[points.length - 1] >= 0 ? "#00e676" : "#ff3b5c";
  const areaPts = `0,130 ${coords.join(" ")} 600,130`;
  return (
    `<svg viewBox="0 0 600 130">` +
    `<defs><linearGradient id="pnlGrad" x1="0" y1="0" x2="0" y2="1">` +
    `<stop offset="0%" stop-color="${stroke}" stop-opacity="0.28"/>` +
    `<stop offset="100%" stop-color="${stroke}" stop-opacity="0.0"/>` +
    `</linearGradient></defs>` +
    `<line x1="0" y1="65" x2="600" y2="65" stroke="#18274a" stroke-dasharray="4 4"/>` +
    `<polygon fill="url(#pnlGrad)" points="${areaPts}"/>` +
    `<polyline fill="none" stroke="${stroke}" stroke-width="3" stroke-linecap="round" stroke-linejoin="round" points="${coords.join(" ")}"/>` +
    `</svg>`
  );
}

function renderKpi() {
  const kpi = state.bootstrap?.kpi || {
    openCount: 0,
    wonCount: 0,
    lostCount: 0,
    winRate: 0,
    openExposure: 0,
    totalStaked: 0,
    netPnl: 0,
    roiPct: 0,
    byProfile: [],
  };
  const pnlCls = kpi.netPnl >= 0 ? "pos" : "neg";
  const roiCls = kpi.roiPct >= 0 ? "pos" : "neg";
  document.getElementById("kpiGrid").innerHTML = `
    <div class="kpi-box"><div class="kpi-lbl">Bilancio Netto</div><div class="kpi-val ${pnlCls}">${kpi.netPnl >= 0 ? "+" : ""}${kpi.netPnl.toFixed(2)} €</div></div>
    <div class="kpi-box"><div class="kpi-lbl">ROI Personale</div><div class="kpi-val ${roiCls}">${kpi.roiPct >= 0 ? "+" : ""}${kpi.roiPct.toFixed(1)}%</div></div>
    <div class="kpi-box"><div class="kpi-lbl">Win Rate (${kpi.wonCount}✅ / ${kpi.lostCount}❌)</div><div class="kpi-val">${kpi.winRate.toFixed(1)}%</div></div>
    <div class="kpi-box"><div class="kpi-lbl">Esposizione Aperta (${kpi.openCount})</div><div class="kpi-val">${kpi.openExposure.toFixed(2)} €</div></div>
  `;

  document.getElementById("pnlChartWrap").innerHTML = buildPnlSvg(state.bootstrap?.slips || []);

  const profBox = document.getElementById("profileBreakdown");
  if (!kpi.byProfile.length) {
    profBox.innerHTML = `<div class="leg-meta">Nessuna schedina registrata ancora.</div>`;
  } else {
    profBox.innerHTML = kpi.byProfile
      .map(
        (p) => `
      <div class="prof-row">
        <div><strong>${escapeHtml(p.profile)}</strong><div class="leg-meta">${p.total} tot · ${p.won}✅ ${p.lost}❌ ${p.open}🟢 · WR ${p.winRate.toFixed(0)}%</div></div>
        <div style="text-align:right"><strong class="${p.pnl >= 0 ? "pos" : "neg"}">${p.pnl >= 0 ? "+" : ""}${p.pnl.toFixed(2)}€</strong><div class="leg-meta">ROI ${p.roi >= 0 ? "+" : ""}${p.roi.toFixed(1)}%</div></div>
      </div>`
      )
      .join("");
  }
}

function renderRadar() {
  const st = state.stats;
  const gBox = document.getElementById("globalStatsBox");
  if (st) {
    gBox.innerHTML = `
      <div class="mini-kpi"><div class="kpi-lbl">Yield</div><strong class="${st.yield_pct >= 0 ? "pos" : "neg"}">${st.yield_pct >= 0 ? "+" : ""}${Number(st.yield_pct || 0).toFixed(1)}%</strong></div>
      <div class="mini-kpi"><div class="kpi-lbl">Win Rate</div><strong>${Number(st.win_rate_pct || 0).toFixed(1)}%</strong></div>
      <div class="mini-kpi"><div class="kpi-lbl">CLV</div><strong>${st.avg_clv_pct >= 0 ? "+" : ""}${Number(st.avg_clv_pct || 0).toFixed(2)}%</strong></div>
    `;
  } else {
    gBox.innerHTML = `<div class="leg-meta">Statistiche globali non disponibili.</div>`;
  }

  const radar = state.pool?.radar || {};
  const blocks = [];
  const sharp = radar.sharp_signals || [];
  const traps = radar.trap_alerts || [];
  const under = radar.undervalued_teams || [];

  if (sharp.length) {
    blocks.push(
      `<div class="card"><div class="card-title">💎 Segnali Sharp (${sharp.length})</div>` +
        sharp
          .slice(0, 6)
          .map(
            (s) =>
              `<div class="leg-row"><div class="leg-main"><div class="leg-teams">${escapeHtml(s.match)}</div><div class="leg-meta">${escapeHtml(s.note || `${s.market} ${s.selection}`)}</div></div><div class="leg-right"><span class="pill green">EV +${(Number(s.ev || 0) * 100).toFixed(1)}%</span></div></div>`
          )
          .join("") +
        `</div>`
    );
  }
  if (traps.length) {
    blocks.push(
      `<div class="card"><div class="card-title">⚠️ Favorite Trappola (${traps.length})</div>` +
        traps
          .slice(0, 5)
          .map(
            (t) =>
              `<div class="leg-row"><div class="leg-main"><div class="leg-teams">${escapeHtml(t.match)}</div><div class="leg-meta">${escapeHtml(t.note || "Quota compressa vs modello")}</div></div><div class="leg-right"><span class="pill amber">@ ${Number(t.odds || 0).toFixed(2)}</span></div></div>`
          )
          .join("") +
        `</div>`
    );
  }
  if (under.length) {
    blocks.push(
      `<div class="card"><div class="card-title">🔎 Squadre Sottovalutate xG (${under.length})</div>` +
        under
          .slice(0, 6)
          .map(
            (u) =>
              `<div class="leg-row"><div class="leg-main"><div class="leg-teams">${escapeHtml(u.team)} (${escapeHtml(humanizeLeague(u.league))})</div><div class="leg-meta">${escapeHtml(u.note || "xG diff positivo")}</div></div><div class="leg-right"><span class="pill accent">xG</span></div></div>`
          )
          .join("") +
        `</div>`
    );
  }

  const props = state.pool?.props || {};
  const scorers = (props.scorers || []).filter(isFutureMatch);
  const shots = (props.shots || []).filter(isFutureMatch);
  const cards = (props.cards || []).filter(isFutureMatch);

  if (scorers.length || shots.length || cards.length) {
    const propItems = [
      ...scorers.slice(0, 5).map((p) => ({ ...p, _ic: "⚽" })),
      ...shots.slice(0, 4).map((p) => ({ ...p, _ic: "🎯" })),
      ...cards.slice(0, 4).map((p) => ({ ...p, _ic: "🟨" })),
    ];
    blocks.push(
      `<div class="card"><div class="card-title">⚽ Top Marcatori &amp; Player Props (${propItems.length})</div>` +
        propItems
          .map(
            (p) =>
              `<div class="leg-row"><div class="leg-main"><div class="leg-teams">${p._ic} ${escapeHtml(p.selection)}</div><div class="leg-meta">${escapeHtml(p.match)} · ${escapeHtml(formatDateIt(p.match_date, p.kickoff_time))}</div></div><div class="leg-right"><span class="pill accent">${(Number(p.model_prob || 0) * 100).toFixed(0)}%</span><div class="leg-meta">Min ${Number(p.min_fair_odds || 1).toFixed(2)}</div></div></div>`
          )
          .join("") +
        `</div>`
    );
  }

  document.getElementById("radarContent").innerHTML = blocks.length
    ? blocks.join("")
    : `<div class="empty-state">Nessun alert Radar attivo in questo ciclo.</div>`;
}

async function apiFetch(path, options = {}) {
  const res = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      "X-Telegram-Init-Data": state.initData,
      ...(options.headers || {}),
    },
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.error || data.reason || `HTTP ${res.status}`);
  }
  return data;
}

async function loadAllData(preserveSelection = false) {
  const bust = `?t=${Date.now()}`;
  const [poolRes, statsRes] = await Promise.allSettled([
    fetch(`${POOL_URL}${bust}`).then((r) => (r.ok ? r.json() : null)),
    fetch(`${STATS_URL}${bust}`).then((r) => (r.ok ? r.json() : null)),
  ]);
  if (poolRes.status === "fulfilled" && poolRes.value) state.pool = poolRes.value;
  if (statsRes.status === "fulfilled" && statsRes.value) state.stats = statsRes.value;

  if (state.initData) {
    try {
      const boot = await apiFetch("/api/me/bootstrap", { method: "GET" });
      state.bootstrap = boot;
      if (!preserveSelection && boot.defaultStake) {
        state.stakeEur = Number(boot.defaultStake);
      }
      document.getElementById("userStatus").textContent = boot.user?.displayName || "Connesso";
    } catch (err) {
      document.getElementById("userStatus").textContent = "Offline / Auth scaduta";
      showToast(err.message || "Errore connessione API", true);
    }
  } else {
    document.getElementById("previewBanner").classList.remove("hidden");
    document.getElementById("userStatus").textContent = "Anteprima Browser";
  }

  if (!preserveSelection) {
    applyBuilderDefaultSelection();
  }
  renderBuilder();
  renderSlips();
  renderKpi();
  renderRadar();
}

async function saveCurrentSlip() {
  if (!state.initData) {
    showToast("Apri la Mini App da Telegram (/app) per salvare.", true);
    return;
  }
  if (!state.selectedLegs.length || state.saving) return;
  state.saving = true;
  const btn = document.getElementById("btnSaveSlip");
  btn.disabled = true;
  btn.textContent = "⏳ Salvo...";
  try {
    const profileName = state.builderMode === "profilo"
      ? state.strictProfile
      : `mix_${state.selectedLegs.length}leg`;
    const res = await apiFetch("/api/me/slips", {
      method: "POST",
      body: JSON.stringify({
        mode: state.builderMode,
        profileName,
        stakeEur: state.stakeEur,
        legs: state.selectedLegs,
      }),
    });
    haptic("medium");
    showToast(`✅ Schedina #${res.saved?.id} salvata! Notifica automatica attiva.`);
    await loadAllData(true);
    switchTab("slips");
  } catch (err) {
    showToast(err.message || "Errore salvataggio", true);
  } finally {
    state.saving = false;
    btn.disabled = false;
    btn.textContent = "📌 Salva";
  }
}

async function saveDefaultBudget() {
  if (!state.initData) {
    showToast("Apri da Telegram per salvare la puntata su Neon.", true);
    return;
  }
  try {
    const res = await apiFetch("/api/me/budget", {
      method: "POST",
      body: JSON.stringify({ stakeEur: state.stakeEur }),
    });
    haptic("light");
    showToast(`💾 Puntata predefinita salvata: ${Number(res.defaultStake).toFixed(2)} €`);
  } catch (err) {
    showToast(err.message || "Errore salvataggio budget", true);
  }
}

async function deleteSlipById(slipId) {
  if (!state.initData || !slipId) return;
  try {
    await apiFetch(`/api/me/slips/${slipId}`, { method: "DELETE" });
    haptic("light");
    showToast(`🗑 Schedina #${slipId} eliminata.`);
    await loadAllData(true);
  } catch (err) {
    showToast(err.message || "Impossibile eliminare", true);
  }
}

function switchTab(tab) {
  state.activeTab = tab;
  document.querySelectorAll(".tab-view").forEach((el) => {
    el.classList.toggle("active", el.id === `view-${tab}`);
  });
  document.querySelectorAll(".nav-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.tab === tab);
  });
  renderTicketDock();
  try {
    window.scrollTo({ top: 0, behavior: "smooth" });
  } catch {}
}

function bindEvents() {
  document.querySelectorAll(".nav-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  document.querySelectorAll("[data-bmode]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.builderMode = btn.dataset.bmode;
      document.querySelectorAll("[data-bmode]").forEach((b) => b.classList.toggle("active", b === btn));
      applyBuilderDefaultSelection();
      renderBuilder();
    });
  });

  document.querySelectorAll("[data-preset]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.mixPreset = btn.dataset.preset;
      document.querySelectorAll("[data-preset]").forEach((b) => b.classList.toggle("active", b === btn));
      applyBuilderDefaultSelection();
      renderBuilder();
    });
  });

  document.querySelectorAll("[data-profile]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.strictProfile = btn.dataset.profile;
      document.querySelectorAll("[data-profile]").forEach((b) => b.classList.toggle("active", b === btn));
      applyBuilderDefaultSelection();
      renderBuilder();
    });
  });

  document.querySelectorAll("[data-lg]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.leagueFilter = btn.dataset.lg;
      document.querySelectorAll("[data-lg]").forEach((b) => b.classList.toggle("active", b === btn));
      applyBuilderDefaultSelection();
      renderBuilder();
    });
  });

  document.querySelectorAll("[data-days]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const d = parseInt(btn.dataset.days || "7", 10);
      state.daysFilter = [0, 3, 5, 7].includes(d) ? d : 7;
      document.querySelectorAll("[data-days]").forEach((b) => b.classList.toggle("active", b === btn));
      applyBuilderDefaultSelection();
      renderBuilder();
    });
  });

  document.getElementById("searchInput").addEventListener("input", (e) => {
    state.search = e.target.value || "";
    renderBuilder();
  });

  document.querySelectorAll("[data-sttab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.slipsTab = btn.dataset.sttab;
      document.querySelectorAll("[data-sttab]").forEach((b) => b.classList.toggle("active", b === btn));
      renderSlips();
    });
  });

  document.querySelectorAll(".stake-chip").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.stakeEur = Number(btn.dataset.stake);
      renderTicketDock();
    });
  });

  document.getElementById("stakeInput").addEventListener("input", (e) => {
    const val = parseFloat(e.target.value);
    if (!isNaN(val) && val >= 0.5) {
      state.stakeEur = Math.min(50000, val);
      renderTicketDock();
    }
  });

  document.getElementById("btnClearTicket").addEventListener("click", () => {
    state.selectedLegs = [];
    renderBuilder();
  });

  document.getElementById("btnSaveSlip").addEventListener("click", saveCurrentSlip);
  document.getElementById("btnSaveBudget").addEventListener("click", saveDefaultBudget);
  document.getElementById("btnRefresh").addEventListener("click", () => loadAllData(true));
}

function showSecurityGate(subtitle = "ENTER PASSCODE TO AUTHORIZE SESSION", errorMsg = "", disableForm = false) {
  const gate = document.getElementById("securityGate");
  const sub = document.getElementById("gateSubtitle");
  const err = document.getElementById("gateError");
  const form = document.getElementById("gateForm");
  if (!gate) return;
  gate.classList.remove("hidden");
  if (sub) sub.textContent = subtitle;
  if (err) {
    if (errorMsg) {
      err.textContent = errorMsg;
      err.classList.remove("hidden");
    } else {
      err.textContent = "";
      err.classList.add("hidden");
    }
  }
  if (form) form.classList.toggle("hidden", Boolean(disableForm));
}

function hideSecurityGate() {
  const gate = document.getElementById("securityGate");
  if (gate) gate.classList.add("hidden");
}

function applyStartParam() {
  const sp = String(state.startParam || "").trim().toLowerCase();
  if (!sp) return;
  if (["builder", "slips", "kpi", "radar"].includes(sp)) {
    switchTab(sp);
    return;
  }
  if (sp.startsWith("profilo_")) {
    const prof = sp.replace("profilo_", "");
    if (["conservativo", "equilibrato", "aggressivo", "bomba"].includes(prof)) {
      state.builderMode = "profilo";
      state.strictProfile = prof;
      document.querySelectorAll("[data-bmode]").forEach((b) => b.classList.toggle("active", b.dataset.bmode === "profilo"));
      document.querySelectorAll("[data-profile]").forEach((b) => b.classList.toggle("active", b.dataset.profile === prof));
      switchTab("builder");
    }
  }
}

async function checkAuthAndBoot() {
  if (!state.initData) {
    // Browser preview outside Telegram: keep local preview usable, show banner
    hideSecurityGate();
    await loadAllData(false);
    return;
  }

  showSecurityGate("VERIFYING KRONOS // KV CLEARANCE...", "", true);
  try {
    const res = await apiFetch("/api/auth/status", {
      method: "POST",
      body: JSON.stringify({ initData: state.initData }),
    });
    if (res.authorized) {
      state.authorized = true;
      hideSecurityGate();
      await loadAllData(false);
      applyStartParam();
    } else {
      state.authorized = false;
      showSecurityGate("ENTER PASSCODE TO AUTHORIZE SESSION", "", false);
      const inp = document.getElementById("gatePasswordInput");
      if (inp) inp.focus();
    }
  } catch (err) {
    showSecurityGate("SESSIONE TELEGRAM NON VALIDA", err.message || "Riapri la Mini App da Telegram.", true);
  }
}

async function handleGateUnlockSubmit(e) {
  e.preventDefault();
  const inp = document.getElementById("gatePasswordInput");
  const btn = document.getElementById("btnGateUnlock");
  const pwd = (inp ? inp.value : "").trim();
  if (!pwd) return;

  if (btn) {
    btn.disabled = true;
    btn.textContent = "⏳ VERIFICA IN CORSO...";
  }
  try {
    const res = await apiFetch("/api/auth/unlock", {
      method: "POST",
      body: JSON.stringify({ initData: state.initData, password: pwd }),
    });
    if (res.authorized) {
      state.authorized = true;
      if (inp) inp.value = "";
      hideSecurityGate();
      haptic("medium");
      showToast("🔓 Accesso autorizzato — RUNNER-01 attivo!");
      await loadAllData(false);
      applyStartParam();
    } else {
      showSecurityGate("ENTER PASSCODE TO AUTHORIZE SESSION", res.error || "Codice di sicurezza errato.", false);
    }
  } catch (err) {
    haptic("heavy");
    showSecurityGate("ENTER PASSCODE TO AUTHORIZE SESSION", err.message || "Codice di sicurezza non valido.", false);
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = "⚡ SBLOCCA TERMINALE";
    }
  }
}

document.addEventListener("DOMContentLoaded", () => {
  if (tg) {
    try {
      tg.ready();
      tg.expand();
      tg.setHeaderColor?.("#05070e");
      tg.setBackgroundColor?.("#05070e");
    } catch {}
  }
  bindEvents();
  const gateForm = document.getElementById("gateForm");
  if (gateForm) {
    gateForm.addEventListener("submit", handleGateUnlockSubmit);
  }
  checkAuthAndBoot();
});
