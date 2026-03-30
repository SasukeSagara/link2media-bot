"""Настройки из переменных окружения (pydantic-settings)."""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated, Any

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    """
    Имена переменных окружения — как раньше (BOT_TOKEN, TELEGRAM_CACHE_CHAT_ID, …).
    Опционально читается файл `.env` в рабочей директории (если есть);
    переменные среды имеют приоритет над файлом.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        env_ignore_empty=True,
    )

    bot_token: str = Field(
        ...,
        min_length=1,
        description="Токен Telegram-бота",
        validation_alias="BOT_TOKEN",
    )
    log_level: str = Field(default="INFO", validation_alias="LOG_LEVEL")
    cache_chat_id: int | None = Field(
        default=None,
        description="Канал/супергруппа для кэша inline",
        validation_alias="TELEGRAM_CACHE_CHAT_ID",
    )
    inline_timeout_sec: float = Field(
        default=9.0, validation_alias="INLINE_TIMEOUT_SEC"
    )
    download_workers: int = Field(
        default=2, ge=1, le=32, validation_alias="DOWNLOAD_WORKERS"
    )
    max_queue_size: int = Field(
        default=100,
        ge=1,
        le=5000,
        validation_alias="MAX_QUEUE_SIZE",
    )
    queue_shutdown_timeout_sec: float = Field(
        default=10.0,
        ge=1.0,
        le=120.0,
        validation_alias="QUEUE_SHUTDOWN_TIMEOUT_SEC",
    )
    max_video_bytes: int = Field(
        default=50 * 1024 * 1024,
        ge=1_000_000,
        validation_alias="MAX_VIDEO_BYTES",
    )
    max_photo_bytes: int = Field(
        default=10 * 1024 * 1024,
        ge=100_000,
        validation_alias="MAX_PHOTO_BYTES",
    )
    telegram_album_max: int = Field(
        default=10,
        ge=2,
        le=10,
        validation_alias="TELEGRAM_ALBUM_MAX",
    )
    network_retry_attempts: int = Field(
        default=3,
        ge=1,
        le=10,
        validation_alias="NETWORK_RETRY_ATTEMPTS",
    )
    network_retry_base_delay_sec: float = Field(
        default=0.5,
        ge=0.0,
        le=10.0,
        validation_alias="NETWORK_RETRY_BASE_DELAY_SEC",
    )
    temp_dir_prefix: str = Field(
        default="ttd_job_",
        min_length=1,
        validation_alias="TEMP_DIR_PREFIX",
    )
    allowed_user_ids: frozenset[int] | None = Field(
        default=None,
        description="Пусто — все пользователи; иначе только перечисленные id",
        validation_alias="ALLOWED_USER_IDS",
    )
    send_original_caption: bool = Field(
        default=False,
        validation_alias="SEND_ORIGINAL_CAPTION",
    )
    send_original_link: bool = Field(
        default=False,
        validation_alias="SEND_ORIGINAL_LINK",
    )
    prefer_video_note: bool = Field(
        default=False,
        validation_alias="PREFER_VIDEO_NOTE",
    )
    user_prefs_db_path: str = Field(
        default="data/user_prefs.sqlite3",
        min_length=1,
        validation_alias="USER_PREFS_DB_PATH",
    )
    default_locale: str = Field(
        default="en",
        min_length=2,
        validation_alias="DEFAULT_LOCALE",
    )
    supported_locales: Annotated[frozenset[str], NoDecode] = Field(
        default_factory=lambda: frozenset({"en", "ru"}),
        validation_alias="SUPPORTED_LOCALES",
    )

    @field_validator("log_level", mode="before")
    @classmethod
    def _upper_log_level(cls, v: Any) -> str:
        if isinstance(v, str):
            return v.strip().upper()
        return str(v).upper()

    @field_validator("allowed_user_ids", mode="before")
    @classmethod
    def _parse_allowed_user_ids(cls, v: Any) -> frozenset[int] | None:
        if v is None or v == "":
            return None
        if isinstance(v, frozenset):
            return v if len(v) else None
        if isinstance(v, (set, list, tuple)):
            ids = frozenset(int(x) for x in v)
            return ids if ids else None
        s = str(v).strip()
        if not s:
            return None
        out: set[int] = set()
        for part in s.replace(";", ",").split(","):
            part = part.strip()
            if not part:
                continue
            try:
                out.add(int(part))
            except ValueError:
                continue
        return frozenset(out) if out else None

    @field_validator("default_locale", mode="before")
    @classmethod
    def _normalize_default_locale(cls, v: Any) -> str:
        normalized = cls._normalize_locale_code(v)
        return normalized or "en"

    @field_validator("supported_locales", mode="before")
    @classmethod
    def _parse_supported_locales(cls, v: Any) -> frozenset[str]:
        if v is None or v == "":
            return frozenset({"en", "ru"})
        if isinstance(v, frozenset):
            return v if v else frozenset({"en", "ru"})
        if isinstance(v, (set, list, tuple)):
            parts = [str(x) for x in v]
        else:
            parts = str(v).replace(";", ",").split(",")
        out: set[str] = set()
        for part in parts:
            normalized = cls._normalize_locale_code(part)
            if normalized:
                out.add(normalized)
        return frozenset(out) if out else frozenset({"en", "ru"})

    @staticmethod
    def _normalize_locale_code(v: Any) -> str:
        s = str(v).strip().lower()
        if not s:
            return ""
        s = s.replace("_", "-")
        return s.split("-", 1)[0]


@lru_cache
def get_settings() -> Settings:
    return Settings()
