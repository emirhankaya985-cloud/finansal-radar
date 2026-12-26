"""Database layer: Neon PostgreSQL (via DATABASE_URL) with automatic SQLite fallback."""
from __future__ import annotations

import json
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
SQLITE_PATH = DATA_DIR / "finansal_radar.db"


class Database:
    def __init__(self, database_url: str | None = None, sqlite_path: Path | None = None) -> None:
        self.database_url = (database_url if database_url is not None else os.getenv("DATABASE_URL", "")).strip()
        self.sqlite_path = sqlite_path or SQLITE_PATH
        self.backend = "postgres" if self.database_url.startswith(("postgres://", "postgresql://")) else "sqlite"
        if self.backend == "sqlite":
            self.sqlite_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self):
        if self.backend == "postgres":
            import psycopg
            return psycopg.connect(self.database_url, autocommit=True)
        conn = sqlite3.connect(self.sqlite_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        stmts = [
            """
            CREATE TABLE IF NOT EXISTS market_snapshots (
                symbol TEXT PRIMARY KEY,
                market TEXT NOT NULL,
                name TEXT NOT NULL,
                price REAL NOT NULL,
                change_pct REAL NOT NULL,
                rsi14 REAL,
                trend TEXT NOT NULL,
                score INTEGER NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS calendar_events (
                event_id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                event_date TEXT NOT NULL,
                category TEXT NOT NULL,
                impact TEXT NOT NULL,
                source TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS alerts (
                id INTEGER PRIMARY KEY,
                symbol TEXT NOT NULL,
                market TEXT NOT NULL,
                target_price REAL NOT NULL,
                direction TEXT NOT NULL,
                note TEXT DEFAULT '',
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS news_items (
                news_id TEXT PRIMARY KEY,
                symbol TEXT NOT NULL,
                title TEXT NOT NULL,
                url TEXT NOT NULL,
                published_at TEXT NOT NULL,
                source TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS sent_notifications (
                notif_id TEXT PRIMARY KEY,
                sent_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS watchlist_items (
                symbol TEXT PRIMARY KEY,
                market TEXT NOT NULL,
                name TEXT NOT NULL,
                added_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS custom_sources (
                source_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                url TEXT NOT NULL,
                category TEXT NOT NULL,
                added_at TEXT NOT NULL
            )
            """,
        ]
        with closing(self._connect()) as conn:
            cur = conn.cursor()
            for stmt in stmts:
                cur.execute(stmt)
            # Safe additive migrations for 45-indicator matrix columns
            for col_def in ("pos_count INTEGER DEFAULT 0", "indicators_json TEXT DEFAULT ''"):
                col_name = col_def.split()[0]
                if self.backend == "postgres":
                    cur.execute(f"ALTER TABLE market_snapshots ADD COLUMN IF NOT EXISTS {col_def}")
                else:
                    cur.execute("PRAGMA table_info(market_snapshots)")
                    existing = {row[1] for row in cur.fetchall()}
                    if col_name not in existing:
                        cur.execute(f"ALTER TABLE market_snapshots ADD COLUMN {col_def}")
            if self.backend == "sqlite":
                conn.commit()

    def upsert_snapshots(self, rows: list[dict[str, Any]]) -> int:
        if not rows:
            return 0
        now = datetime.now(timezone.utc).isoformat()
        placeholder = "%s" if self.backend == "postgres" else "?"
        sql = f"""
            INSERT INTO market_snapshots (symbol, market, name, price, change_pct, rsi14, trend, score, pos_count, indicators_json, updated_at)
            VALUES ({",".join([placeholder]*11)})
            ON CONFLICT(symbol) DO UPDATE SET
                market=excluded.market,
                name=excluded.name,
                price=excluded.price,
                change_pct=excluded.change_pct,
                rsi14=excluded.rsi14,
                trend=excluded.trend,
                score=excluded.score,
                pos_count=excluded.pos_count,
                indicators_json=excluded.indicators_json,
                updated_at=excluded.updated_at
        """
        with closing(self._connect()) as conn:
            cur = conn.cursor()
            for r in rows:
                cur.execute(
                    sql,
                    (
                        r["symbol"],
                        r["market"],
                        r["name"],
                        float(r["price"]),
                        float(r["change_pct"]),
                        r.get("rsi14"),
                        r["trend"],
                        int(r["score"]),
                        int(r.get("pos_count") or 0),
                        str(r.get("indicators_json") or ""),
                        r.get("updated_at") or now,
                    ),
                )
            if self.backend == "sqlite":
                conn.commit()
        return len(rows)

    def list_snapshots(self, market: str | None = None) -> list[dict[str, Any]]:
        placeholder = "%s" if self.backend == "postgres" else "?"
        with closing(self._connect()) as conn:
            cur = conn.cursor()
            if market and market.upper() in {"BIST", "NASDAQ", "CRYPTO", "COMMODITY"}:
                cur.execute(
                    f"SELECT symbol, market, name, price, change_pct, rsi14, trend, score, pos_count, indicators_json, updated_at FROM market_snapshots WHERE market = {placeholder} ORDER BY score DESC, symbol ASC",
                    (market.upper(),),
                )
            else:
                cur.execute(
                    "SELECT symbol, market, name, price, change_pct, rsi14, trend, score, pos_count, indicators_json, updated_at FROM market_snapshots ORDER BY score DESC, symbol ASC"
                )
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, row)) for row in cur.fetchall()]

    def upsert_calendar_events(self, events: list[dict[str, Any]]) -> int:
        if not events:
            return 0
        placeholder = "%s" if self.backend == "postgres" else "?"
        sql = f"""
            INSERT INTO calendar_events (event_id, title, event_date, category, impact, source)
            VALUES ({",".join([placeholder]*6)})
            ON CONFLICT(event_id) DO UPDATE SET
                title=excluded.title,
                event_date=excluded.event_date,
                category=excluded.category,
                impact=excluded.impact,
                source=excluded.source
        """
        with closing(self._connect()) as conn:
            cur = conn.cursor()
            for e in events:
                cur.execute(sql, (e["event_id"], e["title"], e["event_date"], e["category"], e["impact"], e["source"]))
            if self.backend == "sqlite":
                conn.commit()
        return len(events)

    def list_calendar_events(self, limit: int = 30) -> list[dict[str, Any]]:
        placeholder = "%s" if self.backend == "postgres" else "?"
        with closing(self._connect()) as conn:
            cur = conn.cursor()
            cur.execute(
                f"SELECT event_id, title, event_date, category, impact, source FROM calendar_events ORDER BY event_date ASC LIMIT {placeholder}",
                (limit,),
            )
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, row)) for row in cur.fetchall()]

    def upsert_news(self, items: list[dict[str, Any]]) -> int:
        if not items:
            return 0
        placeholder = "%s" if self.backend == "postgres" else "?"
        sql = f"""
            INSERT INTO news_items (news_id, symbol, title, url, published_at, source)
            VALUES ({",".join([placeholder]*6)})
            ON CONFLICT(news_id) DO UPDATE SET
                title=excluded.title,
                published_at=excluded.published_at
        """
        with closing(self._connect()) as conn:
            cur = conn.cursor()
            for n in items:
                cur.execute(sql, (n["news_id"], n["symbol"], n["title"], n["url"], n["published_at"], n["source"]))
            if self.backend == "sqlite":
                conn.commit()
        return len(items)

    def list_news(self, limit: int = 30) -> list[dict[str, Any]]:
        placeholder = "%s" if self.backend == "postgres" else "?"
        with closing(self._connect()) as conn:
            cur = conn.cursor()
            cur.execute(
                f"SELECT news_id, symbol, title, url, published_at, source FROM news_items ORDER BY published_at DESC LIMIT {placeholder}",
                (limit,),
            )
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, row)) for row in cur.fetchall()]

    def has_notification(self, notif_id: str) -> bool:
        placeholder = "%s" if self.backend == "postgres" else "?"
        with closing(self._connect()) as conn:
            cur = conn.cursor()
            cur.execute(f"SELECT 1 FROM sent_notifications WHERE notif_id = {placeholder}", (notif_id,))
            return cur.fetchone() is not None

    def mark_notification_sent(self, notif_id: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        placeholder = "%s" if self.backend == "postgres" else "?"
        sql = f"INSERT INTO sent_notifications (notif_id, sent_at) VALUES ({placeholder}, {placeholder}) ON CONFLICT(notif_id) DO NOTHING"
        with closing(self._connect()) as conn:
            cur = conn.cursor()
            cur.execute(sql, (notif_id, now))
            if self.backend == "sqlite":
                conn.commit()

    def seed_watchlist_if_empty(self, default_watchlist: dict[str, list[tuple[str, str]]]) -> int:
        if self.list_watchlist():
            return 0
        now = datetime.now(timezone.utc).isoformat()
        placeholder = "%s" if self.backend == "postgres" else "?"
        sql = f"INSERT INTO watchlist_items (symbol, market, name, added_at) VALUES ({placeholder},{placeholder},{placeholder},{placeholder}) ON CONFLICT(symbol) DO NOTHING"
        count = 0
        with closing(self._connect()) as conn:
            cur = conn.cursor()
            for market, items in default_watchlist.items():
                for sym, name in items:
                    cur.execute(sql, (sym, market, name, now))
                    count += 1
            if self.backend == "sqlite":
                conn.commit()
        return count

    def list_watchlist(self) -> list[dict[str, Any]]:
        with closing(self._connect()) as conn:
            cur = conn.cursor()
            cur.execute("SELECT symbol, market, name, added_at FROM watchlist_items ORDER BY market ASC, symbol ASC")
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, row)) for row in cur.fetchall()]

    def add_watchlist_item(self, symbol: str, market: str, name: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        placeholder = "%s" if self.backend == "postgres" else "?"
        sql = f"""
            INSERT INTO watchlist_items (symbol, market, name, added_at)
            VALUES ({placeholder},{placeholder},{placeholder},{placeholder})
            ON CONFLICT(symbol) DO UPDATE SET market=excluded.market, name=excluded.name
        """
        with closing(self._connect()) as conn:
            cur = conn.cursor()
            cur.execute(sql, (symbol.upper().strip(), market.upper().strip(), name.strip() or symbol.upper().strip(), now))
            if self.backend == "sqlite":
                conn.commit()

    def remove_watchlist_item(self, symbol: str) -> bool:
        placeholder = "%s" if self.backend == "postgres" else "?"
        with closing(self._connect()) as conn:
            cur = conn.cursor()
            cur.execute(f"DELETE FROM watchlist_items WHERE symbol = {placeholder}", (symbol.upper().strip(),))
            deleted = cur.rowcount > 0
            if self.backend == "sqlite":
                conn.commit()
            return deleted

    def list_sources(self) -> list[dict[str, Any]]:
        with closing(self._connect()) as conn:
            cur = conn.cursor()
            cur.execute("SELECT source_id, name, url, category, added_at FROM custom_sources ORDER BY added_at DESC")
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, row)) for row in cur.fetchall()]

    def add_source(self, source_id: str, name: str, url: str, category: str = "FINANS") -> None:
        now = datetime.now(timezone.utc).isoformat()
        placeholder = "%s" if self.backend == "postgres" else "?"
        sql = f"""
            INSERT INTO custom_sources (source_id, name, url, category, added_at)
            VALUES ({placeholder},{placeholder},{placeholder},{placeholder},{placeholder})
            ON CONFLICT(source_id) DO UPDATE SET name=excluded.name, url=excluded.url, category=excluded.category
        """
        with closing(self._connect()) as conn:
            cur = conn.cursor()
            cur.execute(sql, (source_id, name.strip(), url.strip(), category.strip().upper() or "FINANS", now))
            if self.backend == "sqlite":
                conn.commit()

    def remove_source(self, source_id: str) -> bool:
        placeholder = "%s" if self.backend == "postgres" else "?"
        with closing(self._connect()) as conn:
            cur = conn.cursor()
            cur.execute(f"DELETE FROM custom_sources WHERE source_id = {placeholder}", (source_id,))
            deleted = cur.rowcount > 0
            if self.backend == "sqlite":
                conn.commit()
            return deleted

    def list_alerts(self) -> list[dict[str, Any]]:
        with closing(self._connect()) as conn:
            cur = conn.cursor()
            cur.execute("SELECT id, symbol, market, target_price, direction, note, created_at FROM alerts ORDER BY id DESC")
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, row)) for row in cur.fetchall()]

    def add_alert(self, symbol: str, market: str, target_price: float, direction: str, note: str = "") -> int:
        now = datetime.now(timezone.utc).isoformat()
        placeholder = "%s" if self.backend == "postgres" else "?"
        direction_clean = "ABOVE" if direction.upper() == "ABOVE" else "BELOW"
        with closing(self._connect()) as conn:
            cur = conn.cursor()
            if self.backend == "postgres":
                cur.execute(
                    f"INSERT INTO alerts (id, symbol, market, target_price, direction, note, created_at) VALUES ((SELECT COALESCE(MAX(id),0)+1 FROM alerts), {placeholder},{placeholder},{placeholder},{placeholder},{placeholder},{placeholder}) RETURNING id",
                    (symbol.upper().strip(), market.upper().strip(), float(target_price), direction_clean, note.strip(), now),
                )
                return int(cur.fetchone()[0])
            cur.execute(
                f"INSERT INTO alerts (symbol, market, target_price, direction, note, created_at) VALUES ({placeholder},{placeholder},{placeholder},{placeholder},{placeholder},{placeholder})",
                (symbol.upper().strip(), market.upper().strip(), float(target_price), direction_clean, note.strip(), now),
            )
            conn.commit()
            return int(cur.lastrowid)

    def remove_alert(self, alert_id: int) -> bool:
        placeholder = "%s" if self.backend == "postgres" else "?"
        with closing(self._connect()) as conn:
            cur = conn.cursor()
            cur.execute(f"DELETE FROM alerts WHERE id = {placeholder}", (int(alert_id),))
            deleted = cur.rowcount > 0
            if self.backend == "sqlite":
                conn.commit()
            return deleted
