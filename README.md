# link2media-bot (l2m)

[![GitHub stars](https://img.shields.io/github/stars/SasukeSagara/link2media-bot?style=flat-square)](https://github.com/SasukeSagara/link2media-bot/stargazers)
[![GitHub forks](https://img.shields.io/github/forks/SasukeSagara/link2media-bot?style=flat-square)](https://github.com/SasukeSagara/link2media-bot/network/members)
[![GitHub issues](https://img.shields.io/github/issues/SasukeSagara/link2media-bot?style=flat-square)](https://github.com/SasukeSagara/link2media-bot/issues)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue?style=flat-square)](https://www.python.org/)
[![uv](https://img.shields.io/badge/package%20manager-uv-6e56cf?style=flat-square)](https://docs.astral.sh/uv/)

A Telegram bot for downloading media from URLs (videos and galleries) with inline mode, per-user preferences, and i18n support.

## Features

- Accepts URLs, resolves a source, and downloads media via `yt-dlp`.
- Sends results as video or media gallery depending on content.
- Supports inline mode with `file_id` caching via `TELEGRAM_CACHE_CHAT_ID`.
- Provides per-user settings via `/settings`:
  - `SEND_ORIGINAL_CAPTION`;
  - `PREFER_VIDEO_NOTE`;
  - `INTERFACE_LANGUAGE` (`en`/`ru`).
- Supports access control (`ALLOWED_USER_IDS`), retry policy, and media size limits.

## Quick start

### 1) Local run (uv)

```bash
uv sync
```

Linux/macOS:

```bash
export BOT_TOKEN="your_token"
uv run python main.py
```

PowerShell:

```powershell
$env:BOT_TOKEN="your_token"
uv run python main.py
```

### 2) Run with Docker

```bash
docker compose up -d --build
```

Before starting, create `.env` near `docker-compose.yml` (you can use `env.example`).
For per-user settings data:

- `USER_PREFS_VOLUME=user_prefs_data` (default, named volume);
- `USER_PREFS_VOLUME=./data` (bind mount to local directory, convenient for dev).

## Main commands

```bash
uv sync
uv run python main.py
uv run pytest
docker compose up -d --build
```

## Configuration

Full list: [`docs/CONFIGURATION.md`](docs/CONFIGURATION.md).  
Variables template: [`env.example`](env.example).

Key parameters:

| Variable | Required | Default | Purpose |
| --- | --- | --- | --- |
| `BOT_TOKEN` | Yes | — | Telegram bot token |
| `TELEGRAM_CACHE_CHAT_ID` | No | `None` | Chat for inline `file_id` cache |
| `DOWNLOAD_WORKERS` | No | `2` | Queue workers count |
| `MAX_QUEUE_SIZE` | No | `100` | Maximum queue size |
| `INLINE_TIMEOUT_SEC` | No | `9.0` | Inline download timeout |
| `MAX_VIDEO_BYTES` | No | `52428800` | Video size limit for sending |
| `MAX_PHOTO_BYTES` | No | `10485760` | Photo size limit for gallery |
| `SEND_ORIGINAL_CAPTION` | No | `false` | Default original caption behavior |
| `SEND_ORIGINAL_LINK` | No | `false` | Add source URL in caption (with `SEND_ORIGINAL_CAPTION`) |
| `PREFER_VIDEO_NOTE` | No | `false` | Default preference for video note |
| `DEFAULT_LOCALE` | No | `en` | Default interface locale |
| `SUPPORTED_LOCALES` | No | `en,ru` | Supported locales |
| `USER_PREFS_DB_PATH` | No | `data/user_prefs.sqlite3` | SQLite DB for user overrides |

Docker note: if you need a custom interface language, pass `DEFAULT_LOCALE` and `SUPPORTED_LOCALES` explicitly via `.env` for `docker compose`.

## Architecture

```mermaid
flowchart LR
    U[Telegram Update] --> P[presentation/telegram]
    P --> A[application]
    A --> D[domain]
    A --> I[infrastructure]
    I --> S[(SQLite prefs)]
    I --> Q[(Download Queue)]
    I --> Y[yt-dlp adapters]
```

Layers:

- `app/presentation/telegram` - `handlers/` package, `download_flow`, `delivery`; `app/presentation/i18n` - UI strings and locales.
- `app/application` - use-cases, orchestration, and user preferences service.
- `app/domain` - entities, policies, and ports.
- `app/infrastructure` - queue, source/download adapters, SQLite repository.

## Processing flow (chat and inline)

```mermaid
flowchart TD
    A[User sends URL] --> B[handlers and download_flow]
    B --> C{Mode}
    C -->|Chat| D[DownloadQueue.enqueue]
    C -->|Inline| E[Inline timeout window]
    D --> F[download_service.py]
    E --> F
    F --> G{Result type}
    G -->|Video| H[send video / video note]
    G -->|Gallery| I[send media group]
    H --> J[delivery.py]
    I --> J
```

## User preference priority

```mermaid
flowchart TD
    A[Global env defaults] --> D[Effective preferences]
    B[SQLite user overrides] --> D
    C[Telegram language_code] --> E[Locale resolve]
    B --> E
    A --> E
    E --> D
```

Locale rule: `user override > telegram language_code > DEFAULT_LOCALE`.

## Documentation

- Architecture: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)
- Configuration: [`docs/CONFIGURATION.md`](docs/CONFIGURATION.md)
- Development: [`docs/DEVELOPMENT.md`](docs/DEVELOPMENT.md)
- Changelog: [`CHANGELOG.md`](CHANGELOG.md)
- Security policy: [`SECURITY.md`](SECURITY.md)
- Code of Conduct: [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md)
- Contributing: [`CONTRIBUTING.md`](CONTRIBUTING.md)
- License: [`LICENSE`](LICENSE)

## Project structure

```text
app/
  presentation/telegram/handlers/  # bot handlers (subpackage)
  presentation/telegram/   # download_flow, delivery, …
  presentation/i18n/       # locale JSON files, t(), user-facing errors
  application/             # use-cases and orchestration
  domain/                  # entities, policies, ports
  infrastructure/          # queue, sources, downloader adapters, sqlite
tests/
docs/
```

## Limitations

- Telegram Bot API limits upload file sizes.
- Some sources may require cookies/authentication.
- For stable inline in groups, it is recommended to use a dedicated cache chat.

## Disclaimer

Please comply with copyright laws and platform rules when using this project.
