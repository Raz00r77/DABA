"""Configuration management combining environment variables and YAML configs.

Supports full pydantic/pyyaml in production and zero-dependency stdlib fallback.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = PROJECT_ROOT / "config"


@dataclass
class LeagueConfig:
    code: str
    name: str
    country: str
    enabled: bool = False
    is_cup: bool = False
    midweek_only: bool = False
    league_strength: float = 0.0
    football_data_code: str = ""
    understat_slug: str | None = None
    odds_api_key: str = ""
    api_football_id: int = 0
    has_real_xg: bool = False
    seasons_to_fetch: list[str] = field(default_factory=list)


@dataclass
class ModelStrategyConfig:
    dixon_coles_half_life_days: float = 180.0
    attack_half_life_days: float = 150.0
    defense_half_life_days: float = 240.0
    enable_temperature_calibration: bool = True
    uncertainty_penalty_z: float = 0.50
    xg_blend_weight: float = 0.65
    dixon_coles_weight_in_ensemble: float = 0.60
    ml_weight_in_ensemble: float = 0.40
    devig_method: str = "shin"
    min_team_matches: int = 6
    market_shrinkage_weight: float = 0.20


@dataclass
class ValueFilterConfig:
    min_ev_single: float = 0.035
    max_ev_single: float = 0.25
    min_ev_min_odds_buffer: float = 0.02
    min_odds_single: float = 1.45
    max_odds_single: float = 4.50
    min_model_prob_single: float = 0.25


@dataclass
class PortfolioConfig:
    kelly_fraction: float = 0.25
    max_stake_single_pct: float = 0.03
    min_stake_single_pct: float = 0.005
    max_daily_exposure_pct: float = 0.10
    max_singles_per_day: int = 4


@dataclass
class AccumulatorConfig:
    enabled: bool = True
    legs: int = 2
    min_leg_prob: float = 0.60
    min_leg_ev: float = -0.01
    target_odds_min: float = 1.85
    target_odds_max: float = 2.50
    fixed_stake_pct: float = 0.0125


@dataclass
class SchedinaConfig:
    enabled: bool = True
    min_legs: int = 3
    max_legs: int = 5
    min_leg_prob: float = 0.55
    min_leg_ev: float = -0.02
    target_odds_min: float = 3.20
    target_odds_max: float = 7.50
    fixed_stake_pct: float = 0.005


@dataclass
class AgentConfig:
    model_name: str = "gemini-3.5-flash-lite"
    max_candidates_per_run: int = 8
    allow_stake_reduction_on_risk: bool = True


@dataclass
class ResidualMLConfig:
    enabled: bool = False
    shadow_mode: bool = True
    min_samples: int = 200
    max_shift: float = 0.04
    min_training_matches: int = 200


@dataclass
class MetaAllocationConfig:
    enabled: bool = False
    shadow_mode: bool = True
    min_samples: int = 200
    min_settled_picks: int = 200
    neg_clv_ev_bump: float = 0.015
    pos_clv_stake_boost: float = 1.15


@dataclass
class GraphTensorConfig:
    enabled: bool = False
    shadow_mode: bool = True
    graph_weight: float = 0.45
    vector_weight: float = 0.35
    tensor_weight: float = 0.20
    max_log_shift: float = 0.10
    min_training_matches: int = 60


@dataclass
class RiskProfileConfig:
    label: str = ""
    min_odds: float = 1.18
    max_odds: float = 1.50
    min_ev: float = 0.025
    max_ev: float = 0.25
    min_prob: float = 0.62
    min_legs: int = 1
    max_legs: int = 2
    max_stake_pct: float = 0.020
    require_calibrated_league: bool = False
    preferred_markets: list[str] = field(default_factory=list)


def default_risk_profiles() -> dict[str, RiskProfileConfig]:
    return {
        "conservativo": RiskProfileConfig(
            label="Conservativo (Safe · Basso Rischio)",
            min_odds=1.18,
            max_odds=1.50,
            min_ev=0.005,
            max_ev=0.25,
            min_prob=0.62,
            min_legs=1,
            max_legs=3,
            max_stake_pct=0.020,
            require_calibrated_league=False,
            preferred_markets=["DOUBLE_CHANCE", "TOTALS", "MULTIGOL", "DNB", "1X2"],
        ),
        "equilibrato": RiskProfileConfig(
            label="Equilibrato (Smart · Rischio Moderato)",
            min_odds=1.45,
            max_odds=2.20,
            min_ev=0.010,
            max_ev=0.25,
            min_prob=0.45,
            min_legs=1,
            max_legs=4,
            max_stake_pct=0.015,
            require_calibrated_league=False,
            preferred_markets=["1X2", "TOTALS", "MULTIGOL", "DNB", "DOUBLE_CHANCE"],
        ),
        "aggressivo": RiskProfileConfig(
            label="Aggressivo (Value · Rischio Medio-Alto)",
            min_odds=2.00,
            max_odds=3.50,
            min_ev=0.025,
            max_ev=0.25,
            min_prob=0.28,
            min_legs=1,
            max_legs=4,
            max_stake_pct=0.008,
            require_calibrated_league=False,
            preferred_markets=["1X2", "TOTALS", "DNB"],
        ),
        "bomba": RiskProfileConfig(
            label="Bomba (High-Odds · Rischio Alto)",
            min_odds=3.00,
            max_odds=5.00,
            min_ev=0.035,
            max_ev=0.25,
            min_prob=0.18,
            min_legs=1,
            max_legs=6,
            max_stake_pct=0.004,
            require_calibrated_league=True,
            preferred_markets=["1X2", "TOTALS"],
        ),
    }


@dataclass
class StrategyConfig:
    model: ModelStrategyConfig = field(default_factory=ModelStrategyConfig)
    value_filter: ValueFilterConfig = field(default_factory=ValueFilterConfig)
    portfolio: PortfolioConfig = field(default_factory=PortfolioConfig)
    raddoppio: AccumulatorConfig = field(default_factory=AccumulatorConfig)
    schedina_smart: SchedinaConfig = field(default_factory=SchedinaConfig)
    agent: AgentConfig = field(default_factory=AgentConfig)
    residual_ml: ResidualMLConfig = field(default_factory=ResidualMLConfig)
    meta_allocation: MetaAllocationConfig = field(default_factory=MetaAllocationConfig)
    graph_tensor: GraphTensorConfig = field(default_factory=GraphTensorConfig)
    league_overrides: dict[str, dict[str, float]] = field(default_factory=dict)
    default_operating_mode: str = "mix"
    min_kickoff_hours: float = 1.0
    max_days_ahead: int = 7
    risk_profiles: dict[str, RiskProfileConfig] = field(default_factory=default_risk_profiles)


@dataclass
class EnvSettings:
    database_url: str = f"sqlite:///{(PROJECT_ROOT / 'data' / 'betting_agent.db').as_posix()}"
    gemini_api_key: str = ""
    the_odds_api_key: str = ""
    api_football_key: str = ""
    telegram_bot_token: str = ""
    telegram_channel_id: str = ""
    telegram_admin_chat_id: str = ""
    dashboard_url: str = "https://example.github.io/deep-analysis-betting-agent/"
    run_mode: str = "paper"


def _parse_scalar(val: str) -> Any:
    val = val.strip()
    if val in ("null", "~", ""):
        return None
    if val.lower() == "true":
        return True
    if val.lower() == "false":
        return False
    if (val.startswith('"') and val.endswith('"')) or (val.startswith("'") and val.endswith("'")):
        return val[1:-1]
    if val.startswith("[") and val.endswith("]"):
        inner = val[1:-1].strip()
        if not inner:
            return []
        return [_parse_scalar(item) for item in inner.split(",")]
    try:
        if "." in val:
            return float(val)
        return int(val)
    except ValueError:
        return val


def _fallback_yaml_load(text: str) -> dict[str, Any]:
    """Minimal YAML subset parser for config files when PyYAML is not installed."""
    root: dict[str, Any] = {}
    stack: list[tuple[int, Any]] = [(-1, root)]

    for raw_line in text.splitlines():
        line = raw_line.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip(" "))
        stripped = line.strip()

        while len(stack) > 1 and indent <= stack[-1][0]:
            stack.pop()
        parent = stack[-1][1]

        if stripped.startswith("- "):
            item_str = stripped[2:].strip()
            if isinstance(parent, dict):
                if not parent and len(stack) > 1:
                    stack.pop()
                    parent = stack[-1][1]
                # Find last key if parent was supposed to hold a list
                last_key = next(reversed(parent))
                if not isinstance(parent[last_key], list):
                    parent[last_key] = []
                target_list = parent[last_key]
            else:
                target_list = parent

            if ":" in item_str:
                k, v = item_str.split(":", 1)
                obj: dict[str, Any] = {k.strip(): _parse_scalar(v)}
                target_list.append(obj)
                stack.append((indent + 1, obj))
            else:
                target_list.append(_parse_scalar(item_str))
        elif ":" in stripped:
            k, v = stripped.split(":", 1)
            key = k.strip()
            val_str = v.strip()
            if val_str == "":
                new_dict: dict[str, Any] = {}
                if isinstance(parent, dict):
                    parent[key] = new_dict
                stack.append((indent, new_dict))
            else:
                if isinstance(parent, dict):
                    parent[key] = _parse_scalar(val_str)

    return root


def _load_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    text = path.read_text(encoding="utf-8")
    try:
        import yaml  # type: ignore

        return yaml.safe_load(text) or {}
    except ImportError:
        return _fallback_yaml_load(text)


def _load_dotenv_into_dict(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        values[k.strip()] = v.strip().strip('"').strip("'")
    return values


@lru_cache(maxsize=1)
def get_env_settings() -> EnvSettings:
    dotenv = _load_dotenv_into_dict(PROJECT_ROOT / ".env")

    def _get(key: str, default: str = "") -> str:
        return os.environ.get(key, dotenv.get(key, default))

    default_db = f"sqlite:///{(PROJECT_ROOT / 'data' / 'betting_agent.db').as_posix()}"
    return EnvSettings(
        database_url=_get("DATABASE_URL", default_db),
        gemini_api_key=_get("GEMINI_API_KEY", ""),
        the_odds_api_key=_get("THE_ODDS_API_KEY", ""),
        api_football_key=_get("API_FOOTBALL_KEY", ""),
        telegram_bot_token=_get("TELEGRAM_BOT_TOKEN", ""),
        telegram_channel_id=_get("TELEGRAM_CHANNEL_ID", ""),
        telegram_admin_chat_id=_get("TELEGRAM_ADMIN_CHAT_ID", ""),
        dashboard_url=_get("DASHBOARD_URL", "https://example.github.io/deep-analysis-betting-agent/"),
        run_mode=_get("RUN_MODE", "paper"),
    )


@lru_cache(maxsize=1)
def get_leagues_config(only_enabled: bool = True) -> list[LeagueConfig]:
    raw = _load_yaml(CONFIG_DIR / "leagues.yaml")
    leagues = [LeagueConfig(**item) for item in raw.get("leagues", [])]
    if only_enabled:
        return [lg for lg in leagues if lg.enabled]
    return leagues


@lru_cache(maxsize=1)
def get_strategy_config() -> StrategyConfig:
    raw = _load_yaml(CONFIG_DIR / "strategy.yaml")
    raw_profiles = raw.get("risk_profiles", {})
    risk_profiles = default_risk_profiles()
    if isinstance(raw_profiles, dict):
        for name, item in raw_profiles.items():
            if isinstance(item, dict):
                risk_profiles[str(name).lower()] = RiskProfileConfig(**item)
    op_mode = raw.get("operating_mode", {})
    default_mode = str(op_mode.get("default", "mix")).lower() if isinstance(op_mode, dict) else "mix"
    min_kickoff_hours = float(op_mode.get("min_kickoff_hours", 1.0)) if isinstance(op_mode, dict) else 1.0
    max_days_ahead = int(op_mode.get("max_days_ahead", 7)) if isinstance(op_mode, dict) else 7
    return StrategyConfig(
        model=ModelStrategyConfig(**raw.get("model", {})),
        value_filter=ValueFilterConfig(**raw.get("value_filter", {})),
        portfolio=PortfolioConfig(**raw.get("portfolio", {})),
        raddoppio=AccumulatorConfig(**raw.get("raddoppio", {})),
        schedina_smart=SchedinaConfig(**raw.get("schedina_smart", {})),
        agent=AgentConfig(**raw.get("agent", {})),
        residual_ml=ResidualMLConfig(**raw.get("residual_ml", {})),
        meta_allocation=MetaAllocationConfig(**raw.get("meta_allocation", {})),
        graph_tensor=GraphTensorConfig(**(raw.get("graph_tensor") or {})),
        league_overrides=raw.get("league_overrides", {}),
        default_operating_mode=default_mode,
        min_kickoff_hours=min_kickoff_hours,
        max_days_ahead=max_days_ahead,
        risk_profiles=risk_profiles,
    )


@lru_cache(maxsize=1)
def get_schedule_config() -> dict[str, Any]:
    return _load_yaml(CONFIG_DIR / "schedule.yaml")
