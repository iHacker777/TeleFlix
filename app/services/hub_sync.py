from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote, urlencode

from telethon import errors, events
from telethon.tl import types

from app.config import Settings
from app.models import (
    ChatType,
    HubLibraryResponse,
    HubMediaItem,
    HubRow,
    HubSource,
    HubStateResponse,
    HubSyncResponse,
)
from app.services.cache import MediaMetadataCache
from app.services.hub_store import HubStore
from app.services.library_groups import Collection, in_collection, top_rated
from app.services.media_inspector import inspect_video_message
from app.services.media_library import MediaNotFoundError
from app.services.omdb import IMDB_ID_RE, OmdbClient, OmdbError, OmdbKeyError
from app.services.preview_extractor import PreviewExtractor
from app.services.telegram_client import TelegramAuthError, TelegramSessionManager
from app.services.title_parser import PARSER_VERSION, parse_media_title
from app.services.tmdb import TmdbClient, TmdbUnavailableError

logger = logging.getLogger(__name__)

# How often saved IMDb and Rotten Tomatoes ratings are looked up again. New releases change
# quickly; older titles barely move. A free OMDb key allows 1,000 lookups a day.
_RATINGS_REFRESH_RECENT = timedelta(days=3)  # released this year or last year
_RATINGS_REFRESH_UNKNOWN_YEAR = timedelta(days=14)
_RATINGS_REFRESH_OLDER = timedelta(days=30)
_RATINGS_RETRY_NOT_FOUND = timedelta(days=7)  # OMDb had no ratings yet
_RATINGS_PAUSE_AFTER_LIMIT = timedelta(hours=1)  # OMDb's daily limit was reached
_RATINGS_PAUSE_AFTER_BAD_KEY = timedelta(minutes=10)  # e.g. a new key whose email link isn't clicked yet
_RATINGS_BATCH_TITLES = 40
# TMDB couldn't be reached or was busy: wait this long (or as long as it asks) before trying again.
_TMDB_PAUSE_AFTER_FAILURE = timedelta(seconds=30)
_TMDB_LONGEST_PAUSE = timedelta(minutes=10)
_PARSER_VERSION_KEY = "title_parser_version"


def _ratings_due(row: dict[str, Any], now: datetime) -> bool:
    """True when a matched title has no saved ratings yet or they're old enough to look up again."""
    checked_raw = row.get("ratings_checked_at")
    if not checked_raw:
        return True
    try:
        checked = datetime.fromisoformat(str(checked_raw))
    except ValueError:
        return True
    if checked.tzinfo is None:
        checked = checked.replace(tzinfo=timezone.utc)
    age = now - checked
    if row.get("imdb_rating") is None and row.get("rt_score") is None:
        return age >= _RATINGS_RETRY_NOT_FOUND
    year = row.get("release_year")
    if not year:
        return age >= _RATINGS_REFRESH_UNKNOWN_YEAR
    if int(year) >= now.year - 1:
        return age >= _RATINGS_REFRESH_RECENT
    return age >= _RATINGS_REFRESH_OLDER


