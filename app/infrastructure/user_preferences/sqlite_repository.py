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
                SELECT user_id, send_original_caption, prefer_video_note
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
            prefer_video_note=self._to_bool_or_none(row[2]),
        )

    def upsert(self, prefs: UserPreferences) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO user_preferences (user_id, send_original_caption, prefer_video_note)
                VALUES (?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    send_original_caption = excluded.send_original_caption,
                    prefer_video_note = excluded.prefer_video_note,
                    updated_at = CURRENT_TIMESTAMP
                """,
                (
                    prefs.user_id,
                    self._to_db_bool(prefs.send_original_caption),
                    self._to_db_bool(prefs.prefer_video_note),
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
                    prefer_video_note INTEGER NULL,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )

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
