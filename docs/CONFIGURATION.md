# Конфигурация

Приложение использует `pydantic-settings` и читает:

- переменные окружения;
- `.env` в корне проекта (если есть).

Переменные окружения имеют приоритет над `.env`.

## Основные параметры

- `BOT_TOKEN` — токен Telegram бота.
- `LOG_LEVEL` — уровень логирования (`INFO`, `DEBUG`, ...).
- `TELEGRAM_CACHE_CHAT_ID` — чат для кэширования inline `file_id`.
- `INLINE_TIMEOUT_SEC` — таймаут inline-сценария.
- `DOWNLOAD_WORKERS` — число воркеров очереди.
- `MAX_QUEUE_SIZE` — максимальный размер очереди.
- `QUEUE_SHUTDOWN_TIMEOUT_SEC` — ожидание drain очереди при shutdown.
- `MAX_VIDEO_BYTES` — лимит видео для отправки.
- `MAX_PHOTO_BYTES` — лимит фото для галереи.
- `TELEGRAM_ALBUM_MAX` — размер чанка медиа-группы (2..10).
- `NETWORK_RETRY_ATTEMPTS` — число retry сетевых операций.
- `NETWORK_RETRY_BASE_DELAY_SEC` — базовая задержка retry.
- `TEMP_DIR_PREFIX` — префикс временных директорий задач.
- `ALLOWED_USER_IDS` — whitelist пользователей (через запятую).
- `SEND_ORIGINAL_CAPTION` — отправлять оригинальное описание.
- `SEND_ORIGINAL_LINK` — добавлять кликабельную ссылку на оригинал в caption (работает вместе с `SEND_ORIGINAL_CAPTION`).
- `PREFER_VIDEO_NOTE` — предпочитать отправку в формате video note (обычные сообщения).
- `USER_PREFS_DB_PATH` — путь к SQLite БД пользовательских оверрайдов.
- `DEFAULT_LOCALE` — дефолтная локаль интерфейса бота (например, `en`).
- `SUPPORTED_LOCALES` — поддерживаемые локали (CSV, например `en,ru,de`).

## Персональные настройки через `/settings`

Пользователь может управлять частью опций через интерфейс бота:

- `SEND_ORIGINAL_CAPTION` (персональный toggle);
- `PREFER_VIDEO_NOTE` (персональный toggle);
- `INTERFACE_LANGUAGE` (персональный выбор языка интерфейса).

Приоритет значений:

- если для пользователя задан override, используется он;
- если override отсутствует (`NULL`), используется `language_code` из Telegram (best effort);
- если Telegram-локаль не поддерживается, используется глобальный `DEFAULT_LOCALE`.

## Локали и нормализация

- Коды локалей нормализуются к базовому языку: `ru-RU`/`ru_RU` -> `ru`.
- Если `DEFAULT_LOCALE` не входит в `SUPPORTED_LOCALES`, используется первая локаль из `SUPPORTED_LOCALES`.

## Практика для production

- Не храните `BOT_TOKEN` в репозитории.
- Используйте отдельный cache chat для стабильного inline.
- Для публичного инстанса ограничивайте доступ через `ALLOWED_USER_IDS`.
- Подбирайте `DOWNLOAD_WORKERS` и `MAX_QUEUE_SIZE` по метрикам нагрузки.
