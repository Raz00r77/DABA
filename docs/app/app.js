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

const LEAGUE_ORDER = ["I1", "E0", "SP1", "D1", "I2", "F1", "UCL", "UEL", "E1", "N1", "P1", "B1"];

const LEAGUE_FLAGS = {
  I1: "🇮🇹",
  I2: "🇮🇹",
  E0: "🏴󠁧󠁢󠁥󠁮󠁧󠁿",
  E1: "🏴󠁧󠁢󠁥󠁮󠁧󠁿",
  D1: "🇩🇪",
  SP1: "🇪🇸",
  F1: "🇫🇷",
  N1: "🇳🇱",
  P1: "🇵🇹",
  B1: "🇧🇪",
  UCL: "🏆",
  UEL: "🏆",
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
  builderMode: "builder", // "builder" | "piano"
  targetLegs: 4,
  maxOddsCap: null, // null = all odds (rightmost tick), or numeric step 1.20, 1.40, 1.60, ...
  leagueFilter: "ALL",
  daysFilter: 7,
  marketFamilyFilter: "ALL",
  search: "",
  stakeEur: 5,
  planBudgetEur: 20,
  planNumSlips: 3,
  savingPlan: false,
  selectedAltByMatch: {}, // matchKey -> alternative leg chosen by user
  selectedLeagueAltByMatch: {}, // matchKey -> alternative real-odds leg chosen in Campionati tab
  selectedLeagueTab: "I1",
  leagueDaysFilter: "7",
  leagueSearch: "",
  selectedLegs: [], // array of candidate objects (max 1 per match)
  userOddsByKey: {}, // legBookKey -> user's real bookmaker odds override
  copilotOpen: false,
  edgeDim: "legs", // "legs" | "league" | "market"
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
  const ko = item?.kickoff_time;
  if (ko && String(ko).includes("T")) {
    const koMs = Date.parse(normalizeUtcIso(ko));
    if (!isNaN(koMs)) {
      const koRomeDate = new Intl.DateTimeFormat("en-CA", {
        timeZone: "Europe/Rome",
        year: "numeric",
        month: "2-digit",
        day: "2-digit",
      }).format(new Date(koMs));
      if (koRomeDate > maxDateRome) return false;
      return koMs >= Date.now() + 3600 * 1000;
    }
  }
  return Boolean(d && d >= todayRome && d <= maxDateRome);
}

