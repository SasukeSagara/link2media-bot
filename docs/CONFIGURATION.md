# Configuration

The application uses `pydantic-settings` and reads:

- environment variables;
- `.env` in the project root (if present).

Environment variables override `.env`.

## Main parameters

- `BOT_TOKEN` — Telegram bot token.
- `LOG_LEVEL` — log level (`INFO`, `DEBUG`, ...).
- `TELEGRAM_CACHE_CHAT_ID` — chat used to cache inline `file_id`.
- `INLINE_TIMEOUT_SEC` — timeout for the inline flow.
- `DOWNLOAD_WORKERS` — number of queue workers.
- `MAX_QUEUE_SIZE` — maximum queue size.
- `QUEUE_SHUTDOWN_TIMEOUT_SEC` — queue drain timeout on shutdown.
- `MAX_VIDEO_BYTES` — max video size allowed for sending.
- `MAX_PHOTO_BYTES` — max photo size allowed for gallery sending.
- `TELEGRAM_ALBUM_MAX` — media-group chunk size (2..10).
- `NETWORK_RETRY_ATTEMPTS` — retry attempts for network operations.
- `NETWORK_RETRY_BASE_DELAY_SEC` — base retry delay.
- `TEMP_DIR_PREFIX` — temporary job directory prefix.
- `ALLOWED_USER_IDS` — allowed user whitelist (comma-separated).
- `SEND_ORIGINAL_CAPTION` — send original source caption text.
- `SEND_ORIGINAL_LINK` — append clickable source link in caption (works with `SEND_ORIGINAL_CAPTION`).
- `PREFER_VIDEO_NOTE` — prefer sending as video note (regular chat messages).
- `USER_PREFS_DB_PATH` — path to SQLite DB with per-user overrides.
- `DEFAULT_LOCALE` — default bot interface locale (for example, `en`).
- `SUPPORTED_LOCALES` — supported locales (CSV, for example `en,ru,de`).

## Per-user settings via `/settings`

Users can control part of the options through the bot UI:

- `SEND_ORIGINAL_CAPTION` (per-user toggle);
- `PREFER_VIDEO_NOTE` (per-user toggle);
- `INTERFACE_LANGUAGE` (per-user UI language selection).

Value priority:

- if a user override exists, it is used;
- if the override is missing (`NULL`), Telegram `language_code` is used (best effort);
- if Telegram locale is not supported, global `DEFAULT_LOCALE` is used.

## Locales and normalization

- Locale codes are normalized to base language: `ru-RU`/`ru_RU` -> `ru`.
- If `DEFAULT_LOCALE` is not in `SUPPORTED_LOCALES`, the first locale from `SUPPORTED_LOCALES` is used.

## Production recommendations

- Do not store `BOT_TOKEN` in the repository.
- Use a separate cache chat for stable inline behavior.
- Restrict access via `ALLOWED_USER_IDS` for public instances.
- Tune `DOWNLOAD_WORKERS` and `MAX_QUEUE_SIZE` using workload metrics.
