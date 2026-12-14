from __future__ import annotations

import asyncio
import logging
import re
from collections import OrderedDict
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

from telethon import errors

from app.config import Settings
from app.services.media_library import MediaLibraryService

logger = logging.getLogger(__name__)

MIN_TELEGRAM_CHUNK = 4096
MAX_TELEGRAM_CHUNK = 512 * 1024  # 512 KiB
CACHE_BLOCK_SIZE = 16 * 1024  # 16 KiB aligned block size (divides all choose_request_size values)
HEADER_TAIL_WINDOW = 2 * 1024 * 1024  # Cache first & last 2 MiB per file for instant probes/seeks
MAX_EDGE_CACHE_BLOCKS = 4096  # ~64 MiB max LRU cache across files
READAHEAD_CHUNKS = 6  # Prefetch up to ~3 MiB ahead of consumer
_RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")


class RangeNotSatisfiableError(Exception):
    """Raised when an HTTP Range header cannot be satisfied for the given file size."""

    def __init__(self, total_size: int, message: str = "Requested range is not satisfiable") -> None:
        super().__init__(message)
        self.total_size = total_size
        self.message = message


@dataclass(frozen=True, slots=True)
class ByteRange:
    """Resolved inclusive byte range [start, end] for a media file of total_size."""

    start: int
    end: int
    total_size: int
    is_partial: bool

    @property
    def content_length(self) -> int:
        return self.end - self.start + 1

    @property
    def content_range_header(self) -> str:
        return f"bytes {self.start}-{self.end}/{self.total_size}"


def parse_range_header(range_header: str | None, total_size: int) -> ByteRange:
    """Parse an HTTP Range header into a validated inclusive ByteRange.

    Returns a full-file ByteRange (`is_partial=False`) when `range_header` is absent
    or syntactically non-byte-range, and raises `RangeNotSatisfiableError` when
    the requested byte positions are invalid for `total_size`.
    """
    if total_size <= 0:
        raise RangeNotSatisfiableError(max(total_size, 0), "Cannot stream empty media.")

    if not range_header:
        return ByteRange(start=0, end=total_size - 1, total_size=total_size, is_partial=False)

    raw = range_header.strip()
    # Handle single range; if multi-range is sent, take the first spec if valid
    if "," in raw and raw.lower().startswith("bytes="):
        first_spec = raw[6:].split(",", 1)[0].strip()
        raw = f"bytes={first_spec}"

    match = _RANGE_RE.match(raw.lower())
    if not match:
        return ByteRange(start=0, end=total_size - 1, total_size=total_size, is_partial=False)

    start_str, end_str = match.groups()
    if not start_str and not end_str:
        raise RangeNotSatisfiableError(total_size, "Empty byte range specification.")

    if not start_str:
        # Suffix-byte-range: bytes=-N (last N bytes)
        suffix_length = int(end_str)
        if suffix_length <= 0:
            raise RangeNotSatisfiableError(total_size, "Suffix byte range must be positive.")
        start = max(0, total_size - suffix_length)
        end = total_size - 1
    else:
        start = int(start_str)
        if start >= total_size:
            raise RangeNotSatisfiableError(total_size, "Range start exceeds file size.")
        end = int(end_str) if end_str else total_size - 1
        if end < start:
            raise RangeNotSatisfiableError(total_size, "Range end is less than range start.")
        end = min(end, total_size - 1)

    return ByteRange(start=start, end=end, total_size=total_size, is_partial=True)


def choose_request_size(content_length: int, configured_max: int = MAX_TELEGRAM_CHUNK) -> int:
    """Select an MTProto-aligned request chunk size (power-of-two multiple of 4096).

    Small probe requests (e.g., browser `bytes=0-1` or MP4 moov-atom tail checks)
    use smaller chunks to minimize latency and wasted bandwidth.
    """
    capped_max = max(MIN_TELEGRAM_CHUNK, min(configured_max, MAX_TELEGRAM_CHUNK))
    capped_max -= capped_max % MIN_TELEGRAM_CHUNK

    if content_length <= 16 * 1024:
        return 16 * 1024
    if content_length <= 64 * 1024:
        return min(64 * 1024, capped_max)
    if content_length <= 256 * 1024:
        return min(256 * 1024, capped_max)
    return capped_max


