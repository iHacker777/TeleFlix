from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from telethon.tl import types

from app.config import Settings
from app.main import create_app
from app.models import AuthState, BotButtonKind
from app.services.bot_search import extract_bot_buttons, parse_start_deep_link


def test_parse_start_deep_link_and_extract_buttons() -> None:
    assert parse_start_deep_link("https://t.me/MovieFileBot?start=file_99") == ("MovieFileBot", "file_99")
    assert parse_start_deep_link("tg://resolve?domain=MovieFileBot&start=abc") == ("MovieFileBot", "abc")
    assert parse_start_deep_link("https://example.com/page") is None

    markup = types.ReplyInlineMarkup(
        rows=[
            types.KeyboardInlineButtonRow(
                buttons=[
                    types.KeyboardInlineButton(
                        text="Leo (2023) 1080p",
                        type=types.InlineButtonTypeCallback(data=b"get:1"),
                    ),
                    types.KeyboardInlineButton(
                        text="Get File",
                        type=types.InlineButtonTypeUrl(url="https://t.me/FileBot?start=dl_1"),
                    ),
                    types.KeyboardInlineButton(
                        text="Channel",
                        type=types.InlineButtonTypeUrl(url="https://t.me/somechannel"),
                    ),
                ]
            )
        ]
    )
    msg = SimpleNamespace(id=10, message="Choose quality:", reply_markup=markup)
    btns = extract_bot_buttons(msg)
    assert [b.kind for b in btns] == [BotButtonKind.CALLBACK, BotButtonKind.START_LINK, BotButtonKind.URL]
    assert btns[0].text == "Leo (2023) 1080p"

    cmd_msg = SimpleNamespace(id=11, message="Results:\n/get_101 - Leo 1080p\n/get_102 - Leo 720p", reply_markup=None)
    cmd_btns = extract_bot_buttons(cmd_msg)
    assert [b.command for b in cmd_btns] == ["/get_101", "/get_102"]
    assert all(b.kind == BotButtonKind.COMMAND for b in cmd_btns)


