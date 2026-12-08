"""Dynamic Elo rating tracker for football teams."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any


@dataclass
class EloTracker:
    base_rating: float = 1500.0
    home_advantage: float = 65.0
    k_factor: float = 24.0
    ratings: dict[str, float] = field(default_factory=dict)
    last_season: str | None = None

    def get_rating(self, team: str) -> float:
        return self.ratings.get(team, self.base_rating)

    def expected_score(self, home_team: str, away_team: str) -> float:
        r_h = self.get_rating(home_team) + self.home_advantage
        r_a = self.get_rating(away_team)
        return 1.0 / (1.0 + 10.0 ** ((r_a - r_h) / 400.0))

    def predict_1x2_prior(self, home_team: str, away_team: str) -> tuple[float, float, float]:
        """Lightweight 1X2 probability estimate from Elo difference."""
        e_h = self.expected_score(home_team, away_team)
        diff = (self.get_rating(home_team) + self.home_advantage) - self.get_rating(away_team)
        p_draw = 0.28 * math.exp(-((diff / 220.0) ** 2))
        p_home = max(0.02, e_h * (1.0 - p_draw))
        p_away = max(0.02, (1.0 - e_h) * (1.0 - p_draw))
        total = p_home + p_draw + p_away
        return p_home / total, p_draw / total, p_away / total

    def update(
        self,
        home_team: str,
        away_team: str,
        home_goals: int,
        away_goals: int,
        season: str | None = None,
    ) -> None:
        if season and self.last_season and season != self.last_season:
            # Regress 30% toward mean between seasons
            for t in list(self.ratings.keys()):
                self.ratings[t] = 0.70 * self.ratings[t] + 0.30 * self.base_rating
        if season:
            self.last_season = season

        e_h = self.expected_score(home_team, away_team)
        if home_goals > away_goals:
            s_h = 1.0
        elif home_goals == away_goals:
            s_h = 0.5
        else:
            s_h = 0.0

        gd = abs(home_goals - away_goals)
        mov_mult = math.log(gd + 1.0) * (2.2 / (((self.get_rating(home_team) - self.get_rating(away_team)) * 0.001) + 2.2))
        mov_mult = max(0.75, min(2.0, mov_mult))

        delta = self.k_factor * mov_mult * (s_h - e_h)
        self.ratings[home_team] = self.get_rating(home_team) + delta
        self.ratings[away_team] = self.get_rating(away_team) - delta

    def fit_matches(self, matches: list[dict[str, Any]]) -> "EloTracker":
        for m in matches:
            if m.get("home_goals") is None or m.get("away_goals") is None:
                continue
            self.update(
                m["home_team"],
                m["away_team"],
                int(m["home_goals"]),
                int(m["away_goals"]),
                season=m.get("season"),
            )
        return self
