from __future__ import annotations

import asyncio
import logging
import re
import time
from typing import Any
from urllib.parse import parse_qs, urlparse

from telethon import errors, events, utils
from telethon.tl import types

from app.models import (
    BotButtonKind,
    BotButtonOption,
    BotDialogSummary,
    BotSearchActionResponse,
    BotSearchConfigResponse,
    BotSearchMessage,
    HubMediaItem,
)
from app.services.hub_store import HubStore
from app.services.hub_sync import HubSyncService
from app.services.media_inspector import inspect_video_message
from app.services.media_library import MediaNotFoundError
from app.services.telegram_client import TelegramAuthError, TelegramSessionManager

logger = logging.getLogger(__name__)

_CFG_BOT_PEER = "search_bot_peer"
_CFG_BOT_TITLE = "search_bot_title"
_CFG_TARGET_CHAT = "search_target_chat_id"
_TEXT_CMD_RE = re.compile(r"(?:^|\s)(/[A-Za-z][A-Za-z0-9_]{2,64})\b")


def parse_start_deep_link(url: str | None) -> tuple[str, str] | None:
    """Extract `(bot_username, start_payload)` from a `t.me/<bot>?start=<payload>` deep link."""
    if not url:
        return None
    parsed = urlparse(url.strip())
    host = parsed.netloc.lower()
    qs = parse_qs(parsed.query)
    start_vals = qs.get("start")
    if not start_vals or not start_vals[0]:
        return None

    if parsed.scheme in {"http", "https"} and host in {"t.me", "www.t.me", "telegram.me", "www.telegram.me"}:
        username = parsed.path.strip("/").split("/")[0]
        if username:
            return (username.lstrip("@"), start_vals[0])
    elif parsed.scheme == "tg" and host == "resolve":
        domain = (qs.get("domain") or [""])[0].strip().lstrip("@")
        if domain:
            return (domain, start_vals[0])
    return None


def _coerce_peer(peer: str | int) -> str | int:
    if isinstance(peer, int):
        return peer
    raw = peer.strip()
    if raw.lstrip("-").isdigit():
        return int(raw)
    return raw


def extract_bot_buttons(message: Any) -> list[BotButtonOption]:
    """Extract clickable callback, deep-link, URL, or `/command` options from a bot message."""
    options: list[BotButtonOption] = []

    # Prefer Telethon's high-level `message.buttons` matrix when available
    btn_matrix = getattr(message, "buttons", None)
    if isinstance(btn_matrix, (list, tuple)):
        for r_idx, row in enumerate(btn_matrix):
            for c_idx, btn in enumerate(row or []):
                label = str(getattr(btn, "text", "") or "").strip()
                if not label:
                    continue
                btn_url = getattr(btn, "url", None)
                if btn_url:
                    kind = (
                        BotButtonKind.START_LINK
                        if parse_start_deep_link(str(btn_url)) is not None
                        else BotButtonKind.URL
                    )
                    options.append(
                        BotButtonOption(row=r_idx, col=c_idx, text=label, kind=kind, url=str(btn_url))
                    )
                else:
                    options.append(
                        BotButtonOption(row=r_idx, col=c_idx, text=label, kind=BotButtonKind.CALLBACK)
                    )
        if options:
            return options

    reply_markup = getattr(message, "reply_markup", None)
    rows = getattr(reply_markup, "rows", None) if reply_markup is not None else None
    if rows:
        for r_idx, row in enumerate(rows):
            for c_idx, btn in enumerate(getattr(row, "buttons", None) or []):
                label = str(getattr(btn, "text", "") or "").strip()
                if not label:
                    continue
                btn_type = getattr(btn, "type", None)
                raw_url = getattr(btn_type, "url", None) or getattr(btn, "url", None)
                if raw_url:
                    btn_url = str(raw_url).strip()
                    kind = (
                        BotButtonKind.START_LINK
                        if parse_start_deep_link(btn_url) is not None
                        else BotButtonKind.URL
                    )
                    options.append(
                        BotButtonOption(row=r_idx, col=c_idx, text=label, kind=kind, url=btn_url)
                    )
                elif (
                    isinstance(btn_type, (types.InlineButtonTypeCallback, types.ButtonTypeDefault))
                    or hasattr(btn_type, "data")
                    or hasattr(btn, "data")
                ):
                    options.append(
                        BotButtonOption(row=r_idx, col=c_idx, text=label, kind=BotButtonKind.CALLBACK)
                    )
        if options:
            return options

    # Fallback: parse clickable `/command` links from plain-text bot replies
    text = str(getattr(message, "message", None) or getattr(message, "text", None) or "")
    seen_cmds: set[str] = set()
    for match in _TEXT_CMD_RE.finditer(text):
        cmd = match.group(1)
        if cmd in seen_cmds:
            continue
        seen_cmds.add(cmd)
        options.append(
            BotButtonOption(
                row=len(options),
                col=0,
                text=cmd,
                kind=BotButtonKind.COMMAND,
                command=cmd,
            )
        )
    return options


