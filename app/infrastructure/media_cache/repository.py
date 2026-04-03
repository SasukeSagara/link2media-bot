"""SQLite: file_id по отпечатку URL и профилю доставки."""

from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Generator, Sequence


class SqliteMediaFileCacheRepository:
    def __init__(self, db_path: str) -> None:
        self._hold: sqlite3.Connection | None = None
        if db_path == ":memory:":
            # Отдельная in-memory БД на экземпляр (иначе тесты и несколько репо делят одну таблицу).
            mem = uuid.uuid4().hex
            self._hold = sqlite3.connect(
                f"file:ttd_mc_{mem}?mode=memory&cache=shared", uri=True
            )
            self._init_schema_on(self._hold)
            self._hold.commit()
            self._dsn = None
        else:
            p = Path(db_path)
            p.parent.mkdir(parents=True, exist_ok=True)
            self._dsn = str(p)
            self._init_schema()

    def _init_schema_on(self, conn: sqlite3.Connection) -> None:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS media_file_cache (
                url_hash TEXT NOT NULL,
                delivery_profile TEXT NOT NULL,
                pipeline_version TEXT NOT NULL,
                file_ids_json TEXT NOT NULL,
                created_at INTEGER NOT NULL DEFAULT (strftime('%s','now')),
                PRIMARY KEY (url_hash, delivery_profile, pipeline_version)
            )
            """
        )

    def _init_schema(self) -> None:
        with self._connection() as conn:
            self._init_schema_on(conn)

    @contextmanager
    def _connection(self) -> Generator[sqlite3.Connection, None, None]:
        if self._hold is not None:
            yield self._hold
            self._hold.commit()
            return
        assert self._dsn is not None
        conn = sqlite3.connect(self._dsn)
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            yield conn
            conn.commit()
        finally:
            conn.close()

    def get(self, url_hash: str, delivery_profile: str, pipeline_version: str) -> list[str] | None:
        with self._connection() as conn:
            row = conn.execute(
                """
                SELECT file_ids_json FROM media_file_cache
                WHERE url_hash = ? AND delivery_profile = ? AND pipeline_version = ?
                """,
                (url_hash, delivery_profile, pipeline_version),
            ).fetchone()
        if row is None:
            return None
        try:
            data = json.loads(row[0])
            if isinstance(data, list) and all(isinstance(x, str) for x in data):
                return list(data)
        except (json.JSONDecodeError, TypeError):
            return None
        return None

    def put(
        self,
        url_hash: str,
        delivery_profile: str,
        pipeline_version: str,
        file_ids: Sequence[str],
    ) -> None:
        if not file_ids:
            return
        payload = json.dumps(list(file_ids))
        with self._connection() as conn:
            conn.execute(
                """
                INSERT INTO media_file_cache (url_hash, delivery_profile, pipeline_version, file_ids_json)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(url_hash, delivery_profile, pipeline_version) DO UPDATE SET
                    file_ids_json = excluded.file_ids_json,
                    created_at = strftime('%s','now')
                """,
                (url_hash, delivery_profile, pipeline_version, payload),
            )

    def delete(self, url_hash: str, delivery_profile: str, pipeline_version: str) -> None:
        with self._connection() as conn:
            conn.execute(
                """
                DELETE FROM media_file_cache
                WHERE url_hash = ? AND delivery_profile = ? AND pipeline_version = ?
                """,
                (url_hash, delivery_profile, pipeline_version),
            )
