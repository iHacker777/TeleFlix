from __future__ import annotations

import logging
from urllib.parse import quote

from telethon import errors
from telethon.tl import types

from app.config import Settings
from app.errors import AppError
from app.models import ChatListResponse, ChatSummary, ChatType, MediaItem, MediaLibraryResponse
from app.services.cache import CachedMediaRecord, MediaMetadataCache, ThumbnailCache
from app.services.media_inspector import InspectedVideo, inspect_video_message
from app.services.telegram_client import TelegramAuthError, TelegramSessionManager

logger = logging.getLogger(__name__)


class MediaNotFoundError(AppError):
    """Raised when a chat or message media cannot be found or is not a video."""

    def __init__(self, message: str, status_code: int = 404, code: str | None = None, params: dict | None = None) -> None:
        super().__init__(message, status_code=status_code, code=code, params=params)


class MediaLibraryService:
    """Browses Telegram dialogs, inspects video/document metadata, and lazily fetches thumbnails."""

    def __init__(
        self,
        settings: Settings,
        session_manager: TelegramSessionManager,
        metadata_cache: MediaMetadataCache,
        thumbnail_cache: ThumbnailCache,
    ) -> None:
        self.settings = settings
        self.session_manager = session_manager
        self.metadata_cache = metadata_cache
        self.thumbnail_cache = thumbnail_cache

    @staticmethod
    def _classify_dialog(dialog: object) -> ChatSummary:
        entity = getattr(dialog, "entity", None)
        dialog_id = int(getattr(dialog, "id"))
        raw_name = (getattr(dialog, "name", None) or getattr(dialog, "title", None) or "").strip()

        if isinstance(entity, types.User):
            is_self = bool(getattr(entity, "is_self", False))
            chat_type = ChatType.SAVED if is_self else ChatType.PRIVATE
            if is_self:
                title = "Saved Messages"
            else:
                full_name = " ".join(
                    part for part in (getattr(entity, "first_name", None), getattr(entity, "last_name", None)) if part
                ).strip()
                title = raw_name or full_name or getattr(entity, "username", None) or f"User {dialog_id}"
        elif isinstance(entity, types.Chat):
            chat_type = ChatType.GROUP
            title = raw_name or f"Group {dialog_id}"
        elif isinstance(entity, types.Channel):
            chat_type = ChatType.SUPERGROUP if getattr(entity, "megagroup", False) else ChatType.CHANNEL
            title = raw_name or f"Channel {dialog_id}"
        else:
            chat_type = ChatType.PRIVATE
            title = raw_name or f"Chat {dialog_id}"

        last_msg = getattr(dialog, "message", None)
        last_date = getattr(last_msg, "date", None) if last_msg else getattr(dialog, "date", None)

        return ChatSummary(
            id=dialog_id,
            title=title,
            chat_type=chat_type,
            username=getattr(entity, "username", None),
            unread_count=int(getattr(dialog, "unread_count", 0) or 0),
            is_creator=bool(getattr(entity, "creator", False)),
            is_verified=bool(getattr(entity, "verified", False)),
            participants_count=getattr(entity, "participants_count", None),
            last_message_date=last_date,
        )

    @staticmethod
    def _entity_display_name(entity: object, chat_id: int) -> str:
        if isinstance(entity, types.User):
            if getattr(entity, "is_self", False):
                return "Saved Messages"
            full_name = " ".join(
                part for part in (getattr(entity, "first_name", None), getattr(entity, "last_name", None)) if part
            ).strip()
            return full_name or getattr(entity, "username", None) or f"User {chat_id}"
        return getattr(entity, "title", None) or getattr(entity, "username", None) or f"Chat {chat_id}"

    def _build_stream_urls(self, chat_id: int, message_id: int, file_name: str) -> tuple[str, str]:
        safe_name = quote(file_name, safe="._-")
        token_suffix = f"?token={quote(self.settings.stream_token)}" if self.settings.stream_token else ""
        api_url = f"/api/stream/{chat_id}/{message_id}{token_suffix}"
        external_url = f"/stream/{chat_id}/{message_id}/{safe_name}{token_suffix}"
        return api_url, external_url

    def _to_media_item(
        self,
        chat_id: int,
        chat_name: str,
        message: object,
        video: InspectedVideo,
    ) -> MediaItem:
        stream_url, external_stream_url = self._build_stream_urls(chat_id, video.message_id, video.file_name)
        thumb_url = (
            f"/api/chats/{chat_id}/messages/{video.message_id}/thumbnail"
            if video.has_thumbnail
            else None
        )
        caption = getattr(message, "message", None) or getattr(message, "text", None) or None
        if isinstance(caption, str):
            caption = caption.strip() or None

        return MediaItem(
            message_id=video.message_id,
            chat_id=chat_id,
            chat_name=chat_name,
            file_name=video.file_name,
            file_size=video.file_size,
            mime_type=video.mime_type,
            resolved_mime_type=video.resolved_mime_type,
            upload_date=getattr(message, "date"),
            duration_seconds=video.duration_seconds,
            width=video.width,
            height=video.height,
            caption=caption,
            has_thumbnail=video.has_thumbnail,
            thumbnail_url=thumb_url,
            streamable=True,
            browser_playable=video.browser_playable,
            streaming_note=video.streaming_note,
            stream_url=stream_url,
            external_stream_url=external_stream_url,
            is_document=video.is_document,
        )

    async def list_chats(
        self,
        limit: int = 50,
        offset: int = 0,
        search: str | None = None,
        chat_types: set[ChatType] | None = None,
    ) -> ChatListResponse:
        """List accessible Telegram chats, groups, channels, and Saved Messages."""
        client = await self.session_manager.get_authorized_client()
        query = (search or "").strip().lower()

        matched: list[ChatSummary] = []
        try:
            async for dialog in client.iter_dialogs():
                summary = self._classify_dialog(dialog)
                if chat_types is not None and summary.chat_type not in chat_types:
                    continue
                if query:
                    haystack = f"{summary.title} {summary.username or ''} {summary.id}".lower()
                    if query not in haystack:
                        continue
                matched.append(summary)
        except errors.FloodWaitError as exc:
            raise TelegramAuthError(
                f"Telegram rate limit hit while listing chats. Retry in {exc.seconds}s.",
                status_code=429,
            ) from exc

        total = len(matched)
        page = matched[offset : offset + limit]
        return ChatListResponse(
            items=page,
            total=total,
            limit=limit,
            offset=offset,
            has_more=(offset + len(page)) < total,
        )

    async def get_chat_media(
        self,
        chat_id: int,
        limit: int = 24,
        offset_id: int = 0,
        search: str | None = None,
    ) -> MediaLibraryResponse:
        """Retrieve a paginated list of video/document messages from a chat without downloading files."""
        client = await self.session_manager.get_authorized_client()
        try:
            entity = await client.get_entity(chat_id)
        except (ValueError, errors.PeerIdInvalidError, errors.ChannelPrivateError) as exc:
            raise MediaNotFoundError(f"Chat {chat_id} could not be accessed: {exc}", status_code=404) from exc

        chat_name = self._entity_display_name(entity, chat_id)
        query = (search or "").strip().lower()

        items: list[MediaItem] = []
        scanned = 0
        last_seen_id: int | None = None
        # Bound message scanning per page so text-heavy chats stay responsive
        max_scan = min(max(limit * 10, 200), 500)
        reached_end = True

        iter_kwargs: dict[str, object] = {"limit": max_scan}
        if offset_id > 0:
            iter_kwargs["offset_id"] = offset_id

        try:
            async for message in client.iter_messages(entity, **iter_kwargs):
                scanned += 1
                last_seen_id = int(message.id)

                inspected = inspect_video_message(message)
                if inspected is None:
                    continue

                if query:
                    caption = (getattr(message, "message", None) or "").lower()
                    if query not in inspected.file_name.lower() and query not in caption:
                        continue

                self.metadata_cache.set(chat_id, inspected.message_id, chat_name, message, inspected)
                items.append(self._to_media_item(chat_id, chat_name, message, inspected))

                if len(items) >= limit:
                    reached_end = False
                    break
            else:
                # Exhausted iter_messages; if we hit max_scan exactly, older messages likely remain
                if scanned >= max_scan:
                    reached_end = False
        except errors.ChannelPrivateError as exc:
            raise MediaNotFoundError("You do not have permission to access this private channel.", status_code=403) from exc
        except errors.FloodWaitError as exc:
            raise TelegramAuthError(
                f"Telegram rate limit hit while loading media. Retry in {exc.seconds}s.",
                status_code=429,
            ) from exc

        next_offset_id = last_seen_id if (not reached_end and last_seen_id is not None) else None
        return MediaLibraryResponse(
            chat_id=chat_id,
            chat_name=chat_name,
            items=items,
            limit=limit,
            offset_id=offset_id,
            next_offset_id=next_offset_id,
            has_more=next_offset_id is not None,
            scanned_messages=scanned,
        )

    async def get_media_record(
        self,
        chat_id: int,
        message_id: int,
        *,
        force_refresh: bool = False,
    ) -> CachedMediaRecord:
        """Fetch and cache a single video message's metadata (without downloading its payload)."""
        if not force_refresh:
            cached = self.metadata_cache.get(chat_id, message_id)
            if cached is not None:
                return cached

        client = await self.session_manager.get_authorized_client()
        try:
            entity = await client.get_entity(chat_id)
            message = await client.get_messages(entity, ids=message_id)
        except (ValueError, errors.PeerIdInvalidError, errors.ChannelPrivateError) as exc:
            raise MediaNotFoundError(f"Unable to access chat {chat_id}: {exc}", status_code=404) from exc
        except errors.FloodWaitError as exc:
            raise TelegramAuthError(
                f"Telegram rate limit hit. Retry in {exc.seconds}s.",
                status_code=429,
            ) from exc

        if message is None:
            raise MediaNotFoundError(f"Message {message_id} not found in chat {chat_id}.", status_code=404)

        inspected = inspect_video_message(message)
        if inspected is None:
            raise MediaNotFoundError(
                f"Message {message_id} in chat {chat_id} does not contain a streamable video.",
                status_code=415,
            )

        chat_name = self._entity_display_name(entity, chat_id)
        return self.metadata_cache.set(chat_id, message_id, chat_name, message, inspected)

    @staticmethod
    def _select_photo_thumb(message: object) -> object | None:
        media = getattr(message, "media", None)
        document = getattr(media, "document", None)
        thumbs = getattr(document, "thumbs", None) or []
        photo_sizes = [
            t for t in thumbs if isinstance(t, (types.PhotoSize, types.PhotoCachedSize))
        ]
        if photo_sizes:
            return max(photo_sizes, key=lambda t: getattr(t, "w", 0) * getattr(t, "h", 0))
        # Fall back to any non-video thumb (e.g., PhotoStrippedSize)
        for t in thumbs:
            if not isinstance(t, types.VideoSize):
                return t
        return None

    async def get_thumbnail(self, chat_id: int, message_id: int) -> tuple[bytes, str]:
        """Lazily download and cache the message thumbnail image."""
        cached = self.thumbnail_cache.get(chat_id, message_id)
        if cached is not None:
            return cached

        record = await self.get_media_record(chat_id, message_id)
        if not record.video.has_thumbnail:
            raise MediaNotFoundError("Thumbnail not available for this media item.", status_code=404)

        client = await self.session_manager.get_authorized_client()
        thumb = self._select_photo_thumb(record.message)
        if thumb is None:
            raise MediaNotFoundError("Image thumbnail not available for this media item.", status_code=404)

        try:
            data = await client.download_media(record.message, file=bytes, thumb=thumb)
        except (errors.FileReferenceExpiredError, errors.FilerefUpgradeNeededError):
            record = await self.get_media_record(chat_id, message_id, force_refresh=True)
            thumb = self._select_photo_thumb(record.message)
            if thumb is None:
                raise MediaNotFoundError("Thumbnail not available.", status_code=404)
            data = await client.download_media(record.message, file=bytes, thumb=thumb)
        except errors.FloodWaitError as exc:
            raise TelegramAuthError(
                f"Telegram rate limit hit while fetching thumbnail. Retry in {exc.seconds}s.",
                status_code=429,
            ) from exc

        if not isinstance(data, (bytes, bytearray)) or len(data) == 0:
            raise MediaNotFoundError("Failed to download thumbnail.", status_code=404)

        raw = bytes(data)
        self.thumbnail_cache.set(chat_id, message_id, raw, "image/jpeg")
        return raw, "image/jpeg"
