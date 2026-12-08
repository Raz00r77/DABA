"""Structured output schemas for the Gemini Deep Analysis Agent."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class DeepAnalysisReport:
    risk_flag: str = "OK"  # OK | REDUCE_STAKE | NO_BET
    confidence_label: str = "MEDIA"  # ALTA | MEDIA | BASSA
    stake_multiplier: float = 1.0  # 1.0, 0.5, or 0.0
    key_factors: list[str] = field(default_factory=list)
    rationale_it: str = ""