class HubSyncService:
    """Synchronizes selected Telegram channels/chats into the local SQLite TeleFlix catalog."""

    def __init__(
        self,
        settings: Settings,
        session_manager: TelegramSessionManager,
        hub_store: HubStore,
        metadata_cache: MediaMetadataCache,
        preview_extractor: PreviewExtractor | None = None,
        tmdb_client: TmdbClient | None = None,
        omdb_client: OmdbClient | None = None,
    ) -> None:
        self.settings = settings
        self.session_manager = session_manager
        self.hub_store = hub_store
        self.metadata_cache = metadata_cache
        self.preview_extractor = preview_extractor or PreviewExtractor(settings)
        self.tmdb_client = tmdb_client or TmdbClient()
        self.omdb_client = omdb_client or OmdbClient()
        self._sync_lock = asyncio.Lock()
        self._syncing = False
        self._listener_client_id: int | None = None
        self._recent_photo_by_chat: dict[int, tuple[int, Any, int | None]] = {}
        self._ratings_lock = asyncio.Lock()
        self._ratings_task: asyncio.Task[None] | None = None
        self._ratings_status: str | None = None
        self._ratings_paused_until: datetime | None = None
        self._tmdb_paused_until: datetime | None = None
        self._titles_current = False

    def get_effective_tmdb_key(self) -> str | None:
        return self.settings.tmdb_api_key or self.hub_store.get_config("tmdb_api_key")

    def get_effective_omdb_key(self) -> str | None:
        return self.settings.omdb_api_key or self.hub_store.get_config("omdb_api_key")

    def _current_ratings_status(self) -> str | None:
        if not self.get_effective_omdb_key():
            return None
        if not self.get_effective_tmdb_key():
            return "needs_tmdb"
        return self._ratings_status

    def reset_ratings_status(self) -> None:
        """Forget OMDb errors after the key changes, so lookups start again straight away."""
        self._ratings_status = None
        self._ratings_paused_until = None

    @staticmethod
    def _classify_entity(entity: object, chat_id: int) -> tuple[str, ChatType, str | None]:
        if isinstance(entity, types.User):
            if getattr(entity, "is_self", False):
                return ("Saved Messages", ChatType.SAVED, getattr(entity, "username", None))
            full_name = " ".join(
                p for p in (getattr(entity, "first_name", None), getattr(entity, "last_name", None)) if p
            ).strip()
            title = full_name or getattr(entity, "username", None) or f"User {chat_id}"
            return (title, ChatType.PRIVATE, getattr(entity, "username", None))
        if isinstance(entity, types.Chat):
            return (getattr(entity, "title", None) or f"Group {chat_id}", ChatType.GROUP, None)
        if isinstance(entity, types.Channel):
            ctype = ChatType.SUPERGROUP if getattr(entity, "megagroup", False) else ChatType.CHANNEL
            title = getattr(entity, "title", None) or getattr(entity, "username", None) or f"Channel {chat_id}"
            return (title, ctype, getattr(entity, "username", None))
        return (f"Chat {chat_id}", ChatType.PRIVATE, None)

    def _build_record_dict(
        self,
        chat_id: int,
        chat_name: str,
        message: Any,
        poster_message_id: int | None = None,
    ) -> dict[str, Any] | None:
        inspected = inspect_video_message(message)
        if inspected is None:
            return None

        caption = getattr(message, "message", None) or getattr(message, "text", None) or None
        if isinstance(caption, str):
            caption = caption.strip() or None

        parsed = parse_media_title(inspected.file_name, caption)
        self.metadata_cache.set(chat_id, inspected.message_id, chat_name, message, inspected)

        upload_dt = getattr(message, "date", None)
        upload_iso = upload_dt.isoformat() if upload_dt else ""

        return {
            "chat_id": chat_id,
            "message_id": inspected.message_id,
            "chat_name": chat_name,
            "file_name": inspected.file_name,
            "clean_title": parsed.clean_title,
            "release_year": parsed.release_year,
            "quality": parsed.quality,
            "tags_json": json.dumps(parsed.tags),
            "file_size": inspected.file_size,
            "mime_type": inspected.mime_type,
            "resolved_mime_type": inspected.resolved_mime_type,
            "upload_date": upload_iso,
            "duration_seconds": inspected.duration_seconds,
            "width": inspected.width,
            "height": inspected.height,
            "caption": caption,
            "has_thumbnail": 1 if inspected.has_thumbnail else 0,
            "is_document": 1 if inspected.is_document else 0,
            "browser_playable": 1 if inspected.browser_playable else 0,
            "streaming_note": inspected.streaming_note,
            "poster_message_id": poster_message_id,
        }

    @staticmethod
    def _is_photo_message(message: Any) -> bool:
        return isinstance(getattr(message, "media", None), types.MessageMediaPhoto)

    @classmethod
    def _match_adjacent_posters(cls, messages: list[Any]) -> dict[int, int]:
        """Link nearby Telegram photo messages (posters) to video messages in the same chat."""
        ordered = sorted(messages, key=lambda m: int(m.id))
        poster_map: dict[int, int] = {}

        for idx, msg in enumerate(ordered):
            if inspect_video_message(msg) is None:
                continue
            vid_id = int(msg.id)
            vid_group = getattr(msg, "grouped_id", None)
            vid_date = getattr(msg, "date", None)

            # Check immediate neighbors (preceding first, then following)
            for neighbor_idx in (idx - 1, idx + 1):
                if neighbor_idx < 0 or neighbor_idx >= len(ordered):
                    continue
                nb = ordered[neighbor_idx]
                if not cls._is_photo_message(nb):
                    continue
                nb_group = getattr(nb, "grouped_id", None)
                if vid_group is not None and nb_group == vid_group:
                    poster_map[vid_id] = int(nb.id)
                    break
                nb_date = getattr(nb, "date", None)
                id_diff = abs(vid_id - int(nb.id))
                time_diff = abs((vid_date - nb_date).total_seconds()) if (vid_date and nb_date) else 0
                if id_diff <= 2 and time_diff <= 180:
                    poster_map[vid_id] = int(nb.id)
                    break

        return poster_map

    def _row_to_hub_item(self, row: dict[str, Any]) -> HubMediaItem:
        chat_id = int(row["chat_id"])
        msg_id = int(row["message_id"])
        file_name = row["file_name"]
        safe_name = quote(file_name, safe="._-")
        token_suffix = f"?token={quote(self.settings.stream_token)}" if self.settings.stream_token else ""

        pos = float(row.get("watch_position_seconds") or 0.0)
        dur = row.get("watch_duration_seconds") or row.get("duration_seconds")
        dur_f = float(dur) if dur else None
        pct = min(100.0, round((pos / dur_f) * 100.0, 1)) if dur_f and dur_f > 0 and pos > 0 else 0.0

        has_thumb = bool(row.get("has_thumbnail"))
        poster_msg_id = row.get("poster_message_id")
        can_preview = bool(has_thumb or poster_msg_id or self.preview_extractor.ffmpeg_available)
        preview_url = f"/api/hub/media/{chat_id}/{msg_id}/preview" if can_preview else None

        # Links to the title's page on each ratings site (all https, built from validated IDs).
        tmdb_id = row.get("tmdb_id")
        tmdb_media_type = row.get("tmdb_media_type")
        tmdb_url = (
            f"https://www.themoviedb.org/{'tv' if tmdb_media_type == 'tv' else 'movie'}/{int(tmdb_id)}"
            if tmdb_id
            else None
        )
        imdb_id = row.get("imdb_id")
        if not (imdb_id and IMDB_ID_RE.match(str(imdb_id))):
            imdb_id = None
        imdb_url = f"https://www.imdb.com/title/{imdb_id}/" if imdb_id else None
        rt_score = row.get("rt_score")
        rt_url = row.get("rt_url")
        if rt_score is not None and not rt_url:
            # OMDb gave a score but no page link: search Rotten Tomatoes for the title instead.
            rt_url = "https://www.rottentomatoes.com/search?" + urlencode({"search": row["clean_title"]})

        return HubMediaItem(
            chat_id=chat_id,
            message_id=msg_id,
            chat_name=row["chat_name"],
            file_name=file_name,
            clean_title=row["clean_title"],
            release_year=row.get("release_year"),
            quality=row.get("quality"),
            tags=list(row.get("tags") or []),
            file_size=int(row["file_size"]),
            mime_type=row["mime_type"],
            resolved_mime_type=row["resolved_mime_type"],
            upload_date=row["upload_date"],
            duration_seconds=row.get("duration_seconds"),
            width=row.get("width"),
            height=row.get("height"),
            caption=row.get("caption"),
            has_thumbnail=has_thumb,
            thumbnail_url=f"/api/chats/{chat_id}/messages/{msg_id}/thumbnail" if has_thumb else None,
            poster_message_id=poster_msg_id,
            tmdb_id=tmdb_id,
            tmdb_media_type=tmdb_media_type,
            tmdb_poster_url=row.get("tmdb_poster_url"),
            tmdb_backdrop_url=row.get("tmdb_backdrop_url"),
            tmdb_overview=row.get("tmdb_overview"),
            tmdb_rating=row.get("tmdb_rating"),
            tmdb_url=tmdb_url,
            tmdb_genres=list(row.get("tmdb_genres") or []),
            imdb_id=imdb_id,
            imdb_rating=row.get("imdb_rating") if imdb_id else None,
            imdb_url=imdb_url,
            rt_score=rt_score,
            rt_url=rt_url,
            preview_url=preview_url,
            browser_playable=bool(row.get("browser_playable")),
            streaming_note=row.get("streaming_note"),
            stream_url=f"/api/stream/{chat_id}/{msg_id}{token_suffix}",
            external_stream_url=f"/stream/{chat_id}/{msg_id}/{safe_name}{token_suffix}",
            is_document=bool(row.get("is_document")),
            watch_position_seconds=pos,
            watch_duration_seconds=dur_f,
            progress_percent=pct,
            last_watched_at=row.get("last_watched_at"),
            in_watchlist=bool(row.get("in_watchlist")),
            selected_audio_idx=int(row.get("selected_audio_idx") or 0),
            selected_subtitle_idx=row.get("selected_subtitle_idx"),
        )

    async def ensure_live_listener(self) -> None:
        """Attach Telethon NewMessage/MessageDeleted listeners once per authorized client."""
        try:
            client = await self.session_manager.get_authorized_client()
        except TelegramAuthError:
            return

        cid = id(client)
        if self._listener_client_id == cid:
            return

        async def _on_new_message(event: events.NewMessage.Event) -> None:
            chat_id = event.chat_id
            if chat_id is None:
                return
            cid_int = int(chat_id)
            source = self.hub_store.get_source(cid_int)
            if source is None:
                return

            if self._is_photo_message(event.message):
                self._recent_photo_by_chat[cid_int] = (
                    int(event.message.id),
                    getattr(event.message, "date", None),
                    getattr(event.message, "grouped_id", None),
                )
                return

            poster_msg_id: int | None = None
            recent_photo = self._recent_photo_by_chat.get(cid_int)
            if recent_photo:
                p_id, p_date, p_group = recent_photo
                v_group = getattr(event.message, "grouped_id", None)
                v_date = getattr(event.message, "date", None)
                if (v_group is not None and p_group == v_group) or (
                    abs(int(event.message.id) - p_id) <= 2
                    and (not (p_date and v_date) or abs((v_date - p_date).total_seconds()) <= 180)
                ):
                    poster_msg_id = p_id

            record = self._build_record_dict(cid_int, source["title"], event.message, poster_message_id=poster_msg_id)
            if record is not None:
                self.hub_store.upsert_media_items([record])
                self.hub_store.update_source_sync_cursor(
                    cid_int,
                    last_synced_msg_id=int(event.message.id),
                )
                await self.enrich_pending_metadata()
                logger.info(
                    "Live-indexed new video msg_id=%s in hub source chat_id=%s",
                    event.message.id,
                    chat_id,
                )

        async def _on_deleted(event: events.MessageDeleted.Event) -> None:
            deleted_ids = [int(mid) for mid in getattr(event, "deleted_ids", []) or []]
            if not deleted_ids:
                return
            chat_id = getattr(event, "chat_id", None)
            self.hub_store.delete_media_messages(int(chat_id) if chat_id is not None else None, deleted_ids)

        client.add_event_handler(_on_new_message, events.NewMessage())
        client.add_event_handler(_on_deleted, events.MessageDeleted())
        self._listener_client_id = cid

    async def get_state(self) -> HubStateResponse:
        sources_raw = self.hub_store.list_sources()
        sources = [HubSource(**s) for s in sources_raw]
        total_items = sum(s.item_count for s in sources)
        last_synced = max((s.last_synced_at for s in sources if s.last_synced_at), default=None)
        return HubStateResponse(
            setup_completed=self.hub_store.is_setup_completed(),
            sources=sources,
            total_items=total_items,
            syncing=self._syncing,
            last_synced_at=last_synced,
            tmdb_configured=bool(self.get_effective_tmdb_key()),
            omdb_configured=bool(self.get_effective_omdb_key()),
            ratings_status=self._current_ratings_status(),
            ffmpeg_available=self.preview_extractor.ffmpeg_available,
        )

    async def index_forwarded_message(self, chat_id: int, chat_name: str, message: Any) -> HubMediaItem | None:
        """Immediately index a newly copied/forwarded video message into the hub catalog."""
        record = self._build_record_dict(int(chat_id), chat_name, message)
        if record is None:
            return None
        self.hub_store.upsert_media_items([record])
        self.hub_store.update_source_sync_cursor(int(chat_id), last_synced_msg_id=int(message.id))
        await self.enrich_pending_metadata()
        row = self.hub_store.get_media_item(int(chat_id), int(message.id))
        return self._row_to_hub_item(row) if row else None

    async def configure_sources(self, source_ids: list[int], *, require_non_empty: bool = False) -> HubSyncResponse:
        """Update selected TeleFlix channels/chats and immediately sync the library."""
        unique_ids = list(dict.fromkeys(int(cid) for cid in source_ids))
        if require_non_empty and not unique_ids:
            raise MediaNotFoundError(
                "Select at least one channel or chat for TeleFlix.", status_code=400, code="no_sources_selected"
            )

        client = await self.session_manager.get_authorized_client()
        await self.ensure_live_listener()

        inaccessible_errors = (
            ValueError,
            errors.PeerIdInvalidError,
            errors.ChannelPrivateError,
            errors.ChatForbiddenError,
            errors.UserBannedInChannelError,
            errors.ChannelInvalidError,
        )
        resolved_sources: list[dict[str, Any]] = []
        skipped_ids: list[int] = []
        for chat_id in unique_ids:
            try:
                entity = await client.get_entity(chat_id)
            except inaccessible_errors as exc:
                logger.warning("Skipping inaccessible chat_id=%s while configuring sources: %s", chat_id, exc)
                skipped_ids.append(chat_id)
                continue
            title, chat_type, username = self._classify_entity(entity, chat_id)
            resolved_sources.append(
                {
                    "chat_id": chat_id,
                    "title": title,
                    "chat_type": chat_type.value,
                    "username": username,
                }
            )

        if unique_ids and not resolved_sources:
            raise MediaNotFoundError(
                "None of the selected channels or chats are currently accessible.",
                status_code=404,
                code="sources_inaccessible",
            )

        self.hub_store.replace_sources(resolved_sources)
        return await self.sync_all(load_older=False)

    async def _sync_single_source(
        self,
        client: Any,
        source: dict[str, Any],
        *,
        load_older: bool = False,
        initial_scan_limit: int = 300,
    ) -> int:
        chat_id = int(source["chat_id"])
        chat_name = source["title"]
        last_synced = int(source.get("last_synced_msg_id") or 0)
        oldest_scanned = int(source.get("oldest_scanned_msg_id") or 0)

        try:
            entity = await client.get_entity(chat_id)
        except (
            ValueError,
            errors.PeerIdInvalidError,
            errors.ChannelPrivateError,
            errors.ChatForbiddenError,
            errors.UserBannedInChannelError,
            errors.ChannelInvalidError,
        ) as exc:
            logger.warning("Skipping inaccessible hub source chat_id=%s: %s", chat_id, exc)
            return 0

        iter_kwargs: dict[str, Any] = {"limit": initial_scan_limit}
        if load_older and oldest_scanned > 0:
            iter_kwargs["offset_id"] = oldest_scanned
        elif not load_older and last_synced > 0:
            iter_kwargs["min_id"] = last_synced

        scanned_messages: list[Any] = []
        max_seen = last_synced
        min_seen = oldest_scanned if oldest_scanned > 0 else 0

        try:
            async for message in client.iter_messages(entity, **iter_kwargs):
                mid = int(message.id)
                if mid > max_seen:
                    max_seen = mid
                if min_seen == 0 or mid < min_seen:
                    min_seen = mid
                scanned_messages.append(message)
        except errors.FloodWaitError as exc:
            raise TelegramAuthError(
                f"Telegram rate limit hit while syncing '{chat_name}'. Retry in {exc.seconds}s.",
                status_code=429,
                code="flood",
                reason="sync_flood_wait",
                params={"chat": chat_name, "seconds": int(exc.seconds)},
            ) from exc

        poster_map = self._match_adjacent_posters(scanned_messages)
        records: list[dict[str, Any]] = []
        for message in scanned_messages:
            rec = self._build_record_dict(
                chat_id,
                chat_name,
                message,
                poster_message_id=poster_map.get(int(message.id)),
            )
            if rec is not None:
                records.append(rec)

        upserted = self.hub_store.upsert_media_items(records)
        self.hub_store.update_source_sync_cursor(
            chat_id,
            last_synced_msg_id=max_seen if max_seen > 0 else None,
            oldest_scanned_msg_id=min_seen if min_seen > 0 else None,
        )
        return upserted

    def refresh_parsed_titles(self) -> int:
        """Once per title-parser version: read every title again from its file name.

        Files indexed by an older TeleFlix keep the title it read then (like "@WMR Dont Breathe").
        Titles that change are looked up on TMDB again, and so is every title without a match,
        because an older TeleFlix saved "no match" when TMDB was only busy. Returns how many
        titles changed.
        """
        if self._titles_current:
            return 0
        self._titles_current = True
        if self.hub_store.get_config(_PARSER_VERSION_KEY) == str(PARSER_VERSION):
            return 0
        updates: list[dict[str, Any]] = []
        for row in self.hub_store.list_media():
            parsed = parse_media_title(str(row["file_name"]), row.get("caption"))
            if (parsed.clean_title, parsed.release_year, parsed.quality, parsed.tags) != (
                row["clean_title"], row.get("release_year"), row.get("quality"), list(row.get("tags") or []),
            ):
                updates.append({
                    "chat_id": int(row["chat_id"]),
                    "message_id": int(row["message_id"]),
                    "clean_title": parsed.clean_title,
                    "release_year": parsed.release_year,
                    "quality": parsed.quality,
                    "tags_json": json.dumps(parsed.tags),
                })
        self.hub_store.update_parsed_titles(updates)
        self.hub_store.reset_tmdb_checks()
        self.hub_store.set_config(_PARSER_VERSION_KEY, str(PARSER_VERSION))
        if updates:
            logger.info("Read %d titles again with the newer title reader.", len(updates))
        return len(updates)

    def resume_tmdb_lookups(self) -> None:
        """A new TMDB key: look titles up now rather than after a pause."""
        self._tmdb_paused_until = None

    async def enrich_pending_tmdb(self, limit: int = 50) -> int:
        """Enrich un-checked TeleFlix items with TMDB posters, backdrops, ratings, and genres.

        A title is marked as checked only when TMDB answered. When TMDB can't be reached or is
        busy, the rest wait for the next try, after a short pause.
        """
        self.refresh_parsed_titles()
        api_key = self.get_effective_tmdb_key()
        if not api_key:
            return 0
        now = datetime.now(timezone.utc)
        if self._tmdb_paused_until and now < self._tmdb_paused_until:
            return 0

        pending = [r for r in self.hub_store.list_media() if not r.get("tmdb_checked")][:limit]
        if not pending:
            return 0

        sem = asyncio.Semaphore(4)
        enriched = 0
        stop = False

        async def _enrich_one(row: dict[str, Any]) -> None:
            nonlocal enriched, stop
            async with sem:
                if stop:
                    return
                try:
                    meta = await self.tmdb_client.lookup(
                        api_key,
                        row["clean_title"],
                        row.get("release_year"),
                    )
                except TmdbUnavailableError as exc:
                    if not stop:
                        stop = True
                        wait = _TMDB_PAUSE_AFTER_FAILURE
                        if exc.retry_after:
                            wait = max(wait, timedelta(seconds=exc.retry_after))
                        self._tmdb_paused_until = datetime.now(timezone.utc) + min(wait, _TMDB_LONGEST_PAUSE)
                        logger.info("TMDB is unavailable (%s); posters will be looked up again shortly.", exc)
                    return
            chat_id, message_id = int(row["chat_id"]), int(row["message_id"])
            if meta is not None:
                self.hub_store.update_tmdb_metadata(
                    chat_id,
                    message_id,
                    tmdb_id=meta.tmdb_id,
                    tmdb_media_type=meta.media_type,
                    tmdb_poster_url=meta.poster_url,
                    tmdb_backdrop_url=meta.backdrop_url,
                    tmdb_overview=meta.overview,
                    tmdb_rating=meta.rating,
                    tmdb_genres=meta.genres,
                )
                if meta.leading_words_dropped:
                    # TMDB found it without the uploader's tag in front ("MCU Lift" is "Lift").
                    words = str(row["clean_title"]).split()
                    title = " ".join(words[meta.leading_words_dropped:]).lstrip(" -–—:•|")
                    if title:
                        self.hub_store.set_clean_title(chat_id, message_id, title)
                enriched += 1
            else:
                self.hub_store.update_tmdb_metadata(
                    chat_id,
                    message_id,
                    tmdb_id=None,
                    tmdb_media_type=None,
                    tmdb_poster_url=None,
                    tmdb_backdrop_url=None,
                    tmdb_overview=None,
                    tmdb_rating=None,
                    tmdb_genres=[],
                )

        await asyncio.gather(*(_enrich_one(r) for r in pending))
        return enriched

    async def enrich_pending_ratings(self, limit: int = _RATINGS_BATCH_TITLES) -> int:
        """Look up IMDb and Rotten Tomatoes ratings (via OMDb) for up to `limit` titles that need them.

        Titles are identified exactly: TMDB's match gives the IMDb ID, and OMDb is asked for that ID,
        never for a title search. Several files of the same title share one lookup. Returns how many
        titles were looked up.
        """
        omdb_key = self.get_effective_omdb_key()
        if not omdb_key:
            return 0
        tmdb_key = self.get_effective_tmdb_key()
        if not tmdb_key:
            self._ratings_status = "needs_tmdb"
            return 0
        if self._ratings_status == "needs_tmdb":
            self._ratings_status = None

        async with self._ratings_lock:
            now = datetime.now(timezone.utc)
            if self._ratings_paused_until and now < self._ratings_paused_until:
                return 0

            groups: dict[tuple[str, int], list[dict[str, Any]]] = {}
            for row in self.hub_store.list_media():
                if row.get("tmdb_id") and _ratings_due(row, now):
                    key = ("tv" if row.get("tmdb_media_type") == "tv" else "movie", int(row["tmdb_id"]))
                    groups.setdefault(key, []).append(row)
            if not groups:
                return 0

            # Titles never looked up go first, then the longest-unchecked.
            ordered = sorted(
                groups.items(),
                key=lambda kv: min(str(r.get("ratings_checked_at") or "") for r in kv[1]),
            )[:limit]

            sem = asyncio.Semaphore(4)
            looked_up = 0
            stop = False

            async def _rate_one(media_type: str, tmdb_id: int, rows: list[dict[str, Any]]) -> None:
                nonlocal looked_up, stop
                async with sem:
                    if stop:
                        return
                    imdb_id = next((str(r["imdb_id"]) for r in rows if r.get("imdb_id")), None)
                    try:
                        if imdb_id is None:
                            imdb_id = await self.tmdb_client.imdb_id(tmdb_key, tmdb_id, media_type)
                        ratings = await self.omdb_client.lookup(omdb_key, imdb_id) if imdb_id else None
                    except OmdbKeyError as exc:
                        stop = True
                        self._ratings_status = exc.reason
                        pause = _RATINGS_PAUSE_AFTER_LIMIT if exc.limit_reached else _RATINGS_PAUSE_AFTER_BAD_KEY
                        self._ratings_paused_until = datetime.now(timezone.utc) + pause
                        logger.warning("OMDb refused the key (%s); ratings lookups paused.", exc.reason)
                        return
                    except (OmdbError, TmdbUnavailableError) as exc:
                        logger.info("Ratings lookup for TMDB %s %s will be retried: %s", media_type, tmdb_id, exc)
                        return

                if imdb_id:
                    self._ratings_status = "ok"
                keys = [(int(r["chat_id"]), int(r["message_id"])) for r in rows]
                self.hub_store.update_ratings(
                    keys,
                    imdb_id=imdb_id,
                    imdb_rating=ratings.imdb_rating if ratings else None,
                    rt_score=ratings.rt_score if ratings else None,
                    rt_url=ratings.rt_url if ratings else None,
                )
                looked_up += 1

            await asyncio.gather(*(_rate_one(mt, tid, rows) for (mt, tid), rows in ordered))
            return looked_up

    async def _ratings_refresh_loop(self) -> None:
        try:
            while await self.enrich_pending_ratings() > 0:
                await asyncio.sleep(1)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Ratings refresh stopped unexpectedly")

    def schedule_ratings_refresh(self) -> None:
        """Keep ratings up to date in the background, without slowing down the page."""
        if not (self.get_effective_omdb_key() and self.get_effective_tmdb_key()):
            return
        if self._ratings_task is not None and not self._ratings_task.done():
            return
        self._ratings_task = asyncio.create_task(self._ratings_refresh_loop())

    async def stop_ratings_refresh(self) -> None:
        task, self._ratings_task = self._ratings_task, None
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    async def enrich_pending_metadata(self) -> None:
        """TMDB details first (they identify each title), then ratings for the titles just matched."""
        await self.enrich_pending_tmdb()
        await self.enrich_pending_ratings()
        self.schedule_ratings_refresh()

    async def sync_all(self, *, load_older: bool = False) -> HubSyncResponse:
        """Incrementally sync all configured TeleFlix channels/chats."""
        async with self._sync_lock:
            self._syncing = True
            try:
                client = await self.session_manager.get_authorized_client()
                await self.ensure_live_listener()
                sources = self.hub_store.list_sources()
                total_new = 0
                for src in sources:
                    total_new += await self._sync_single_source(client, src, load_older=load_older)

                await self.enrich_pending_metadata()

                updated_sources = [HubSource(**s) for s in self.hub_store.list_sources()]
                total_items = sum(s.item_count for s in updated_sources)
                return HubSyncResponse(
                    synced_sources=len(updated_sources),
                    new_items_indexed=total_new,
                    total_items=total_items,
                    sources=updated_sources,
                )
            finally:
                self._syncing = False

    async def get_library(
        self,
        *,
        chat_id: int | None = None,
        search: str | None = None,
        quality: str | None = None,
        watchlist_only: bool = False,
        collection: Collection | None = None,
    ) -> HubLibraryResponse:
        """Build Netflix-style TeleFlix payload from the local SQLite catalog."""
        await self.ensure_live_listener()
        self.refresh_parsed_titles()
        if self.get_effective_tmdb_key():
            await self.enrich_pending_tmdb()
        self.schedule_ratings_refresh()
        setup_completed = self.hub_store.is_setup_completed()
        sources = [HubSource(**s) for s in self.hub_store.list_sources()]

        raw_all = self.hub_store.list_media()
        all_items = [self._row_to_hub_item(r) for r in raw_all]

        # Filtered flat items for search/filter views
        if chat_id is None and not search and not quality and not watchlist_only:
            filtered_items = all_items
        else:
            raw_filtered = self.hub_store.list_media(
                chat_id=chat_id,
                search=search,
                quality=quality,
                watchlist_only=watchlist_only,
            )
            filtered_items = [self._row_to_hub_item(r) for r in raw_filtered]
        if collection:
            filtered_items = in_collection(filtered_items, collection)

        # Hero: newest item with TMDB backdrop or thumbnail, fallback to newest item
        hero = next(
            (item for item in all_items if item.tmdb_backdrop_url or item.tmdb_poster_url or item.preview_url),
            all_items[0] if all_items else None,
        )

        continue_watching = sorted(
            [
                item
                for item in all_items
                if item.watch_position_seconds >= 5.0 and item.progress_percent < 95.0 and item.last_watched_at
            ],
            key=lambda i: i.last_watched_at or "",
            reverse=True,
        )[:20]

        watchlist = [item for item in all_items if item.in_watchlist]
        recent = all_items[:24]

        rows: list[HubRow] = []
        if continue_watching:
            rows.append(HubRow(key="continue", title="Continue Watching", items=continue_watching))
        if watchlist:
            rows.append(HubRow(key="watchlist", title="My List", items=watchlist))
        if recent:
            rows.append(HubRow(key="recent", title="Recently Added", items=recent))

        # Per-source channel rows when multiple sources exist (or show single source row if helpful)
        if len(sources) > 1:
            for src in sources:
                src_items = [item for item in all_items if item.chat_id == src.chat_id][:24]
                if src_items:
                    rows.append(HubRow(key=f"source:{src.chat_id}", title=src.title, items=src_items))

        # Top Rated, then one row for each picture quality. Each has a See All view (collection=...).
        best = top_rated(all_items)[:24]
        if best:
            rows.append(HubRow(key="top_rated", title="Top Rated", items=best))
        for key, title in (("4k", "4K"), ("1080p", "1080p"), ("720p", "720p & Below")):
            group = in_collection(all_items, key)[:24]
            if group:
                rows.append(HubRow(key=f"quality:{key}", title=title, items=group))

        # TMDB genre + caption hashtag rows
        tag_groups: dict[str, list[HubMediaItem]] = {}
        for item in all_items:
            seen_genres: set[str] = set()
            for g in item.tmdb_genres:
                seen_genres.add(g)
                tag_groups.setdefault(g, []).append(item)
            for t in item.tags:
                if t.startswith("#"):
                    name = t[1:]
                    if name not in seen_genres:
                        tag_groups.setdefault(name, []).append(item)
        for tag_name, tag_items in sorted(tag_groups.items()):
            if len(tag_items) >= 1:
                rows.append(HubRow(key=f"tag:{tag_name}", title=tag_name, items=tag_items[:24]))

        return HubLibraryResponse(
            setup_completed=setup_completed,
            sources=sources,
            hero=hero,
            continue_watching=continue_watching,
            watchlist=watchlist,
            recent=recent,
            rows=rows,
            items=filtered_items,
            total=len(filtered_items),
        )
