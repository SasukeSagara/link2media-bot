import pytest

from app.application.download_service import DownloadService
from app.domain.download_result import DownloadResult
from app.domain.video_meta import VideoMeta
from app.infrastructure.queue.download_queue import DownloadQueue


class FakeSource:
    name = "fake"
    priority = 1

    def find_url_in_text(self, text: str) -> str | None:
        return text

    def download(self, url: str, *, inline: bool) -> DownloadResult:
        _ = (url, inline)
        return DownloadResult.video(None, VideoMeta.fallback())


@pytest.mark.asyncio
async def test_download_service_calls_source_through_queue() -> None:
    q = DownloadQueue(worker_count=1, max_queue_size=5)
    await q.start()
    try:
        svc = DownloadService(q)
        result = await svc.download(FakeSource(), "https://example.com", inline=False)
        assert result.kind == "video"
    finally:
        await q.stop()
