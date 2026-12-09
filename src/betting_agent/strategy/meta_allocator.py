"""CLV-Weighted Meta-Allocator: Bayesian stake and min-EV adaptation per league and market."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from betting_agent.config import MetaAllocationConfig


@dataclass
class AllocationAdjustment:
    ev_delta: float
    stake_multiplier: float
    shrunk_clv_pct: float
    sample_size: int


class MetaAllocator:
    """Adapts min_ev threshold and Kelly stake multiplier using Bayesian-shrunk CLV%."""

    def __init__(
        self,
        records: list[dict[str, Any]] | None = None,
        cfg: MetaAllocationConfig | None = None,
        prior_n: float = 15.0,
    ) -> None:
        self.cfg = cfg or MetaAllocationConfig()
        self.prior_n = prior_n
        self.records = records or []
        self.total_settled = len(self.records)

        self.by_league_clv: dict[str, list[float]] = {}
        self.by_market_clv: dict[str, list[float]] = {}
        self.by_pair_clv: dict[tuple[str, str], list[float]] = {}

        for r in self.records:
            clv = r.get("clv_pct")
            if clv is None:
                continue
            clv_f = float(clv)
            lg = str(r.get("league_code") or "")
            mkt = str(r.get("market") or "").upper()
            if lg:
                self.by_league_clv.setdefault(lg, []).append(clv_f)
            if mkt:
                self.by_market_clv.setdefault(mkt, []).append(clv_f)
            if lg and mkt:
                self.by_pair_clv.setdefault((lg, mkt), []).append(clv_f)

    @classmethod
    def from_store(
        cls,
        store: Any,
        cfg: MetaAllocationConfig | None = None,
    ) -> "MetaAllocator":
        records: list[dict[str, Any]] = []
        if hasattr(store, "get_settled_clv_records"):
            records = store.get_settled_clv_records()
        return cls(records=records, cfg=cfg)

    def _shrunk_clv(self, clvs: list[float]) -> float:
        if not clvs:
            return 0.0
        n = len(clvs)
        mean_clv = sum(clvs) / n
        return (n * mean_clv) / (n + self.prior_n)

    def get_adjustment(
        self,
        league_code: str,
        market: str,
        allow_shadow: bool = False,
    ) -> AllocationAdjustment:
        min_req = self.cfg.min_samples if hasattr(self.cfg, "min_samples") else self.cfg.min_settled_picks
        active = self.cfg.enabled or (allow_shadow and getattr(self.cfg, "shadow_mode", False))
        if not active or (not allow_shadow and self.total_settled < max(min_req, self.cfg.min_settled_picks)):
            return AllocationAdjustment(
                ev_delta=0.0,
                stake_multiplier=1.0,
                shrunk_clv_pct=0.0,
                sample_size=self.total_settled,
            )

        lg = str(league_code or "")
        mkt = str(market or "").upper()
        pair_clvs = self.by_pair_clv.get((lg, mkt), [])
        lg_clvs = self.by_league_clv.get(lg, [])
        mkt_clvs = self.by_market_clv.get(mkt, [])

        # Hierarchical shrinkage: pair when >= 10, else blend league & market
        if len(pair_clvs) >= 10:
            shrunk = self._shrunk_clv(pair_clvs)
            n = len(pair_clvs)
        else:
            s_lg = self._shrunk_clv(lg_clvs)
            s_mkt = self._shrunk_clv(mkt_clvs)
            if lg_clvs and mkt_clvs:
                shrunk = 0.5 * s_lg + 0.5 * s_mkt
            else:
                shrunk = s_lg if lg_clvs else s_mkt
            n = max(len(lg_clvs), len(mkt_clvs))

        ev_delta = 0.0
        stake_mult = 1.0
        if shrunk < 0.0:
            ev_delta = self.cfg.neg_clv_ev_bump
            stake_mult = 0.75
        elif shrunk > 1.5:
            ratio = min(1.0, (shrunk - 1.5) / 2.5)
            stake_mult = round(1.0 + ratio * (self.cfg.pos_clv_stake_boost - 1.0), 4)

        return AllocationAdjustment(
            ev_delta=round(ev_delta, 4),
            stake_multiplier=stake_mult,
            shrunk_clv_pct=round(shrunk, 3),
            sample_size=n,
        )
