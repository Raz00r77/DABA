"""Proxy-xG Estimator: trains on Serie A (real xG + box stats) to estimate xG for Serie B."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any


def _solve_linear_system(a: list[list[float]], b: list[float]) -> list[float]:
    """Gaussian elimination with partial pivoting for small dense systems."""
    n = len(b)
    aug = [row[:] + [b[i]] for i, row in enumerate(a)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(aug[r][col]))
        aug[col], aug[pivot] = aug[pivot], aug[col]
        diag = aug[col][col]
        if abs(diag) < 1e-12:
            continue
        for j in range(col, n + 1):
            aug[col][j] /= diag
        for r in range(n):
            if r == col:
                continue
            factor = aug[r][col]
            for j in range(col, n + 1):
                aug[r][j] -= factor * aug[col][j]
    return [aug[i][n] for i in range(n)]


@dataclass
class ProxyXGModel:
    """Ridge regression estimator mapping match box-score stats to expected goals (xG)."""

    alpha: float = 10.0
    weights: list[float] = field(default_factory=list)
    feature_names: tuple[str, ...] = (
        "bias",
        "shots",
        "shots_on_target",
        "corners",
        "goals",
        "is_home",
        "sot_ratio",
        "opp_sot",
        "is_heavy_weather",
    )

    @staticmethod
    def _default_prior_weights() -> list[float]:
        # 9-feature domain prior matching feature_names
        return [0.10, 0.042, 0.20, 0.022, 0.17, 0.06, 0.14, 0.015, -0.08]

    @staticmethod
    def _extract_team_features(
        shots: float,
        sot: float,
        corners: float,
        goals: float,
        is_home: float,
        opp_sot: float = 0.0,
        is_heavy_weather: float = 0.0,
    ) -> list[float]:
        sot_ratio = sot / max(1.0, shots)
        return [1.0, shots, sot, corners, goals, is_home, sot_ratio, opp_sot, is_heavy_weather]

    def fit(self, matches: list[dict[str, Any]]) -> "ProxyXGModel":
        """Fit on matches that have real home_xg/away_xg and shot statistics."""
        xs: list[list[float]] = []
        ys: list[float] = []

        for m in matches:
            if m.get("home_xg") is None or m.get("away_xg") is None:
                continue
            if m.get("is_proxy_xg"):
                continue
            hs = m.get("home_shots")
            as_ = m.get("away_shots")
            hsot = m.get("home_shots_on_target")
            asot = m.get("away_shots_on_target")
            if hs is None or as_ is None or hsot is None or asot is None:
                continue

            hc = float(m.get("home_corners") or 0)
            ac = float(m.get("away_corners") or 0)
            hg = float(m.get("home_goals") or 0)
            ag = float(m.get("away_goals") or 0)
            heavy = 1.0 if m.get("is_heavy_weather") else 0.0

            xs.append(self._extract_team_features(float(hs), float(hsot), hc, hg, 1.0, float(asot), heavy))
            ys.append(float(m["home_xg"]))

            xs.append(self._extract_team_features(float(as_), float(asot), ac, ag, 0.0, float(hsot), heavy))
            ys.append(float(m["away_xg"]))

        if len(xs) < 12:
            self.weights = self._default_prior_weights()
            return self

        d = len(xs[0])
        xtx = [[0.0] * d for _ in range(d)]
        xty = [0.0] * d

        for row, y in zip(xs, ys):
            for i in range(d):
                xty[i] += row[i] * y
                for j in range(d):
                    xtx[i][j] += row[i] * row[j]

        for i in range(1, d):  # do not regularize bias
            xtx[i][i] += self.alpha

        self.weights = _solve_linear_system(xtx, xty)
        return self

    def predict_one(
        self,
        shots: float,
        shots_on_target: float,
        corners: float,
        goals: float,
        is_home: bool,
        opp_sot: float = 0.0,
        is_heavy_weather: bool = False,
    ) -> float:
        if not self.weights or len(self.weights) != len(self.feature_names):
            self.weights = self._default_prior_weights()
        feats = self._extract_team_features(
            shots,
            shots_on_target,
            corners,
            goals,
            1.0 if is_home else 0.0,
            opp_sot,
            1.0 if is_heavy_weather else 0.0,
        )
        pred = sum(w * x for w, x in zip(self.weights, feats))
        return round(max(0.05, min(5.5, pred)), 4)

    def predict_match(self, m: dict[str, Any]) -> tuple[float, float] | None:
        hs = m.get("home_shots")
        as_ = m.get("away_shots")
        hsot = m.get("home_shots_on_target")
        asot = m.get("away_shots_on_target")
        if hs is None or as_ is None or hsot is None or asot is None:
            return None
        heavy = bool(m.get("is_heavy_weather", False))
        h_xg = self.predict_one(
            float(hs),
            float(hsot),
            float(m.get("home_corners") or 0),
            float(m.get("home_goals") or 0),
            True,
            opp_sot=float(asot),
            is_heavy_weather=heavy,
        )
        a_xg = self.predict_one(
            float(as_),
            float(asot),
            float(m.get("away_corners") or 0),
            float(m.get("away_goals") or 0),
            False,
            opp_sot=float(hsot),
            is_heavy_weather=heavy,
        )
        return h_xg, a_xg