function matchesDateWindow(item, windowKey = 7) {
  if (String(windowKey) === "weekend") {
    const todayRome = getRomeDateStr(0);
    const maxDateRome = getRomeDateStr(7);
    const d = String(item?.match_date || "").slice(0, 10);
    let targetDate = d;
    const ko = item?.kickoff_time;
    if (ko && String(ko).includes("T")) {
      const koMs = Date.parse(normalizeUtcIso(ko));
      if (!isNaN(koMs)) {
        if (koMs < Date.now() + 3600 * 1000) return false;
        targetDate = new Intl.DateTimeFormat("en-CA", {
          timeZone: "Europe/Rome",
          year: "numeric",
          month: "2-digit",
          day: "2-digit",
        }).format(new Date(koMs));
      }
    }
    if (!targetDate || targetDate < todayRome || targetDate > maxDateRome) return false;
    const parts = targetDate.split("-").map(Number);
    if (parts.length !== 3) return false;
    const dow = new Date(Date.UTC(parts[0], parts[1] - 1, parts[2], 12, 0, 0)).getUTCDay();
    // Weekend window: Fri (5), Sat (6), Sun (0), Mon (1)
    return dow === 5 || dow === 6 || dow === 0 || dow === 1;
  }
  return isFutureMatch(item, Number(windowKey));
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

function getMarketFamily(item) {
  const m = String(item?.market || "").toUpperCase();
  const s = String(item?.selection || "").toUpperCase();
  if (m === "1X2" || m === "DOUBLE_CHANCE" || m === "DNB" || m === "AH") return "OUTCOME";
  if (m === "MULTIGOL" || m === "COMBO") return "MG_COMBO";
  if ((m === "TOTALS" && s.startsWith("OVER")) || (m === "BTTS" && s === "YES")) return "OVER_GG";
  if ((m === "TOTALS" && s.startsWith("UNDER")) || (m === "BTTS" && s === "NO")) return "UNDER_NG";
  return "OTHER";
}

function getUnifiedMatchMarkets() {
  const pool = state.pool;
  const groupedMap = new Map();
  let rawMaxOdds = 1.2;
  if (!pool) return { groupedMap, maxPoolOdds: 5.0 };

  const sources = [];
  if (Array.isArray(pool.ranked_candidates)) sources.push(...pool.ranked_candidates);
  if (Array.isArray(pool.singles)) sources.push(...pool.singles);
  if (Array.isArray(pool.watchlist_candidates)) sources.push(...pool.watchlist_candidates);
  if (pool.profile_singles && typeof pool.profile_singles === "object") {
    for (const arr of Object.values(pool.profile_singles)) {
      if (Array.isArray(arr)) sources.push(...arr);
    }
  }
  if (pool.match_alternatives && typeof pool.match_alternatives === "object") {
    for (const arr of Object.values(pool.match_alternatives)) {
      if (Array.isArray(arr)) sources.push(...arr);
    }
  }

  const q = state.search.trim().toLowerCase();
  const famFilter = state.marketFamilyFilter || "ALL";
  const seenKeyMkt = new Set();

  for (const c of sources) {
    if (!c) continue;
    if (!matchesDateWindow(c, state.daysFilter)) continue;
    if (!matchesLeagueGroup(c, state.leagueFilter)) continue;
    if (famFilter !== "ALL" && getMarketFamily(c) !== famFilter) continue;
    if (q) {
      const hay = `${c.match || ""} ${humanizeLeague(c.league)} ${c.league || ""}`.toLowerCase();
      if (!hay.includes(q)) continue;
    }
    const odds = Number(c.odds);
    if (!isFinite(odds) || odds <= 1.01) continue;
    const mk = getLegKey(c);
    const dedup = `${mk}|${String(c.market || "").toUpperCase()}|${String(c.selection || "").toUpperCase()}`;
    if (seenKeyMkt.has(dedup)) continue;
    seenKeyMkt.add(dedup);
    if (odds > rawMaxOdds) rawMaxOdds = odds;
    if (!groupedMap.has(mk)) groupedMap.set(mk, []);
    groupedMap.get(mk).push(c);
  }

  const scoreFn = (item) => (Number(item.ev) || 0) + 0.12 * (Number(item.model_prob) || 0);
  for (const arr of groupedMap.values()) {
    arr.sort((a, b) => scoreFn(b) - scoreFn(a));
  }

  const maxPoolOdds = Number(Math.max(1.2, Math.ceil((rawMaxOdds - 1e-6) / 0.2) * 0.2).toFixed(2));
  return { groupedMap, maxPoolOdds };
}

function getBuilderPoolContext() {
  const { groupedMap, maxPoolOdds } = getUnifiedMatchMarkets();
  const effectiveCap = state.maxOddsCap == null ? maxPoolOdds : Math.max(1.2, Math.min(Number(state.maxOddsCap), maxPoolOdds));
  const items = [];
  const filteredAltsByMatch = {};

  for (const [mk, arr] of groupedMap.entries()) {
    const allowed = arr.filter((c) => Number(c.odds) <= effectiveCap + 1e-6);
    if (!allowed.length) continue;
    items.push(allowed[0]);
    filteredAltsByMatch[mk] = allowed.slice(0, 5);
  }

  const scoreFn = (item) => (Number(item.ev) || 0) + 0.12 * (Number(item.model_prob) || 0);
  items.sort((a, b) => scoreFn(b) - scoreFn(a));
  return { items, filteredAltsByMatch, maxPoolOdds, effectiveCap };
}

function getBuilderPool() {
  return getBuilderPoolContext().items;
}

function applyBuilderDefaultSelection() {
  const { items, effectiveCap } = getBuilderPoolContext();
  const n = Math.max(0, Math.min(Number(state.targetLegs) || 4, Math.min(20, items.length)));
  state.selectedLegs = items.slice(0, n).map((base) => {
    const key = getLegKey(base);
    const prev = state.selectedAltByMatch[key];
    return prev && Number(prev.odds) <= effectiveCap + 1e-6 ? prev : base;
  });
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
  if (state.selectedLegs.length > 0) {
    state.targetLegs = state.selectedLegs.length;
  }
  haptic("light");
  renderBuilder();
  renderLeagues();
  renderTicketDock();
}

function getLegBookKey(leg) {
  return `${getLegKey(leg)}|${String(leg?.market || "").toUpperCase()}|${String(leg?.selection || "").toUpperCase()}`;
}

function getEffectiveOdds(leg) {
  const bk = getLegBookKey(leg);
  const custom = Number(state.userOddsByKey[bk]);
  if (isFinite(custom) && custom > 1.01) return Number(custom.toFixed(2));
  return Number((Number(leg?.odds) || 1.01).toFixed(2));
}

function estimateLegVigPct(leg) {
  if (leg?.market_vig_pct != null && isFinite(Number(leg.market_vig_pct))) {
    return Math.max(0, Number(leg.market_vig_pct));
  }
  const m = String(leg?.market || "").toUpperCase();
  const s = String(leg?.selection || "").toUpperCase();
  if (m === "1X2") return 5.2;
  if (m === "TOTALS" && (s === "OVER_2.5" || s === "UNDER_2.5")) return 5.8;
  if (m === "DOUBLE_CHANCE" || m === "DNB") return 7.0;
  return 9.5;
}

function evaluateBookmakerOdds(leg, bookOdds, bankrollRef = 100) {
  const p = Math.max(0.01, Math.min(0.99, Number(leg?.model_prob || 0.5)));
  const q = Number(bookOdds);
  const minOdds = Number(leg?.min_odds || (1 / p) * 1.02);
  if (!isFinite(q) || q <= 1.01) return null;
  const ev = p * q - 1.0;
  const evPct = ev * 100;
  const kellyFull = q > 1.0 ? Math.max(0, (p * (q - 1) - (1 - p)) / (q - 1)) : 0;
  const stakePct = Math.min(0.03, kellyFull * 0.25);
  const stakeSug = Math.round(bankrollRef * stakePct * 100) / 100;
  let status = "stop";
  let label = "🔴 PASSO";
  if (q >= minOdds - 1e-6 || ev >= 0.035) {
    status = "go";
    label = "🟢 GIOCABILE";
  } else if (ev >= 0) {
    status = "warn";
    label = "🟡 AL LIMITE";
  }
  return { ev, evPct, minOdds, stakePct: stakePct * 100, stakeSug, status, label };
}

function renderExtraBadgesHtml(item) {
  const pills = [];
  if (item?.sharp_edge_pct != null && isFinite(Number(item.sharp_edge_pct))) {
    const se = Number(item.sharp_edge_pct);
    if (se >= 0.5) {
      pills.push(`<span class="pill accent">💎 Sharp ${se >= 0 ? "+" : ""}${se.toFixed(1)}%</span>`);
    }
  }
  if (item?.market_vig_pct != null && isFinite(Number(item.market_vig_pct))) {
    const vig = Number(item.market_vig_pct);
    const tier = item.vig_tier || (vig <= 5.5 ? "LOW" : vig <= 8.0 ? "MED" : "HIGH");
    const cls = tier === "LOW" ? "green" : tier === "MED" ? "" : "amber";
    pills.push(`<span class="pill ${cls}">Vig ${vig.toFixed(1)}%</span>`);
  }
  if (item?.xg_adjustment && item.xg_adjustment.reason) {
    const dh = Number(item.xg_adjustment.delta_home || 0);
    const da = Number(item.xg_adjustment.delta_away || 0);
    const lbl = dh !== 0 || da !== 0 ? `${dh >= 0 ? "+" : ""}${dh.toFixed(2)}/${da >= 0 ? "+" : ""}${da.toFixed(2)}` : "";
    pills.push(`<span class="pill xg-adj-pill" title="${escapeHtml(item.xg_adjustment.reason)}">🩹 xG Δ ${escapeHtml(lbl)}</span>`);
  }
  return pills.join("");
}

function renderBookCheckRow(item) {
  const bk = getLegBookKey(item);
  const curVal = state.userOddsByKey[bk];
  const evalObj = curVal != null ? evaluateBookmakerOdds(item, curVal, Math.max(20, state.planBudgetEur || 100)) : null;
  const semHtml = evalObj
    ? `<div class="book-semaforo ${evalObj.status}">${evalObj.label} · EV ${evalObj.evPct >= 0 ? "+" : ""}${evalObj.evPct.toFixed(1)}%${
        evalObj.status === "go" && evalObj.stakeSug > 0 ? ` · ${evalObj.stakeSug.toFixed(1)}€` : ""
      }</div>`
    : `<div class="leg-meta">Min ${Number(item.min_odds || 1).toFixed(2)}${item.sharp_fair_odds ? ` · Sharp ${Number(item.sharp_fair_odds).toFixed(2)}` : ""}</div>`;
  return `
    <div class="book-check-row" data-book-stop="1">
      <div class="book-check-left">
        <span>📱 Quota book:</span>
        <input type="number" class="book-odds-input" data-book-key="${escapeHtml(bk)}" step="0.01" min="1.02" max="50" placeholder="${Number(item.odds || 1.5).toFixed(2)}" value="${curVal != null ? Number(curVal).toFixed(2) : ""}" />
      </div>
      ${semHtml}
    </div>`;
}

function bindBookCheckInputs(container) {
  if (!container) return;
  container.querySelectorAll("[data-book-stop]").forEach((el) => {
    el.addEventListener("click", (ev) => ev.stopPropagation());
  });
  container.querySelectorAll(".book-odds-input").forEach((inp) => {
    inp.addEventListener("click", (ev) => ev.stopPropagation());
    inp.addEventListener("change", (ev) => {
      ev.stopPropagation();
      const bk = inp.dataset.bookKey;
      const v = parseFloat(inp.value);
      if (!isNaN(v) && v > 1.01) {
        state.userOddsByKey[bk] = Number(v.toFixed(2));
      } else {
        delete state.userOddsByKey[bk];
      }
      renderBuilder();
      renderLeagues();
      renderTicketDock();
    });
  });
}

function analyzeSlipCopilot(legs, stakeEur) {
  const stake = Math.max(0.5, Number(stakeEur) || 5);
  let totalOdds = 1.0;
  let totalProb = 1.0;
  let payoutRetention = 1.0;
  const leagueCounts = {};
  const slotCounts = {};
  const alerts = [];

  for (const lg of legs) {
    const q = getEffectiveOdds(lg);
    const p = Math.max(0.01, Math.min(0.99, Number(lg.model_prob || 0.5)));
    totalOdds *= q;
    totalProb *= p;
    const vig = estimateLegVigPct(lg) / 100.0;
    payoutRetention *= Math.max(0.5, 1.0 - vig);

    const lc = String(lg.league || "").toUpperCase();
    if (lc) leagueCounts[lc] = (leagueCounts[lc] || 0) + 1;

    const koRaw = lg.kickoff_time || lg.match_date || "";
    const slotKey = String(koRaw).includes("T") ? String(koRaw).slice(0, 13) : String(koRaw).slice(0, 10);
    if (slotKey) slotCounts[slotKey] = (slotCounts[slotKey] || 0) + 1;

    const badge = String(lg.badge || "");
    const tags = Array.isArray(lg.tags) ? lg.tags : [];
    if (badge.includes("STEAM AGAINST")) {
      alerts.push({ danger: true, text: `⛔ STEAM AGAINST su ${lg.match}: il mercato sharp si muove contro la pick.` });
    }
    if (tags.includes("KEY_INJURY") || tags.includes("TURNOVER_ALERT")) {
      alerts.push({ danger: false, text: `🩹 Rischio rosa (${tags.join(", ")}) su ${lg.match}.` });
    }
    const evLeg = p * q - 1.0;
    if (evLeg < -0.02) {
      alerts.push({ danger: true, text: `🔴 Quota book negativa su ${lg.match} (EV ${(evLeg * 100).toFixed(1)}%).` });
    }
  }

  for (const [lc, cnt] of Object.entries(leagueCounts)) {
    if (cnt >= 3) {
      alerts.push({ danger: false, text: `⚠️ Sovraesposizione lega: ${cnt} eventi in ${humanizeLeague(lc)}.` });
    }
  }
  for (const [, cnt] of Object.entries(slotCounts)) {
    if (cnt >= 3) {
      alerts.push({ danger: false, text: `⚠️ Concentrazione oraria: ${cnt} gare nella stessa fascia.` });
      break;
    }
  }

  const compoundVigPct = Math.max(0, (1.0 - payoutRetention) * 100.0);

  let bottleneck = null;
  if (legs.length >= 2) {
    let worstScore = Infinity;
    for (const lg of legs) {
      const q = getEffectiveOdds(lg);
      const p = Math.max(0.01, Math.min(0.99, Number(lg.model_prob || 0.5)));
      const ev = p * q - 1.0;
      const tags = Array.isArray(lg.tags) ? lg.tags : [];
      const riskPen = (tags.includes("KEY_INJURY") || tags.includes("TURNOVER_ALERT") ? 0.15 : 0) +
        (String(lg.badge || "").includes("STEAM AGAINST") ? 0.25 : 0);
      const eff = ev / Math.max(0.08, 1.0 - p) - riskPen;
      if (eff < worstScore) {
        worstScore = eff;
        bottleneck = { leg: lg, ev, q, p, eff };
      }
    }
  }

  const comparisons = [];
  const multiExp = stake * totalProb * totalOdds;
  comparisons.push({
    name: `Multipla (${legs.length})`,
    hitProb: totalProb * 100,
    expReturn: multiExp,
    maxWin: stake * totalOdds,
  });

  if (legs.length >= 2) {
    const unitStake = stake / legs.length;
    let singlesExp = 0;
    let singlesMax = 0;
    let anyHitProb = 1.0;
    for (const lg of legs) {
      const q = getEffectiveOdds(lg);
      const p = Math.max(0.01, Math.min(0.99, Number(lg.model_prob || 0.5)));
      singlesExp += unitStake * p * q;
      singlesMax += unitStake * q;
      anyHitProb *= (1.0 - p);
    }
    comparisons.push({
      name: `${legs.length} Singole`,
      hitProb: (1.0 - anyHitProb) * 100,
      expReturn: singlesExp,
      maxWin: singlesMax,
    });
  }

  if (legs.length >= 3 && legs.length <= 6) {
    const n = legs.length;
    const colStake = stake / n;
    let sysExp = 0;
    let sysMax = 0;
    let probAtLeastNMinus1 = totalProb;
    for (let skip = 0; skip < n; skip++) {
      let cOdds = 1.0;
      let cProb = 1.0;
      let exactMissProb = 1.0;
      for (let j = 0; j < n; j++) {
        const q = getEffectiveOdds(legs[j]);
        const p = Math.max(0.01, Math.min(0.99, Number(legs[j].model_prob || 0.5)));
        if (j === skip) {
          exactMissProb *= (1.0 - p);
        } else {
          cOdds *= q;
          cProb *= p;
          exactMissProb *= p;
        }
      }
      sysExp += colStake * cProb * cOdds;
      sysMax += colStake * cOdds;
      probAtLeastNMinus1 += exactMissProb;
    }
    comparisons.push({
      name: `Sistema ${n - 1}/${n}`,
      hitProb: Math.min(100, probAtLeastNMinus1 * 100),
      expReturn: sysExp,
      maxWin: sysMax,
    });
  }

  return {
    totalOdds,
    totalProb,
    probOutOf10: totalProb * 10,
    compoundVigPct,
    alerts,
    bottleneck,
    comparisons,
  };
}

function findWeakestLegReplacement(weakLeg) {
  const { items } = getBuilderPoolContext();
  const used = new Set(state.selectedLegs.map((lg) => getLegKey(lg)));
  const weakKey = getLegKey(weakLeg);
  const weakEv = Number(weakLeg.ev || 0);
  const candidates = items.filter((c) => {
    const k = getLegKey(c);
    if (used.has(k) || k === weakKey) return false;
    const tags = Array.isArray(c.tags) ? c.tags : [];
    if (tags.includes("KEY_INJURY") || tags.includes("TURNOVER_ALERT")) return false;
    if (String(c.badge || "").includes("STEAM AGAINST")) return false;
    return Number(c.ev || 0) >= weakEv - 0.01;
  });
  return candidates[0] || null;
}

function replaceWeakestLeg() {
  const analysis = analyzeSlipCopilot(state.selectedLegs, state.stakeEur);
  if (!analysis.bottleneck) return;
  const weak = analysis.bottleneck.leg;
  const repl = findWeakestLegReplacement(weak);
  if (!repl) {
    showToast("Nessuna alternativa migliore disponibile nei filtri attuali.", true);
    return;
  }
  const idx = state.selectedLegs.findIndex((lg) => getLegKey(lg) === getLegKey(weak));
  if (idx >= 0) {
    state.selectedLegs[idx] = repl;
    haptic("medium");
    showToast(`🔄 Sostituita ${weak.match} → ${repl.match}`);
    renderBuilder();
    renderLeagues();
    renderTicketDock();
  }
}

function renderCopilotPanel(analysis) {
  const panel = document.getElementById("dockCopilotPanel");
  const toggleBtn = document.getElementById("btnToggleCopilot");
  if (!panel || !toggleBtn) return;

  const alertCount = analysis.alerts.length;
  toggleBtn.classList.toggle("has-alerts", alertCount > 0);
  toggleBtn.textContent = alertCount > 0
    ? `🧠 Co-pilota (${alertCount}⚠️)`
    : (state.copilotOpen ? "🧠 Chiudi" : "🧠 Co-pilota");

  panel.classList.toggle("hidden", !state.copilotOpen);
  if (!state.copilotOpen) return;

  const kpisHtml = `
    <div class="copilot-kpis">
      <div class="copilot-kpi"><small>Prob. Combinata</small><strong>${(analysis.totalProb * 100).toFixed(1)}% (~${analysis.probOutOf10.toFixed(1)}/10)</strong></div>
      <div class="copilot-kpi"><small>Vig Accumulato</small><strong style="color:${analysis.compoundVigPct > 20 ? "var(--amber)" : "var(--accent)"}">${analysis.compoundVigPct.toFixed(1)}%</strong></div>
      <div class="copilot-kpi"><small>Alert Rischio</small><strong style="color:${alertCount > 0 ? "var(--amber)" : "var(--green)"}">${alertCount === 0 ? "0 ✓" : alertCount}</strong></div>
    </div>`;

  const alertsHtml = analysis.alerts
    .slice(0, 4)
    .map((a) => `<div class="copilot-alert${a.danger ? " danger" : ""}">${escapeHtml(a.text)}</div>`)
    .join("");

  let bottleneckHtml = "";
  if (analysis.bottleneck) {
    const b = analysis.bottleneck;
    const repl = findWeakestLegReplacement(b.leg);
    bottleneckHtml = `
      <div class="bottleneck-box">
        <div>
          <div style="font-weight:800;color:#ffb74d;">⚠️ Gamba Zavorra: ${escapeHtml(b.leg.match)}</div>
          <div class="leg-meta">${escapeHtml(shortSelection(b.leg.market, b.leg.selection))} @ ${b.q.toFixed(2)} · Prob ${(b.p * 100).toFixed(0)}% · EV ${(b.ev * 100) >= 0 ? "+" : ""}${(b.ev * 100).toFixed(1)}%</div>
        </div>
        ${repl ? `<button type="button" class="btn-swap-weak" id="btnSwapWeakLeg">🔄 Sostituisci</button>` : ""}
      </div>`;
  }

  const cmpHtml = analysis.comparisons.length > 1
    ? `<table class="compare-table">
        <thead><tr><th>Strategia</th><th>Prob. Incasso</th><th>Resa Attesa</th><th>Max Vincita</th></tr></thead>
        <tbody>${analysis.comparisons
          .map(
            (c) =>
              `<tr><td><b>${escapeHtml(c.name)}</b></td><td>${c.hitProb.toFixed(0)}%</td><td class="${c.expReturn >= state.stakeEur ? "pos" : "neg"}">${c.expReturn.toFixed(2)}€</td><td>${c.maxWin.toFixed(2)}€</td></tr>`
          )
          .join("")}</tbody>
      </table>`
    : "";

  panel.innerHTML = `${kpisHtml}${alertsHtml}${bottleneckHtml}${cmpHtml}`;
  const swapBtn = document.getElementById("btnSwapWeakLeg");
  if (swapBtn) swapBtn.addEventListener("click", replaceWeakestLeg);
}

function renderTicketDock() {
  const dock = document.getElementById("ticketDock");
  if (!dock) return;
  const show =
    ((state.activeTab === "builder" && state.builderMode !== "piano") || state.activeTab === "leagues") &&
    state.selectedLegs.length > 0;
  dock.classList.toggle("hidden", !show);
  if (!show) return;

  const stake = Math.max(0.5, Number(state.stakeEur) || 5);
  const analysis = analyzeSlipCopilot(state.selectedLegs, stake);
  const totalOdds = analysis.totalOdds;
  const totalProb = analysis.totalProb;
  const evPct = (totalProb * totalOdds - 1.0) * 100;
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

  renderCopilotPanel(analysis);
}

function computeBettingPlan() {
  const pool = state.pool;
  const budget = Math.max(1, Math.min(50000, Math.round(Number(state.planBudgetEur || 20) * 100) / 100));
  const nSlips = [2, 3, 4].includes(Number(state.planNumSlips)) ? Number(state.planNumSlips) : 3;
  if (!pool) return { budget, numSlips: 0, slips: [], totalMatches: 0, expectedProfit: 0, weightedEvPct: 0 };

  const templates = {
    2: [
      { key: "ancora", label: "🛡 Ancora (Base)", profile: "conservativo", targetLegs: 2, weight: 0.60 },
      { key: "motore", label: "⚖️ Motore +EV", profile: "equilibrato", targetLegs: 3, weight: 0.40 },
    ],
    3: [
      { key: "ancora", label: "🛡 Ancora (Base)", profile: "conservativo", targetLegs: 2, weight: 0.50 },
      { key: "motore", label: "⚖️ Motore +EV", profile: "equilibrato", targetLegs: 3, weight: 0.35 },
      { key: "booster", label: "🚀 Booster Value", profile: "aggressivo", targetLegs: 3, weight: 0.15 },
    ],
    4: [
      { key: "ancora", label: "🛡 Ancora (Base)", profile: "conservativo", targetLegs: 2, weight: 0.35 },
      { key: "motore1", label: "⚖️ Motore +EV #1", profile: "equilibrato", targetLegs: 2, weight: 0.30 },
      { key: "motore2", label: "⚖️ Motore +EV #2", profile: "equilibrato", targetLegs: 3, weight: 0.20 },
      { key: "booster", label: "🚀 Booster Value", profile: "aggressivo", targetLegs: 3, weight: 0.15 },
    ],
  };

  const slots = templates[nSlips];
  const allRanked = (pool.ranked_candidates || []).filter((c) => isFutureMatch(c, 7));
  const usedMatches = new Set();
  const built = [];

  for (const slot of slots) {
    const strictPool = ((pool.profile_singles && pool.profile_singles[slot.profile]) || []).filter(
      (c) => isFutureMatch(c, 7) && !usedMatches.has(getLegKey(c))
    );
    const chosen = [];
    for (const c of strictPool) {
      const mk = getLegKey(c);
      if (usedMatches.has(mk)) continue;
      usedMatches.add(mk);
      chosen.push(c);
      if (chosen.length >= slot.targetLegs) break;
    }
    if (chosen.length < slot.targetLegs) {
      const fallback = allRanked
        .filter((c) => !usedMatches.has(getLegKey(c)))
        .sort((a, b) => {
          if (slot.profile === "conservativo") return Number(b.model_prob || 0) - Number(a.model_prob || 0);
          if (slot.profile === "aggressivo") return Number(b.odds || 1) * Number(b.ev || 0) - Number(a.odds || 1) * Number(a.ev || 0);
          return Number(b.ev || 0) - Number(a.ev || 0);
        });
      for (const c of fallback) {
        const mk = getLegKey(c);
        if (usedMatches.has(mk)) continue;
        if (slot.profile === "conservativo" && Number(c.odds || 0) > 1.75 && chosen.length >= 1) continue;
        usedMatches.add(mk);
        chosen.push(c);
        if (chosen.length >= slot.targetLegs) break;
      }
    }
    if (chosen.length > 0) built.push({ ...slot, legs: chosen });
  }

  if (!built.length) return { budget, numSlips: 0, slips: [], totalMatches: 0, expectedProfit: 0, weightedEvPct: 0 };

  const totalWeight = built.reduce((a, s) => a + s.weight, 0) || 1;
  let allocated = 0;
  const slips = built.map((s, idx) => {
    let stake = Math.max(0.5, Math.round((budget * (s.weight / totalWeight)) * 100) / 100);
    if (idx === built.length - 1) {
      stake = Math.max(0.5, Math.round((budget - allocated) * 100) / 100);
    } else {
      allocated = Math.round((allocated + stake) * 100) / 100;
    }
    let totalOdds = 1.0;
    let totalProb = 1.0;
    for (const lg of s.legs) {
      totalOdds *= Math.max(1.01, Number(lg.odds) || 1.01);
      totalProb *= Math.max(0.01, Number(lg.model_prob) || 0.5);
    }
    return {
      index: idx + 1,
      key: s.key,
      label: s.label,
      profile: s.profile,
      weightPct: Math.round((s.weight / totalWeight) * 100),
      stakeEur: stake,
      totalOdds: Math.round(totalOdds * 100) / 100,
      evPct: Math.round((totalProb * totalOdds - 1.0) * 1000) / 10,
      potentialPayout: Math.round(stake * totalOdds * 100) / 100,
      expectedReturn: stake * totalProb * totalOdds,
      legs: s.legs,
    };
  });

  const exactBudget = Math.round(slips.reduce((a, s) => a + s.stakeEur, 0) * 100) / 100;
  const expectedReturn = slips.reduce((a, s) => a + s.expectedReturn, 0);
  const expectedProfit = expectedReturn - exactBudget;
  const weightedEvPct = exactBudget > 0 ? (expectedProfit / exactBudget) * 100 : 0;
  return {
    budget: exactBudget,
    numSlips: slips.length,
    slips,
    totalMatches: usedMatches.size,
    expectedProfit: Math.round(expectedProfit * 100) / 100,
    weightedEvPct: Math.round(weightedEvPct * 10) / 10,
  };
}

function renderPlan() {
  const plan = computeBettingPlan();
  const sumBox = document.getElementById("planSummaryBox");
  const listEl = document.getElementById("planSlipsList");
  const saveBtn = document.getElementById("btnSavePlan");
  const inp = document.getElementById("planBudgetInput");
  if (inp && document.activeElement !== inp) inp.value = String(state.planBudgetEur);

  document.querySelectorAll(".plan-budget-chip").forEach((b) => {
    b.classList.toggle("active", Number(b.dataset.pbudget) === Number(state.planBudgetEur));
  });
  document.querySelectorAll(".plan-num-chip").forEach((b) => {
    b.classList.toggle("active", Number(b.dataset.pnum) === Number(state.planNumSlips));
  });

  if (!plan.slips.length) {
    sumBox.innerHTML = `<div class="leg-meta">Nessun evento futuro sufficiente per generare il piano.</div>`;
    listEl.innerHTML = "";
    if (saveBtn) saveBtn.disabled = true;
    return;
  }

  const bestCover = plan.slips.find((s) => s.potentialPayout >= plan.budget);
  const coverTxt = bestCover
    ? `Basta centrare la <b>Schedina ${bestCover.index}</b> (${bestCover.potentialPayout.toFixed(2)} €) per coprire il piano.`
    : `Centrando le prime 2 schedine chiudi il ciclo in profitto.`;

  sumBox.innerHTML = `
    <div class="plan-kpi-row">
      <span>💰 Allocati: <b>${plan.budget.toFixed(2)} €</b> (${plan.totalMatches} match distinti)</span>
      <span class="${plan.weightedEvPct >= 0 ? "pos" : "neg"}">📈 EV ${plan.weightedEvPct >= 0 ? "+" : ""}${plan.weightedEvPct.toFixed(1)}% (${plan.expectedProfit >= 0 ? "+" : ""}${plan.expectedProfit.toFixed(2)} €)</span>
    </div>
    <div class="leg-meta" style="margin-top:4px;">🎯 ${coverTxt}</div>
    <div class="leg-meta" style="margin-top:3px;">🧭 Mantieni il budget costante nel tempo (no martingala).</div>
  `;

  if (saveBtn) {
    saveBtn.disabled = state.savingPlan;
    saveBtn.textContent = state.savingPlan
      ? "⏳ Salvataggio Piano..."
      : `💾 Salva tutto il Piano (${plan.numSlips} schedine · ${plan.budget.toFixed(2)} €)`;
  }

  listEl.innerHTML = plan.slips
    .map((s) => {
      const legsHtml = s.legs
        .map((lg) => {
          const dt = formatDateIt(lg.match_date, lg.kickoff_time);
          return `
            <div class="leg-row">
              <div class="leg-main">
                <div class="leg-teams">${escapeHtml(lg.match)}</div>
                <div class="leg-meta">${escapeHtml(humanizeLeague(lg.league))} · ${escapeHtml(dt)}</div>
              </div>
              <div class="leg-right">
                <code>${escapeHtml(shortSelection(lg.market, lg.selection))}</code> @ <b>${Number(lg.odds).toFixed(2)}</b>
              </div>
            </div>`;
        })
        .join("");
      return `
        <div class="card plan-card">
          <div class="slip-head">
            <strong>${s.index}. ${escapeHtml(s.label)}</strong>
            <span class="pill accent">${s.stakeEur.toFixed(2)} € (${s.weightPct}%)</span>
          </div>
          <div class="slip-sub">
            <span>Quota: <b>${s.totalOdds.toFixed(2)}</b> · <span class="${s.evPct >= 0 ? "pos" : "neg"}">EV ${s.evPct >= 0 ? "+" : ""}${s.evPct.toFixed(1)}%</span></span>
            <span>🏆 Pot: <b>${s.potentialPayout.toFixed(2)} €</b></span>
          </div>
          <div>${legsHtml}</div>
        </div>`;
    })
    .join("");
}

async function saveCurrentPlan() {
  if (!state.initData) {
    showToast("Apri la Mini App da Telegram (/app) per salvare il piano.", true);
    return;
  }
  const plan = computeBettingPlan();
  if (!plan.slips.length || state.savingPlan) return;
  state.savingPlan = true;
  renderPlan();
  try {
    const res = await apiFetch("/api/me/plan/save", {
      method: "POST",
      body: JSON.stringify({
        slips: plan.slips.map((s) => ({
          profileName: `piano_${s.key}`,
          stakeEur: s.stakeEur,
          legs: s.legs,
        })),
      }),
    });
    haptic("medium");
    showToast(`✅ Piano salvato (${res.count || plan.slips.length} schedine) su Neon!`);
    await loadAllData(true);
    switchTab("slips");
  } catch (err) {
    showToast(err.message || "Errore salvataggio piano", true);
  } finally {
    state.savingPlan = false;
    renderPlan();
  }
}

function renderBuilder() {
  const isPiano = state.builderMode === "piano";
  const slidersCard = document.getElementById("builderSlidersCard");
  if (slidersCard) slidersCard.classList.toggle("hidden", isPiano);
  const planSec = document.getElementById("planSection");
  if (planSec) planSec.classList.toggle("hidden", !isPiano);
  const fBar = document.getElementById("builderFilterBar");
  if (fBar) fBar.classList.toggle("hidden", isPiano);
  const bList = document.getElementById("builderList");
  if (bList) bList.classList.toggle("hidden", isPiano);
  const sMeta = document.querySelector("#view-builder .section-meta");
  if (sMeta) sMeta.classList.toggle("hidden", isPiano);

  if (isPiano) {
    renderPlan();
    renderTicketDock();
    return;
  }

  const { items: list, filteredAltsByMatch, maxPoolOdds, effectiveCap } = getBuilderPoolContext();

  // Sync Slider 1: Numero Eventi
  const legsSlider = document.getElementById("legsCountSlider");
  const legsVal = document.getElementById("legsCountValue");
  const legsMid = document.getElementById("legsSliderMid");
  const legsMaxLbl = document.getElementById("legsSliderMax");
  const maxLegs = Math.max(1, Math.min(20, list.length));
  if (legsSlider) {
    legsSlider.min = "1";
    legsSlider.max = String(maxLegs);
    legsSlider.disabled = list.length === 0;
    const shownCount = Math.min(state.selectedLegs.length > 0 ? state.selectedLegs.length : state.targetLegs, maxLegs);
    legsSlider.value = String(Math.max(1, shownCount));
  }
  if (legsVal) legsVal.textContent = `${state.selectedLegs.length} / ${list.length}`;
  if (legsMid) legsMid.textContent = String(Math.max(1, Math.round(maxLegs / 2)));
  if (legsMaxLbl) legsMaxLbl.textContent = String(maxLegs);

  // Sync Slider 2: Quota Massima (step 0.20)
  const oddsSlider = document.getElementById("maxOddsSlider");
  const oddsVal = document.getElementById("maxOddsValue");
  const oddsMid = document.getElementById("oddsSliderMid");
  const oddsMaxLbl = document.getElementById("oddsSliderMax");
  const sliderMax = Math.max(1.2, maxPoolOdds);
  const isAllOdds = state.maxOddsCap == null || effectiveCap >= sliderMax - 1e-6;
  if (oddsSlider) {
    oddsSlider.min = "1.20";
    oddsSlider.max = sliderMax.toFixed(2);
    oddsSlider.step = "0.20";
    oddsSlider.value = effectiveCap.toFixed(2);
  }
  if (oddsVal) oddsVal.textContent = isAllOdds ? `Tutte (≤ ${sliderMax.toFixed(2)})` : `≤ ${effectiveCap.toFixed(2)}`;
  if (oddsMid) {
    const midStep = Math.round(((1.2 + sliderMax) / 2) / 0.2) * 0.2;
    oddsMid.textContent = `≤ ${midStep.toFixed(2)}`;
  }
  if (oddsMaxLbl) oddsMaxLbl.textContent = `Tutte (≤ ${sliderMax.toFixed(2)})`;

  document.getElementById("builderCountLabel").textContent = `${list.length} eventi disponibili`;
  document.getElementById("poolUpdatedLabel").textContent = state.pool?.updated_at
    ? `Agg: ${state.pool.updated_at}`
    : "";

  const container = document.getElementById("builderList");
  if (!list.length) {
    container.innerHTML = `<div class="empty-state">Nessun evento futuro qualificato entro quota ≤ ${effectiveCap.toFixed(2)}.<br/>Prova ad alzare la quota massima o cambiare filtro.</div>`;
    renderTicketDock();
    return;
  }

  const selectedMap = new Map(state.selectedLegs.map((lg) => [getLegKey(lg), lg]));
  const fairByMatch = (state.pool && state.pool.fair_markets) || {};

  container.innerHTML = list
    .map((baseItem) => {
      const key = getLegKey(baseItem);
      const midStr = baseItem.match_id != null ? String(baseItem.match_id) : "";
      const prevAlt = state.selectedAltByMatch[key];
      const activeItem =
        selectedMap.get(key) ||
        (prevAlt && Number(prevAlt.odds) <= effectiveCap + 1e-6 ? prevAlt : null) ||
        baseItem;
      const isSel = selectedMap.has(key);
      const evPct = (Number(activeItem.ev || 0) * 100).toFixed(1);
      const probPct = (Number(activeItem.model_prob || 0) * 100).toFixed(0);
      const dt = formatDateIt(activeItem.match_date, activeItem.kickoff_time);
      const selLbl = shortSelection(activeItem.market, activeItem.selection);

      const alts = Array.isArray(filteredAltsByMatch[key]) && filteredAltsByMatch[key].length > 1
        ? filteredAltsByMatch[key]
        : [];
      const altHtml = alts.length
        ? `<div class="alt-markets-row">${alts
            .map((a, idx) => {
              const isCur = a.market === activeItem.market && a.selection === activeItem.selection;
              return `<button type="button" class="alt-pill${isCur ? " active" : ""}" data-alt-key="${escapeHtml(key)}" data-alt-idx="${idx}">${escapeHtml(shortSelection(a.market, a.selection))} @ ${Number(a.odds).toFixed(2)}</button>`;
            })
            .join("")}</div>`
        : "";

      const fairs = midStr && Array.isArray(fairByMatch[midStr]) ? fairByMatch[midStr] : [];
      const fairHtml = fairs.length
        ? `<div class="fair-markets-row">📐 <span>Min. ADM:</span> ${fairs
            .map((f) => `<span class="fair-tag">${escapeHtml(f.label)} ≥ <b>${Number(f.min_adm_odds).toFixed(2)}</b></span>`)
            .join(" ")}</div>`
        : "";

      return `
        <div class="pick-card${isSel ? " selected" : ""}" data-key="${escapeHtml(key)}">
          <div class="pick-head">
            <span>${escapeHtml(humanizeLeague(activeItem.league))} · ${escapeHtml(dt)}</span>
            <span>${activeItem.badge ? escapeHtml(activeItem.badge) : `xG ${escapeHtml(activeItem.xg || "-")}`}</span>
          </div>
          <div class="pick-match">
            <span>${escapeHtml(activeItem.match)}</span>
            <span class="pick-check">${isSel ? "✓" : ""}</span>
          </div>
          <div class="pick-metrics">
            <span class="pill accent">${escapeHtml(selLbl)} @ ${getEffectiveOdds(activeItem).toFixed(2)}</span>
            <span class="pill green">EV +${evPct}%</span>
            <span class="pill">Prob ${probPct}%</span>
            ${renderExtraBadgesHtml(activeItem)}
          </div>
          ${renderBookCheckRow(activeItem)}
          ${altHtml}
          ${fairHtml}
          ${activeItem.reason ? `<div class="pick-reason">${escapeHtml(activeItem.reason)}</div>` : ""}
        </div>`;
    })
    .join("");

  bindBookCheckInputs(container);
  renderWatchlistSection();

  container.querySelectorAll(".alt-pill").forEach((btn) => {
    btn.addEventListener("click", (ev) => {
      ev.stopPropagation();
      const key = btn.dataset.altKey;
      const idx = parseInt(btn.dataset.altIdx || "0", 10);
      const alts = Array.isArray(filteredAltsByMatch[key]) ? filteredAltsByMatch[key] : [];
      const chosen = alts[idx];
      if (!chosen) return;
      state.selectedAltByMatch[key] = chosen;
      const selIdx = state.selectedLegs.findIndex((l) => getLegKey(l) === key);
      if (selIdx >= 0) {
        state.selectedLegs[selIdx] = chosen;
      }
      haptic("light");
      renderBuilder();
    });
  });

  container.querySelectorAll(".pick-card").forEach((el) => {
    el.addEventListener("click", () => {
      const key = el.dataset.key;
      const base = list.find((item) => getLegKey(item) === key);
      const prevAlt = state.selectedAltByMatch[key];
      const found = (prevAlt && Number(prevAlt.odds) <= effectiveCap + 1e-6 ? prevAlt : null) || base;
      if (found) toggleLegSelection(found);
    });
  });

  renderTicketDock();
}

function segClass(visual) {
  if (!visual) return "seg-wait";
  if (visual.icon === "✅") return "seg-won";
  if (visual.icon === "❌") return "seg-lost";
  if (visual.live) return "seg-live";
  if (visual.awaiting) return "seg-await";
  return "seg-wait";
}

function resolveMatchExplorerEntry(matchRow, pool = state.pool) {
  const p = pool || {};
  const mid = matchRow?.match_id != null ? Number(matchRow.match_id) : null;
  const matchKey = getLegKey(matchRow);

  // Collect real-odds options across ranked_candidates, singles, match_alternatives, profile_singles, and matchRow.real_options
  const optMap = new Map();
  let isTopPick = Boolean(matchRow?.is_top_pick);

  const pushOpt = (cand, fromTop = false) => {
    if (!cand) return;
    const odds = Number(cand.odds);
    if (!isFinite(odds) || odds <= 1.01) return;
    const cMid = cand.match_id != null ? Number(cand.match_id) : null;
    const same = (mid != null && cMid != null && mid === cMid) || getLegKey(cand) === matchKey;
    if (!same) return;
    if (fromTop) isTopPick = true;
    const key = `${String(cand.market || "").toUpperCase()}|${String(cand.selection || "").toUpperCase()}`;
    if (!optMap.has(key)) {
      optMap.set(key, {
        ...cand,
        match_id: mid != null ? mid : cand.match_id,
        league: cand.league || matchRow.league,
        match_date: cand.match_date || matchRow.match_date,
        kickoff_time: cand.kickoff_time || matchRow.kickoff_time || "",
        match: cand.match || matchRow.match,
        xg: cand.xg || matchRow.xg || "-",
        odds: Number(odds.toFixed(2)),
        min_odds: Number((Number(cand.min_odds) || 1.01).toFixed(2)),
        model_prob: Number(cand.model_prob || 0),
        ev: cand.ev != null ? Number(cand.ev) : null,
        has_real_odds: true,
      });
    }
  };

  if (Array.isArray(p.ranked_candidates)) {
    for (const c of p.ranked_candidates) pushOpt(c, true);
  }
  if (Array.isArray(p.singles)) {
    for (const c of p.singles) pushOpt(c, true);
  }
  if (mid != null && p.match_alternatives && Array.isArray(p.match_alternatives[String(mid)])) {
    for (const c of p.match_alternatives[String(mid)]) pushOpt(c, true);
  }
  if (p.profile_singles && typeof p.profile_singles === "object") {
    for (const arr of Object.values(p.profile_singles)) {
      if (Array.isArray(arr)) for (const c of arr) pushOpt(c, true);
    }
  }
  if (Array.isArray(matchRow?.real_options)) {
    for (const c of matchRow.real_options) pushOpt(c, false);
  }
  if (matchRow?.best_model_pick && matchRow.best_model_pick.has_real_odds) {
    pushOpt(matchRow.best_model_pick, false);
  }

  const realOptions = [...optMap.values()].sort(
    (a, b) => (Number(b.ev) || 0) + 0.12 * (Number(b.model_prob) || 0) - ((Number(a.ev) || 0) + 0.12 * (Number(a.model_prob) || 0))
  );

  if (realOptions.length > 0) {
    return {
      tier: isTopPick ? "top_pick" : "model_real",
      hasRealOdds: true,
      isTopPick,
      bestPick: realOptions[0],
      realOptions: realOptions.slice(0, 3),
    };
  }

  // Case 3: Fair Odds Only (no bookmaker odds feed -> NO fake EV, NO Kelly, read-only fair reference)
  if (matchRow?.best_model_pick && !matchRow.best_model_pick.has_real_odds) {
    const bp = matchRow.best_model_pick;
    return {
      tier: "fair_only",
      hasRealOdds: false,
      isTopPick: false,
      bestPick: { ...bp, odds: null, ev: null, has_real_odds: false },
      realOptions: [],
    };
  }

  const p1 = Number(matchRow?.prob_1 || 0) / 100;
  const px = Number(matchRow?.prob_x || 0) / 100;
  const p2 = Number(matchRow?.prob_2 || 0) / 100;
  const po25 = Number(matchRow?.prob_over25 || 0) / 100;
  const statOpts = [
    { market: "1X2", selection: "HOME", model_prob: p1 },
    { market: "1X2", selection: "DRAW", model_prob: px },
    { market: "1X2", selection: "AWAY", model_prob: p2 },
    { market: "DOUBLE_CHANCE", selection: "1X", model_prob: p1 + px },
    { market: "DOUBLE_CHANCE", selection: "X2", model_prob: px + p2 },
    { market: "TOTALS", selection: "OVER_2.5", model_prob: po25 },
    { market: "TOTALS", selection: "UNDER_2.5", model_prob: po25 > 0 ? Math.max(0, 1 - po25) : 0 },
  ].filter((o) => o.model_prob > 0);
  const balanced = statOpts.filter((o) => o.model_prob >= 0.42 && o.model_prob <= 0.85);
  const chosen = (balanced.length ? balanced : statOpts).sort((a, b) => b.model_prob - a.model_prob)[0] || {
    market: "1X2",
    selection: "HOME",
    model_prob: 0.5,
  };
  const pSafe = Math.max(0.05, chosen.model_prob);
  return {
    tier: "fair_only",
    hasRealOdds: false,
    isTopPick: false,
    bestPick: {
      match_id: mid,
      league: matchRow?.league || "",
      match_date: matchRow?.match_date || "",
      kickoff_time: matchRow?.kickoff_time || "",
      match: matchRow?.match || "",
      market: chosen.market,
      selection: chosen.selection,
      odds: null,
      fair_odds: Number((1 / pSafe).toFixed(2)),
      min_odds: Number(((1 / pSafe) * 1.07).toFixed(2)),
      model_prob: Number(chosen.model_prob.toFixed(4)),
      ev: null,
      xg: matchRow?.xg || "-",
      has_real_odds: false,
    },
    realOptions: [],
  };
}

function renderLeagues() {
  const tabsBar = document.getElementById("leagueTabsBar");
  const listEl = document.getElementById("leaguesList");
  const countLbl = document.getElementById("leagueCountLabel");
  const calBadge = document.getElementById("leagueCalibratedBadge");
  if (!tabsBar || !listEl) return;

  const pool = state.pool;
  const allMatches = ((pool && pool.matches) || []).filter((m) => matchesDateWindow(m, state.leagueDaysFilter));

  const countsByLeague = {};
  for (const m of allMatches) {
    const code = String(m.league || "").toUpperCase();
    if (!code) continue;
    countsByLeague[code] = (countsByLeague[code] || 0) + 1;
  }

  const knownOrder = [
    ...LEAGUE_ORDER,
    ...((pool && Array.isArray(pool.active_leagues) ? pool.active_leagues : []) || []),
    ...Object.keys(countsByLeague),
  ];
  const uniqueOrder = [...new Set(knownOrder.map((c) => String(c || "").toUpperCase()).filter(Boolean))];
  const visibleLeagues = uniqueOrder.filter((code) => (countsByLeague[code] || 0) > 0);

  if (!visibleLeagues.length) {
    tabsBar.innerHTML = "";
    if (countLbl) countLbl.textContent = "0 partite in programma";
    if (calBadge) calBadge.textContent = "";
    listEl.innerHTML = `<div class="empty-state">Nessuna partita in programma per la finestra temporale selezionata.</div>`;
    renderTicketDock();
    return;
  }

  if (!visibleLeagues.includes(state.selectedLeagueTab)) {
    state.selectedLeagueTab = visibleLeagues[0];
  }

  tabsBar.innerHTML = visibleLeagues
    .map((code) => {
      const active = code === state.selectedLeagueTab;
      const flag = LEAGUE_FLAGS[code] || "⚽";
      return `<button type="button" class="league-tab-btn${active ? " active" : ""}" data-ltab="${escapeHtml(code)}">${flag} ${escapeHtml(humanizeLeague(code))} <span class="lg-cnt">(${countsByLeague[code]})</span></button>`;
    })
    .join("");

  tabsBar.querySelectorAll(".league-tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.selectedLeagueTab = btn.dataset.ltab;
      haptic("light");
      renderLeagues();
    });
  });

  const q = state.leagueSearch.trim().toLowerCase();
  const leagueMatches = allMatches
    .filter((m) => {
      if (String(m.league || "").toUpperCase() !== state.selectedLeagueTab) return false;
      if (q && !String(m.match || "").toLowerCase().includes(q)) return false;
      return true;
    })
    .sort((a, b) => String(a.kickoff_time || a.match_date || "").localeCompare(String(b.kickoff_time || b.match_date || "")));

  const calibratedList = (pool && Array.isArray(pool.calibrated_leagues)) ? pool.calibrated_leagues.map((x) => String(x).toUpperCase()) : [];
  const isCal = calibratedList.includes(state.selectedLeagueTab);
  if (countLbl) countLbl.textContent = `${leagueMatches.length} partite · ${humanizeLeague(state.selectedLeagueTab)}`;
  if (calBadge) {
    calBadge.innerHTML = isCal
      ? `<span class="pill green">✓ Calibrata</span>`
      : `<span class="pill amber">⚠️ Non calibrata</span>`;
  }

  if (!leagueMatches.length) {
    listEl.innerHTML = `<div class="empty-state">Nessuna partita trovata per i filtri selezionati in ${escapeHtml(humanizeLeague(state.selectedLeagueTab))}.</div>`;
    renderTicketDock();
    return;
  }

  const selectedMap = new Map(state.selectedLegs.map((lg) => [getLegKey(lg), lg]));
  const fairByMatch = (pool && pool.fair_markets) || {};
  const entriesByKey = {};

  listEl.innerHTML = leagueMatches
    .map((m) => {
      const key = getLegKey(m);
      const midStr = m.match_id != null ? String(m.match_id) : "";
      const entry = resolveMatchExplorerEntry(m, pool);
      entriesByKey[key] = entry;
      const dt = formatDateIt(m.match_date, m.kickoff_time);
      const isSel = selectedMap.has(key);

      const tierBadge = entry.tier === "top_pick"
        ? `<span class="pill green">⭐ Top Pick</span>`
        : entry.tier === "model_real"
        ? `<span class="pill amber">📊 Modello</span>`
        : `<span class="pill muted">📐 Solo Fair Odds</span>`;

      const probsStrip = `
        <div class="match-probs-strip">
          <div class="prob-cell">1<b>${Number(m.prob_1 || 0).toFixed(0)}%</b></div>
          <div class="prob-cell">X<b>${Number(m.prob_x || 0).toFixed(0)}%</b></div>
          <div class="prob-cell">2<b>${Number(m.prob_2 || 0).toFixed(0)}%</b></div>
          <div class="prob-cell">O2.5<b>${Number(m.prob_over25 || 0).toFixed(0)}%</b></div>
        </div>`;

      let pickBoxHtml = "";
      let altHtml = "";
      if (entry.hasRealOdds) {
        const activePick = selectedMap.get(key) || state.selectedLeagueAltByMatch[key] || entry.bestPick;
        const selLbl = shortSelection(activePick.market, activePick.selection);
        const evVal = activePick.ev != null ? Number(activePick.ev) * 100 : null;
        const evChip = evVal != null
          ? `<span class="pill ${evVal >= 0 ? "green" : "muted"}">EV ${evVal >= 0 ? "+" : ""}${evVal.toFixed(1)}%</span>`
          : "";
        pickBoxHtml = `
          <div class="league-pick-box">
            <div>
              <div class="pick-metrics" style="margin-top:0;">
                <span class="pill accent">${escapeHtml(selLbl)} @ ${getEffectiveOdds(activePick).toFixed(2)}</span>
                <span class="pill">Prob ${(Number(activePick.model_prob || 0) * 100).toFixed(0)}%</span>
                ${evChip}
                ${renderExtraBadgesHtml(activePick)}
              </div>
            </div>
            <button type="button" class="btn-add-leg${isSel ? " added" : ""}" data-ladd="${escapeHtml(key)}">${isSel ? "✓ In schedina" : "➕ Aggiungi"}</button>
          </div>
          ${renderBookCheckRow(activePick)}`;
        if (entry.realOptions.length > 1) {
          altHtml = `<div class="alt-markets-row">${entry.realOptions
            .map((a, idx) => {
              const isCur = a.market === activePick.market && a.selection === activePick.selection;
              return `<button type="button" class="alt-pill${isCur ? " active" : ""}" data-lalt-key="${escapeHtml(key)}" data-lalt-idx="${idx}">${escapeHtml(shortSelection(a.market, a.selection))} @ ${Number(a.odds).toFixed(2)}</button>`;
            })
            .join("")}</div>`;
        }
      } else {
        const bp = entry.bestPick;
        const selLbl = shortSelection(bp.market, bp.selection);
        pickBoxHtml = `
          <div class="league-pick-box fair-only">
            <div>
              <div class="pick-metrics" style="margin-top:0;">
                <span class="pill muted">${escapeHtml(selLbl)}</span>
                <span class="pill">Prob ${(Number(bp.model_prob || 0) * 100).toFixed(0)}%</span>
                <span class="pill">Fair ${Number(bp.fair_odds || 1).toFixed(2)}</span>
                <span class="pill">Min ADM ≥ ${Number(bp.min_odds || 1).toFixed(2)}</span>
              </div>
              <div class="fair-only-note">Quota bookmaker non disponibile: nessun calcolo +EV/Kelly automatico.</div>
            </div>
          </div>`;
      }

      const fairs = Array.isArray(m.fair_markets)
        ? m.fair_markets
        : (midStr && Array.isArray(fairByMatch[midStr]) ? fairByMatch[midStr] : []);
      const fairHtml = fairs.length
        ? `<div class="fair-markets-row">📐 <span>Min. ADM:</span> ${fairs
            .map((f) => `<span class="fair-tag">${escapeHtml(f.label)} ≥ <b>${Number(f.min_adm_odds).toFixed(2)}</b></span>`)
            .join(" ")}</div>`
        : "";

      return `
        <div class="pick-card${isSel ? " selected" : ""}">
          <div class="pick-head">
            <span>${escapeHtml(dt)} · xG ${escapeHtml(m.xg || "-")}</span>
            ${tierBadge}
          </div>
          <div class="pick-match">
            <span>${escapeHtml(m.match)}</span>
            <span class="pick-check">${isSel ? "✓" : ""}</span>
          </div>
          ${probsStrip}
          ${pickBoxHtml}
          ${altHtml}
          ${fairHtml}
        </div>`;
    })
    .join("");

  bindBookCheckInputs(listEl);

  listEl.querySelectorAll(".btn-add-leg").forEach((btn) => {
    btn.addEventListener("click", (ev) => {
      ev.stopPropagation();
      const key = btn.dataset.ladd;
      const entry = entriesByKey[key];
      if (!entry || !entry.hasRealOdds) return;
      const chosen = state.selectedLeagueAltByMatch[key] || entry.bestPick;
      toggleLegSelection(chosen);
    });
  });

  listEl.querySelectorAll("[data-lalt-key]").forEach((btn) => {
    btn.addEventListener("click", (ev) => {
      ev.stopPropagation();
      const key = btn.dataset.laltKey;
      const idx = parseInt(btn.dataset.laltIdx || "0", 10);
      const entry = entriesByKey[key];
      const chosen = entry && entry.realOptions ? entry.realOptions[idx] : null;
      if (!chosen) return;
      state.selectedLeagueAltByMatch[key] = chosen;
      const selIdx = state.selectedLegs.findIndex((l) => getLegKey(l) === key);
      if (selIdx >= 0) {
        state.selectedLegs[selIdx] = chosen;
      }
      haptic("light");
      renderLeagues();
      renderTicketDock();
    });
  });

  renderTicketDock();
}

