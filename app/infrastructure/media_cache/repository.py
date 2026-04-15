"""SQLite: file_id by URL fingerprint and delivery profile."""

from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Generator, Sequence


@dataclass(frozen=True)
class MediaFileCacheEntry:
    file_ids: list[str]
    caption: str | None = None


class SqliteMediaFileCacheRepository:
    def __init__(self, db_path: str) -> None:
        self._hold: sqlite3.Connection | None = None
        if db_path == ":memory:":
            mem = uuid.uuid4().hex
            self._hold = sqlite3.connect(
                f"file:l2m_mc_{mem}?mode=memory&cache=shared", uri=True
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
                description TEXT,
                caption_text TEXT,
                PRIMARY KEY (url_hash, delivery_profile, pipeline_version)
            )
            """
        )
        cols = {row[1] for row in conn.execute("PRAGMA table_info(media_file_cache)")}
        if "description" not in cols:
            conn.execute("ALTER TABLE media_file_cache ADD COLUMN description TEXT")
        if "caption_text" not in cols:
            conn.execute("ALTER TABLE media_file_cache ADD COLUMN caption_text TEXT")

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

    @staticmethod
    def _norm_text(raw: object) -> str | None:
        if raw is None or raw == "":
            return None
        if isinstance(raw, str):
            s = raw.strip()
            return s or None
        return None

    def get(
        self, url_hash: str, delivery_profile: str, pipeline_version: str
    ) -> MediaFileCacheEntry | None:
        with self._connection() as conn:
            row = conn.execute(
                """
                SELECT file_ids_json, description, caption_text FROM media_file_cache
                WHERE url_hash = ? AND delivery_profile = ? AND pipeline_version = ?
                """,
                (url_hash, delivery_profile, pipeline_version),
            ).fetchone()
        if row is None:
            return None
        legacy_desc = self._norm_text(row[1])
        cap = self._norm_text(row[2])
        # New records use caption_text only; legacy records could have description only (VideoMeta).
        merged = cap or legacy_desc
        try:
            data = json.loads(row[0])
            if isinstance(data, list) and all(isinstance(x, str) for x in data):
                file_ids = [x for x in data if isinstance(x, str)]
                return MediaFileCacheEntry(file_ids, merged)
        except (json.JSONDecodeError, TypeError):
            return None
        return None

    def put(
        self,
        url_hash: str,
        delivery_profile: str,
        pipeline_version: str,
        file_ids: Sequence[str],
        *,
        caption: str | None = None,
    ) -> None:
        if not file_ids:
            return
        payload = json.dumps(list(file_ids))
        with self._connection() as conn:
            conn.execute(
                """
                INSERT INTO media_file_cache (
                    url_hash, delivery_profile, pipeline_version,
                    file_ids_json, description, caption_text
                )
                VALUES (?, ?, ?, ?, NULL, ?)
                ON CONFLICT(url_hash, delivery_profile, pipeline_version) DO UPDATE SET
                    file_ids_json = excluded.file_ids_json,
                    description = NULL,
                    caption_text = excluded.caption_text,
                    created_at = strftime('%s','now')
                """,
                (url_hash, delivery_profile, pipeline_version, payload, caption),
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
