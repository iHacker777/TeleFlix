from __future__ import annotations

import asyncio
import logging
import shutil
from pathlib import Path

from app.config import Settings

logger = logging.getLogger(__name__)


def find_ffmpeg() -> str | None:
    """Locate ffmpeg binary on PATH or common Homebrew locations."""
    found = shutil.which("ffmpeg")
    if found:
        return found
    for candidate in (
        "/opt/homebrew/bin/ffmpeg",
        "/opt/homebrew/opt/ffmpeg/bin/ffmpeg",
        "/usr/local/bin/ffmpeg",
        "/usr/bin/ffmpeg",
    ):
        if Path(candidate).exists():
            return candidate
    return None


def find_ffprobe() -> str | None:
    """Locate ffprobe binary on PATH or common Homebrew locations."""
    found = shutil.which("ffprobe")
    if found:
        return found
    for candidate in (
        "/opt/homebrew/bin/ffprobe",
        "/opt/homebrew/opt/ffmpeg/bin/ffprobe",
        "/usr/local/bin/ffprobe",
        "/usr/bin/ffprobe",
    ):
        if Path(candidate).exists():
            return candidate
    return None


class PreviewExtractor:
    """Manages disk-cached preview thumbnails and optional ffmpeg frame extraction."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._semaphore = asyncio.Semaphore(2)
        self._failed_keys: set[tuple[int, int]] = set()

    @property
    def ffmpeg_available(self) -> bool:
        return find_ffmpeg() is not None

    def _cache_path(self, chat_id: int, message_id: int) -> Path:
        return self.settings.thumbs_cache_dir / f"{chat_id}_{message_id}.jpg"

    def get_cached_preview(self, chat_id: int, message_id: int) -> bytes | None:
        path = self._cache_path(chat_id, message_id)
        if path.exists() and path.is_file():
            try:
                data = path.read_bytes()
                if data:
                    return data
            except OSError:
                return None
        return None

    def save_cached_preview(self, chat_id: int, message_id: int, data: bytes) -> None:
        if not data:
            return
        self.settings.ensure_directories()
        path = self._cache_path(chat_id, message_id)
        try:
            path.write_bytes(data)
        except OSError as exc:
            logger.debug("Failed to write preview cache %s: %s", path, exc)

    async def extract_frame_from_stream(
        self,
        chat_id: int,
        message_id: int,
        stream_url: str,
        duration_seconds: float | None = None,
    ) -> bytes | None:
        """Use ffmpeg to grab a single JPEG frame over HTTP Range streaming without downloading the file."""
        key = (chat_id, message_id)
        if key in self._failed_keys:
            return None

        ffmpeg_bin = find_ffmpeg()
        if not ffmpeg_bin:
            return None

        seek_candidates = [
            min(90, max(5, int(duration_seconds * 0.1))) if duration_seconds and duration_seconds > 10 else 12,
            1,
        ]

        async with self._semaphore:
            # Re-check cache in case a concurrent request just finished it
            cached = self.get_cached_preview(chat_id, message_id)
            if cached:
                return cached

            for seek_sec in seek_candidates:
                data = await self._run_ffmpeg(ffmpeg_bin, stream_url, seek_sec)
                if data:
                    self.save_cached_preview(chat_id, message_id, data)
                    return data

        self._failed_keys.add(key)
        return None

    @staticmethod
    async def _run_ffmpeg(ffmpeg_bin: str, stream_url: str, seek_seconds: int) -> bytes | None:
        cmd = [
            ffmpeg_bin,
            "-hide_banner",
            "-loglevel",
            "error",
            "-ss",
            str(seek_seconds),
            "-i",
            stream_url,
            "-frames:v",
            "1",
            "-vf",
            "scale=640:-2",
            "-q:v",
            "4",
            "-f",
            "image2pipe",
            "-vcodec",
            "mjpeg",
            "pipe:1",
        ]
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=15.0)
            if proc.returncode == 0 and stdout and stdout.startswith(b"\xff\xd8"):
                return stdout
            if stderr:
                logger.debug("ffmpeg preview stderr: %s", stderr.decode(errors="ignore").strip())
        except asyncio.TimeoutError:
            logger.debug("ffmpeg preview timed out for %s", stream_url)
            try:
                proc.kill()
            except Exception:
                pass
        except Exception as exc:
            logger.debug("ffmpeg preview failed: %s", exc)
        return None