function renderWatchlistSection() {
  const sec = document.getElementById("watchlistSection");
  if (!sec) return;
  const raw = (state.pool && Array.isArray(state.pool.watchlist_candidates)) ? state.pool.watchlist_candidates : [];
  const filtered = raw.filter(
    (c) => matchesDateWindow(c, state.daysFilter) && matchesLeagueGroup(c, state.leagueFilter)
  );
  if (!filtered.length || state.builderMode === "piano") {
    sec.classList.add("hidden");
    sec.innerHTML = "";
    return;
  }
  const selectedMap = new Map(state.selectedLegs.map((lg) => [getLegKey(lg), lg]));
  sec.classList.remove("hidden");
  sec.innerHTML = `
    <div class="watchlist-head">
      <span>🟡 Watchlist · Fascia Balanced (${filtered.length})</span>
      <span class="leg-meta">Prob ≥45% · Q ≤2.80 · Non nel bot</span>
    </div>
    <div class="cards-stack">${filtered
      .slice(0, 8)
      .map((item) => {
        const key = getLegKey(item);
        const isSel = selectedMap.has(key);
        const selLbl = shortSelection(item.market, item.selection);
        const evPct = (Number(item.ev || 0) * 100).toFixed(1);
        return `
          <div class="pick-card${isSel ? " selected" : ""}" data-wkey="${escapeHtml(key)}">
            <div class="pick-head">
              <span>${escapeHtml(humanizeLeague(item.league))} · ${escapeHtml(formatDateIt(item.match_date, item.kickoff_time))}</span>
              <span class="pill amber">🟡 WATCHLIST</span>
            </div>
            <div class="pick-match"><span>${escapeHtml(item.match)}</span><span class="pick-check">${isSel ? "✓" : ""}</span></div>
            <div class="pick-metrics">
              <span class="pill accent">${escapeHtml(selLbl)} @ ${getEffectiveOdds(item).toFixed(2)}</span>
              <span class="pill green">EV +${evPct}%</span>
              <span class="pill">Prob ${(Number(item.model_prob || 0) * 100).toFixed(0)}%</span>
              ${renderExtraBadgesHtml(item)}
            </div>
            ${renderBookCheckRow(item)}
          </div>`;
      })
      .join("")}</div>`;
  bindBookCheckInputs(sec);
  sec.querySelectorAll("[data-wkey]").forEach((el) => {
    el.addEventListener("click", () => {
      const found = filtered.find((c) => getLegKey(c) === el.dataset.wkey);
      if (found) toggleLegSelection(found);
    });
  });
}