def build_content_disposition(file_name: str) -> str:
    """Build an RFC 6266 / RFC 5987 inline Content-Disposition header."""
    ascii_fallback = "".join(
        ch if 32 <= ord(ch) < 127 and ch not in {'"', "\\", ";"} else "_"
        for ch in file_name
    ).strip() or "video.mp4"
    encoded = quote(file_name, safe="")
    return f"inline; filename=\"{ascii_fallback}\"; filename*=UTF-8''{encoded}"


class TelegramVideoStreamer:
    """Streams Telegram video/document bytes via Telethon `iter_download` with HTTP Range support."""

    def __init__(self, settings: Settings, media_library: MediaLibraryService) -> None:
        self.settings = settings
        self.media_library = media_library
        self._edge_cache: OrderedDict[tuple[int, int, int, int], bytes] = OrderedDict()

    @staticmethod
    def _is_edge_block(block_start: int, total_size: int) -> bool:
        if block_start < HEADER_TAIL_WINDOW:
            return True
        tail_start = max(0, total_size - HEADER_TAIL_WINDOW)
        return (block_start + CACHE_BLOCK_SIZE) > tail_start

    def _get_cached_slice(
        self,
        chat_id: int,
        message_id: int,
        total_size: int,
        offset: int,
        remaining: int,
    ) -> bytes | None:
        block_idx = offset // CACHE_BLOCK_SIZE
        key = (chat_id, message_id, total_size, block_idx)
        block = self._edge_cache.get(key)
        if block is None:
            return None
        self._edge_cache.move_to_end(key)
        in_block_off = offset - (block_idx * CACHE_BLOCK_SIZE)
        if in_block_off >= len(block):
            return None
        return block[in_block_off : in_block_off + remaining]

    def _cache_chunk_blocks(
        self,
        chat_id: int,
        message_id: int,
        total_size: int,
        chunk_start: int,
        raw_bytes: bytes,
    ) -> None:
        pos = chunk_start
        offset_in_chunk = 0
        rem = pos % CACHE_BLOCK_SIZE
        if rem != 0:
            step = CACHE_BLOCK_SIZE - rem
            pos += step
            offset_in_chunk += step

        while offset_in_chunk < len(raw_bytes):
            block_end = min(len(raw_bytes), offset_in_chunk + CACHE_BLOCK_SIZE)
            block_len = block_end - offset_in_chunk
            is_full = block_len == CACHE_BLOCK_SIZE
            is_eof = (pos + block_len) == total_size
            if (is_full or is_eof) and self._is_edge_block(pos, total_size):
                key = (chat_id, message_id, total_size, pos // CACHE_BLOCK_SIZE)
                self._edge_cache[key] = raw_bytes[offset_in_chunk:block_end]
                self._edge_cache.move_to_end(key)
                while len(self._edge_cache) > MAX_EDGE_CACHE_BLOCKS:
                    self._edge_cache.popitem(last=False)
            pos += CACHE_BLOCK_SIZE
            offset_in_chunk += CACHE_BLOCK_SIZE

    @staticmethod
    def build_headers(
        chat_id: int,
        message_id: int,
        file_name: str,
        mime_type: str,
        byte_range: ByteRange,
    ) -> dict[str, str]:
        headers = {
            "Accept-Ranges": "bytes",
            "Content-Type": mime_type,
            "Content-Length": str(byte_range.content_length),
            "Content-Disposition": build_content_disposition(file_name),
            "ETag": f'W/"{chat_id}-{message_id}-{byte_range.total_size}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, max-age=300",
        }
        if byte_range.is_partial:
            headers["Content-Range"] = byte_range.content_range_header
        return headers

    async def stream_range(
        self,
        chat_id: int,
        message_id: int,
        byte_range: ByteRange,
        initial_message: Any | None = None,
    ) -> AsyncIterator[bytes]:
        """Yield exact byte range `[byte_range.start, byte_range.end]` from Telegram via `iter_download`.

        Aligns Telethon's `offset` to `request_size` (a multiple of 4096) so MTProto
        `upload.getFile` succeeds for arbitrary byte offsets without re-fetching inside Telethon.
        Automatically refreshes expired `file_reference` mid-stream if needed.
        """
        record_message = initial_message
        if record_message is None:
            record = await self.media_library.get_media_record(chat_id, message_id)
            record_message = record.message

        total_size = byte_range.total_size
        remaining = byte_range.content_length
        current_byte = byte_range.start
        max_refreshes = 3
        refreshes = 0

        while remaining > 0:
            # Serve cached header/tail blocks instantly without hitting Telegram again
            while remaining > 0:
                cached = self._get_cached_slice(chat_id, message_id, total_size, current_byte, remaining)
                if not cached:
                    break
                yield cached
                take = len(cached)
                remaining -= take
                current_byte += take
            if remaining <= 0:
                break

            client = await self.media_library.session_manager.get_authorized_client()
            media = getattr(record_message, "media", None) or record_message

            request_size = choose_request_size(remaining, self.settings.stream_chunk_size)
            aligned_offset = (current_byte // request_size) * request_size
            skip_bytes = current_byte - aligned_offset

            download_iter = client.iter_download(
                media,
                offset=aligned_offset,
                request_size=request_size,
                chunk_size=request_size,
                file_size=total_size,
            )

            queue: asyncio.Queue[bytes | BaseException | None] = asyncio.Queue(
                maxsize=READAHEAD_CHUNKS
            )

            async def _produce() -> None:
                iter_pos = aligned_offset
                try:
                    async for raw_chunk in download_iter:
                        if not raw_chunk:
                            continue
                        raw_bytes = bytes(raw_chunk)
                        self._cache_chunk_blocks(chat_id, message_id, total_size, iter_pos, raw_bytes)
                        iter_pos += len(raw_bytes)
                        await queue.put(raw_bytes)
                    await queue.put(None)
                except asyncio.CancelledError:
                    raise
                except BaseException as exc:
                    await queue.put(exc)
                finally:
                    close_fn = getattr(download_iter, "close", None)
                    if callable(close_fn):
                        try:
                            await close_fn()
                        except Exception:
                            pass

            producer_task = asyncio.create_task(_produce())

            try:
                while True:
                    item = await queue.get()
                    if item is None:
                        # Iterator ended normally; stop even if Telegram returned fewer bytes
                        remaining = 0
                        break
                    if isinstance(item, BaseException):
                        raise item

                    raw_bytes = item
                    chunk_len = len(raw_bytes)
                    if skip_bytes >= chunk_len:
                        skip_bytes -= chunk_len
                        continue

                    slice_start = skip_bytes
                    skip_bytes = 0

                    available = chunk_len - slice_start
                    take = min(available, remaining)
                    slice_end = slice_start + take

                    yield raw_bytes[slice_start:slice_end]

                    remaining -= take
                    current_byte += take
                    if remaining <= 0:
                        break
            except (errors.FileReferenceExpiredError, errors.FilerefUpgradeNeededError):
                refreshes += 1
                if refreshes > max_refreshes:
                    logger.error(
                        "Exceeded max file_reference refreshes for chat_id=%s msg_id=%s",
                        chat_id,
                        message_id,
                    )
                    raise
                logger.info(
                    "Refreshing expired file_reference for chat_id=%s msg_id=%s at byte=%s",
                    chat_id,
                    message_id,
                    current_byte,
                )
                refreshed = await self.media_library.get_media_record(
                    chat_id, message_id, force_refresh=True
                )
                record_message = refreshed.message
            except errors.FloodWaitError as exc:
                if exc.seconds <= 10:
                    logger.warning("FloodWait %ss during stream; sleeping briefly", exc.seconds)
                    await asyncio.sleep(exc.seconds)
                    continue
                logger.error("FloodWait %ss too long during stream; aborting", exc.seconds)
                raise
            except asyncio.CancelledError:
                logger.debug("Client disconnected stream chat_id=%s msg_id=%s", chat_id, message_id)
                raise
            finally:
                if not producer_task.done():
                    producer_task.cancel()
                await asyncio.gather(producer_task, return_exceptions=True)
