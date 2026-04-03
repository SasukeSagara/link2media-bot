# Архитектура

Проект построен по слоистой схеме с разделением ответственности.

## Слои

- `app/presentation` — пользовательский интерфейс: `presentation/i18n` (локали, строки), `presentation/telegram` (адаптер Telegram API: handlers, delivery).
- `app/application` — orchestration/use-cases, бизнес-процессы, маппинг ошибок.
- `app/domain` — доменные модели, политики, порты.
- `app/infrastructure` — адаптеры внешних систем (`yt-dlp`, HTTP, очередь, source-резолверы).

## Поток обработки

1. Telegram update приходит в `presentation/telegram/handlers/update_handlers.py` (тонкий слой: ACL, локаль, извлечение URL); публичный API пакета — `handlers/__init__.py`.
2. Сценарий ссылки — `presentation/telegram/download_flow.py` (`run_chat_url_flow` / `run_inline_query_flow`): `DownloadService` → `DownloadQueue` → `MediaSource.download`.
3. Источник (например `TikTokSource`, `GenericYtDlpSource`) при необходимости вызывает `infrastructure/downloader/ytdlp_core.download_ytdlp_core` (только yt-dlp, без TikTok-веток).
4. Для чата/inline: effective-предпочтения через `UserPreferencesService`; отправка — `presentation/telegram/delivery.py`.
5. Временные файлы очищаются в `DownloadService` после доставки.

## Новый источник медиа (`MediaSource`)

1. Добавить класс в `app/infrastructure/sources/` с атрибутами `name`, `priority` и методами `find_url_in_text(text) -> str | None`, `download(url, *, inline) -> DownloadResult`.
2. Реализация `download`:
   - для «обычного» сайта достаточно нормализовать URL (например `url_normalize.normalize_generic_url`) и вызвать `download_ytdlp_core(..., page_html=None, build_meta=lambda info, _: build_video_meta(info))`;
   - для сайта с особыми ветками (как TikTok) — своя логика до вызова `ytdlp_core` и свой `build_meta` / `page_html` (см. `tiktok.py` + `tiktok_fallback`).
3. Зарегистрировать экземпляр в кортеже `app/infrastructure/sources/registry.py` (`_SOURCES`); более высокий `priority` проверяется раньше.

Команды `/settings` и callback — `presentation/telegram/handlers/settings.py`.

## Ключевые принципы

- Transport не содержит бизнес-логики.
- Доменные сущности не зависят от Telegram/yt-dlp.
- Все операционные лимиты и ретраи настраиваются через `Settings`/env.
- Ошибки типизированы и централизованно мапятся в user-facing сообщения.
- Персональные настройки имеют приоритет над глобальными env-дефолтами.

## Наблюдаемость

- Каждой задаче присваивается `job_id`.
- `job_id` проходит через логи и помогает трассировать сценарий end-to-end.
- Очередь отдаёт snapshot и пишет тайминги ожидания/выполнения.

## Эволюция структуры

Текущее разбиение (`handlers/` + `download_flow.py`, `ytdlp_core`, источники в `sources/`) — целевая модель репозитория. История крупных изменений: [`CHANGELOG.md`](../CHANGELOG.md).