function computePersonalEdgeProfile(slips) {
  const closed = (slips || []).filter((s) => ["WON", "LOST"].includes(String(s.status || "").toUpperCase()));
  const byLegs = {};
  const byLeague = {};
  const byMarket = {};

  const addRow = (bucket, label, won, stake, pnl) => {
    if (!bucket[label]) bucket[label] = { label, total: 0, won: 0, staked: 0, pnl: 0 };
    bucket[label].total += 1;
    if (won) bucket[label].won += 1;
    bucket[label].staked += stake;
    bucket[label].pnl += pnl;
  };

  for (const s of closed) {
    const won = String(s.status).toUpperCase() === "WON";
    const stake = Number(s.stake_eur || 0);
    const pnl = Number(s.pnl_eur || 0);
    const legs = Array.isArray(s.legs) ? s.legs : [];
    const n = legs.length;
    const legGroup = n <= 1 ? "Singole (1)" : n <= 3 ? "Multiple 2-3" : "Multiple 4+";
    addRow(byLegs, legGroup, won, stake, pnl);

    const unitStake = n > 0 ? stake / n : stake;
    for (const lg of legs) {
      const lSt = String(lg.status || "").toUpperCase();
      if (lSt !== "WON" && lSt !== "LOST") continue;
      const lWon = lSt === "WON";
      const lPnl = lWon ? unitStake * (Number(lg.odds || 1) - 1) : -unitStake;
      addRow(byLeague, humanizeLeague(lg.league_code || lg.league || "ALTRO"), lWon, unitStake, lPnl);
      addRow(byMarket, String(lg.market || "ALTRO").toUpperCase(), lWon, unitStake, lPnl);
    }
  }

  const finalize = (obj) =>
    Object.values(obj)
      .map((r) => ({
        ...r,
        wr: r.total > 0 ? (r.won / r.total) * 100 : 0,
        roi: r.staked > 0 ? (r.pnl / r.staked) * 100 : 0,
      }))
      .sort((a, b) => b.total - a.total)
      .slice(0, 6);

  return {
    closedCount: closed.length,
    legs: finalize(byLegs),
    league: finalize(byLeague),
    market: finalize(byMarket),
  };
}

