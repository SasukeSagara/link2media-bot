# Разработка

## Локальный запуск

```bash
uv sync
uv run python main.py
```

Для Windows PowerShell:

```powershell
$env:BOT_TOKEN="..."
uv run python main.py
```

## Тесты

```bash
uv run pytest
```

## Стиль изменений

- Держите слой `presentation` тонким.
- Новую бизнес-логику добавляйте в `application`.
- Доменные модели и политики не должны зависеть от Telegram/yt-dlp.
- Интеграции и I/O — только в `infrastructure`.

## Рекомендации по PR

- Небольшие PR (до ~300 строк) проще ревьюить.
- Добавляйте тесты на новые ветки логики.
- Обновляйте `README`/`docs`, если меняется поведение или конфиг.