class BotSearchService:
    """Queries configured Telegram bots, surfaces clickable menus, and auto-saves delivered videos."""

    def __init__(
        self,
        session_manager: TelegramSessionManager,
        hub_store: HubStore,
        hub_sync: HubSyncService,
    ) -> None:
        self.session_manager = session_manager
        self.hub_store = hub_store
        self.hub_sync = hub_sync

    async def list_bot_dialogs(self) -> list[BotDialogSummary]:
        """List Telegram bots and groups in the user's dialogs for quick bot configuration."""
        client = await self.session_manager.get_authorized_client()
        bots: list[BotDialogSummary] = []
        others: list[BotDialogSummary] = []

        async for dialog in client.iter_dialogs():
            entity = getattr(dialog, "entity", None)
            did = int(getattr(dialog, "id"))
            title = (getattr(dialog, "name", None) or getattr(dialog, "title", None) or "").strip()
            username = getattr(entity, "username", None)

            if isinstance(entity, types.User) and getattr(entity, "bot", False):
                full_name = " ".join(
                    p for p in (getattr(entity, "first_name", None), getattr(entity, "last_name", None)) if p
                ).strip()
                bots.append(
                    BotDialogSummary(
                        id=did,
                        title=title or full_name or (f"@{username}" if username else f"Bot {did}"),
                        username=username,
                        kind="bot",
                    )
                )
            elif isinstance(entity, (types.Chat, types.Channel)) and (
                isinstance(entity, types.Chat) or getattr(entity, "megagroup", False)
            ):
                others.append(
                    BotDialogSummary(
                        id=did,
                        title=title or f"Group {did}",
                        username=username,
                        kind="supergroup" if getattr(entity, "megagroup", False) else "group",
                    )
                )

        return bots + others

    def get_config(self) -> BotSearchConfigResponse:
        """Return currently configured search bot and destination channel."""
        bot_peer = self.hub_store.get_config(_CFG_BOT_PEER)
        bot_title = self.hub_store.get_config(_CFG_BOT_TITLE)
        raw_target = self.hub_store.get_config(_CFG_TARGET_CHAT)
        sources = self.hub_store.list_sources()

        target_chat_id: int | None = int(raw_target) if raw_target and raw_target.lstrip("-").isdigit() else None
        if target_chat_id is None and sources:
            target_chat_id = int(sources[0]["chat_id"])

        target_title: str | None = None
        if target_chat_id is not None:
            src = self.hub_store.get_source(target_chat_id)
            if src:
                target_title = src["title"]

        return BotSearchConfigResponse(
            bot_peer=bot_peer,
            bot_title=bot_title,
            target_chat_id=target_chat_id,
            target_chat_title=target_title,
        )

    async def save_config(self, bot_peer: str | None, target_chat_id: int | None) -> BotSearchConfigResponse:
        """Validate and persist search bot & destination channel preferences."""
        clean_peer = bot_peer.strip() if bot_peer else None
        bot_title: str | None = None

        if clean_peer:
            client = await self.session_manager.get_authorized_client()
            try:
                entity = await client.get_entity(_coerce_peer(clean_peer))
            except Exception as exc:
                raise MediaNotFoundError(f"Could not find Telegram bot/chat '{clean_peer}': {exc}", status_code=404) from exc
            username = getattr(entity, "username", None)
            if username and not clean_peer.startswith("@"):
                clean_peer = f"@{username}"
            bot_title, _, _ = self.hub_sync._classify_entity(entity, utils.get_peer_id(entity))
        self.hub_store.set_config(_CFG_BOT_PEER, clean_peer)
        self.hub_store.set_config(_CFG_BOT_TITLE, bot_title)

        if target_chat_id is not None:
            self.hub_store.set_config(_CFG_TARGET_CHAT, str(int(target_chat_id)))
        else:
            self.hub_store.set_config(_CFG_TARGET_CHAT, None)

        return self.get_config()

    def _resolve_target_chat(self, requested_target_id: int | None) -> tuple[int, str]:
        cfg = self.get_config()
        target_id = requested_target_id if requested_target_id is not None else cfg.target_chat_id
        if target_id is None:
            raise MediaNotFoundError(
                "No destination channel is configured. Choose a TeleFlix channel first.",
                status_code=400,
            )
        src = self.hub_store.get_source(int(target_id))
        title = src["title"] if src else f"Chat {target_id}"
        return int(target_id), title

    async def _run_and_collect(
        self,
        client: Any,
        listen_chat_id: int,
        trigger_fn: Any,
        *,
        initial_timeout: float = 8.0,
        min_msg_id: int = 0,
        watched_edit_msg_id: int | None = None,
    ) -> tuple[list[Any], Any | None, Any]:
        """Execute a Telegram bot trigger while listening for new messages and edits."""
        event_queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()

        async def _on_new(event: Any) -> None:
            msg = getattr(event, "message", None)
            if msg is not None:
                await event_queue.put(("new", msg))

        async def _on_edit(event: Any) -> None:
            msg = getattr(event, "message", None)
            if msg is not None:
                await event_queue.put(("edit", msg))

        new_builder = events.NewMessage(chats=listen_chat_id)
        edit_builder = events.MessageEdited(chats=listen_chat_id)
        client.add_event_handler(_on_new, new_builder)
        client.add_event_handler(_on_edit, edit_builder)

        try:
            trigger_result = await trigger_fn()
            baseline_id = min_msg_id
            if hasattr(trigger_result, "id"):
                baseline_id = max(baseline_id, int(trigger_result.id))

            videos: list[Any] = []
            seen_vid_ids: set[int] = set()
            latest_menu: Any | None = None
            deadline = time.monotonic() + initial_timeout

            while time.monotonic() < deadline:
                remaining = max(0.05, deadline - time.monotonic())
                try:
                    kind, msg = await asyncio.wait_for(event_queue.get(), timeout=remaining)
                except asyncio.TimeoutError:
                    break

                if getattr(msg, "out", False):
                    continue
                mid = int(getattr(msg, "id", 0) or 0)
                if kind == "new" and baseline_id and mid <= baseline_id:
                    continue
                if kind == "edit" and watched_edit_msg_id is not None and mid != watched_edit_msg_id:
                    if baseline_id and mid <= baseline_id:
                        continue

                if inspect_video_message(msg) is not None:
                    if mid not in seen_vid_ids:
                        seen_vid_ids.add(mid)
                        videos.append(msg)
                    # Brief settle window to capture multi-file batches cleanly
                    deadline = min(deadline, time.monotonic() + 1.2)
                    continue

                latest_menu = msg
                if extract_bot_buttons(msg):
                    # Found clickable options; wait only a moment in case a video accompanies it
                    deadline = min(deadline, time.monotonic() + 0.5)
                else:
                    # Plain text reply (often "Searching..."); wait briefly for an edit or next message
                    deadline = min(deadline, time.monotonic() + 3.0)

            return videos, latest_menu, trigger_result
        finally:
            try:
                client.remove_event_handler(_on_new, new_builder)
            except Exception:
                pass
            try:
                client.remove_event_handler(_on_edit, edit_builder)
            except Exception:
                pass

    async def _forward_videos_to_target(
        self,
        client: Any,
        target_chat_id: int,
        target_title: str,
        video_messages: list[Any],
    ) -> list[HubMediaItem]:
        """Server-side copy delivered bot videos directly into the user's TeleFlix channel."""
        if not video_messages:
            return []

        target_entity = await client.get_entity(target_chat_id)
        try:
            forwarded = await client.forward_messages(target_entity, video_messages, drop_author=True)
        except TypeError:
            forwarded = await client.forward_messages(target_entity, video_messages)

        if not isinstance(forwarded, list):
            forwarded = [forwarded] if forwarded is not None else []

        saved_items: list[HubMediaItem] = []
        for copied in forwarded:
            if copied is None:
                continue
            item = await self.hub_sync.index_forwarded_message(target_chat_id, target_title, copied)
            if item is not None:
                saved_items.append(item)
        return saved_items

    def _build_action_response(
        self,
        *,
        chat_id: int,
        videos: list[Any],
        menu_msg: Any | None,
        saved_items: list[HubMediaItem],
        target_chat_id: int,
        target_chat_title: str,
        callback_notice: str | None = None,
    ) -> BotSearchActionResponse:
        if saved_items:
            return BotSearchActionResponse(
                status="saved",
                callback_notice=callback_notice,
                saved_items=saved_items,
                target_chat_id=target_chat_id,
                target_chat_title=target_chat_title,
            )

        if menu_msg is not None:
            buttons = extract_bot_buttons(menu_msg)
            text = str(getattr(menu_msg, "message", None) or getattr(menu_msg, "text", None) or "").strip()
            msg_view = BotSearchMessage(
                chat_id=chat_id,
                message_id=int(menu_msg.id),
                text=text or "(No text in bot reply)",
                buttons=buttons,
            )
            return BotSearchActionResponse(
                status="options" if buttons else "prompt",
                callback_notice=callback_notice,
                message=msg_view,
                target_chat_id=target_chat_id,
                target_chat_title=target_chat_title,
            )

        return BotSearchActionResponse(
            status="timeout",
            callback_notice=callback_notice or "No response from bot yet. Try again or check Telegram.",
            callback_notice_code=None if callback_notice else "bot_no_reply",
            target_chat_id=target_chat_id,
            target_chat_title=target_chat_title,
        )

    async def search(
        self,
        query: str,
        *,
        bot_peer: str | None = None,
        target_chat_id: int | None = None,
    ) -> BotSearchActionResponse:
        """Send a movie query to the configured Telegram bot and return clickable options or saved videos."""
        cfg = self.get_config()
        resolved_peer = (bot_peer or cfg.bot_peer or "").strip()
        if not resolved_peer:
            raise MediaNotFoundError(
                "No search bot configured. Select or enter your Telegram bot in Settings first.",
                status_code=400,
            )

        dest_chat_id, dest_title = self._resolve_target_chat(target_chat_id)
        client = await self.session_manager.get_authorized_client()
        try:
            bot_entity = await client.get_entity(_coerce_peer(resolved_peer))
        except Exception as exc:
            raise MediaNotFoundError(f"Could not access bot '{resolved_peer}': {exc}", status_code=404) from exc

        listen_chat_id = int(utils.get_peer_id(bot_entity))

        try:
            videos, menu_msg, _ = await self._run_and_collect(
                client,
                listen_chat_id,
                lambda: client.send_message(bot_entity, query.strip()),
            )
        except errors.FloodWaitError as exc:
            raise TelegramAuthError(
                f"Telegram rate limit hit. Retry in {exc.seconds}s.",
                status_code=429,
                code="flood",
                reason="flood_wait",
                params={"seconds": int(exc.seconds)},
            ) from exc

        saved_items = await self._forward_videos_to_target(client, dest_chat_id, dest_title, videos)
        return self._build_action_response(
            chat_id=listen_chat_id,
            videos=videos,
            menu_msg=menu_msg,
            saved_items=saved_items,
            target_chat_id=dest_chat_id,
            target_chat_title=dest_title,
        )

    async def click_option(
        self,
        *,
        chat_id: int,
        message_id: int,
        row: int,
        col: int,
        kind: BotButtonKind = BotButtonKind.CALLBACK,
        url: str | None = None,
        command: str | None = None,
        target_chat_id: int | None = None,
    ) -> BotSearchActionResponse:
        """Click an inline bot button (or follow deep-link/command) and auto-save delivered videos."""
        dest_chat_id, dest_title = self._resolve_target_chat(target_chat_id)
        client = await self.session_manager.get_authorized_client()

        if kind == BotButtonKind.START_LINK:
            parsed = parse_start_deep_link(url)
            if parsed is None:
                raise MediaNotFoundError("Invalid Telegram start deep link.", status_code=400)
            bot_username, payload = parsed
            bot_entity = await client.get_entity(bot_username)
            listen_id = int(utils.get_peer_id(bot_entity))
            videos, menu_msg, _ = await self._run_and_collect(
                client,
                listen_id,
                lambda: client.send_message(bot_entity, f"/start {payload}"),
            )
            saved_items = await self._forward_videos_to_target(client, dest_chat_id, dest_title, videos)
            return self._build_action_response(
                chat_id=listen_id,
                videos=videos,
                menu_msg=menu_msg,
                saved_items=saved_items,
                target_chat_id=dest_chat_id,
                target_chat_title=dest_title,
            )

        bot_entity = await client.get_entity(chat_id)
        listen_id = int(utils.get_peer_id(bot_entity))

        if kind == BotButtonKind.COMMAND:
            if not command:
                raise MediaNotFoundError("Missing bot command.", status_code=400)
            videos, menu_msg, _ = await self._run_and_collect(
                client,
                listen_id,
                lambda: client.send_message(bot_entity, command.strip()),
            )
            saved_items = await self._forward_videos_to_target(client, dest_chat_id, dest_title, videos)
            return self._build_action_response(
                chat_id=listen_id,
                videos=videos,
                menu_msg=menu_msg,
                saved_items=saved_items,
                target_chat_id=dest_chat_id,
                target_chat_title=dest_title,
            )

        msg = await client.get_messages(bot_entity, ids=message_id)
        if msg is None:
            raise MediaNotFoundError("Bot message no longer exists; please search again.", status_code=404)

        videos, menu_msg, cb_res = await self._run_and_collect(
            client,
            listen_id,
            lambda: msg.click(row, col),
            watched_edit_msg_id=message_id,
        )
        cb_notice = str(getattr(cb_res, "message", None) or "").strip() or None
        saved_items = await self._forward_videos_to_target(client, dest_chat_id, dest_title, videos)
        return self._build_action_response(
            chat_id=listen_id,
            videos=videos,
            menu_msg=menu_msg,
            saved_items=saved_items,
            target_chat_id=dest_chat_id,
            target_chat_title=dest_title,
            callback_notice=cb_notice,
        )
