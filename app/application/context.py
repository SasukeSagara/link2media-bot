"""Контекст выполнения для корреляции логов по job."""

from __future__ import annotations

from contextvars import ContextVar

_job_id_var: ContextVar[str | None] = ContextVar("job_id", default=None)


def set_current_job_id(job_id: str | None) -> None:
    _job_id_var.set(job_id)


def get_current_job_id() -> str | None:
    return _job_id_var.get()
