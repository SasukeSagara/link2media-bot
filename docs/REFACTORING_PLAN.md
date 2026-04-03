# План рефакторинга: источники, yt-dlp-ядро, Telegram-оркестрация

Документ фиксирует целевую модель и порядок работ. Сроки не задаются; каждый этап должен заканчиваться зелёными тестами и по возможности небольшим diff.

**Статус:** фазы A–C по коду выполнены (модули presentation, `ytdlp_core`, источники; подраздел «Новый источник» в `docs/ARCHITECTURE.md`).


## Цели

1. **Источники (`MediaSource`)** отражают реальность: специфика сайта живёт в своём модуле (например TikTok), а не в «общем» `unified.py`.
2. **Ядро yt-dlp** — один предсказуемый путь: extract → ветвление playlist / image-only / single video без знания о конкретном бренде сайта.
3. **Тонкие хендлеры**: разбор update, ACL, локаль, вызов оркестратора доставки; без дублирования чат vs inline.
4. **Документированное правило** «куда добавлять новый сайт» — см. раздел «Контракт расширения» ниже.

## Не цели (на этом этапе)

- Реализация кэша `file_id` из roadmap (только подготовить чистые точки входа: «после успешной доставки» / «до скачивания»).
- Смена polling на webhook.
- Изменение публичного контракта env без необходимости.

## Текущие проблемы (кратко)

| Проблема | Где проявляется |
|----------|------------------|
| `TikTokSource` и `GenericYtDlpSource` оба зовут `download_unified` | `sources/tiktok.py`, `sources/generic.py` |
| TikTok-ветки внутри общего пайплайна | `downloader/unified.py` + `tiktok_fallback.py` |
| Длинный файл, дубли чат/inline (video note, размер, кэш) | `presentation/telegram/handlers.py` |
| Граница handlers / delivery размыта | подготовка путей и ветвление рядом с вызовами API |

## Целевая схема потоков

```mermaid
flowchart TD
  subgraph presentation [presentation.telegram]
    H[handlers: ACL locale routing]
    O[delivery_orchestrator или use-case модуль]
    D[delivery.py API Telegram]
  end
  subgraph application [application]
    DS[DownloadService]
  end
  subgraph infra [infrastructure]
    R[registry resolve url + source]
    TT[TikTokSource.download]
    G[GenericYtDlpSource.download]
    CORE[ytdlp_core или download_ytdlp_only]
    TF[tiktok_fallback helpers]
    Q[DownloadQueue]
  end
  H --> R
  H --> O
  O --> DS
  DS --> Q
  Q --> TT
  Q --> G
  TT --> TF
  TT --> CORE
  G --> CORE
  O --> D
```

Смысл: **handlers** не знают про ffmpeg/caption детали больше, чем нужно для маршрутизации; **оркестратор** (новый модуль) знает сценарии «галерея / видео / video note / inline ограничения».

---

## Фаза A — Разрезать `handlers.py` без смены поведения

**Задача:** уменьшить файл и убрать дубли, не меняя UX.

| Шаг | Действие |
|-----|----------|
| A1 | Вынести настройки в `presentation/telegram/settings_handlers.py` (или `handlers_settings.py`): `cmd_settings`, `on_settings_callback`, `_settings_markup`, `_render_settings_text`, константы callback_data. |
| A2 | Вынести video note в `presentation/telegram/video_note.py`: `_prepare_video_note` / sync+async, путь `*.videonote.mp4`. |
| ~~caption_reply.py~~ объединено с `caption.py` (один модуль подписи и доставки overflow). |
| A3 | Ввести модуль `presentation/telegram/download_flow.py` (название условное): функции уровня `run_chat_url_flow(...)`, `run_inline_query_flow(...)` с общей внутренней логикой «download → PreparedPaths / DeliveryPlan → вызовы delivery → cleanup». |
| A4 | `handlers.py` оставить: `cmd_start`, `cmd_help`, импорты и регистрация тонких делегатов в `on_text` / `on_inline_query`. |