@pytest.mark.asyncio
async def test_bot_search_click_and_auto_forward_flow(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path / "data")
    app = create_app(settings)

    now = datetime(2026, 3, 1, tzinfo=timezone.utc)
    bot_user = types.User(id=777, bot=True, first_name="MovieFinder", username="MovieFinderBot")
    hub_channel = types.Channel(id=200, title="My Movie Hub", photo=types.ChatPhotoEmpty(), date=now, access_hash=1)
    hub_chat_id = -1000000000200

    doc = types.Document(
        id=9901,
        access_hash=55,
        file_reference=b"ref",
        date=now,
        mime_type="video/mp4",
        size=1024 * 1024 * 50,
        dc_id=2,
        attributes=[
            types.DocumentAttributeFilename(file_name="Leo.2023.1080p.mp4"),
            types.DocumentAttributeVideo(duration=7200.0, w=1920, h=1080),
        ],
        thumbs=[],
    )
    delivered_video = SimpleNamespace(
        id=503,
        out=False,
        date=now,
        media=types.MessageMediaDocument(document=doc),
        document=doc,
        message="Leo (2023)",
    )

    class FakeBotMessage:
        def __init__(self, msg_id: int, text: str, markup, client_ref) -> None:
            self.id = msg_id
            self.out = False
            self.date = now
            self.message = text
            self.reply_markup = markup
            self.media = None
            self.document = None
            self._client = client_ref

        async def click(self, row: int, col: int):
            self._client.clicked.append((self.id, row, col))
            await self._client._emit_new(delivered_video)
            return SimpleNamespace(message="Sent file!")

    class FakeBotClient:
        def __init__(self) -> None:
            self.handlers: list[tuple] = []
            self.clicked: list[tuple[int, int, int]] = []
            self.forwarded: list[tuple[int, bool]] = []
            self.bot_msg: FakeBotMessage | None = None
            self.next_id = 500
            self.channel_msgs: list = []

        def add_event_handler(self, callback, builder=None):
            self.handlers.append((callback, builder))

        def remove_event_handler(self, callback, builder=None):
            self.handlers = [(cb, b) for (cb, b) in self.handlers if cb != callback]

        async def _emit_new(self, msg):
            for cb, _ in list(self.handlers):
                await cb(SimpleNamespace(chat_id=777, message=msg))

        async def iter_dialogs(self):
            yield SimpleNamespace(id=777, name="MovieFinder", title="MovieFinder", entity=bot_user)
            yield SimpleNamespace(id=hub_chat_id, name="My Movie Hub", title="My Movie Hub", entity=hub_channel)

        async def get_entity(self, peer):
            if peer in ("@MovieFinderBot", "MovieFinderBot", 777):
                return bot_user
            if peer == hub_chat_id:
                return hub_channel
            raise ValueError(f"Unknown peer {peer}")

        async def iter_messages(self, entity, limit=100, **kwargs):
            for m in self.channel_msgs:
                yield m

        async def send_message(self, entity, text: str):
            self.next_id += 1
            sent = SimpleNamespace(id=self.next_id, out=True)
            if text.startswith("/start "):
                await self._emit_new(delivered_video)
                return sent
            markup = types.ReplyInlineMarkup(
                rows=[
                    types.KeyboardInlineButtonRow(
                        buttons=[
                            types.KeyboardInlineButton(
                                text="Leo (2023) 1080p",
                                type=types.InlineButtonTypeCallback(data=b"dl:1"),
                            ),
                            types.KeyboardInlineButton(
                                text="Direct Link",
                                type=types.InlineButtonTypeUrl(url="https://t.me/MovieFinderBot?start=file99"),
                            ),
                        ]
                    )
                ]
            )
            self.bot_msg = FakeBotMessage(self.next_id + 1, f"Results for {text}", markup, self)
            await self._emit_new(self.bot_msg)
            return sent

        async def get_messages(self, entity, ids: int):
            if self.bot_msg and ids == self.bot_msg.id:
                return self.bot_msg
            return None

        async def forward_messages(self, entity, messages, drop_author: bool = False):
            self.forwarded.append((entity.id, drop_author))
            copied = SimpleNamespace(
                id=888,
                date=now,
                media=doc and types.MessageMediaDocument(document=doc),
                document=doc,
                message="Leo (2023)",
            )
            self.channel_msgs.append(copied)
            return [copied]

    fake_client = FakeBotClient()

    async def _auth_client():
        return fake_client

    app.state.session_manager._state = AuthState.AUTHORIZED
    app.state.session_manager.get_authorized_client = _auth_client  # type: ignore[method-assign]

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        # Configure a TeleFlix destination channel first
        setup = await client.post("/api/hub/setup", json={"source_ids": [hub_chat_id]})
        assert setup.status_code == 200

        bots = await client.get("/api/hub/bots")
        assert bots.status_code == 200
        assert bots.json()[0]["username"] == "MovieFinderBot"

        cfg_res = await client.put(
            "/api/hub/bot-config",
            json={"bot_peer": "MovieFinderBot", "target_chat_id": hub_chat_id},
        )
        assert cfg_res.status_code == 200
        assert cfg_res.json()["bot_peer"] == "@MovieFinderBot"
        assert cfg_res.json()["target_chat_id"] == hub_chat_id

        search_res = await client.post("/api/hub/bot-search", json={"query": "Leo 2023"})
        assert search_res.status_code == 200
        sj = search_res.json()
        assert sj["status"] == "options"
        assert len(sj["message"]["buttons"]) == 2
        assert sj["message"]["buttons"][0]["text"] == "Leo (2023) 1080p"

        click_res = await client.post(
            "/api/hub/bot-click",
            json={
                "chat_id": sj["message"]["chat_id"],
                "message_id": sj["message"]["message_id"],
                "row": 0,
                "col": 0,
                "kind": "callback",
            },
        )
        assert click_res.status_code == 200
        cj = click_res.json()
        assert cj["status"] == "saved"
        assert cj["callback_notice"] == "Sent file!"
        assert len(cj["saved_items"]) == 1
        assert cj["saved_items"][0]["file_name"] == "Leo.2023.1080p.mp4"
        assert fake_client.forwarded == [(200, True)]

        # Also verify deep-link start button auto-forwards cleanly
        start_click = await client.post(
            "/api/hub/bot-click",
            json={
                "chat_id": sj["message"]["chat_id"],
                "message_id": sj["message"]["message_id"],
                "row": 0,
                "col": 1,
                "kind": "start_link",
                "url": "https://t.me/MovieFinderBot?start=file99",
            },
        )
        assert start_click.status_code == 200
        assert start_click.json()["status"] == "saved"

        # Newly forwarded movie appears immediately in the TeleFlix library
        lib = await client.get("/api/hub/library")
        assert lib.status_code == 200
        assert lib.json()["total"] == 1
        assert lib.json()["items"][0]["clean_title"] == "Leo"
