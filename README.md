# tg-tiktok-downloader

Telegram-бот для скачивания медиа по ссылке: **видео**, **альбомы (фото/карусели)** — через [yt-dlp](https://github.com/yt-dlp/yt-dlp), плюс **inline-режим** для отправки результата из любого чата.

## Возможности

- **Источники**: TikTok (отдельный приоритет URL) и любой поддерживаемый yt-dlp сайт по HTTPS-ссылке (YouTube Shorts, X/Twitter и др.; Instagram часто требует cookies — см. документацию yt-dlp).
- **Автовыбор типа**: одно видео или набор файлов (плейлист / «картиночные» форматы в метаданных); альбомы в Telegram отправляются группами по **10** медиа (лимит Bot API).
- **Inline**: превью видео через загрузку на серверы Telegram (`file_id`); альбомы в inline **не** отправляются — подсказка открыть бота в личку.
- **Очередь загрузок**: несколько воркеров (`DOWNLOAD_WORKERS`), чтобы не перегружать CPU/сеть при многих пользователях.
- **Надёжность сети**: встроенные ретраи HTTP/yt-dlp на временных сетевых сбоях.
- **Наблюдаемость**: correlation id (`job`) в логах для трассировки задачи от handler до downloader.
- **Ограничение доступа**: опциональный белый список `ALLOWED_USER_IDS`.
- **Подписи**: опционально прикреплять оригинальное описание к видео/альбому (`SEND_ORIGINAL_CAPTION`).
- **Конфигурация**: [pydantic-settings](https://docs.pydantic.dev/latest/concepts/pydantic_settings/), переменные окружения; опционально файл `.env` в рабочей директории.

## Требования

- Python **3.11+**
- [uv](https://docs.astral.sh/uv/) (рекомендуется) или pip
- Токен бота от [@BotFather](https://t.me/BotFather); для inline: команда `/setinline`

## Переменные окружения

| Переменная | Обязательно | Описание |
|------------|-------------|----------|
| `BOT_TOKEN` | да | Токен Telegram-бота |
| `LOG_LEVEL` | нет | Уровень логов, по умолчанию `INFO` |
| `INSTALL_FFMPEG` | нет (Docker build) | Ставить `ffmpeg` в Docker-образ при сборке (`true`/`false`), по умолчанию `true` |
| `TELEGRAM_CACHE_CHAT_ID` | нет | ID канала/супергруппы (бот — админ): стабильный inline без `/start` у каждого пользователя |
| `INLINE_TIMEOUT_SEC` | нет | Таймаут на скачивание для inline (сек), по умолчанию `9` (~лимит ответа Telegram ~10 с) |
| `DOWNLOAD_WORKERS` | нет | Число параллельных воркеров очереди, по умолчанию `2` |
| `MAX_QUEUE_SIZE` | нет | Максимум задач в очереди, по умолчанию `100` |
| `QUEUE_SHUTDOWN_TIMEOUT_SEC` | нет | Сколько ждать drain очереди при остановке, по умолчанию `10` |
| `MAX_VIDEO_BYTES` | нет | Лимит размера видео для отправки, по умолчанию `52428800` (50 МБ) |
| `MAX_PHOTO_BYTES` | нет | Лимит размера фото для галереи, по умолчанию `10485760` (10 МБ) |
| `TELEGRAM_ALBUM_MAX` | нет | Максимум медиа в одном альбоме, по умолчанию `10` |
| `NETWORK_RETRY_ATTEMPTS` | нет | Кол-во retry для сетевых операций, по умолчанию `3` |
| `NETWORK_RETRY_BASE_DELAY_SEC` | нет | Базовая задержка retry (сек), по умолчанию `0.5` |
| `TEMP_DIR_PREFIX` | нет | Префикс temp-директорий задач, по умолчанию `ttd_job_` |
| `ALLOWED_USER_IDS` | нет | Список user id через запятую; пусто — доступ у всех |
| `SEND_ORIGINAL_CAPTION` | нет | `true`/`false` — подпись из метаданных к видео/первому медиа альбома, по умолчанию `false` |

Скопируйте `env.example` в `.env` и заполните значения. В Docker переменные из `.env` рядом с `docker compose` подставляются в контейнер.

## Запуск локально (uv)

```bash
uv sync
# Windows PowerShell:
$env:BOT_TOKEN="ваш_токен"
uv run python main.py
```

Или экспортируйте `BOT_TOKEN` в окружении и выполните `uv run python main.py`.

## Запуск в Docker

```bash
# .env с BOT_TOKEN=...
docker compose up -d --build
```

Если нужен минимальный образ без `ffmpeg`, установите в `.env`:

```bash
INSTALL_FFMPEG=false
```

По умолчанию `INSTALL_FFMPEG=true`, и тогда при сборке `docker compose` добавит `ffmpeg` в контейнер.

## Ограничения Telegram

- Видео от бота: до **50 МБ**; фото в альбоме: ориентир **10 МБ** на файл.
- В одном `send_media_group` — **до 10** медиа; большие альбомы режутся на несколько сообщений.

## Структура проекта (кратко)

- `main.py` — точка входа, polling, инициализация очереди.
- `app/config.py` — настройки (pydantic-settings).
- `app/presentation/telegram/handlers.py` — Telegram transport (команды, сообщения, inline).
- `app/presentation/telegram/delivery.py` — отправка media/inline в Telegram API.
- `app/application/` — service-оркестрация и типизированные ошибки.
- `app/infrastructure/downloader/` — `unified`, `ytdlp_client`, `tiktok_fallback`.
- `app/infrastructure/sources/` — TikTok и generic URL, реестр приоритетов.
- `app/infrastructure/queue/` — очередь загрузок.
- `app/domain/` — `video_meta`, `download_result`, `policies`, `ports`.

## Лицензия и ответственность

Соблюдайте авторские права и правила платформ. Использование бота — на ваш страх и риск.
