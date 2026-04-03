"""HTTP: /metrics (Prometheus), /health, /readiness."""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import TYPE_CHECKING, ClassVar

from prometheus_client import CONTENT_TYPE_LATEST, Gauge, generate_latest

if TYPE_CHECKING:
    from app.infrastructure.queue import DownloadQueue

logger = logging.getLogger(__name__)

_queue_depth = Gauge(
    "ttd_download_queue_depth",
    "Текущий размер очереди задач скачивания (ожидают воркер).",
)


@dataclass
class MetricsRuntimeState:
    """Состояние рантайма для scrape и readiness (заполняется из post_init)."""

    queue: DownloadQueue | None = None


@dataclass
class MetricsAdminServer:
    """Фоновый ThreadingHTTPServer; при отсутствии порта не поднимается."""

    bind_host: str
    port: int
    runtime: MetricsRuntimeState
    _server: ThreadingHTTPServer | None = field(default=None, repr=False)
    _thread: threading.Thread | None = field(default=None, repr=False)

    def start(self) -> None:
        if self._server is not None:
            return

        runtime = self.runtime

        class _Handler(BaseHTTPRequestHandler):
            state: ClassVar[MetricsRuntimeState] = runtime

            def log_message(self, fmt: str, *args: object) -> None:
                logger.debug("%s - " + fmt, self.address_string(), *args)

            def do_GET(self) -> None:  # noqa: N802
                path = self.path.split("?", 1)[0]
                if path in ("/health", "/healthz"):
                    self.send_response(200)
                    self.send_header("Content-Type", "text/plain; charset=utf-8")
                    self.end_headers()
                    self.wfile.write(b"ok\n")
                    return
                if path in ("/ready", "/readyz"):
                    q = self.state.queue
                    ready = q is not None and q.is_accepting_jobs
                    body = b"ready\n" if ready else b"not ready\n"
                    self.send_response(200 if ready else 503)
                    self.send_header("Content-Type", "text/plain; charset=utf-8")
                    self.end_headers()
                    self.wfile.write(body)
                    return
                if path == "/metrics":
                    q = self.state.queue
                    if q is not None:
                        _queue_depth.set(q.snapshot()["qsize"])
                    data = generate_latest()
                    self.send_response(200)
                    self.send_header("Content-Type", CONTENT_TYPE_LATEST)
                    self.end_headers()
                    self.wfile.write(data)
                    return
                self.send_error(404, "Not Found")

        self._server = ThreadingHTTPServer((self.bind_host, self.port), _Handler)
        self._thread = threading.Thread(
            target=self._server.serve_forever,
            name="metrics-http",
            daemon=True,
        )
        self._thread.start()
        logger.info(
            "HTTP observability: http://%s:%s/metrics, /health, /ready",
            self.bind_host,
            self.port,
        )

    def shutdown(self) -> None:
        if self._server is None:
            return
        self._server.shutdown()
        self._server.server_close()
        self._server = None
        if self._thread is not None:
            self._thread.join(timeout=5.0)
            self._thread = None
