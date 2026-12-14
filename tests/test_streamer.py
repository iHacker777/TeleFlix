from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from telethon import errors

from app.config import Settings
from app.services.cache import CachedMediaRecord
from app.services.media_inspector import InspectedVideo
from app.services.streamer import TelegramVideoStreamer, parse_range_header


class FakeDownloadIterator:
    def __init__(self, payload: bytes, offset: int, request_size: int, fail_after_chunks: int | None = None, use_memoryview: bool = False):
        self.payload = payload
        self.pos = offset
        self.request_size = request_size
        self.fail_after_chunks = fail_after_chunks
        self.use_memoryview = use_memoryview
        self.chunks_yielded = 0
        self.closed = False

    def __aiter__(self):
        return self

    async def __anext__(self) -> bytes | memoryview:
        if self.fail_after_chunks is not None and self.chunks_yielded >= self.fail_after_chunks:
            raise errors.FileReferenceExpiredError(request=None)
        if self.pos >= len(self.payload):
            raise StopAsyncIteration
        chunk = self.payload[self.pos : self.pos + self.request_size]
        self.pos += len(chunk)
        self.chunks_yielded += 1
        return memoryview(chunk) if self.use_memoryview else chunk

    async def close(self) -> None:
        self.closed = True


class FakeTelethonClient:
    def __init__(self, payload: bytes, *, expire_once: bool = False, use_memoryview: bool = False) -> None:
        self.payload = payload
        self.expire_once = expire_once
        self.use_memoryview = use_memoryview
        self.calls: list[dict] = []
        self.iterators: list[FakeDownloadIterator] = []

    def iter_download(self, media, *, offset=0, request_size=512 * 1024, chunk_size=None, file_size=None):
        assert offset % request_size == 0
        assert request_size % 4096 == 0
        self.calls.append({"offset": offset, "request_size": request_size, "file_size": file_size})
        fail_after = 1 if (self.expire_once and len(self.calls) == 1) else None
        it = FakeDownloadIterator(
            self.payload,
            offset=offset,
            request_size=request_size,
            fail_after_chunks=fail_after,
            use_memoryview=self.use_memoryview,
        )
        self.iterators.append(it)
        return it


class FakeSessionManager:
    def __init__(self, client: FakeTelethonClient) -> None:
        self._client = client

    async def get_authorized_client(self) -> FakeTelethonClient:
        return self._client


class FakeMediaLibrary:
    def __init__(self, client: FakeTelethonClient, payload_len: int) -> None:
        self.session_manager = FakeSessionManager(client)
        self.refresh_count = 0
        self.payload_len = payload_len

    async def get_media_record(self, chat_id: int, message_id: int, *, force_refresh: bool = False):
        if force_refresh:
            self.refresh_count += 1
        return CachedMediaRecord(
            chat_id=chat_id,
            chat_name="Test Chat",
            message=SimpleNamespace(id=message_id, media=object(), date=datetime.now(timezone.utc)),
            video=InspectedVideo(
                message_id=message_id,
                file_name="sample.mp4",
                file_size=self.payload_len,
                mime_type="video/mp4",
                resolved_mime_type="video/mp4",
                duration_seconds=10.0,
                width=1280,
                height=720,
                has_thumbnail=False,
                is_document=False,
                browser_playable=True,
                streaming_note=None,
            ),
            expires_at=9999999999.0,
        )


@pytest.mark.asyncio
async def test_stream_unaligned_range_returns_exact_bytes_and_closes_iterator() -> None:
    payload = bytes((i % 251 for i in range(120_000)))
    client = FakeTelethonClient(payload, use_memoryview=True)
    library = FakeMediaLibrary(client, len(payload))
    streamer = TelegramVideoStreamer(Settings(stream_chunk_size=65536), library)  # type: ignore[arg-type]

    byte_range = parse_range_header("bytes=20000-89999", len(payload))
    collected = bytearray()
    async for chunk in streamer.stream_range(1, 2, byte_range):
        assert isinstance(chunk, bytes)
        collected.extend(chunk)

    assert bytes(collected) == payload[20000:90000]
    assert len(client.iterators) == 1
    assert client.iterators[0].closed is True


@pytest.mark.asyncio
async def test_stream_recovers_from_file_reference_expired_mid_stream() -> None:
    payload = bytes((i % 239 for i in range(150_000)))
    client = FakeTelethonClient(payload, expire_once=True)
    library = FakeMediaLibrary(client, len(payload))
    streamer = TelegramVideoStreamer(Settings(stream_chunk_size=65536), library)  # type: ignore[arg-type]

    byte_range = parse_range_header("bytes=5000-140000", len(payload))
    collected = bytearray()
    async for chunk in streamer.stream_range(1, 9, byte_range):
        collected.extend(chunk)

    assert bytes(collected) == payload[5000:140001]
    assert library.refresh_count == 1
    assert all(it.closed for it in client.iterators)


@pytest.mark.asyncio
async def test_stream_early_close_cleans_up_iterator() -> None:
    payload = bytes(range(256)) * 1000
    client = FakeTelethonClient(payload)
    library = FakeMediaLibrary(client, len(payload))
    streamer = TelegramVideoStreamer(Settings(stream_chunk_size=65536), library)  # type: ignore[arg-type]

    byte_range = parse_range_header("bytes=0-", len(payload))
    gen = streamer.stream_range(1, 1, byte_range)
    first = await gen.__anext__()
    assert len(first) > 0
    await gen.aclose()
    assert client.iterators[0].closed is True


@pytest.mark.asyncio
async def test_stream_header_tail_cache_avoids_duplicate_telegram_reads() -> None:
    payload = bytes((i % 251 for i in range(120_000)))
    client = FakeTelethonClient(payload)
    library = FakeMediaLibrary(client, len(payload))
    streamer = TelegramVideoStreamer(Settings(stream_chunk_size=65536), library)  # type: ignore[arg-type]

    probe_range = parse_range_header("bytes=0-32767", len(payload))
    first_pass = bytearray()
    async for chunk in streamer.stream_range(1, 5, probe_range):
        first_pass.extend(chunk)
    assert bytes(first_pass) == payload[:32768]
    assert len(client.calls) == 1

    # Second read inside cached header window must not hit Telethon again
    second_pass = bytearray()
    async for chunk in streamer.stream_range(1, 5, parse_range_header("bytes=100-16383", len(payload))):
        second_pass.extend(chunk)
    assert bytes(second_pass) == payload[100:16384]
    assert len(client.calls) == 1