function renderPersonalEdgeProfile(slips) {
  const box = document.getElementById("personalEdgeBox");
  if (!box) return;
  const prof = computePersonalEdgeProfile(slips);
  if (!state.initData || prof.closedCount === 0) {
    box.classList.add("hidden");
    box.innerHTML = "";
    return;
  }
  const rows = prof[state.edgeDim] || prof.legs;
  box.classList.remove("hidden");
  box.innerHTML = `
    <div class="edge-profile-card">
      <div class="card-title" style="margin-bottom:4px;">🧭 Personal Edge Profile (${prof.closedCount} chiuse)</div>
      <div class="edge-tabs">
        <button type="button" class="edge-tab-btn${state.edgeDim === "legs" ? " active" : ""}" data-edim="legs">Per Gambe</button>
        <button type="button" class="edge-tab-btn${state.edgeDim === "league" ? " active" : ""}" data-edim="league">Per Lega</button>
        <button type="button" class="edge-tab-btn${state.edgeDim === "market" ? " active" : ""}" data-edim="market">Per Mercato</button>
      </div>
      ${
        rows.length
          ? rows
              .map(
                (r) => `
          <div class="prof-row">
            <div><strong>${escapeHtml(r.label)}</strong><div class="leg-meta">${r.total} ev · ${r.won}✅ · WR ${r.wr.toFixed(0)}%</div></div>
            <div style="text-align:right"><strong class="${r.pnl >= 0 ? "pos" : "neg"}">${r.pnl >= 0 ? "+" : ""}${r.pnl.toFixed(2)}€</strong><div class="leg-meta">ROI ${r.roi >= 0 ? "+" : ""}${r.roi.toFixed(1)}%</div></div>
          </div>`
              )
              .join("")
          : `<div class="leg-meta">Dati insufficienti per questa vista.</div>`
      }
    </div>`;
  box.querySelectorAll("[data-edim]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.edgeDim = btn.dataset.edim;
      renderPersonalEdgeProfile(slips);
    });
  });
}

