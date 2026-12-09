"""Dual-backend repository store: Neon PostgreSQL (psycopg) & zero-dep local SQLite."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


SQLITE_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS leagues (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    country TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    has_real_xg INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS teams (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    canonical_name TEXT UNIQUE NOT NULL,
    league_code TEXT NOT NULL,
    elo_rating REAL NOT NULL DEFAULT 1500.0
);

CREATE TABLE IF NOT EXISTS matches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    league_code TEXT NOT NULL,
    season TEXT NOT NULL,
    match_date TEXT NOT NULL,
    home_team TEXT NOT NULL,
    away_team TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'SCHEDULED',
    home_goals INTEGER,
    away_goals INTEGER,
    home_xg REAL,
    away_xg REAL,
    is_proxy_xg INTEGER NOT NULL DEFAULT 0,
    home_shots INTEGER,
    away_shots INTEGER,
    home_shots_on_target INTEGER,
    away_shots_on_target INTEGER,
    home_corners INTEGER,
    away_corners INTEGER,
    home_yellow INTEGER,
    away_yellow INTEGER,
    odds_home REAL,
    odds_draw REAL,
    odds_away REAL,
    odds_over25 REAL,
    odds_under25 REAL,
    sharp_home REAL,
    sharp_draw REAL,
    sharp_away REAL,
    external_fixture_id TEXT,
    UNIQUE(league_code, season, match_date, home_team, away_team)
);

CREATE TABLE IF NOT EXISTS odds_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    match_id INTEGER NOT NULL,
    captured_at TEXT NOT NULL,
    bookmaker TEXT NOT NULL,
    market TEXT NOT NULL,
    selection TEXT NOT NULL,
    odds REAL NOT NULL,
    FOREIGN KEY(match_id) REFERENCES matches(id)
);

CREATE TABLE IF NOT EXISTS predictions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    match_id INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    model_version TEXT NOT NULL,
    prob_home REAL NOT NULL,
    prob_draw REAL NOT NULL,
    prob_away REAL NOT NULL,
    prob_over25 REAL NOT NULL,
    prob_btts REAL NOT NULL,
    expected_home_goals REAL NOT NULL,
    expected_away_goals REAL NOT NULL,
    FOREIGN KEY(match_id) REFERENCES matches(id)
);

CREATE TABLE IF NOT EXISTS picks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    pick_type TEXT NOT NULL,
    total_odds REAL NOT NULL,
    min_acceptable_odds REAL NOT NULL,
    model_prob REAL NOT NULL,
    expected_value REAL NOT NULL,
    stake_units REAL NOT NULL,
    risk_flag TEXT NOT NULL DEFAULT 'OK',
    rationale TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'PENDING',
    pnl_units REAL NOT NULL DEFAULT 0.0,
    clv_pct REAL,
    model_version TEXT NOT NULL DEFAULT 'v1.9',
    telegram_message_id INTEGER
);

CREATE TABLE IF NOT EXISTS pick_legs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    pick_id INTEGER NOT NULL,
    match_id INTEGER NOT NULL,
    market TEXT NOT NULL,
    selection TEXT NOT NULL,
    odds REAL NOT NULL,
    model_prob REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'PENDING',
    FOREIGN KEY(pick_id) REFERENCES picks(id),
    FOREIGN KEY(match_id) REFERENCES matches(id)
);

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    telegram_user_id INTEGER UNIQUE NOT NULL,
    username TEXT,
    tier TEXT NOT NULL DEFAULT 'FREE',
    bankroll_eur REAL NOT NULL DEFAULT 100.0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS api_budget_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider TEXT NOT NULL,
    called_at TEXT NOT NULL,
    credits_used INTEGER NOT NULL DEFAULT 1,
    endpoint TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS ask_usage (
    usage_date TEXT NOT NULL,
    telegram_user_id INTEGER NOT NULL,
    ask_count INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (usage_date, telegram_user_id)
);
"""

