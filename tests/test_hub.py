from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from telethon import errors
from telethon.tl import types

from app.config import Settings
from app.main import create_app
from app.models import AuthState, AuthStatusResponse, UserSummary
from app.services.title_parser import parse_media_title
from app.services.tmdb import TmdbMetadata


class FakeHubTelegramClient:
    def __init__(self) -> None:
        self.iter_download_calls = 0
        self.handlers: list[tuple] = []

        self.channel = types.Channel(
            id=200,
            title="TeleFlix",
            photo=types.ChatPhotoEmpty(),
            date=datetime(2026, 1, 1, tzinfo=timezone.utc),
            access_hash=111,
        )
        self.group = types.Chat(
            id=300,
            title="Anime Vault",
            photo=types.ChatPhotoEmpty(),
            participants_count=4,
            date=datetime(2026, 1, 1, tzinfo=timezone.utc),
            version=1,
        )
        self._entities = {
            -1000000000200: self.channel,
            -300: self.group,
        }

        doc1 = types.Document(
            id=1001,
            access_hash=1,
            file_reference=b"r1",
            date=datetime(2026, 3, 1, tzinfo=timezone.utc),
            mime_type="application/octet-stream",
            size=2_000_000_000,
            dc_id=2,
            attributes=[
                types.DocumentAttributeFilename(file_name="Inception.2010.1080p.BluRay.x264.mkv"),
                types.DocumentAttributeVideo(duration=8880.0, w=1920, h=1080),
            ],
            thumbs=[types.PhotoSize(type="m", w=320, h=180, size=1000)],
        )
        doc2 = types.Document(
            id=1002,
            access_hash=2,
            file_reference=b"r2",
            date=datetime(2026, 3, 2, tzinfo=timezone.utc),
            mime_type="video/mp4",
            size=500_000_000,
            dc_id=2,
            attributes=[
                types.DocumentAttributeFilename(file_name="Dune.2021.2160p.WEB-DL.HEVC.mp4"),
                types.DocumentAttributeVideo(duration=9300.0, w=3840, h=2160),
            ],
            thumbs=[],
        )
        doc3 = types.Document(
            id=1003,
            access_hash=3,
            file_reference=b"r3",
            date=datetime(2026, 3, 3, tzinfo=timezone.utc),
            mime_type="video/mp4",
            size=300_000_000,
            dc_id=2,
            attributes=[
                types.DocumentAttributeFilename(file_name="Akira.1988.1080p.mp4"),
                types.DocumentAttributeVideo(duration=7440.0, w=1920, h=1080),
            ],
            thumbs=[],
        )

        self._messages_by_chat = {
            -1000000000200: [
                SimpleNamespace(id=12, date=doc2.date, media=types.MessageMediaDocument(document=doc2), document=doc2, message="#SciFi"),
                SimpleNamespace(id=11, date=doc1.date, media=types.MessageMediaDocument(document=doc1), document=doc1, message="#Thriller"),
            ],
            -300: [
                SimpleNamespace(
                    id=21,
                    date=doc3.date,
                    media=types.MessageMediaDocument(document=doc3),
                    document=doc3,
                    message="#Anime",
                ),
                SimpleNamespace(
                    id=20,
                    date=doc3.date,
                    media=types.MessageMediaPhoto(
                        photo=types.Photo(
                            id=888,
                            access_hash=88,
                            file_reference=b"p1",
                            date=doc3.date,
                            sizes=[],
                            dc_id=2,
                        )
                    ),
                    document=None,
                    message="",
                ),
            ],
        }
        self.downloaded_photos: int = 0

    def add_event_handler(self, callback, event=None) -> None:
        self.handlers.append((callback, event))

    async def get_entity(self, chat_id: int):
        if chat_id not in self._entities:
            raise ValueError(f"Unknown chat {chat_id}")
        return self._entities[chat_id]

    async def get_messages(self, entity, ids: int):
        cid = -1000000000200 if entity is self.channel else -300
        for msg in self._messages_by_chat[cid]:
            if msg.id == ids:
                return msg
        return None

    async def download_media(self, message, file=None, thumb=None):
        self.downloaded_photos += 1
        return b"\xff\xd8\xff\xe0POSTER_JPEG"

    async def iter_messages(self, entity, limit=300, min_id=0, offset_id=0):
        cid = -1000000000200 if entity is self.channel else -300
        for msg in self._messages_by_chat[cid]:
            if min_id and msg.id <= min_id:
                continue
            if offset_id and msg.id >= offset_id:
                continue
            yield msg


