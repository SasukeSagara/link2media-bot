# Architecture

The project follows a layered design with clear separation of responsibilities.

## Layers

- `app/presentation` — user interface: `presentation/i18n` (locales, UI strings), `presentation/telegram` (Telegram API adapter: handlers, delivery).
- `app/application` — orchestration/use-cases, business processes, error mapping.
- `app/domain` — domain models, policies, ports.
- `app/infrastructure` — external system adapters (`yt-dlp`, HTTP, queue, source resolvers).

## Processing flow

1. Telegram update enters `presentation/telegram/handlers/update_handlers.py` (thin layer: ACL, locale, URL extraction); package public API is `handlers/__init__.py`.
2. URL flow is handled in `presentation/telegram/download_flow.py` (`run_chat_url_flow` / `run_inline_query_flow`): `DownloadService` → `DownloadQueue` → `MediaSource.download`.
3. A source (for example `TikTokSource`, `GenericYtDlpSource`) may call `infrastructure/downloader/ytdlp_core.download_ytdlp_core` when needed (yt-dlp only, without TikTok-specific branching).
4. For chat/inline, effective preferences are resolved via `UserPreferencesService`; sending is handled by `presentation/telegram/delivery.py`.
5. Temporary files are cleaned by `DownloadService` after delivery.

## New media source (`MediaSource`)

1. Add a class in `app/infrastructure/sources/` with attributes `name`, `priority` and methods `find_url_in_text(text) -> str | None`, `download(url, *, inline) -> DownloadResult`.
2. `download` implementation:
   - for a regular site, normalize URL (for example `url_normalize.normalize_generic_url`) and call `download_ytdlp_core(..., page_html=None, build_meta=lambda info, _: build_video_meta(info))`;
   - for a site with special branches (like TikTok), implement custom logic before `ytdlp_core` and custom `build_meta` / `page_html` (see `tiktok.py` + `tiktok_fallback`).
3. Register an instance in tuple `app/infrastructure/sources/registry.py` (`_SOURCES`); higher `priority` is checked first.

`/settings` command and callbacks are in `presentation/telegram/handlers/settings.py`.

## Core principles

- Transport must not contain business logic.
- Domain entities must not depend on Telegram/yt-dlp.
- All operational limits and retries are configured via `Settings`/env.
- Errors are typed and centrally mapped to user-facing messages.
- Per-user settings override global env defaults.

## Observability

- Every task gets a `job_id`.
- `job_id` is propagated through logs and helps trace flows end-to-end.
- Queue provides snapshots and writes wait/execute timings.

## Structure evolution

Current split (`handlers/` + `download_flow.py`, `ytdlp_core`, sources in `sources/`) is the target repository model. Major changes history: [`CHANGELOG.md`](../CHANGELOG.md).