function renderSlips() {
  const bSlips = state.bootstrap?.slips || [];
  renderPersonalEdgeProfile(bSlips);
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
              st === "OPEN" || canDel
                ? `<div class="slip-foot"><span class="leg-meta">Salvata il ${escapeHtml(String(s.created_at || "").slice(0, 10))}</span><div class="slip-foot-actions">${
                    st === "OPEN"
                      ? `<button class="btn-share" data-share="${s.id}" type="button">📤 Condividi</button>`
                      : ""
                  }${
                    canDel
                      ? `<button class="btn-del" data-del="${s.id}" type="button">🗑 Elimina</button>`
                      : ""
                  }</div></div>`
                : ""
            }
          </div>
        </div>`;
    })
    .join("");

  container.querySelectorAll(".btn-share").forEach((btn) => {
    btn.addEventListener("click", () => shareSlipToGroup(Number(btn.dataset.share)));
  });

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
  const scorers = (props.scorers || []).filter((p) => isFutureMatch(p, 7));
  const shots = (props.shots || []).filter((p) => isFutureMatch(p, 7));
  const cards = (props.cards || []).filter((p) => isFutureMatch(p, 7));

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
  renderLeagues();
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
    const profileName = state.maxOddsCap != null
      ? `q${Number(state.maxOddsCap).toFixed(2)}_${state.selectedLegs.length}leg`
      : `mix_${state.selectedLegs.length}leg`;
    const res = await apiFetch("/api/me/slips", {
      method: "POST",
      body: JSON.stringify({
        mode: "builder",
        profileName,
        stakeEur: state.stakeEur,
        legs: state.selectedLegs.map((lg) => ({
          ...lg,
          odds: getEffectiveOdds(lg),
        })),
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

async function shareSlipToGroup(slipId) {
  if (!state.initData || !slipId) return;
  try {
    await apiFetch(`/api/me/slips/${slipId}/share`, { method: "POST" });
    haptic("medium");
    showToast(`📤 Schedina #${slipId} condivisa nel gruppo!`);
  } catch (err) {
    showToast(err.message || "Impossibile condividere nel gruppo", true);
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
  if (tab === "leagues") renderLeagues();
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
      if (state.builderMode !== "piano") applyBuilderDefaultSelection();
      renderBuilder();
    });
  });

  const legsSlider = document.getElementById("legsCountSlider");
  if (legsSlider) {
    legsSlider.addEventListener("input", (e) => {
      const n = parseInt(e.target.value, 10);
      if (!isNaN(n) && n >= 1) {
        state.targetLegs = n;
        applyBuilderDefaultSelection();
        renderBuilder();
      }
    });
  }

  const oddsSlider = document.getElementById("maxOddsSlider");
  if (oddsSlider) {
    oddsSlider.addEventListener("input", (e) => {
      const val = Math.round(parseFloat(e.target.value) * 100) / 100;
      const sliderMax = parseFloat(e.target.max || "5.00");
      if (!isNaN(val) && val >= 1.2) {
        state.maxOddsCap = val >= sliderMax - 1e-6 ? null : val;
        for (const [k, alt] of Object.entries(state.selectedAltByMatch)) {
          if (state.maxOddsCap != null && Number(alt?.odds) > state.maxOddsCap + 1e-6) {
            delete state.selectedAltByMatch[k];
          }
        }
        applyBuilderDefaultSelection();
        renderBuilder();
      }
    });
  }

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
      const raw = String(btn.dataset.days || "7");
      if (raw === "weekend") {
        state.daysFilter = "weekend";
      } else {
        const d = parseInt(raw, 10);
        state.daysFilter = [0, 3, 5, 7].includes(d) ? d : 7;
      }
      document.querySelectorAll("[data-days]").forEach((b) => b.classList.toggle("active", b === btn));
      applyBuilderDefaultSelection();
      renderBuilder();
    });
  });

  document.querySelectorAll("[data-mgrp]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const fam = String(btn.dataset.mgrp || "ALL").toUpperCase();
      state.marketFamilyFilter = ["ALL", "OUTCOME", "OVER_GG", "UNDER_NG", "MG_COMBO"].includes(fam) ? fam : "ALL";
      document.querySelectorAll("[data-mgrp]").forEach((b) => b.classList.toggle("active", b === btn));
      if (state.marketFamilyFilter !== "ALL") {
        for (const [k, alt] of Object.entries(state.selectedAltByMatch)) {
          if (getMarketFamily(alt) !== state.marketFamilyFilter) {
            delete state.selectedAltByMatch[k];
          }
        }
      }
      applyBuilderDefaultSelection();
      renderBuilder();
    });
  });

  document.querySelectorAll("[data-ldays]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const raw = String(btn.dataset.ldays || "7");
      state.leagueDaysFilter = ["0", "weekend", "7"].includes(raw) ? raw : "7";
      document.querySelectorAll("[data-ldays]").forEach((b) => b.classList.toggle("active", b === btn));
      renderLeagues();
    });
  });

  const lgSearch = document.getElementById("leagueSearchInput");
  if (lgSearch) {
    lgSearch.addEventListener("input", (e) => {
      state.leagueSearch = e.target.value || "";
      renderLeagues();
    });
  }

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

  const copilotBtn = document.getElementById("btnToggleCopilot");
  if (copilotBtn) {
    copilotBtn.addEventListener("click", () => {
      state.copilotOpen = !state.copilotOpen;
      haptic("light");
      renderTicketDock();
    });
  }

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
    renderLeagues();
  });

  const planInput = document.getElementById("planBudgetInput");
  if (planInput) {
    planInput.addEventListener("input", (e) => {
      const val = parseFloat(e.target.value);
      if (!isNaN(val) && val >= 1) {
        state.planBudgetEur = Math.min(50000, Math.round(val * 100) / 100);
        renderPlan();
      }
    });
  }
  document.querySelectorAll(".plan-budget-chip").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.planBudgetEur = Number(btn.dataset.pbudget || 20);
      renderPlan();
    });
  });
  document.querySelectorAll(".plan-num-chip").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.planNumSlips = parseInt(btn.dataset.pnum || "3", 10) || 3;
      renderPlan();
    });
  });
  const btnSavePlan = document.getElementById("btnSavePlan");
  if (btnSavePlan) {
    btnSavePlan.addEventListener("click", saveCurrentPlan);
  }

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
  if (["builder", "leagues", "slips", "kpi", "radar"].includes(sp)) {
    switchTab(sp);
    return;
  }
  if (sp.startsWith("league_")) {
    const code = sp.replace("league_", "").toUpperCase();
    if (LEAGUE_ORDER.includes(code)) {
      state.selectedLeagueTab = code;
      switchTab("leagues");
      return;
    }
  }
  if (sp === "piano") {
    state.builderMode = "piano";
    document.querySelectorAll("[data-bmode]").forEach((b) => b.classList.toggle("active", b.dataset.bmode === "piano"));
    switchTab("builder");
    renderBuilder();
    return;
  }
  if (sp.startsWith("profilo_")) {
    const prof = sp.replace("profilo_", "");
    const legacyCaps = { conservativo: 1.6, equilibrato: 2.2, aggressivo: 3.6, bomba: 5.0 };
    if (legacyCaps[prof] != null) {
      state.builderMode = "builder";
      state.maxOddsCap = legacyCaps[prof];
      document.querySelectorAll("[data-bmode]").forEach((b) => b.classList.toggle("active", b.dataset.bmode === "builder"));
      applyBuilderDefaultSelection();
      switchTab("builder");
      renderBuilder();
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