POSTGRES_SCHEMA_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS leagues (
        id SERIAL PRIMARY KEY,
        code TEXT UNIQUE NOT NULL,
        name TEXT NOT NULL,
        country TEXT NOT NULL,
        enabled INTEGER NOT NULL DEFAULT 1,
        has_real_xg INTEGER NOT NULL DEFAULT 0
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS teams (
        id SERIAL PRIMARY KEY,
        canonical_name TEXT UNIQUE NOT NULL,
        league_code TEXT NOT NULL,
        elo_rating DOUBLE PRECISION NOT NULL DEFAULT 1500.0
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS matches (
        id SERIAL PRIMARY KEY,
        league_code TEXT NOT NULL,
        season TEXT NOT NULL,
        match_date TEXT NOT NULL,
        home_team TEXT NOT NULL,
        away_team TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'SCHEDULED',
        home_goals INTEGER,
        away_goals INTEGER,
        home_xg DOUBLE PRECISION,
        away_xg DOUBLE PRECISION,
        is_proxy_xg INTEGER NOT NULL DEFAULT 0,
        home_shots INTEGER,
        away_shots INTEGER,
        home_shots_on_target INTEGER,
        away_shots_on_target INTEGER,
        home_corners INTEGER,
        away_corners INTEGER,
        home_yellow INTEGER,
        away_yellow INTEGER,
        odds_home DOUBLE PRECISION,
        odds_draw DOUBLE PRECISION,
        odds_away DOUBLE PRECISION,
        odds_over25 DOUBLE PRECISION,
        odds_under25 DOUBLE PRECISION,
        sharp_home DOUBLE PRECISION,
        sharp_draw DOUBLE PRECISION,
        sharp_away DOUBLE PRECISION,
        external_fixture_id TEXT,
        UNIQUE(league_code, season, match_date, home_team, away_team)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS odds_snapshots (
        id SERIAL PRIMARY KEY,
        match_id INTEGER NOT NULL REFERENCES matches(id),
        captured_at TEXT NOT NULL,
        bookmaker TEXT NOT NULL,
        market TEXT NOT NULL,
        selection TEXT NOT NULL,
        odds DOUBLE PRECISION NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS predictions (
        id SERIAL PRIMARY KEY,
        match_id INTEGER NOT NULL REFERENCES matches(id),
        created_at TEXT NOT NULL,
        model_version TEXT NOT NULL,
        prob_home DOUBLE PRECISION NOT NULL,
        prob_draw DOUBLE PRECISION NOT NULL,
        prob_away DOUBLE PRECISION NOT NULL,
        prob_over25 DOUBLE PRECISION NOT NULL,
        prob_btts DOUBLE PRECISION NOT NULL,
        expected_home_goals DOUBLE PRECISION NOT NULL,
        expected_away_goals DOUBLE PRECISION NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS picks (
        id SERIAL PRIMARY KEY,
        created_at TEXT NOT NULL,
        pick_type TEXT NOT NULL,
        total_odds DOUBLE PRECISION NOT NULL,
        min_acceptable_odds DOUBLE PRECISION NOT NULL,
        model_prob DOUBLE PRECISION NOT NULL,
        expected_value DOUBLE PRECISION NOT NULL,
        stake_units DOUBLE PRECISION NOT NULL,
        risk_flag TEXT NOT NULL DEFAULT 'OK',
        rationale TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'PENDING',
        pnl_units DOUBLE PRECISION NOT NULL DEFAULT 0.0,
        clv_pct DOUBLE PRECISION,
        model_version TEXT NOT NULL DEFAULT 'v1.9',
        telegram_message_id INTEGER
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS pick_legs (
        id SERIAL PRIMARY KEY,
        pick_id INTEGER NOT NULL REFERENCES picks(id),
        match_id INTEGER NOT NULL REFERENCES matches(id),
        market TEXT NOT NULL,
        selection TEXT NOT NULL,
        odds DOUBLE PRECISION NOT NULL,
        model_prob DOUBLE PRECISION NOT NULL,
        status TEXT NOT NULL DEFAULT 'PENDING'
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS users (
        id SERIAL PRIMARY KEY,
        telegram_user_id BIGINT UNIQUE NOT NULL,
        username TEXT,
        tier TEXT NOT NULL DEFAULT 'FREE',
        bankroll_eur DOUBLE PRECISION NOT NULL DEFAULT 100.0,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS api_budget_log (
        id SERIAL PRIMARY KEY,
        provider TEXT NOT NULL,
        called_at TEXT NOT NULL,
        credits_used INTEGER NOT NULL DEFAULT 1,
        endpoint TEXT NOT NULL DEFAULT ''
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS ask_usage (
        usage_date TEXT NOT NULL,
        telegram_user_id BIGINT NOT NULL,
        ask_count INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (usage_date, telegram_user_id)
    )
    """,
]


def infer_season_code(match_date: str) -> str:
    """Infer football season code (e.g. '2026-12-09' -> '2627', '2026-05-10' -> '2526')."""
    try:
        dt = datetime.strptime(str(match_date)[:10], "%Y-%m-%d")
        start_yy = (dt.year % 100) if dt.month >= 7 else ((dt.year - 1) % 100)
        end_yy = (start_yy + 1) % 100
        return f"{start_yy:02d}{end_yy:02d}"
    except ValueError:
        return "2627"


@dataclass
class MatchRecord:
    league_code: str
    season: str
    match_date: str  # ISO YYYY-MM-DD or YYYY-MM-DDTHH:MM:SS
    home_team: str
    away_team: str
    status: str = "FINISHED"
    home_goals: int | None = None
    away_goals: int | None = None
    home_xg: float | None = None
    away_xg: float | None = None
    is_proxy_xg: bool = False
    home_shots: int | None = None
    away_shots: int | None = None
    home_shots_on_target: int | None = None
    away_shots_on_target: int | None = None
    home_corners: int | None = None
    away_corners: int | None = None
    home_yellow: int | None = None
    away_yellow: int | None = None
    odds_home: float | None = None
    odds_draw: float | None = None
    odds_away: float | None = None
    odds_over25: float | None = None
    odds_under25: float | None = None
    sharp_home: float | None = None
    sharp_draw: float | None = None
    sharp_away: float | None = None
    external_fixture_id: str | None = None
    id: int | None = None


class BettingStore:
    """Persistent store supporting Neon PostgreSQL (psycopg) and local SQLite."""

    def __init__(self, db_path: str | Path = "data/betting_agent.db") -> None:
        raw = str(db_path).strip()
        if raw.startswith(("postgresql://", "postgres://")):
            import psycopg  # type: ignore
            from psycopg.rows import dict_row  # type: ignore

            self.backend = "postgres"
            self.db_path = f"postgresql://***@{raw.split('@')[-1]}"
            self.conn: Any = psycopg.connect(raw, row_factory=dict_row, autocommit=True)
        else:
            if raw.startswith("sqlite:///"):
                raw = raw.replace("sqlite:///", "", 1)
            self.backend = "sqlite"
            p = Path(raw)
            p.parent.mkdir(parents=True, exist_ok=True)
            self.db_path = str(p)
            self.conn = sqlite3.connect(self.db_path)
            self.conn.row_factory = sqlite3.Row

        self.init_schema()

    def _exec(self, sql: str, params: tuple[Any, ...] | list[Any] = ()) -> Any:
        if self.backend == "postgres":
            pg_sql = sql.replace("?", "%s")
            cur = self.conn.cursor()
            cur.execute(pg_sql, params)
            return cur
        return self.conn.execute(sql, params)

    def init_schema(self) -> None:
        if self.backend == "postgres":
            with self.conn.cursor() as cur:
                for stmt in POSTGRES_SCHEMA_STATEMENTS:
                    cur.execute(stmt)
                cur.execute("ALTER TABLE picks ADD COLUMN IF NOT EXISTS model_version TEXT NOT NULL DEFAULT 'v1.9'")
            self.conn.commit()
        else:
            self.conn.executescript(SQLITE_SCHEMA_SQL)
            cols = [r[1] for r in self.conn.execute("PRAGMA table_info(picks)").fetchall()]
            if "model_version" not in cols:
                self.conn.execute("ALTER TABLE picks ADD COLUMN model_version TEXT NOT NULL DEFAULT 'v1.9'")
            self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    def _upsert_match_no_commit(self, m: MatchRecord) -> int:
        cur = self._exec(
            """
            INSERT INTO matches (
                league_code, season, match_date, home_team, away_team, status,
                home_goals, away_goals, home_xg, away_xg, is_proxy_xg,
                home_shots, away_shots, home_shots_on_target, away_shots_on_target,
                home_corners, away_corners, home_yellow, away_yellow,
                odds_home, odds_draw, odds_away, odds_over25, odds_under25,
                sharp_home, sharp_draw, sharp_away, external_fixture_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(league_code, season, match_date, home_team, away_team) DO UPDATE SET
                status = excluded.status,
                home_goals = COALESCE(excluded.home_goals, matches.home_goals),
                away_goals = COALESCE(excluded.away_goals, matches.away_goals),
                home_xg = COALESCE(excluded.home_xg, matches.home_xg),
                away_xg = COALESCE(excluded.away_xg, matches.away_xg),
                is_proxy_xg = CASE WHEN excluded.home_xg IS NOT NULL THEN excluded.is_proxy_xg ELSE matches.is_proxy_xg END,
                home_shots = COALESCE(excluded.home_shots, matches.home_shots),
                away_shots = COALESCE(excluded.away_shots, matches.away_shots),
                home_shots_on_target = COALESCE(excluded.home_shots_on_target, matches.home_shots_on_target),
                away_shots_on_target = COALESCE(excluded.away_shots_on_target, matches.away_shots_on_target),
                odds_home = COALESCE(excluded.odds_home, matches.odds_home),
                odds_draw = COALESCE(excluded.odds_draw, matches.odds_draw),
                odds_away = COALESCE(excluded.odds_away, matches.odds_away),
                odds_over25 = COALESCE(excluded.odds_over25, matches.odds_over25),
                odds_under25 = COALESCE(excluded.odds_under25, matches.odds_under25),
                sharp_home = COALESCE(excluded.sharp_home, matches.sharp_home),
                sharp_draw = COALESCE(excluded.sharp_draw, matches.sharp_draw),
                sharp_away = COALESCE(excluded.sharp_away, matches.sharp_away)
            RETURNING id
            """,
            (
                m.league_code, m.season, m.match_date, m.home_team, m.away_team, m.status,
                m.home_goals, m.away_goals, m.home_xg, m.away_xg, int(m.is_proxy_xg),
                m.home_shots, m.away_shots, m.home_shots_on_target, m.away_shots_on_target,
                m.home_corners, m.away_corners, m.home_yellow, m.away_yellow,
                m.odds_home, m.odds_draw, m.odds_away, m.odds_over25, m.odds_under25,
                m.sharp_home, m.sharp_draw, m.sharp_away, m.external_fixture_id,
            ),
        )
        row = cur.fetchone()
        return int(row["id"])

    def upsert_match(self, m: MatchRecord) -> int:
        match_id = self._upsert_match_no_commit(m)
        self.conn.commit()
        return match_id

    def bulk_upsert_matches(self, matches: list[MatchRecord]) -> int:
        count = 0
        for m in matches:
            self._upsert_match_no_commit(m)
            count += 1
        self.conn.commit()
        return count

    def update_match_proxy_xg(self, match_id: int, home_xg: float, away_xg: float, commit: bool = False) -> None:
        self._exec(
            "UPDATE matches SET home_xg = ?, away_xg = ?, is_proxy_xg = 1 WHERE id = ?",
            (home_xg, away_xg, match_id),
        )
        if commit:
            self.conn.commit()

    def update_pick_telegram_message_id(self, pick_id: int, message_id: int) -> None:
        self._exec(
            "UPDATE picks SET telegram_message_id = ? WHERE id = ?",
            (message_id, pick_id),
        )
        self.conn.commit()

    def update_match_result(
        self,
        league_code: str,
        match_date: str,
        home_team: str,
        away_team: str,
        home_goals: int,
        away_goals: int,
    ) -> int:
        """Update FINISHED score on any matching match row regardless of season ('live' or '2627')."""
        cur = self._exec(
            """
            UPDATE matches
            SET status = 'FINISHED', home_goals = ?, away_goals = ?
            WHERE league_code = ? AND match_date = ? AND home_team = ? AND away_team = ?
            """,
            (int(home_goals), int(away_goals), league_code, match_date[:10], home_team, away_team),
        )
        self.conn.commit()
        return cur.rowcount if hasattr(cur, "rowcount") else 0

    def get_pending_pick_leagues(self) -> set[str]:
        """Return league codes that currently have at least one PENDING pick."""
        rows = self._exec(
            """
            SELECT DISTINCT m.league_code
            FROM picks p
            JOIN pick_legs pl ON pl.pick_id = p.id
            JOIN matches m ON m.id = pl.match_id
            WHERE p.status = 'PENDING'
            """
        ).fetchall()
        return {str(r["league_code"]) for r in rows}

    def has_pending_pick(self, pick_type: str, legs: list[dict[str, Any]]) -> bool:
        """Prevent duplicate PENDING picks with identical type and (match_id, market, selection) legs."""
        target_sig = sorted((int(l["match_id"]), str(l["market"]), str(l["selection"])) for l in legs)
        rows = self._exec(
            "SELECT id FROM picks WHERE status = 'PENDING' AND pick_type = ?",
            (pick_type,),
        ).fetchall()
        for r in rows:
            leg_rows = self._exec(
                "SELECT match_id, market, selection FROM pick_legs WHERE pick_id = ?",
                (r["id"],),
            ).fetchall()
            existing_sig = sorted(
                (int(lr["match_id"]), str(lr["market"]), str(lr["selection"])) for lr in leg_rows
            )
            if existing_sig == target_sig:
                return True
        return False

    def get_matches(
        self,
        league_code: str | None = None,
        status: str | None = None,
        order_asc: bool = True,
    ) -> list[dict[str, Any]]:
        query = "SELECT * FROM matches WHERE 1=1"
        params: list[Any] = []
        if league_code:
            query += " AND league_code = ?"
            params.append(league_code)
        if status:
            query += " AND status = ?"
            params.append(status)
        query += f" ORDER BY match_date {'ASC' if order_asc else 'DESC'}, id ASC"
        rows = self._exec(query, params).fetchall()
        return [dict(r) for r in rows]

    def log_api_call(self, provider: str, credits_used: int = 1, endpoint: str = "") -> None:
        self._exec(
            "INSERT INTO api_budget_log (provider, called_at, credits_used, endpoint) VALUES (?, ?, ?, ?)",
            (provider, datetime.now(timezone.utc).isoformat(), credits_used, endpoint),
        )
        self.conn.commit()

    def get_api_credits_used(self, provider: str, since_iso: str) -> int:
        row = self._exec(
            "SELECT COALESCE(SUM(credits_used), 0) AS total FROM api_budget_log WHERE provider = ? AND called_at >= ?",
            (provider, since_iso),
        ).fetchone()
        return int(row["total"]) if row else 0

    def save_odds_snapshots(
        self,
        match_id: int,
        bookmaker_quotes: dict[str, dict[str, float]],
        captured_at: str | None = None,
    ) -> int:
        """Persist per-bookmaker odds quotes into odds_snapshots."""
        if not bookmaker_quotes:
            return 0
        ts = captured_at or datetime.now(timezone.utc).isoformat()
        key_map = {
            "home": ("1X2", "HOME"),
            "draw": ("1X2", "DRAW"),
            "away": ("1X2", "AWAY"),
            "over25": ("TOTALS", "OVER_2.5"),
            "under25": ("TOTALS", "UNDER_2.5"),
        }
        inserted = 0
        for bookmaker, quotes in bookmaker_quotes.items():
            for raw_k, price in quotes.items():
                mapped = key_map.get(raw_k)
                if not mapped or not price or float(price) <= 1.0:
                    continue
                market, selection = mapped
                self._exec(
                    """
                    INSERT INTO odds_snapshots (match_id, captured_at, bookmaker, market, selection, odds)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (match_id, ts, str(bookmaker), market, selection, float(price)),
                )
                inserted += 1
        if inserted > 0:
            self.conn.commit()
        return inserted

    def ensure_match_odds_snapshot(self, match_row: dict[str, Any]) -> int:
        """Snapshot best/sharp odds stored on a match row when no live bookmaker dict was just saved."""
        m_id = int(match_row["id"])
        synthetic: dict[str, dict[str, float]] = {}
        best_map: dict[str, float] = {}
        for col, k in (
            ("odds_home", "home"),
            ("odds_draw", "draw"),
            ("odds_away", "away"),
            ("odds_over25", "over25"),
            ("odds_under25", "under25"),
        ):
            val = match_row.get(col)
            if val and float(val) > 1.0:
                best_map[k] = float(val)
        if best_map:
            synthetic["market_best"] = best_map

        sharp_map: dict[str, float] = {}
        for col, k in (
            ("sharp_home", "home"),
            ("sharp_draw", "draw"),
            ("sharp_away", "away"),
        ):
            val = match_row.get(col)
            if val and float(val) > 1.0:
                sharp_map[k] = float(val)
        if sharp_map:
            synthetic["pinnacle"] = sharp_map

        return self.save_odds_snapshots(m_id, synthetic)

    def get_odds_snapshots(self, match_id: int | None = None) -> list[dict[str, Any]]:
        if match_id is not None:
            rows = self._exec(
                "SELECT * FROM odds_snapshots WHERE match_id = ? ORDER BY captured_at ASC, id ASC",
                (match_id,),
            ).fetchall()
        else:
            rows = self._exec("SELECT * FROM odds_snapshots ORDER BY captured_at ASC, id ASC").fetchall()
        return [dict(r) for r in rows]

    def get_odds_velocity(self, match_id: int) -> dict[tuple[str, str], dict[str, Any]]:
        """Compute opening-to-latest sharp odds velocity per (market, selection)."""
        snaps = self.get_odds_snapshots(match_id=match_id)
        if not snaps:
            return {}

        by_bk_sel: dict[tuple[str, str, str], list[float]] = {}
        for s in snaps:
            odds_val = float(s.get("odds") or 0.0)
            if odds_val <= 1.0:
                continue
            key = (str(s.get("bookmaker", "")).lower(), str(s["market"]).upper(), str(s["selection"]).upper())
            by_bk_sel.setdefault(key, []).append(odds_val)

        # Prefer pinnacle when >= 2 snapshots exist, else fall back to market_best or any bookmaker
        result: dict[tuple[str, str], dict[str, Any]] = {}
        market_sels = {(mkt, sel) for (_, mkt, sel) in by_bk_sel}
        for mkt, sel in market_sels:
            series: list[float] = []
            for preferred_bk in ("pinnacle", "market_best"):
                cand = by_bk_sel.get((preferred_bk, mkt, sel), [])
                if len(cand) >= 2:
                    series = cand
                    break
            if not series:
                for (bk, m_k, s_k), cand in by_bk_sel.items():
                    if m_k == mkt and s_k == sel and len(cand) >= 2:
                        series = cand
                        break
            if len(series) < 2:
                continue
            open_odds = series[0]
            latest_odds = series[-1]
            implied_prob_delta = round((1.0 / latest_odds) - (1.0 / open_odds), 5)
            pct_move = round((latest_odds - open_odds) / open_odds, 4)
            if implied_prob_delta >= 0.03:
                direction = "STEAM_FOR"
            elif implied_prob_delta <= -0.03:
                direction = "STEAM_AGAINST"
            else:
                direction = "FLAT"
            result[(mkt, sel)] = {
                "open_odds": round(open_odds, 3),
                "latest_odds": round(latest_odds, 3),
                "implied_prob_delta": implied_prob_delta,
                "pct_move": pct_move,
                "direction": direction,
                "snapshots": len(series),
            }
        return result

    def save_prediction(
        self,
        match_id: int,
        pred: Any,
        model_version: str = "v1.8",
    ) -> int:
        """Persist quantitative MatchPrediction into predictions table."""
        cur = self._exec(
            """
            INSERT INTO predictions (
                match_id, created_at, model_version,
                prob_home, prob_draw, prob_away, prob_over25, prob_btts,
                expected_home_goals, expected_away_goals
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            RETURNING id
            """,
            (
                match_id,
                datetime.now(timezone.utc).isoformat(),
                model_version,
                float(pred.prob_home),
                float(pred.prob_draw),
                float(pred.prob_away),
                float(pred.prob_over25),
                float(pred.prob_btts_yes),
                float(pred.expected_home_goals),
                float(pred.expected_away_goals),
            ),
        )
        pred_id = int(cur.fetchone()["id"])
        self.conn.commit()
        return pred_id

    def get_predictions(self, match_id: int | None = None) -> list[dict[str, Any]]:
        if match_id is not None:
            rows = self._exec(
                "SELECT * FROM predictions WHERE match_id = ? ORDER BY created_at ASC, id ASC",
                (match_id,),
            ).fetchall()
        else:
            rows = self._exec("SELECT * FROM predictions ORDER BY created_at ASC, id ASC").fetchall()
        return [dict(r) for r in rows]

    def save_pick(
        self,
        pick_type: str,
        total_odds: float,
        min_acceptable_odds: float,
        model_prob: float,
        expected_value: float,
        stake_units: float,
        risk_flag: str,
        rationale: str,
        legs: list[dict[str, Any]],
        model_version: str = "v1.9",
    ) -> int:
        cur = self._exec(
            """
            INSERT INTO picks (
                created_at, pick_type, total_odds, min_acceptable_odds,
                model_prob, expected_value, stake_units, risk_flag, rationale, model_version
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            RETURNING id
            """,
            (
                datetime.now(timezone.utc).isoformat(),
                pick_type,
                total_odds,
                min_acceptable_odds,
                model_prob,
                expected_value,
                stake_units,
                risk_flag,
                rationale,
                model_version,
            ),
        )
        pick_id = int(cur.fetchone()["id"])
        for leg in legs:
            self._exec(
                """
                INSERT INTO pick_legs (pick_id, match_id, market, selection, odds, model_prob)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    pick_id,
                    leg["match_id"],
                    leg["market"],
                    leg["selection"],
                    leg["odds"],
                    leg["model_prob"],
                ),
            )
        self.conn.commit()
        return pick_id

    def _closing_fair_prob_for_leg(self, leg: dict[str, Any]) -> float | None:
        """Compute devigged closing fair probability from odds_snapshots (Pinnacle preferred) or match row."""
        from betting_agent.models.devig import devig

        m_id = int(leg["match_id"])
        mkt = str(leg["market"]).upper()
        sel = str(leg["selection"]).upper()

        snaps = self._exec(
            "SELECT bookmaker, selection, odds FROM odds_snapshots WHERE match_id = ? AND market = ? ORDER BY captured_at DESC, id DESC",
            (m_id, mkt),
        ).fetchall()

        by_bookie: dict[str, dict[str, float]] = {}
        for s in snaps:
            bm = str(s["bookmaker"])
            s_sel = str(s["selection"]).upper()
            if bm not in by_bookie:
                by_bookie[bm] = {}
            if s_sel not in by_bookie[bm]:
                by_bookie[bm][s_sel] = float(s["odds"])

        if mkt == "1X2":
            keys = ("HOME", "DRAW", "AWAY")
            bm_order = ["pinnacle", "market_best"] + [b for b in by_bookie if b not in ("pinnacle", "market_best")]
            for bm in bm_order:
                q = by_bookie.get(bm, {})
                if all(k in q and q[k] > 1.0 for k in keys):
                    probs = devig([q["HOME"], q["DRAW"], q["AWAY"]], method="shin")
                    return dict(zip(keys, probs)).get(sel)
            # Fallback to match row
            sh, sd, sa = leg.get("sharp_home") or leg.get("odds_home"), leg.get("sharp_draw") or leg.get("odds_draw"), leg.get("sharp_away") or leg.get("odds_away")
            if sh and sd and sa and float(sh) > 1.0 and float(sd) > 1.0 and float(sa) > 1.0:
                probs = devig([float(sh), float(sd), float(sa)], method="shin")
                return dict(zip(keys, probs)).get(sel)

        elif mkt == "TOTALS" and sel in ("OVER_2.5", "UNDER_2.5"):
            keys = ("OVER_2.5", "UNDER_2.5")
            bm_order = ["pinnacle", "market_best"] + [b for b in by_bookie if b not in ("pinnacle", "market_best")]
            for bm in bm_order:
                q = by_bookie.get(bm, {})
                if all(k in q and q[k] > 1.0 for k in keys):
                    probs = devig([q["OVER_2.5"], q["UNDER_2.5"]], method="shin")
                    return dict(zip(keys, probs)).get(sel)
            o25, u25 = leg.get("odds_over25"), leg.get("odds_under25")
            if o25 and u25 and float(o25) > 1.0 and float(u25) > 1.0:
                probs = devig([float(o25), float(u25)], method="shin")
                return dict(zip(keys, probs)).get(sel)

        elif mkt == "DNB" and sel in ("HOME", "AWAY"):
            p_h = self._closing_fair_prob_for_leg({**leg, "market": "1X2", "selection": "HOME"})
            p_a = self._closing_fair_prob_for_leg({**leg, "market": "1X2", "selection": "AWAY"})
            if p_h and p_a and (p_h + p_a) > 0:
                return (p_h / (p_h + p_a)) if sel == "HOME" else (p_a / (p_h + p_a))

        return None

    def settle_pending_picks(self) -> dict[str, int]:
        """Settle PENDING picks whose underlying matches have FINISHED and compute real CLV%."""
        from betting_agent.models.devig import compute_clv_pct

        pending = self._exec(
            "SELECT * FROM picks WHERE status = 'PENDING'"
        ).fetchall()
        settled_won = 0
        settled_lost = 0

        for pick in pending:
            legs = self._exec(
                """
                SELECT pl.*, m.status AS match_status, m.home_goals, m.away_goals,
                       m.odds_home, m.odds_draw, m.odds_away, m.odds_over25, m.odds_under25,
                       m.sharp_home, m.sharp_draw, m.sharp_away
                FROM pick_legs pl
                JOIN matches m ON m.id = pl.match_id
                WHERE pl.pick_id = ?
                """,
                (pick["id"],),
            ).fetchall()
            if not legs or any(leg["match_status"] != "FINISHED" for leg in legs):
                continue

            all_won = True
            effective_odds = 1.0
            combined_close_prob = 1.0
            has_all_close_probs = True

            for leg in legs:
                leg_d = dict(leg)
                mkt_u = str(leg_d["market"]).upper()
                hg = int(leg_d["home_goals"])
                ag = int(leg_d["away_goals"])
                if mkt_u == "DNB" and hg == ag:
                    self._exec("UPDATE pick_legs SET status = ? WHERE id = ?", ("VOID", leg_d["id"]))
                    continue

                won = _evaluate_leg(
                    leg_d["market"],
                    leg_d["selection"],
                    hg,
                    ag,
                )
                leg_status = "WON" if won else "LOST"
                self._exec(
                    "UPDATE pick_legs SET status = ? WHERE id = ?",
                    (leg_status, leg_d["id"]),
                )
                if not won:
                    all_won = False
                else:
                    effective_odds *= float(leg_d["odds"])

                p_close = self._closing_fair_prob_for_leg(leg_d)
                if p_close is not None and p_close > 0.0:
                    combined_close_prob *= p_close
                else:
                    has_all_close_probs = False

            eff_total_odds = float(pick["total_odds"]) if abs(effective_odds - float(pick["total_odds"])) < 0.02 else round(effective_odds, 4)

            if all_won:
                pnl = round(pick["stake_units"] * (eff_total_odds - 1.0), 4)
                status = "WON"
                settled_won += 1
            else:
                pnl = round(-pick["stake_units"], 4)
                status = "LOST"
                settled_lost += 1

            clv_pct = (
                compute_clv_pct(float(pick["total_odds"]), combined_close_prob)
                if has_all_close_probs
                else None
            )

            self._exec(
                "UPDATE picks SET status = ?, pnl_units = ?, clv_pct = ? WHERE id = ?",
                (status, pnl, clv_pct, pick["id"]),
            )
        self.conn.commit()
        return {"won": settled_won, "lost": settled_lost}

    def get_performance_summary(self) -> dict[str, Any]:
        rows = self._exec(
            "SELECT * FROM picks ORDER BY created_at ASC"
        ).fetchall()
        picks = [dict(r) for r in rows]
        settled = [p for p in picks if p["status"] in ("WON", "LOST")]
        total_staked = sum(p["stake_units"] for p in settled)
        total_pnl = sum(p["pnl_units"] for p in settled)
        wins = sum(1 for p in settled if p["status"] == "WON")
        yield_pct = (total_pnl / total_staked * 100.0) if total_staked > 0 else 0.0
        win_rate = (wins / len(settled) * 100.0) if settled else 0.0
        clvs = [p["clv_pct"] for p in settled if p["clv_pct"] is not None]
        avg_clv = (sum(clvs) / len(clvs)) if clvs else 0.0

        # Breakdown by pick_type
        by_pick_type: dict[str, dict[str, Any]] = {}
        for p in settled:
            pt = str(p.get("pick_type", "SINGLE"))
            bucket = by_pick_type.setdefault(
                pt, {"settled": 0, "wins": 0, "staked_units": 0.0, "pnl_units": 0.0, "yield_pct": 0.0}
            )
            bucket["settled"] += 1
            if p["status"] == "WON":
                bucket["wins"] += 1
            bucket["staked_units"] += float(p["stake_units"])
            bucket["pnl_units"] += float(p["pnl_units"])
        for b in by_pick_type.values():
            b["staked_units"] = round(b["staked_units"], 2)
            b["pnl_units"] = round(b["pnl_units"], 2)
            b["yield_pct"] = round((b["pnl_units"] / b["staked_units"] * 100.0) if b["staked_units"] > 0 else 0.0, 2)

        # Breakdown by league (using primary leg league_code)
        by_league: dict[str, dict[str, Any]] = {}
        leg_rows = self._exec(
            """
            SELECT pl.pick_id, m.league_code
            FROM pick_legs pl
            JOIN matches m ON m.id = pl.match_id
            """
        ).fetchall()
        pick_leagues: dict[int, set[str]] = {}
        for lr in leg_rows:
            pick_leagues.setdefault(int(lr["pick_id"]), set()).add(str(lr["league_code"]))

        for p in settled:
            lgs = pick_leagues.get(int(p["id"]), set())
            if not lgs:
                continue
            share = 1.0 / len(lgs)
            for lg in lgs:
                bucket = by_league.setdefault(
                    lg, {"settled": 0, "wins": 0, "staked_units": 0.0, "pnl_units": 0.0, "yield_pct": 0.0}
                )
                bucket["settled"] += 1
                if p["status"] == "WON":
                    bucket["wins"] += 1
                bucket["staked_units"] += float(p["stake_units"]) * share
                bucket["pnl_units"] += float(p["pnl_units"]) * share
        for b in by_league.values():
            b["staked_units"] = round(b["staked_units"], 2)
            b["pnl_units"] = round(b["pnl_units"], 2)
            b["yield_pct"] = round((b["pnl_units"] / b["staked_units"] * 100.0) if b["staked_units"] > 0 else 0.0, 2)

        return {
            "total_picks": len(picks),
            "settled_picks": len(settled),
            "pending_picks": len(picks) - len(settled),
            "wins": wins,
            "losses": len(settled) - wins,
            "win_rate_pct": round(win_rate, 2),
            "total_staked_units": round(total_staked, 2),
            "total_pnl_units": round(total_pnl, 2),
            "yield_pct": round(yield_pct, 2),
            "avg_clv_pct": round(avg_clv, 2),
            "by_pick_type": by_pick_type,
            "by_league": by_league,
            "picks": picks,
        }

    def get_recent_settled_picks_with_legs(self, days: int = 7) -> list[dict[str, Any]]:
        """Fetch settled picks from the last `days` days joined with leg match scores & xG."""
        cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
        pick_rows = self._exec(
            "SELECT * FROM picks WHERE status IN ('WON', 'LOST') AND created_at >= ? ORDER BY created_at DESC",
            (cutoff,),
        ).fetchall()
        results: list[dict[str, Any]] = []
        for p in pick_rows:
            p_dict = dict(p)
            leg_rows = self._exec(
                """
                SELECT pl.*, m.league_code, m.home_team, m.away_team,
                       m.home_goals, m.away_goals, m.home_xg, m.away_xg
                FROM pick_legs pl
                JOIN matches m ON m.id = pl.match_id
                WHERE pl.pick_id = ?
                """,
                (p_dict["id"],),
            ).fetchall()
            p_dict["legs"] = [dict(lr) for lr in leg_rows]
            results.append(p_dict)
        return results

    def get_settled_clv_records(self) -> list[dict[str, Any]]:
        """Return settled pick records joined with primary leg league_code and market for MetaAllocator."""
        rows = self._exec(
            """
            SELECT p.id AS pick_id, p.pick_type, p.status, p.clv_pct, p.stake_units, p.pnl_units,
                   pl.market, m.league_code
            FROM picks p
            JOIN pick_legs pl ON pl.pick_id = p.id
            JOIN matches m ON m.id = pl.match_id
            WHERE p.status IN ('WON', 'LOST')
            ORDER BY p.created_at ASC, pl.id ASC
            """
        ).fetchall()
        seen_picks: set[int] = set()
        records: list[dict[str, Any]] = []
        for r in rows:
            pid = int(r["pick_id"])
            if pid in seen_picks:
                continue
            seen_picks.add(pid)
            records.append(dict(r))
        return records


def _evaluate_leg(market: str, selection: str, hg: int, ag: int) -> bool:
    total = hg + ag
    m = market.upper()
    s = selection.upper()
    if m == "1X2":
        if s == "HOME":
            return hg > ag
        if s == "DRAW":
            return hg == ag
        if s == "AWAY":
            return hg < ag
    if m == "DOUBLE_CHANCE":
        if s == "1X":
            return hg >= ag
        if s == "X2":
            return hg <= ag
        if s == "12":
            return hg != ag
    if m == "DNB":
        if s == "HOME":
            return hg > ag
        if s == "AWAY":
            return hg < ag
    if m == "TOTALS":
        if s == "OVER_2.5":
            return total > 2.5
        if s == "UNDER_2.5":
            return total < 2.5
        if s == "OVER_1.5":
            return total > 1.5
        if s == "UNDER_3.5":
            return total < 3.5
    if m == "BTTS":
        if s == "YES":
            return hg > 0 and ag > 0
        if s == "NO":
            return hg == 0 or ag == 0
    if m == "MULTIGOL":
        if s == "1_3":
            return 1 <= total <= 3
        if s == "2_4":
            return 2 <= total <= 4
    if m == "COMBO":
        if s == "1X_U3.5":
            return hg >= ag and total <= 3
        if s == "1_O1.5":
            return hg > ag and total >= 2
    return False
