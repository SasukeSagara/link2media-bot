# tg-tiktok-downloader

Telegram-бот для скачивания медиа по ссылкам (видео и галереи) с поддержкой inline-режима.

- Python 3.11+
- Асинхронная обработка через очередь задач
- Архитектура со слоями `presentation` / `application` / `domain` / `infrastructure`
- Конфигурация через `env` (`pydantic-settings`)

## О проекте

Бот принимает ссылку, выбирает подходящий источник, скачивает медиа через `yt-dlp` и отправляет результат в Telegram.  
Для inline-сценария используется кэширование `file_id`, чтобы пересылка была быстрее и стабильнее.

## Возможности

- Поддержка TikTok и generic HTTP(S) ссылок, совместимых с `yt-dlp`
- Автоматический выбор: видео или галерея
- Inline-режим с graceful fallback для неподдерживаемых сценариев
- Ограничение доступа по whitelist (`ALLOWED_USER_IDS`)
- Настраиваемые лимиты и retry-политика через env
- Персональные настройки через `/settings` (caption/video note)
- Correlation id (`job`) в логах и метрики очереди

## Быстрый старт

### Локально (uv)

```bash
uv sync
uv run python main.py
```

PowerShell:

```powershell
$env:BOT_TOKEN="your_token"
uv run python main.py
```

### Docker

```bash
docker compose up -d --build
```

## Конфигурация

Полный список параметров: [`docs/CONFIGURATION.md`](docs/CONFIGURATION.md)

Основные переменные:

- `BOT_TOKEN`
- `TELEGRAM_CACHE_CHAT_ID`
- `DOWNLOAD_WORKERS`
- `MAX_QUEUE_SIZE`
- `INLINE_TIMEOUT_SEC`
- `MAX_VIDEO_BYTES`
- `MAX_PHOTO_BYTES`
- `NETWORK_RETRY_ATTEMPTS`
- `SEND_ORIGINAL_CAPTION`
- `PREFER_VIDEO_NOTE`
- `USER_PREFS_DB_PATH`
- `DEFAULT_LOCALE`
- `SUPPORTED_LOCALES`

Смотрите пример: [`env.example`](env.example)

## Персональные настройки

Команда `/settings` открывает меню персональных оверрайдов пользователя:

- `SEND_ORIGINAL_CAPTION` — включить/выключить отправку оригинального описания;
- `PREFER_VIDEO_NOTE` — предпочитать отправку как video note в обычном чате;
- `INTERFACE_LANGUAGE` — переключить язык интерфейса бота.

Приоритет локали: `user override > telegram language_code > env default`.

## Документация

- Архитектура: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)
- Конфигурация: [`docs/CONFIGURATION.md`](docs/CONFIGURATION.md)
- Разработка: [`docs/DEVELOPMENT.md`](docs/DEVELOPMENT.md)
- Roadmap: [`docs/ROADMAP.md`](docs/ROADMAP.md)
- Security policy: [`SECURITY.md`](SECURITY.md)
- Как контрибьютить: [`CONTRIBUTING.md`](CONTRIBUTING.md)

## Структура проекта

```text
app/
  presentation/telegram/   # Telegram handlers + delivery
  application/             # use-cases, errors, context
  domain/                  # entities, policies, ports
  infrastructure/          # queue, sources, downloader adapters
tests/
docs/
```

## Тесты

```bash
uv run pytest
```

## Open Source readiness checklist

- [x] Документация по архитектуре, конфигу и разработке
- [x] CONTRIBUTING и SECURITY policy
- [x] Явная структура слоёв
- [x] Тесты на ключевые сценарии
- [ ] Лицензия (`LICENSE`) — выбрать и добавить

## Ограничения

- Telegram Bot API ограничивает размеры загружаемых файлов.
- Некоторые источники могут требовать cookies/авторизацию.

## Дисклеймер

Соблюдайте авторские права и правила платформ при использовании проекта.
