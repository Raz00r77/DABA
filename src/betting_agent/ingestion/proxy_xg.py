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
    )

    @staticmethod
    def _extract_team_features(
        shots: float,
        sot: float,
        corners: float,
        goals: float,
        is_home: float,
    ) -> list[float]:
        return [1.0, shots, sot, corners, goals, is_home]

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

            xs.append(self._extract_team_features(float(hs), float(hsot), hc, hg, 1.0))
            ys.append(float(m["home_xg"]))

            xs.append(self._extract_team_features(float(as_), float(asot), ac, ag, 0.0))
            ys.append(float(m["away_xg"]))

        if len(xs) < 10:
            # Sensible domain prior fallback if insufficient training data
            self.weights = [0.12, 0.045, 0.21, 0.025, 0.18, 0.06]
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
    ) -> float:
        if not self.weights:
            self.weights = [0.12, 0.045, 0.21, 0.025, 0.18, 0.06]
        feats = self._extract_team_features(
            shots, shots_on_target, corners, goals, 1.0 if is_home else 0.0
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
        h_xg = self.predict_one(
            float(hs),
            float(hsot),
            float(m.get("home_corners") or 0),
            float(m.get("home_goals") or 0),
            True,
        )
        a_xg = self.predict_one(
            float(as_),
            float(asot),
            float(m.get("away_corners") or 0),
            float(m.get("away_goals") or 0),
            False,
        )
        return h_xg, a_xg
