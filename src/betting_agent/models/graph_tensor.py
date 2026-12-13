"""v3.0 — Spectral Graph, Tactical Vector Space (R^5) & Low-Rank CP-3 Tensor Residual Engine.

Pure-stdlib (no numpy/scipy) residual engine layered *on top of* Dixon-Coles / Elo.
It never replaces the base model: it only produces a bounded multiplicative log-shift
on expected goals (lambda_new = lambda_base * exp(delta), |delta| <= max_log_shift).

Pillars (each one estimates the *residual* of observed goal production vs a simple
multiplicative attack/defence baseline, so it captures what ratings cannot):

1. Spectral Directed Graph
   - HodgeRank: weighted least-squares potential on the residual-dominance flow graph
     (sparse Gauss-Seidel on the graph Laplacian) + global intransitivity ratio
     (share of flow energy NOT explained by a gradient = cyclic / non-transitive part).
   - Damped Kleinberg HITS on the dominance graph (authority = beats teams that lose
     to strong teams).
2. Tactical Vector Space R^5 + Mahalanobis geometric H2H
   - 5D team style vectors (attack volume, concession, tempo, physicality, finishing).
   - Exact Mahalanobis distance with (Sigma + ridge*I)^-1 (Gauss-Jordan inversion).
   - Gaussian-kernel regression of residuals over *tactically similar* past opponents.
3. Low-rank CP-3 tensor (attacker x defender x context), rank R, L2-regularised SGD on
   log-residuals: captures pairwise style interactions (rock-paper-scissors effects).

Zero leakage: fit() uses only matches with match_date <= as_of_date; kernel history at
prediction time uses only matches with match_date < target_date.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from datetime import date
from typing import Any

CUP_CODES = ("UCL", "UEL", "UECL")


@dataclass
class GraphTensorAdjustment:
    delta_home: float = 0.0
    delta_away: float = 0.0
    graph_delta_home: float = 0.0
    graph_delta_away: float = 0.0
    vector_delta_home: float = 0.0
    vector_delta_away: float = 0.0
    tensor_delta_home: float = 0.0
    tensor_delta_away: float = 0.0
    tactical_distance: float | None = None
    intransitivity_ratio: float = 0.0
    nearest_analog_home: str | None = None
    nearest_analog_away: str | None = None

    @property
    def is_neutral(self) -> bool:
        return abs(self.delta_home) < 1e-9 and abs(self.delta_away) < 1e-9


def _clamp(x: float, lim: float) -> float:
    return max(-lim, min(lim, x))


def _ordinal(dt: Any) -> int | None:
    s = str(dt or "")[:10]
    try:
        return date(int(s[0:4]), int(s[5:7]), int(s[8:10])).toordinal()
    except (ValueError, IndexError):
        return None


def _f(m: dict[str, Any], key: str) -> float | None:
    v = m.get(key)
    if v is None:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------------------- linear algebra
def invert_matrix(a: list[list[float]]) -> list[list[float]]:
    """Exact Gauss-Jordan inversion with partial pivoting (small dense matrices)."""
    n = len(a)
    aug = [list(map(float, row)) + [1.0 if i == j else 0.0 for j in range(n)] for i, row in enumerate(a)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(aug[r][col]))
        if abs(aug[piv][col]) < 1e-12:
            raise ValueError("singular matrix")
        aug[col], aug[piv] = aug[piv], aug[col]
        pv = aug[col][col]
        aug[col] = [x / pv for x in aug[col]]
        for r in range(n):
            if r != col:
                fac = aug[r][col]
                if fac != 0.0:
                    row_c = aug[col]
                    aug[r] = [x - fac * y for x, y in zip(aug[r], row_c)]
    return [row[n:] for row in aug]


def mahalanobis(u: list[float], v: list[float], inv_cov: list[list[float]]) -> float:
    d = [a - b for a, b in zip(u, v)]
    q = 0.0
    for i, di in enumerate(d):
        row = inv_cov[i]
        q += di * sum(row[j] * dj for j, dj in enumerate(d))
    return math.sqrt(max(0.0, q))


# --------------------------------------------------------------------------- engine
@dataclass
class _Obs:
    ordv: int
    team: str
    opp: str
    resid_for: float
    resid_against: float
    weight: float


class GraphVectorTensorEngine:
    """Graph + vector-space + tensor residual engine (pure stdlib, deterministic)."""

    def __init__(
        self,
        graph_weight: float = 0.45,
        vector_weight: float = 0.35,
        tensor_weight: float = 0.20,
        max_log_shift: float = 0.10,
        min_training_matches: int = 60,
        window_days: int = 540,
        half_life_days: float = 210.0,
        kernel_sigma: float = 1.5,
        kernel_prior: float = 5.0,
        ridge: float = 0.25,
        tensor_rank: int = 3,
        tensor_epochs: int = 8,
        tensor_lr: float = 0.03,
        tensor_reg: float = 0.25,
        seed: int = 17,
    ) -> None:
        tot = max(1e-9, graph_weight + vector_weight + tensor_weight)
        self.graph_weight = graph_weight / tot
        self.vector_weight = vector_weight / tot
        self.tensor_weight = tensor_weight / tot
        self.max_log_shift = max_log_shift
        self.min_training_matches = min_training_matches
        self.window_days = window_days
        self.half_life_days = half_life_days
        self.kernel_sigma = kernel_sigma
        self.kernel_prior = kernel_prior
        self.ridge = ridge
        self.tensor_rank = tensor_rank
        self.tensor_epochs = tensor_epochs
        self.tensor_lr = tensor_lr
        self.tensor_reg = tensor_reg
        self.seed = seed
        self._reset()

    def _reset(self) -> None:
        self.is_fitted = False
        self.n_training = 0
        self.hodge: dict[str, float] = {}
        self.hub_z: dict[str, float] = {}
        self.auth_z: dict[str, float] = {}
        self.intransitivity_ratio = 0.0
        self.vectors: dict[str, list[float]] = {}
        self.inv_cov: list[list[float]] = []
        self.history: dict[str, list[_Obs]] = {}
        self.P: dict[str, list[float]] = {}
        self.Q: dict[str, list[float]] = {}
        self.G: list[list[float]] = []
        self.tensor_active = False

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _obs_goals(m: dict[str, Any], side: str) -> float:
        g = float(m[f"{side}_goals"])
        xg = _f(m, f"{side}_xg")
        return 0.65 * xg + 0.35 * g if xg is not None else g

    @staticmethod
    def _context(league_code: str | None, side: str) -> int:
        if str(league_code or "").upper() in CUP_CODES:
            return 2
        return 0 if side == "home" else 1

    # ------------------------------------------------------------------ fit
    def fit(self, matches: list[dict[str, Any]], as_of_date: str | None = None) -> "GraphVectorTensorEngine":
        self._reset()
        cut = str(as_of_date)[:10] if as_of_date else None
        rows: list[tuple[int, dict[str, Any]]] = []
        for m in matches:
            if m.get("home_goals") is None or m.get("away_goals") is None:
                continue
            d = str(m.get("match_date") or "")[:10]
            if cut and d > cut:
                continue
            o = _ordinal(d)
            if o is not None:
                rows.append((o, m))
        if not rows:
            return self
        rows.sort(key=lambda t: (t[0], str(t[1].get("home_team")), str(t[1].get("away_team"))))
        ref = _ordinal(cut) if cut else rows[-1][0]
        ref = ref if ref is not None else rows[-1][0]
        rows = [(o, m) for o, m in rows if ref - o <= self.window_days]
        self.n_training = len(rows)
        if self.n_training < self.min_training_matches:
            return self

        # ---- multiplicative baseline (attack x defence x venue), decay-weighted
        data = []
        for o, m in rows:
            w = 0.5 ** (max(0, ref - o) / self.half_life_days)
            data.append((o, m, str(m["home_team"]), str(m["away_team"]),
                         self._obs_goals(m, "home"), self._obs_goals(m, "away"), w))
        sw = sum(d[6] for d in data)
        avg_h = sum(d[6] * d[4] for d in data) / sw
        avg_a = sum(d[6] * d[5] for d in data) / sw
        avg = max(0.3, 0.5 * (avg_h + avg_a))
        sm_h = max(0.7, min(1.4, math.sqrt(max(1e-6, avg_h) / max(1e-6, avg_a))))
        sm_a = 1.0 / sm_h
        teams = sorted({d[2] for d in data} | {d[3] for d in data})
        att = {t: 1.0 for t in teams}
        de = {t: 1.0 for t in teams}
        prior = 2.0 * avg
        for _ in range(12):
            num_a = {t: prior for t in teams}
            den_a = {t: prior for t in teams}
            for _o, _m, h, a, oh, oa, w in data:
                num_a[h] += w * oh
                den_a[h] += w * avg * sm_h * de[a]
                num_a[a] += w * oa
                den_a[a] += w * avg * sm_a * de[h]
            att = {t: num_a[t] / den_a[t] for t in teams}
            mean_att = sum(att.values()) / len(att)
            att = {t: v / mean_att for t, v in att.items()}
            num_d = {t: prior for t in teams}
            den_d = {t: prior for t in teams}
            for _o, _m, h, a, oh, oa, w in data:
                num_d[a] += w * oh
                den_d[a] += w * avg * sm_h * att[h]
                num_d[h] += w * oa
                den_d[h] += w * avg * sm_a * att[a]
            de = {t: num_d[t] / den_d[t] for t in teams}

        samples: list[tuple[str, str, int, float, float]] = []  # attacker, defender, ctx, resid, w
        flows: list[tuple[str, str, float, float]] = []  # home, away, y, w
        self.history = {t: [] for t in teams}
        for o, m, h, a, oh, oa, w in data:
            bh = avg * sm_h * att[h] * de[a]
            ba = avg * sm_a * att[a] * de[h]
            rh = math.log((oh + 0.5) / (bh + 0.5))
            ra = math.log((oa + 0.5) / (ba + 0.5))
            lg = str(m.get("league_code") or "")
            samples.append((h, a, self._context(lg, "home"), rh, w))
            samples.append((a, h, self._context(lg, "away"), ra, w))
            flows.append((h, a, rh - ra, w))
            self.history[h].append(_Obs(o, h, a, rh, ra, w))
            self.history[a].append(_Obs(o, a, h, ra, rh, w))

        self._fit_graph(teams, flows)
        self._fit_vectors(teams, data)
        self._fit_tensor(teams, samples)
        self.is_fitted = True
        return self

    # ------------------------------------------------------------------ pillar 1
    def _fit_graph(self, teams: list[str], flows: list[tuple[str, str, float, float]]) -> None:
        adj: dict[str, list[tuple[str, float, float]]] = {t: [] for t in teams}
        for h, a, y, w in flows:
            adj[h].append((a, y, w))   # s_h - s_a ~ y
            adj[a].append((h, -y, w))  # s_a - s_h ~ -y
        lam = 0.5
        s = {t: 0.0 for t in teams}
        for _ in range(40):  # Gauss-Seidel on (L + lam I) s = div
            for t in teams:
                num = 0.0
                den = lam
                for o, y, w in adj[t]:
                    num += w * (s[o] + y)
                    den += w
                s[t] = num / den
        mean_s = sum(s.values()) / len(s)
        self.hodge = {t: v - mean_s for t, v in s.items()}
        tot_e = sum(w * y * y for _h, _a, y, w in flows)
        res_e = sum(w * (y - (self.hodge[h] - self.hodge[a])) ** 2 for h, a, y, w in flows)
        self.intransitivity_ratio = round(res_e / tot_e, 5) if tot_e > 1e-12 else 0.0

        # damped HITS on dominance graph: edge loser -> winner, weight w*margin
        out_e: dict[str, list[tuple[str, float]]] = {t: [] for t in teams}
        in_e: dict[str, list[tuple[str, float]]] = {t: [] for t in teams}
        for h, a, y, w in flows:
            if y > 0:
                out_e[a].append((h, w * y)); in_e[h].append((a, w * y))
            elif y < 0:
                out_e[h].append((a, -w * y)); in_e[a].append((h, -w * y))
        n = len(teams)
        d = 0.85
        hub = {t: 1.0 / n for t in teams}
        auth = {t: 1.0 / n for t in teams}
        for _ in range(25):
            new_auth = {t: sum(hub[u] * wt for u, wt in in_e[t]) for t in teams}
            z = sum(new_auth.values()) or 1.0
            auth = {t: (1 - d) / n + d * v / z for t, v in new_auth.items()}
            new_hub = {t: sum(auth[u] * wt for u, wt in out_e[t]) for t in teams}
            z = sum(new_hub.values()) or 1.0
            hub = {t: (1 - d) / n + d * v / z for t, v in new_hub.items()}
        self.auth_z = self._zscore(auth)
        self.hub_z = self._zscore(hub)

    @staticmethod
    def _zscore(vals: dict[str, float]) -> dict[str, float]:
        n = len(vals)
        if n < 2:
            return {k: 0.0 for k in vals}
        mu = sum(vals.values()) / n
        sd = math.sqrt(sum((v - mu) ** 2 for v in vals.values()) / n)
        if sd < 1e-12:
            return {k: 0.0 for k in vals}
        return {k: max(-2.5, min(2.5, (v - mu) / sd)) for k, v in vals.items()}

    # ------------------------------------------------------------------ pillar 2
    def _fit_vectors(self, teams: list[str], data: list[tuple]) -> None:
        acc: dict[str, list[float]] = {t: [0.0] * 6 for t in teams}  # 5 dims + weight
        for _o, m, h, a, oh, oa, w in data:
            for side, team, opp_side, g_for in (("home", h, "away", oh), ("away", a, "home", oa)):
                sot_f = _f(m, f"{side}_shots_on_target")
                sot_a = _f(m, f"{opp_side}_shots_on_target")
                sh_f = _f(m, f"{side}_shots")
                sh_a = _f(m, f"{opp_side}_shots")
                fouls = _f(m, f"{side}_fouls")
                cards = (_f(m, f"{side}_yellow") or 0.0) + 2.0 * (_f(m, f"{side}_red") or 0.0)
                g_against = self._obs_goals(m, opp_side)
                goals = float(m[f"{side}_goals"])
                xg = _f(m, f"{side}_xg")
                vec = acc[team]
                vec[0] += w * (sot_f if sot_f is not None else 3.0 * g_for)
                vec[1] += w * (sot_a if sot_a is not None else 3.0 * g_against)
                vec[2] += w * ((sh_f + sh_a) if sh_f is not None and sh_a is not None else 8.0 * (g_for + g_against))
                vec[3] += w * ((fouls if fouls is not None else 0.0) + cards)
                vec[4] += w * (goals - xg if xg is not None else 0.0)
                vec[5] += w
        raw = {t: [x / acc[t][5] for x in acc[t][:5]] for t in teams if acc[t][5] > 0}
        if len(raw) < 4:
            return
        dims = 5
        n = len(raw)
        mu = [sum(v[i] for v in raw.values()) / n for i in range(dims)]
        sd = [math.sqrt(sum((v[i] - mu[i]) ** 2 for v in raw.values()) / n) for i in range(dims)]
        self.vectors = {
            t: [((v[i] - mu[i]) / sd[i]) if sd[i] > 1e-9 else 0.0 for i in range(dims)]
            for t, v in raw.items()
        }
        cov = [[0.0] * dims for _ in range(dims)]
        for v in self.vectors.values():
            for i in range(dims):
                for j in range(dims):
                    cov[i][j] += v[i] * v[j] / n
        for i in range(dims):
            cov[i][i] += self.ridge
        self.inv_cov = invert_matrix(cov)

    def tactical_distance(self, team_a: str, team_b: str) -> float | None:
        va = self.vectors.get(team_a)
        vb = self.vectors.get(team_b)
        if va is None or vb is None or not self.inv_cov:
            return None
        return mahalanobis(va, vb, self.inv_cov)

    def _kernel_residual(
        self, team: str, target_opp: str, target_ord: int | None, use_for: bool
    ) -> tuple[float, str | None]:
        """Kernel-weighted residual of `team` vs opponents tactically similar to `target_opp`."""
        v_t = self.vectors.get(target_opp)
        if v_t is None or not self.inv_cov:
            return 0.0, None
        num = 0.0
        den = 0.0
        best_k = -1.0
        best_opp: str | None = None
        two_s2 = 2.0 * self.kernel_sigma ** 2
        dist_cache: dict[str, float] = {}
        for ob in self.history.get(team, ()):
            if target_ord is not None and ob.ordv >= target_ord:
                continue
            v_o = self.vectors.get(ob.opp)
            if v_o is None:
                continue
            dm = dist_cache.get(ob.opp)
            if dm is None:
                dm = mahalanobis(v_o, v_t, self.inv_cov)
                dist_cache[ob.opp] = dm
            k = math.exp(-(dm * dm) / two_s2)
            age = (target_ord - ob.ordv) if target_ord is not None else 0
            k *= 0.5 ** (max(0, age) / self.half_life_days)
            r = ob.resid_for if use_for else ob.resid_against
            num += k * r
            den += k
            if ob.opp != target_opp and k > best_k:
                best_k = k
                best_opp = ob.opp
        if den <= 0.0:
            return 0.0, None
        return num / (den + self.kernel_prior), best_opp

    # ------------------------------------------------------------------ pillar 3
    def _fit_tensor(self, teams: list[str], samples: list[tuple[str, str, int, float, float]]) -> None:
        if len(samples) < 2 * self.min_training_matches:
            return
        rng = random.Random(self.seed)
        R = self.tensor_rank
        self.P = {t: [rng.uniform(-0.1, 0.1) for _ in range(R)] for t in teams}
        self.Q = {t: [rng.uniform(-0.1, 0.1) for _ in range(R)] for t in teams}
        self.G = [[1.0 + rng.uniform(-0.05, 0.05) for _ in range(R)] for _ in range(3)]
        order = list(range(len(samples)))
        lr = self.tensor_lr
        reg = self.tensor_reg
        for _ in range(self.tensor_epochs):
            rng.shuffle(order)
            for idx in order:
                at, df, c, y, w = samples[idx]
                p = self.P[at]; q = self.Q[df]; g = self.G[c]
                pred = sum(p[k] * q[k] * g[k] for k in range(R))
                e = w * (y - pred)
                for k in range(R):
                    pk, qk, gk = p[k], q[k], g[k]
                    p[k] += lr * (e * qk * gk - reg * w * pk)
                    q[k] += lr * (e * pk * gk - reg * w * qk)
                    g[k] += lr * 0.1 * (e * pk * qk - reg * w * (gk - 1.0))
        self.tensor_active = True

    def tensor_residual(self, attacker: str, defender: str, ctx: int) -> float:
        if not self.tensor_active:
            return 0.0
        p = self.P.get(attacker)
        q = self.Q.get(defender)
        if p is None or q is None:
            return 0.0
        g = self.G[ctx]
        return sum(p[k] * q[k] * g[k] for k in range(self.tensor_rank))

    # ------------------------------------------------------------------ predict
    def predict_adjustment(
        self,
        home_team: str,
        away_team: str,
        match_date: str | None = None,
        league_code: str | None = None,
    ) -> GraphTensorAdjustment:
        adj = GraphTensorAdjustment(intransitivity_ratio=self.intransitivity_ratio)
        if not self.is_fitted or home_team not in self.history or away_team not in self.history:
            return adj
        t_ord = _ordinal(match_date) if match_date else None

        # Pillar 1 — HodgeRank gradient + HITS authority
        dh = self.hodge.get(home_team, 0.0) - self.hodge.get(away_team, 0.0)
        da = self.auth_z.get(home_team, 0.0) - self.auth_z.get(away_team, 0.0)
        g_diff = 0.5 * dh + 0.01 * da
        adj.graph_delta_home = round(_clamp(0.5 * g_diff, 0.08), 5)
        adj.graph_delta_away = round(_clamp(-0.5 * g_diff, 0.08), 5)

        # Pillar 2 — Mahalanobis geometric H2H (kernel regression)
        h_att, an_h = self._kernel_residual(home_team, away_team, t_ord, use_for=True)
        a_conc, _ = self._kernel_residual(away_team, home_team, t_ord, use_for=False)
        a_att, an_a = self._kernel_residual(away_team, home_team, t_ord, use_for=True)
        h_conc, _ = self._kernel_residual(home_team, away_team, t_ord, use_for=False)
        adj.vector_delta_home = round(_clamp(0.5 * (h_att + a_conc), 0.07), 5)
        adj.vector_delta_away = round(_clamp(0.5 * (a_att + h_conc), 0.07), 5)
        adj.nearest_analog_home = an_h
        adj.nearest_analog_away = an_a
        dist = self.tactical_distance(home_team, away_team)
        adj.tactical_distance = round(dist, 4) if dist is not None else None

        # Pillar 3 — CP-3 tensor residual
        adj.tensor_delta_home = round(_clamp(
            self.tensor_residual(home_team, away_team, self._context(league_code, "home")), 0.06), 5)
        adj.tensor_delta_away = round(_clamp(
            self.tensor_residual(away_team, home_team, self._context(league_code, "away")), 0.06), 5)

        dh_tot = (self.graph_weight * adj.graph_delta_home + self.vector_weight * adj.vector_delta_home
                  + self.tensor_weight * adj.tensor_delta_home)
        da_tot = (self.graph_weight * adj.graph_delta_away + self.vector_weight * adj.vector_delta_away
                  + self.tensor_weight * adj.tensor_delta_away)
        adj.delta_home = round(_clamp(dh_tot, self.max_log_shift), 5)
        adj.delta_away = round(_clamp(da_tot, self.max_log_shift), 5)
        return adj

    def diagnostics(self) -> dict[str, Any]:
        top = sorted(self.hodge.items(), key=lambda kv: kv[1], reverse=True)[:3]
        return {
            "fitted": self.is_fitted,
            "n_training": self.n_training,
            "teams": len(self.history),
            "intransitivity_ratio": self.intransitivity_ratio,
            "tensor_active": self.tensor_active,
            "vector_teams": len(self.vectors),
            "hodge_top3": [(t, round(v, 3)) for t, v in top],
        }
