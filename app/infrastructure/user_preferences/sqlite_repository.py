"""SQLite-репозиторий пользовательских настроек."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from app.domain.user_preferences import UserPreferences


class SQLiteUserPreferencesRepository:
    def __init__(self, db_path: str) -> None:
        self._db_path = Path(db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def get(self, user_id: int) -> UserPreferences:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT
                    user_id,
                    send_original_caption,
                    send_original_link,
                    prefer_video_note,
                    language_code
                FROM user_preferences
                WHERE user_id = ?
                """,
                (user_id,),
            ).fetchone()
        if row is None:
            return UserPreferences(user_id=user_id)
        return UserPreferences(
            user_id=int(row[0]),
            send_original_caption=self._to_bool_or_none(row[1]),
            send_original_link=self._to_bool_or_none(row[2]),
            prefer_video_note=self._to_bool_or_none(row[3]),
            language_code=self._to_text_or_none(row[4]),
        )

    def upsert(self, prefs: UserPreferences) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO user_preferences (
                    user_id,
                    send_original_caption,
                    send_original_link,
                    prefer_video_note,
                    language_code
                )
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    send_original_caption = excluded.send_original_caption,
                    send_original_link = excluded.send_original_link,
                    prefer_video_note = excluded.prefer_video_note,
                    language_code = excluded.language_code,
                    updated_at = CURRENT_TIMESTAMP
                """,
                (
                    prefs.user_id,
                    self._to_db_bool(prefs.send_original_caption),
                    self._to_db_bool(prefs.send_original_link),
                    self._to_db_bool(prefs.prefer_video_note),
                    self._to_db_text(prefs.language_code),
                ),
            )

    def delete(self, user_id: int) -> None:
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM user_preferences WHERE user_id = ?",
                (user_id,),
            )

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS user_preferences (
                    user_id INTEGER PRIMARY KEY,
                    send_original_caption INTEGER NULL,
                    send_original_link INTEGER NULL,
                    prefer_video_note INTEGER NULL,
                    language_code TEXT NULL,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            self._ensure_column(conn, "send_original_link", "INTEGER NULL")
            self._ensure_column(conn, "language_code", "TEXT NULL")

    @staticmethod
    def _ensure_column(conn: sqlite3.Connection, name: str, definition: str) -> None:
        cols = conn.execute("PRAGMA table_info(user_preferences)").fetchall()
        existing = {str(c[1]) for c in cols}
        if name in existing:
            return
        conn.execute(f"ALTER TABLE user_preferences ADD COLUMN {name} {definition}")

    @staticmethod
    def _to_db_bool(v: bool | None) -> int | None:
        if v is None:
            return None
        return 1 if v else 0

    @staticmethod
    def _to_bool_or_none(v: object) -> bool | None:
        if v is None:
            return None
        return bool(int(v))

    @staticmethod
    def _to_db_text(v: str | None) -> str | None:
        if v is None:
            return None
        out = str(v).strip()
        return out or None

    @staticmethod
    def _to_text_or_none(v: object) -> str | None:
        if v is None:
            return None
        out = str(v).strip()
        return out or None
