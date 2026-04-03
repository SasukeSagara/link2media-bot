# tg-tiktok-downloader

[![GitHub stars](https://img.shields.io/github/stars/SasukeSagara/TG-TikTok-downloader?style=flat-square)](https://github.com/SasukeSagara/TG-TikTok-downloader/stargazers)
[![GitHub forks](https://img.shields.io/github/forks/SasukeSagara/TG-TikTok-downloader?style=flat-square)](https://github.com/SasukeSagara/TG-TikTok-downloader/network/members)
[![GitHub issues](https://img.shields.io/github/issues/SasukeSagara/TG-TikTok-downloader?style=flat-square)](https://github.com/SasukeSagara/TG-TikTok-downloader/issues)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue?style=flat-square)](https://www.python.org/)
[![uv](https://img.shields.io/badge/package%20manager-uv-6e56cf?style=flat-square)](https://docs.astral.sh/uv/)

Telegram-бот для скачивания медиа по ссылкам (видео и галереи) с поддержкой inline-режима, персональных настроек и i18n.

## Что умеет бот

- Принимает URL, выбирает источник и скачивает медиа через `yt-dlp`.
- Отправляет результат как видео или медиагалерею в зависимости от контента.
- Поддерживает inline-режим с кэшированием `file_id` через `TELEGRAM_CACHE_CHAT_ID`.
- Даёт пользователю персональные настройки через `/settings`:
  - `SEND_ORIGINAL_CAPTION`;
  - `PREFER_VIDEO_NOTE`;
  - `INTERFACE_LANGUAGE` (`en`/`ru`).
- Поддерживает ограничение доступа (`ALLOWED_USER_IDS`), retry-политику и лимиты размера медиа.

## Быстрый старт

### 1) Локальный запуск (uv)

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

### 2) Запуск через Docker

```bash
docker compose up -d --build
```

Перед запуском создайте `.env` рядом с `docker-compose.yml` (можно взять `env.example`).
Для данных пользовательских настроек:

- `USER_PREFS_VOLUME=user_prefs_data` (по умолчанию, named volume);
- `USER_PREFS_VOLUME=./data` (bind mount на локальную директорию, удобно для dev).

## Основные команды

```bash
uv sync
uv run python main.py
uv run pytest
docker compose up -d --build
```

## Конфигурация

Полный список: [`docs/CONFIGURATION.md`](docs/CONFIGURATION.md).  
Шаблон переменных: [`env.example`](env.example).

Ключевые параметры:

| Переменная | Обязательная | Default | Назначение |
|---|---|---|---|
| `BOT_TOKEN` | Да | — | Токен Telegram-бота |
| `TELEGRAM_CACHE_CHAT_ID` | Нет | `None` | Чат для кэша inline `file_id` |
| `DOWNLOAD_WORKERS` | Нет | `2` | Кол-во воркеров очереди |
| `MAX_QUEUE_SIZE` | Нет | `100` | Максимальный размер очереди |
| `INLINE_TIMEOUT_SEC` | Нет | `9.0` | Таймаут inline-скачивания |
| `MAX_VIDEO_BYTES` | Нет | `52428800` | Лимит видео для отправки |
| `MAX_PHOTO_BYTES` | Нет | `10485760` | Лимит фото для галереи |
| `SEND_ORIGINAL_CAPTION` | Нет | `false` | Дефолт отправки оригинального caption |
| `SEND_ORIGINAL_LINK` | Нет | `false` | Добавлять текст-ссылку на оригинал в caption (при включенном `SEND_ORIGINAL_CAPTION`) |
| `PREFER_VIDEO_NOTE` | Нет | `false` | Дефолт предпочтения video note |
| `DEFAULT_LOCALE` | Нет | `en` | Дефолтная локаль интерфейса |
| `SUPPORTED_LOCALES` | Нет | `en,ru` | Поддерживаемые локали |
| `USER_PREFS_DB_PATH` | Нет | `data/user_prefs.sqlite3` | SQLite БД персональных оверрайдов |

Примечание для Docker: если нужен кастомный язык интерфейса, явно передайте `DEFAULT_LOCALE` и `SUPPORTED_LOCALES` через `.env` для `docker compose`.

## Архитектура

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

Слои:

- `app/presentation/telegram` - пакет `handlers/`, `download_flow`, `delivery`; `app/presentation/i18n` - строки интерфейса и локали.
- `app/application` - use-cases, orchestration и сервис пользовательских настроек.
- `app/domain` - сущности, политики и порты.
- `app/infrastructure` - очередь, адаптеры источников/скачивания, SQLite репозиторий.

## Поток обработки (чат и inline)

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

## Приоритет пользовательских настроек

```mermaid
flowchart TD
    A[Global env defaults] --> D[Effective preferences]
    B[SQLite user overrides] --> D
    C[Telegram language_code] --> E[Locale resolve]
    B --> E
    A --> E
    E --> D
```

Правило локали: `user override > telegram language_code > DEFAULT_LOCALE`.

## Документация

- Архитектура: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)
- Конфигурация: [`docs/CONFIGURATION.md`](docs/CONFIGURATION.md)
- Разработка: [`docs/DEVELOPMENT.md`](docs/DEVELOPMENT.md)
- История изменений: [`CHANGELOG.md`](CHANGELOG.md)
- Security policy: [`SECURITY.md`](SECURITY.md)
- Как контрибьютить: [`CONTRIBUTING.md`](CONTRIBUTING.md)

## Структура проекта

```text
app/
  presentation/telegram/handlers/  # хендлеры бота (подпакет)
  presentation/telegram/   # download_flow, delivery, …
  presentation/i18n/       # локали JSON, t(), ошибки для пользователя
  application/             # use-cases и orchestration
  domain/                  # entities, policies, ports
  infrastructure/          # queue, sources, downloader adapters, sqlite
tests/
docs/
```

## Ограничения

- Telegram Bot API ограничивает размеры загружаемых файлов.
- Некоторые источники могут требовать cookies/авторизацию.
- Для стабильного inline в группах лучше использовать отдельный cache chat.

## Дисклеймер

Соблюдайте авторские права и правила платформ при использовании проекта.
