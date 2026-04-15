# Changelog

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added

- Prometheus metrics (`/metrics`), health (`/health`) and readiness (`/ready`) endpoints, optional HTTP port.
- Per-user pending download limit (`MAX_PENDING_PER_USER`), rate limit (`RATE_LIMIT_MAX_PER_MINUTE`), and circuit breaker for yt-dlp extraction.
- Telegram `file_id` cache in SQLite (`MEDIA_CACHE_DB_PATH`), profiles `video`, `video_note`, `video_note_fallback_video`.
- Webhook mode (`USE_WEBHOOK`, `WEBHOOK_URL`, ...).
- Hint for suspicious text without recognized URL (`HINT_ON_SUSPICIOUS_URL_TEXT`).
- Pytest `network` marker, CI workflow, Dependabot.
