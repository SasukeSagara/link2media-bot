# Архитектура

Проект построен по слоистой схеме с разделением ответственности.

## Слои

- `app/presentation` — взаимодействие с Telegram API (handlers, delivery).
- `app/application` — orchestration/use-cases, бизнес-процессы, маппинг ошибок.
- `app/domain` — доменные модели, политики, порты.
- `app/infrastructure` — адаптеры внешних систем (`yt-dlp`, HTTP, очередь, source-резолверы).

## Поток обработки

1. Telegram update приходит в `presentation/telegram/handlers.py`.
2. Handler извлекает URL и вызывает `DownloadService`.
3. `DownloadService` ставит задачу в `DownloadQueue` и получает `DownloadResult`.
4. `presentation/telegram/delivery.py` отправляет результат в Telegram.
5. Временные файлы очищаются централизованно в сервисе.

## Ключевые принципы

- Transport не содержит бизнес-логики.
- Доменные сущности не зависят от Telegram/yt-dlp.
- Все операционные лимиты и ретраи настраиваются через `Settings`/env.
- Ошибки типизированы и централизованно мапятся в user-facing сообщения.

## Наблюдаемость

- Каждой задаче присваивается `job_id`.
- `job_id` проходит через логи и помогает трассировать сценарий end-to-end.
- Очередь отдаёт snapshot и пишет тайминги ожидания/выполнения.
