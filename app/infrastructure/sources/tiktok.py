"""Источник: ссылки TikTok."""

from __future__ import annotations

import logging
import re
import tempfile
from pathlib import Path

from app.config import get_settings
from app.domain.download_result import DownloadResult
from app.domain.policies import collect_image_only_formats, formats_have_video
from app.domain.video_meta import build_video_meta
from app.infrastructure.downloader.tiktok_fallback import (
    build_video_meta_with_tiktok_page_html,
    download_tiktok_photo_page,
    is_tiktok_page_url,
    is_tiktok_photo_url,
    normalize_input_url,
    tiktok_oembed_title,
    tiktok_photo_url_to_video_url,
)
from app.infrastructure.downloader.ytdlp_client import download_image_formats, extract_info
from app.infrastructure.downloader.ytdlp_core import download_ytdlp_core

logger = logging.getLogger(__name__)


def _prefer_tiktok_carousel_downloads(
    html_paths: list[Path],
    *,
    ytdlp_item_url: str,
    out_dir: Path,
) -> list[Path]:
    """HTML часто даёт неполный SSR; yt-dlp — отдельные image formats. Берём набор с большим числом файлов."""
    paths = [p for p in html_paths if p.exists()]
    try:
        info_slides = extract_info(ytdlp_item_url)
    except Exception:
        logger.debug(
            "TikTok carousel: extract_info для добора кадров не удался",
            exc_info=True,
        )
        return paths
    if not info_slides:
        return paths
    img_fmts = collect_image_only_formats(info_slides)
    if len(img_fmts) <= len(paths):
        return paths
    y_paths = download_image_formats(info_slides, out_dir)
    y_paths = [p for p in y_paths if p.exists()]
    if len(y_paths) > len(paths):
        logger.info(
            "TikTok carousel: HTML=%s кадр(ов), yt-dlp images=%s",
            len(paths),
            len(y_paths),
        )
        return y_paths
    return paths


_TIKTOK_RE = re.compile(
    r"(https?://(?:www\.|vm\.|vt\.|m\.)?(?:tiktok\.com|vm\.tiktok\.com|vt\.tiktok\.com)/[^\s]+)",
    re.IGNORECASE,
)


class TikTokSource:
    name = "tiktok"
    priority = 100

    def find_url_in_text(self, text: str) -> str | None:
        m = _TIKTOK_RE.search(text or "")
        return m.group(1).rstrip(").,]") if m else None

    def download(self, url: str, *, inline: bool) -> DownloadResult:
        out_dir = Path(tempfile.mkdtemp(prefix=get_settings().temp_dir_prefix))
        normalized_url = normalize_input_url(url)
        is_tt_photo = is_tiktok_photo_url(normalized_url)

        if is_tt_photo:
            logger.warning("TikTok photo precheck: url=%s", normalized_url)
            paths, meta = download_tiktok_photo_page(normalized_url, out_dir)
            ytu = tiktok_photo_url_to_video_url(normalized_url)
            paths = _prefer_tiktok_carousel_downloads(
                paths, ytdlp_item_url=ytu, out_dir=out_dir
            )
            if paths:
                return DownloadResult.gallery(paths, meta)
            logger.warning(
                "TikTok photo HTML-fallback не дал файлов, пробуем yt-dlp и остальную логику"
            )

        ytdlp_url = (
            tiktok_photo_url_to_video_url(normalized_url)
            if is_tt_photo
            else normalized_url
        )

        # Карусель часто шарится как /video/<id> — yt-dlp даёт один image format; HTML даёт все слайды.
        if is_tiktok_page_url(ytdlp_url) and not is_tt_photo:
            try:
                preview = extract_info(ytdlp_url)
            except Exception:
                preview = None
                logger.debug("TikTok: extract_info для photo-mode не удался", exc_info=True)
            if preview:
                fmts = preview.get("formats") or []
                img_pv = collect_image_only_formats(preview)
                slideshowish = (fmts and not formats_have_video(fmts)) or len(img_pv) > 1
                if slideshowish:
                    paths, meta = download_tiktok_photo_page(normalized_url, out_dir)
                    paths = _prefer_tiktok_carousel_downloads(
                        paths, ytdlp_item_url=ytdlp_url, out_dir=out_dir
                    )
                    if paths:
                        logger.info(
                            "TikTok photo-mode (/video/): итого слайдов после добора=%s",
                            len(paths),
                        )
                        return DownloadResult.gallery(paths, meta)

        # HTML (и WAF в tiktok_http) только в download_tiktok_photo_page для карусели;
        # обычное видео — yt-dlp + при необходимости oEmbed, без лишнего GET страницы.
        def build_meta(info: dict, page_html_arg: str | None):
            meta = build_video_meta_with_tiktok_page_html(info, page_html_arg)
            if (meta.caption or "").strip():
                return meta
            otitle = tiktok_oembed_title(ytdlp_url)
            if otitle:
                aug = dict(info)
                d0 = (info.get("description") or "").strip()
                aug["description"] = d0 if d0 else otitle
                return build_video_meta(aug)
            return meta

        return download_ytdlp_core(
            ytdlp_url,
            out_dir,
            inline=inline,
            page_html=None,
            build_meta=build_meta,
        )