def _make_hub_app(tmp_path: Path):
    settings = Settings(_env_file=None, data_dir=tmp_path / "data")
    app = create_app(settings)
    fake_client = FakeHubTelegramClient()

    async def _get_auth_client():
        return fake_client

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
    app.state.session_manager.get_authorized_client = _get_auth_client  # type: ignore[method-assign]
    app.state.session_manager.get_status = _get_status  # type: ignore[method-assign]
    return app, fake_client


def test_title_parser_movies_series_and_hashtags() -> None:
    m1 = parse_media_title("Inception.2010.1080p.BluRay.x264.mkv", "#Thriller #Action")
    assert m1.clean_title == "Inception"
    assert m1.release_year == 2010
    assert m1.quality == "1080p"
    assert "#Thriller" in m1.tags
    assert "#Action" in m1.tags

    m2 = parse_media_title("Severance.S01E03.2160p.WEB-DL.HEVC.mkv", "#Sci_Fi")
    assert m2.clean_title == "Severance S01E03"
    assert m2.quality == "4K"
    assert "S01E03" in m2.tags
    assert "#Sci Fi" in m2.tags


@pytest.mark.asyncio
async def test_hub_setup_switch_channels_progress_and_watchlist(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.services.preview_extractor.find_ffmpeg", lambda: None)
    app, fake_client = _make_hub_app(tmp_path)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        # Initial state: onboarding not completed
        s0 = await client.get("/api/hub/state")
        assert s0.status_code == 200
        assert s0.json()["setup_completed"] is False

        # Empty setup rejected
        bad_setup = await client.post("/api/hub/setup", json={"source_ids": []})
        assert bad_setup.status_code == 400

        # Complete setup with TeleFlix channel
        setup = await client.post("/api/hub/setup", json={"source_ids": [-1000000000200]})
        assert setup.status_code == 200
        assert setup.json()["total_items"] == 2
        assert fake_client.iter_download_calls == 0

        # Check Netflix library payload
        lib1 = await client.get("/api/hub/library")
        assert lib1.status_code == 200
        l1 = lib1.json()
        assert l1["setup_completed"] is True
        assert l1["total"] == 2
        assert l1["hero"]["clean_title"] == "Inception"  # has thumbnail

        # Save progress & watchlist on Inception (msg 11)
        prog = await client.post(
            "/api/hub/media/-1000000000200/11/progress",
            json={"position_seconds": 1200.0, "duration_seconds": 8880.0},
        )
        assert prog.status_code == 200

        wl = await client.post(
            "/api/hub/media/-1000000000200/11/watchlist",
            json={"in_watchlist": True},
        )
        assert wl.status_code == 200

        trk = await client.post(
            "/api/hub/media/-1000000000200/11/tracks",
            json={"audio_idx": 1, "subtitle_idx": -1},
        )
        assert trk.status_code == 200

        lib2 = await client.get("/api/hub/library")
        l2 = lib2.json()
        assert len(l2["continue_watching"]) == 1
        assert l2["continue_watching"][0]["clean_title"] == "Inception"
        assert l2["continue_watching"][0]["selected_audio_idx"] == 1
        assert l2["continue_watching"][0]["selected_subtitle_idx"] == -1
        assert len(l2["watchlist"]) == 1

        # Settings update: add Anime Vault (-300) alongside TeleFlix
        add_src = await client.put("/api/hub/sources", json={"source_ids": [-1000000000200, -300]})
        assert add_src.status_code == 200
        assert add_src.json()["total_items"] == 3

        # Settings update: switch exclusively to Anime Vault (removes TeleFlix items automatically)
        switch_src = await client.put("/api/hub/sources", json={"source_ids": [-300]})
        assert switch_src.status_code == 200
        assert switch_src.json()["total_items"] == 1

        lib3 = await client.get("/api/hub/library")
        l3 = lib3.json()
        assert l3["total"] == 1
        assert l3["items"][0]["clean_title"] == "Akira"
        assert l3["items"][0]["poster_message_id"] == 20
        assert l3["items"][0]["preview_url"] == "/api/hub/media/-300/21/preview"
        assert len(l3["sources"]) == 1
        assert l3["sources"][0]["title"] == "Anime Vault"

        # Adjacent Telegram poster preview + disk caching
        p1 = await client.get("/api/hub/media/-300/21/preview")
        p2 = await client.get("/api/hub/media/-300/21/preview")
        assert p1.status_code == 200 and p1.content == b"\xff\xd8\xff\xe0POSTER_JPEG"
        assert p2.status_code == 200 and p2.content == b"\xff\xd8\xff\xe0POSTER_JPEG"
        assert fake_client.downloaded_photos == 1


@pytest.mark.asyncio
async def test_tmdb_enrichment_and_ffmpeg_preview_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app, _ = _make_hub_app(tmp_path)

    async def fake_tmdb_lookup(api_key: str, title: str, release_year=None):
        return TmdbMetadata(
            tmdb_id=27205,
            media_type="movie",
            poster_url="https://image.tmdb.org/t/p/w500/inception.jpg",
            backdrop_url="https://image.tmdb.org/t/p/w1280/inception_bg.jpg",
            overview="A thief who steals corporate secrets through dream-sharing.",
            rating=8.4,
            genres=["Action", "Sci-Fi"],
        )

    monkeypatch.setattr(app.state.hub_sync.tmdb_client, "lookup", fake_tmdb_lookup)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        await client.post("/api/hub/setup", json={"source_ids": [-1000000000200]})
        res = await client.put("/api/hub/settings", json={"tmdb_api_key": "test_tmdb_key"})
        assert res.status_code == 200
        assert res.json()["tmdb_configured"] is True

        lib = await client.get("/api/hub/library")
        data = lib.json()
        assert data["hero"]["tmdb_id"] == 27205
        assert data["hero"]["tmdb_rating"] == 8.4
        assert "Action" in [r["title"] for r in data["rows"]]

        # Verify ffmpeg frame fallback for msg 12 (no Telegram thumbnail, no adjacent poster)
        monkeypatch.setattr("app.services.preview_extractor.find_ffmpeg", lambda: "/opt/homebrew/bin/ffmpeg")

        async def fake_run_ffmpeg(ffmpeg_bin: str, stream_url: str, seek_seconds: int):
            return b"\xff\xd8\xff\xe0FFMPEG_FRAME"

        monkeypatch.setattr("app.services.preview_extractor.PreviewExtractor._run_ffmpeg", staticmethod(fake_run_ffmpeg))
        frame = await client.get("/api/hub/media/-1000000000200/12/preview")
        assert frame.status_code == 200
        assert frame.content == b"\xff\xd8\xff\xe0FFMPEG_FRAME"


@pytest.mark.asyncio
async def test_configure_sources_skips_inaccessible_private_channels(tmp_path: Path) -> None:
    app, fake_client = _make_hub_app(tmp_path)
    orig_get_entity = fake_client.get_entity

    async def get_entity_with_private_err(chat_id: int):
        if chat_id == -1005994295858:
            raise errors.ChannelPrivateError(request=None)
        return await orig_get_entity(chat_id)

    fake_client.get_entity = get_entity_with_private_err  # type: ignore[method-assign]

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        res = await client.put(
            "/api/hub/sources",
            json={"source_ids": [-1005994295858, -1000000000200]},
        )
        assert res.status_code == 200
        body = res.json()
        assert [s["chat_id"] for s in body["sources"]] == [-1000000000200]
        assert body["total_items"] >= 1
