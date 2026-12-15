from __future__ import annotations

import asyncio
from datetime import datetime
import json
from pathlib import Path
import sqlite3
import threading

from deskpilot_core.config import default_data_dir
from deskpilot_core.models import AuditEntry


class InMemoryAuditStore:
    """Fast bounded in-memory audit sink for tests and ephemeral runs."""

    def __init__(self, max_entries: int = 1000) -> None:
        self._entries: list[AuditEntry] = []
        self._max_entries = max_entries
        self._lock = threading.Lock()

    async def record(self, entry: AuditEntry) -> None:
        with self._lock:
            self._entries.append(entry)
            if len(self._entries) > self._max_entries:
                self._entries = self._entries[-self._max_entries :]

    async def query(
        self,
        limit: int = 100,
        offset: int = 0,
        category: str | None = None,
        status: str | None = None,
    ) -> list[AuditEntry]:
        with self._lock:
            items = list(reversed(self._entries))
        if category:
            items = [e for e in items if e.category == category]
        if status:
            items = [e for e in items if e.status == status]
        return items[offset : offset + limit]

    async def clear(self) -> None:
        with self._lock:
            self._entries.clear()


class SQLiteAuditStore:
    """Thread-safe SQLite-backed audit store."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or (default_data_dir() / "audit.db")
        self._lock = threading.Lock()
        self._initialized = False

    def _ensure_schema(self, conn: sqlite3.Connection) -> None:
        if self._initialized:
            return
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS audit_log (
                id TEXT PRIMARY KEY,
                timestamp TEXT NOT NULL,
                category TEXT NOT NULL,
                event TEXT NOT NULL,
                status TEXT NOT NULL,
                window_title TEXT NOT NULL,
                app_name TEXT NOT NULL,
                summary TEXT NOT NULL,
                duration_ms REAL NOT NULL,
                details_json TEXT NOT NULL
            )
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit_log (timestamp DESC)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_audit_cat ON audit_log (category)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_audit_status ON audit_log (status)")
        conn.commit()
        self._initialized = True

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._ensure_schema(conn)
        return conn

    def _record_sync(self, entry: AuditEntry) -> None:
        with self._lock:
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO audit_log (
                        id, timestamp, category, event, status,
                        window_title, app_name, summary, duration_ms, details_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        entry.id,
                        entry.timestamp.isoformat(),
                        entry.category,
                        entry.event,
                        entry.status,
                        entry.window_title,
                        entry.app_name,
                        entry.summary,
                        entry.duration_ms,
                        json.dumps(entry.details),
                    ),
                )
                conn.commit()

    def _query_sync(
        self,
        limit: int,
        offset: int,
        category: str | None,
        status: str | None,
    ) -> list[AuditEntry]:
        clauses: list[str] = []
        params: list[object] = []
        if category:
            clauses.append("category = ?")
            params.append(category)
        if status:
            clauses.append("status = ?")
            params.append(status)

        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = (
            "SELECT id, timestamp, category, event, status, window_title, "
            "app_name, summary, duration_ms, details_json "
            f"FROM audit_log {where} ORDER BY timestamp DESC LIMIT ? OFFSET ?"
        )
        params.extend([limit, offset])

        with self._lock:
            with self._connect() as conn:
                rows = conn.execute(sql, params).fetchall()

        results: list[AuditEntry] = []
        for row in rows:
            results.append(
                AuditEntry(
                    id=row[0],
                    timestamp=datetime.fromisoformat(row[1]),
                    category=row[2],
                    event=row[3],
                    status=row[4],
                    window_title=row[5],
                    app_name=row[6],
                    summary=row[7],
                    duration_ms=row[8],
                    details=json.loads(row[9]),
                )
            )
        return results

    def _clear_sync(self) -> None:
        with self._lock:
            with self._connect() as conn:
                conn.execute("DELETE FROM audit_log")
                conn.commit()

    async def record(self, entry: AuditEntry) -> None:
        await asyncio.to_thread(self._record_sync, entry)

    async def query(
        self,
        limit: int = 100,
        offset: int = 0,
        category: str | None = None,
        status: str | None = None,
    ) -> list[AuditEntry]:
        return await asyncio.to_thread(self._query_sync, limit, offset, category, status)

    async def clear(self) -> None:
        await asyncio.to_thread(self._clear_sync)
