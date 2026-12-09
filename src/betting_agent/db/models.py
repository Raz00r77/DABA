"""SQLAlchemy 2.0 ORM schema for Neon PostgreSQL and SQLite."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class League(Base):
    __tablename__ = "leagues"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(16), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    country: Mapped[str] = mapped_column(String(64), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    has_real_xg: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class Team(Base):
    __tablename__ = "teams"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    canonical_name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    league_code: Mapped[str] = mapped_column(String(16), nullable=False)
    elo_rating: Mapped[float] = mapped_column(Float, default=1500.0, nullable=False)


class Match(Base):
    __tablename__ = "matches"
    __table_args__ = (
        UniqueConstraint("league_code", "season", "match_date", "home_team", "away_team", name="uq_match_identity"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    league_code: Mapped[str] = mapped_column(String(16), index=True, nullable=False)
    season: Mapped[str] = mapped_column(String(16), index=True, nullable=False)
    match_date: Mapped[datetime] = mapped_column(DateTime, index=True, nullable=False)
    home_team: Mapped[str] = mapped_column(String(100), nullable=False)
    away_team: Mapped[str] = mapped_column(String(100), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="SCHEDULED", nullable=False)

    # Full-time results & match stats
    home_goals: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    away_goals: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    home_xg: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    away_xg: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    is_proxy_xg: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    home_shots: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    away_shots: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    home_shots_on_target: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    away_shots_on_target: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    home_corners: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    away_corners: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    home_yellow: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    away_yellow: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    # Reference odds (closing or latest)
    odds_home: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    odds_draw: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    odds_away: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    odds_over25: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    odds_under25: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    sharp_home: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    sharp_draw: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    sharp_away: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    external_fixture_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)


class OddsSnapshot(Base):
    __tablename__ = "odds_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id"), index=True, nullable=False)
    captured_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    bookmaker: Mapped[str] = mapped_column(String(40), nullable=False)
    market: Mapped[str] = mapped_column(String(32), nullable=False)
    selection: Mapped[str] = mapped_column(String(32), nullable=False)
    odds: Mapped[float] = mapped_column(Float, nullable=False)


class Prediction(Base):
    __tablename__ = "predictions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id"), index=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    model_version: Mapped[str] = mapped_column(String(32), nullable=False)

    prob_home: Mapped[float] = mapped_column(Float, nullable=False)
    prob_draw: Mapped[float] = mapped_column(Float, nullable=False)
    prob_away: Mapped[float] = mapped_column(Float, nullable=False)
    prob_over25: Mapped[float] = mapped_column(Float, nullable=False)
    prob_btts: Mapped[float] = mapped_column(Float, nullable=False)
    expected_home_goals: Mapped[float] = mapped_column(Float, nullable=False)
    expected_away_goals: Mapped[float] = mapped_column(Float, nullable=False)


class Pick(Base):
    __tablename__ = "picks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    pick_type: Mapped[str] = mapped_column(String(24), nullable=False)  # SINGLE, RADDOPPIO, SCHEDINA
    total_odds: Mapped[float] = mapped_column(Float, nullable=False)
    min_acceptable_odds: Mapped[float] = mapped_column(Float, nullable=False)
    model_prob: Mapped[float] = mapped_column(Float, nullable=False)
    expected_value: Mapped[float] = mapped_column(Float, nullable=False)
    stake_units: Mapped[float] = mapped_column(Float, nullable=False)
    risk_flag: Mapped[str] = mapped_column(String(24), default="OK", nullable=False)
    rationale: Mapped[str] = mapped_column(Text, default="", nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="PENDING", nullable=False)  # PENDING, WON, LOST, VOID
    pnl_units: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    clv_pct: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    model_version: Mapped[str] = mapped_column(String(32), default="v1.9", nullable=False)
    telegram_message_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    legs: Mapped[list["PickLeg"]] = relationship(back_populates="pick", cascade="all, delete-orphan")


class PickLeg(Base):
    __tablename__ = "pick_legs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    pick_id: Mapped[int] = mapped_column(ForeignKey("picks.id"), index=True, nullable=False)
    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id"), index=True, nullable=False)
    market: Mapped[str] = mapped_column(String(32), nullable=False)
    selection: Mapped[str] = mapped_column(String(32), nullable=False)
    odds: Mapped[float] = mapped_column(Float, nullable=False)
    model_prob: Mapped[float] = mapped_column(Float, nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="PENDING", nullable=False)

    pick: Mapped["Pick"] = relationship(back_populates="legs")


class UserProfile(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    telegram_user_id: Mapped[int] = mapped_column(Integer, unique=True, nullable=False)
    username: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    tier: Mapped[str] = mapped_column(String(16), default="FREE", nullable=False)  # FREE | VIP
    bankroll_eur: Mapped[float] = mapped_column(Float, default=100.0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)


class ApiBudgetLog(Base):
    __tablename__ = "api_budget_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    called_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    credits_used: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    endpoint: Mapped[str] = mapped_column(String(128), default="", nullable=False)


class AskUsage(Base):
    __tablename__ = "ask_usage"

    usage_date: Mapped[str] = mapped_column(String(16), primary_key=True)
    telegram_user_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ask_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
