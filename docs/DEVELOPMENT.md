# Development

## Local run

```bash
uv sync
uv run python main.py
```

For Windows PowerShell:

```powershell
$env:BOT_TOKEN="..."
uv run python main.py
```

## Tests

```bash
uv run pytest
```

## Change style

- Keep the `presentation` layer thin.
- Add new business logic in `application`.
- Domain models and policies should not depend on Telegram/yt-dlp.
- Integrations and I/O belong only in `infrastructure`.

## PR recommendations

- Small PRs (up to ~300 lines) are easier to review.
- Add tests for new logic branches.
- Update `README`/`docs` when behavior or config changes.
