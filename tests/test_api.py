from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from telethon.tl import types

from app.config import Settings
from app.main import create_app
from app.models import AuthState, AuthStatusResponse, UserSummary


class MockTelegramClient:
    def __init__(self, payload: bytes) -> None:
        self.payload = payload
        self.thumb_bytes = b"\xff\xd8\xff\xe0MOCKJPEG"
        self.download_thumb_calls = 0
        self.iter_download_calls = 0

        user_self = types.User(id=1, is_self=True, first_name="Me")
        channel = types.Channel(
            id=200,
            title="Private Movies",
            photo=types.ChatPhotoEmpty(),
            date=datetime(2026, 1, 1, tzinfo=timezone.utc),
            access_hash=111,
        )
        group = types.Chat(
            id=300,
            title="Friends Group",
            photo=types.ChatPhotoEmpty(),
            participants_count=5,
            date=datetime(2026, 1, 1, tzinfo=timezone.utc),
            version=1,
        )

        self._dialogs = [
            SimpleNamespace(id=1, name="Saved Messages", title="Saved Messages", entity=user_self, unread_count=0, message=None, date=None),
            SimpleNamespace(id=-1000000000200, name="Private Movies", title="Private Movies", entity=channel, unread_count=2, message=None, date=None),
            SimpleNamespace(id=-300, name="Friends Group", title="Friends Group", entity=group, unread_count=0, message=None, date=None),
        ]

        doc_video = types.Document(
            id=501,
            access_hash=123,
            file_reference=b"ref1",
            date=datetime(2026, 2, 1, tzinfo=timezone.utc),
            mime_type="video/mp4",
            size=len(payload),
            dc_id=2,
            attributes=[
                types.DocumentAttributeVideo(duration=42.0, w=1280, h=720),
                types.DocumentAttributeFilename(file_name="clip.mp4"),
            ],
            thumbs=[types.PhotoSize(type="m", w=320, h=180, size=len(self.thumb_bytes))],
        )
        doc_mkv = types.Document(
            id=502,
            access_hash=124,
            file_reference=b"ref2",
            date=datetime(2026, 2, 2, tzinfo=timezone.utc),
            mime_type="application/octet-stream",
            size=len(payload),
            dc_id=2,
            attributes=[types.DocumentAttributeFilename(file_name="film.mkv")],
            thumbs=[],
        )
        doc_pdf = types.Document(
            id=503,
            access_hash=125,
            file_reference=b"ref3",
            date=datetime(2026, 2, 3, tzinfo=timezone.utc),
            mime_type="application/pdf",
            size=1024,
            dc_id=2,
            attributes=[types.DocumentAttributeFilename(file_name="notes.pdf")],
            thumbs=[],
        )

        self._messages = [
            SimpleNamespace(id=30, date=datetime(2026, 2, 3, tzinfo=timezone.utc), media=types.MessageMediaDocument(document=doc_pdf), document=doc_pdf, message=""),
            SimpleNamespace(id=20, date=datetime(2026, 2, 2, tzinfo=timezone.utc), media=types.MessageMediaDocument(document=doc_mkv), document=doc_mkv, message="MKV upload"),
            SimpleNamespace(id=10, date=datetime(2026, 2, 1, tzinfo=timezone.utc), media=types.MessageMediaDocument(document=doc_video), document=doc_video, message="MP4 upload"),
        ]
        self._entities = {
            -1000000000200: channel,
            -300: group,
            1: user_self,
        }

    def is_connected(self) -> bool:
        return True

    async def connect(self) -> None:
        return None

    async def is_user_authorized(self) -> bool:
        return True

    async def iter_dialogs(self):
        for d in self._dialogs:
            yield d

    async def get_entity(self, chat_id: int):
        if chat_id not in self._entities:
            raise ValueError("Unknown peer")
        return self._entities[chat_id]

    async def iter_messages(self, entity, limit=100, offset_id=0):
        count = 0
        for m in self._messages:
            if offset_id and m.id >= offset_id:
                continue
            yield m
            count += 1
            if count >= limit:
                break

    async def get_messages(self, entity, ids: int):
        for m in self._messages:
            if m.id == ids:
                return m
        return None

    async def download_media(self, message, file=None, thumb=None):
        self.download_thumb_calls += 1
        return self.thumb_bytes

    def iter_download(self, media, *, offset=0, request_size=512 * 1024, chunk_size=None, file_size=None):
        self.iter_download_calls += 1
        payload = self.payload

        async def _gen():
            pos = offset
            while pos < len(payload):
                yield payload[pos : pos + request_size]
                pos += request_size

        return _gen()


def _build_test_app(tmp_path: Path, payload: bytes, stream_token: str | None = None):
    settings = Settings(data_dir=tmp_path / "data", stream_token=stream_token)
    app = create_app(settings)
    mock_client = MockTelegramClient(payload)

    async def _get_authorized_client():
        return mock_client

    async def _get_status():
        return AuthStatusResponse(
            state=AuthState.AUTHORIZED,
            has_credentials=True,
            has_session_file=True,
            phone="+15551234567",
            user=UserSummary(id=1, first_name="Test", username="tester"),
            message="Connected",
        )

    app.state.session_manager._state = AuthState.AUTHORIZED
    app.state.session_manager.get_authorized_client = _get_authorized_client  # type: ignore[method-assign]
    app.state.session_manager.get_status = _get_status  # type: ignore[method-assign]
    return app, mock_client


