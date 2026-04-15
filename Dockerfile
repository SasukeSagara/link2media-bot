# syntax=docker/dockerfile:1
FROM python:3.12-slim-bookworm

COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

WORKDIR /app

ARG INSTALL_FFMPEG=true

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

RUN if [ "$INSTALL_FFMPEG" = "true" ]; then \
      apt-get update && \
      apt-get install -y --no-install-recommends ffmpeg && \
      rm -rf /var/lib/apt/lists/*; \
    fi

# Dependencies in a separate layer
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-cache --no-dev

# Full application code (if cache is suspicious: docker compose build --no-cache)
COPY . .

# Run from uv virtual environment
CMD ["uv", "run", "--frozen", "--no-dev", "python", "main.py"]
