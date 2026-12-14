from __future__ import annotations

import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any

from app.services.media_inspector import InspectedVideo


@dataclass(slots=True)
class CachedMediaRecord:
    """Cached Telegram Message and inspected video metadata for fast range seeks."""

    chat_id: int
    chat_name: str
    message: Any
    video: InspectedVideo
    expires_at: float


class MediaMetadataCache:
    """Thread/asyncio-safe in-memory LRU+TTL cache for (chat_id, message_id) metadata."""

    def __init__(self, max_items: int = 1000, ttl_seconds: int = 300) -> None:
        self.max_items = max(1, max_items)
        self.ttl_seconds = max(1, ttl_seconds)
        self._store: OrderedDict[tuple[int, int], CachedMediaRecord] = OrderedDict()

    def get(self, chat_id: int, message_id: int) -> CachedMediaRecord | None:
        key = (chat_id, message_id)
        record = self._store.get(key)
        if record is None:
            return None
        if time.monotonic() >= record.expires_at:
            self._store.pop(key, None)
            return None
        self._store.move_to_end(key)
        return record

    def set(
        self,
        chat_id: int,
        message_id: int,
        chat_name: str,
        message: Any,
        video: InspectedVideo,
    ) -> CachedMediaRecord:
        key = (chat_id, message_id)
        record = CachedMediaRecord(
            chat_id=chat_id,
            chat_name=chat_name,
            message=message,
            video=video,
            expires_at=time.monotonic() + self.ttl_seconds,
        )
        self._store[key] = record
        self._store.move_to_end(key)
        while len(self._store) > self.max_items:
            self._store.popitem(last=False)
        return record

    def invalidate(self, chat_id: int, message_id: int) -> None:
        self._store.pop((chat_id, message_id), None)

    def clear(self) -> None:
        self._store.clear()


class ThumbnailCache:
    """Bounded in-memory LRU cache for thumbnail bytes."""

    def __init__(self, max_items: int = 500) -> None:
        self.max_items = max(1, max_items)
        self._store: OrderedDict[tuple[int, int], tuple[bytes, str]] = OrderedDict()

    def get(self, chat_id: int, message_id: int) -> tuple[bytes, str] | None:
        key = (chat_id, message_id)
        item = self._store.get(key)
        if item is None:
            return None
        self._store.move_to_end(key)
        return item

    def set(self, chat_id: int, message_id: int, data: bytes, media_type: str = "image/jpeg") -> None:
        key = (chat_id, message_id)
        self._store[key] = (data, media_type)
        self._store.move_to_end(key)
        while len(self._store) > self.max_items:
            self._store.popitem(last=False)

    def clear(self) -> None:
        self._store.clear()
