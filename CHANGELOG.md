# Changelog

Формат основан на [Keep a Changelog](https://keepachangelog.com/ru/1.1.0/).

## [Unreleased]

### Added

- Метрики Prometheus (`/metrics`), health (`/health`) и readiness (`/ready`), опциональный HTTP-порт.
- Лимит незавершённых загрузок на пользователя (`MAX_PENDING_PER_USER`), rate limit (`RATE_LIMIT_MAX_PER_MINUTE`), circuit breaker для yt-dlp extract.
- Кэш Telegram `file_id` в SQLite (`MEDIA_CACHE_DB_PATH`), профили `video`, `video_note`, `video_note_fallback_video`.
- Режим webhook (`USE_WEBHOOK`, `WEBHOOK_URL`, …).
- Подсказка при подозрительном тексте без распознанного URL (`HINT_ON_SUSPICIOUS_URL_TEXT`).
- Маркер pytest `network`, CI workflow, Dependabot.