@pytest.mark.asyncio
async def test_chats_media_pagination_and_thumbnail_caching(tmp_path: Path) -> None:
    payload = b"0123456789" * 1000
    app, mock_client = _build_test_app(tmp_path, payload)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        index_resp = await client.get("/")
        assert index_resp.status_code == 200
        assert '<span class="logo-text">TeleFlix</span>' in index_resp.text

        health = await client.get("/api/health")
        assert health.status_code == 200
        assert health.json()["auth_state"] == "authorized"

        chats_resp = await client.get("/api/chats?chat_type=group,supergroup")
        assert chats_resp.status_code == 200
        assert [c["title"] for c in chats_resp.json()["items"]] == ["Friends Group"]

        # Page 1: limit=1 returns msg 20 (MKV document, skipping PDF msg 30)
        page1 = await client.get("/api/chats/-1000000000200/media?limit=1")
        assert page1.status_code == 200
        p1_json = page1.json()
        assert len(p1_json["items"]) == 1
        assert p1_json["items"][0]["message_id"] == 20
        assert p1_json["items"][0]["resolved_mime_type"] == "video/x-matroska"
        assert p1_json["items"][0]["browser_playable"] is False
        assert p1_json["has_more"] is True
        assert p1_json["next_offset_id"] == 20

        # Page 2: offset_id=20 returns msg 10 (MP4 native video)
        page2 = await client.get("/api/chats/-1000000000200/media?limit=1&offset_id=20")
        assert page2.status_code == 200
        p2_json = page2.json()
        assert len(p2_json["items"]) == 1
        assert p2_json["items"][0]["message_id"] == 10
        assert p2_json["items"][0]["browser_playable"] is True

        # Zero video payloads downloaded while building library
        assert mock_client.iter_download_calls == 0

        # Lazy thumbnail fetch + cache hit
        t1 = await client.get("/api/chats/-1000000000200/messages/10/thumbnail")
        t2 = await client.get("/api/chats/-1000000000200/messages/10/thumbnail")
        assert t1.status_code == 200 and t1.content == mock_client.thumb_bytes
        assert t2.status_code == 200 and t2.content == mock_client.thumb_bytes
        assert mock_client.download_thumb_calls == 1


@pytest.mark.asyncio
async def test_http_range_head_206_200_416_and_token(tmp_path: Path) -> None:
    payload = bytes((i % 256 for i in range(20_000)))
    app, mock_client = _build_test_app(tmp_path, payload, stream_token="secret123")

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        # Missing token rejected
        denied = await client.get("/api/stream/-1000000000200/10")
        assert denied.status_code == 403

        # HEAD does not invoke iter_download
        head = await client.head("/stream/-1000000000200/10/clip.mp4?token=secret123")
        assert head.status_code == 200
        assert head.headers["accept-ranges"] == "bytes"
        assert head.headers["content-length"] == str(len(payload))
        assert head.headers["content-type"] == "video/mp4"
        assert mock_client.iter_download_calls == 0

        # 206 Partial Content
        part = await client.get(
            "/stream/-1000000000200/10/clip.mp4?token=secret123",
            headers={"Range": "bytes=5000-5999"},
        )
        assert part.status_code == 206
        assert part.headers["content-range"] == f"bytes 5000-5999/{len(payload)}"
        assert part.headers["content-length"] == "1000"
        assert part.content == payload[5000:6000]

        # 416 Range Not Satisfiable
        bad_range = await client.get(
            "/api/stream/-1000000000200/10?token=secret123",
            headers={"Range": "bytes=999999-"},
        )
        assert bad_range.status_code == 416
        assert bad_range.headers["content-range"] == f"bytes */{len(payload)}"

        # 200 Full stream
        full = await client.get("/api/stream/-1000000000200/10?token=secret123")
        assert full.status_code == 200
        assert full.content == payload


@pytest.mark.asyncio
async def test_open_in_local_vlc_endpoint(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    payload = b"0123456789" * 100
    app, _ = _build_test_app(tmp_path, payload, stream_token="secret123")

    launched: list[tuple] = []

    class FakeProc:
        async def wait(self) -> int:
            return 0

    async def fake_exec(*args, **kwargs):
        launched.append(args)
        return FakeProc()

    monkeypatch.setattr("app.routers.stream._find_vlc_executable_or_app", lambda: ("open", ["-a", "/Applications/VLC.app"]))
    monkeypatch.setattr("app.routers.stream.asyncio.create_subprocess_exec", fake_exec)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:8000") as client:
        resp = await client.post("/api/stream/-1000000000200/10/open-vlc?token=secret123")
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "launched"
        assert body["stream_url"] == "http://127.0.0.1:8000/stream/-1000000000200/10/clip.mp4?token=secret123"
        assert launched == [
            ("open", "-a", "/Applications/VLC.app", "http://127.0.0.1:8000/stream/-1000000000200/10/clip.mp4?token=secret123")
        ]


@pytest.mark.asyncio
async def test_network_info_and_pwa_manifest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    app, _ = _build_test_app(tmp_path, b"hello")
    monkeypatch.setattr("app.routers.health._detect_lan_ipv4", lambda: "192.168.1.42")
    monkeypatch.setattr("app.routers.health._detect_mdns_hostname", lambda: "My-Mac.local")

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:8000") as client:
        info = await client.get("/api/network-info")
        assert info.status_code == 200
        body = info.json()
        assert body["port"] == 8000
        assert body["lan_ip"] == "192.168.1.42"
        assert body["lan_url"] == "http://192.168.1.42:8000"
        assert body["mdns_url"] == "http://My-Mac.local:8000"
        assert body["recommended_url"] in {"http://My-Mac.local:8000", "http://192.168.1.42:8000"}

        manifest = await client.get("/static/manifest.json")
        assert manifest.status_code == 200
        mj = manifest.json()
        assert mj["name"] == "TeleFlix"
        assert mj["display"] == "standalone"
        assert mj["start_url"] == "/"

        icon = await client.get("/static/icon-192.png")
        assert icon.status_code == 200
        assert icon.content[:4] == b"\x89PNG"