**Критерий готовности:** размер `handlers.py` существенно ниже; pytest без изменений сценариев (при необходимости — только перенос импортов в тестах).

**Риск:** циклические импорты между `download_flow` и `delivery`. Решение: `download_flow` импортирует `delivery`; `delivery` не импортирует `download_flow`.

---

## Фаза B — Ядро yt-dlp и источники

**Задача:** совпасть с ментальной моделью «ядро + профильные надстройки».

| Шаг | Действие |
|-----|----------|
| B1 | Выделить **`download_ytdlp_core(url, out_dir, *, inline)`** (имя финальное на усмотрение) в `downloader/ytdlp_core.py`: логика из текущего `unified.py` **без** `is_tiktok_photo_url`, `download_tiktok_photo_page`, `normalize_input_url` для фото-страниц и т.д. — только `extract_info` → playlist / image formats / single video (как сейчас после получения `ytdlp_url`). |
| B2 | **`TikTokSource.download`**: нормализация URL, ветка TikTok photo / HTML fallback; при необходимости вызов `download_ytdlp_core` с уже преобразованным URL. Весь импорт из `tiktok_fallback` сосредоточить здесь (или в подмодуле `sources/tiktok_pipeline.py` если файл разрастётся). |
| B3 | **`GenericYtDlpSource.download`**: минимальная нормализация (если нужна общая), затем только `download_ytdlp_core`. |
| B4 | Удалить или сделать тонким **`unified.py`**: либо реэкспорт для обратной совместимости внутри репо, либо удалить после замены всех импортов. Искать вызовы: `grep download_unified`. |

**Критерий готовности:** ни один «тикток-специфичный» импорт из `tiktok_fallback` внутри `ytdlp_core`; тесты `test_tiktok_fallback`, `test_download_service`, `test_meta` и др. зелёные.

**Риск:** дублирование `normalize_input_url` между источниками. Решение: общая утилита `downloader/url_normalize.py` только для действительно общих правил (без TikTok-фото эвристик).

---

## Фаза C — Контракт расширения и документация

| Шаг | Действие |
|-----|----------|
| C1 | В `docs/ARCHITECTURE.md` добавить подраздел «Новый источник»: (1) при необходимости класс в `infrastructure/sources/` с `priority` и `find_url_in_text`; (2) `download` либо делегирует в `ytdlp_core`, либо реализует кастомный путь и в конце возвращает `DownloadResult`; (3) зарегистрировать в `registry._SOURCES`. |
| C2 | В `.cursor/project-context.md` одна строка-ссылка на `REFACTORING_PLAN.md` после завершения фаз A/B (опционально). |

---

## Фаза D (опционально, после A–C)

- Вынести общий тип «план доставки» (gallery paths / single video / inline-only-hint) в `domain` или `application`, если появится кэш `file_id` и нужна единая модель.
- i18n для `access.deny_message` в рамках отдельной малой задачи.

---

## Порядок PR (рекомендация)

1. **PR1:** Фаза A1–A2 (settings + video_note), без изменения логики on_text.
2. **PR2:** Фаза A3–A4 (`download_flow` + уменьшение handlers).
3. **PR3:** Фаза B (ytdlp_core + перенос TikTok), самый чувствительный к регрессам — прогнать ручной smoke на TikTok/YouTube/галерея.
4. **PR4:** Документация фаза C.

Так проще откатывать и ревьюить.

## Регрессия и тесты

- После каждого PR: `uv run pytest`.
- После B: добавить или усилить unit-тест на «`GenericYtDlpSource` не импортирует tiktok_fallback» (опционально архитектурный тест через `importlib` / grep в CI).
- Ручной чеклист: личка — ссылка видео; личка — альбом; inline — видео; inline — альбом (hint); settings callback; video note on/off.

---

## Краткая сводка

| Фаза | Фокус | Основной выигрыш |
|------|--------|------------------|
| A | handlers → модули + `download_flow` | Читаемость, меньше дублирования чат/inline |
| B | `ytdlp_core` + TikTok в источнике | Предсказуемое место для сайт-специфики |
| C | Документация | Онбординг и меньше «куда писать код» |
