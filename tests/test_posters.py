"""Titles read from file names, and TMDB lookups that give each video its poster."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from app.config import Settings
from app.services.cache import MediaMetadataCache
from app.services.hub_store import HubStore
from app.services.hub_sync import HubSyncService
from app.services.title_parser import PARSER_VERSION, parse_media_title
from app.services.tmdb import TmdbClient, TmdbMetadata, TmdbUnavailableError

from tests.test_ratings import _seed

FOUND = {"results": [{"id": 955916, "title": "Lift", "poster_path": "/lift.jpg", "backdrop_path": None, "genre_ids": [28], "vote_average": 6.4}]}
NOTHING = {"results": []}


# ---------------------------------------------------------------- titles


@pytest.mark.parametrize(
    ("file_name", "title", "year", "quality"),
    [
        ("@WMR_Dont.Breathe.2016.1080p.BluRay.x264.mp4", "Dont Breathe", 2016, "1080p"),
        ("@WMR Dont Breathe 2016 720p.mkv", "Dont Breathe", 2016, "720p"),
        ("@First_@Second_Avatar.2009.1080p.mkv", "Avatar", 2009, "1080p"),
        ("www.Example.com - Leo (2023) Tamil 1080p.mkv", "Leo", 2023, "1080p"),
        ("[WML] Fast.And.Furious.7.2015.720p.BluRay.x264.YIFY.mp4", "Fast And Furious 7", 2015, "720p"),
        ("Free.Guy.2021.2160p.10bit.HDR.mkv", "Free Guy", 2021, "4K"),
        # Not every tag can be told from a title by its look: TMDB sorts these out (see below).
        ("MCU_Lift_2024_TRUE_WEB_DL_1080p_AVC.mkv", "MCU Lift", 2024, "1080p"),
        # A name that is only a handle stays as it is.
        ("@OnlyHandle.mkv", "@OnlyHandle", None, None),
    ],
)
def test_uploader_tags_in_front_of_the_title(file_name: str, title: str, year, quality) -> None:
    parsed = parse_media_title(file_name)
    assert (parsed.clean_title, parsed.release_year, parsed.quality) == (title, year, quality)


# ---------------------------------------------------------------- TMDB client


def _tmdb(handler) -> tuple[TmdbClient, list[dict]]:
    asked: list[dict] = []

    def record(request: httpx.Request) -> httpx.Response:
        asked.append(dict(request.url.params))
        return handler(request)

    return TmdbClient(transport=httpx.MockTransport(record)), asked


@pytest.mark.asyncio
async def test_lookup_leaves_out_an_uploader_tag_only_with_the_year() -> None:
    client, asked = _tmdb(lambda r: httpx.Response(200, json=FOUND if r.url.params["query"] == "Lift" else NOTHING))
    meta = await client.lookup("key", "MCU Lift", 2024)
    assert meta is not None and meta.tmdb_id == 955916 and meta.leading_words_dropped == 1
    assert [(a["query"], a.get("year")) for a in asked] == [("MCU Lift", "2024"), ("MCU Lift", None), ("Lift", "2024")]

    # Without a year a shorter title could be anything: no guessing.
    client, asked = _tmdb(lambda r: httpx.Response(200, json=FOUND if r.url.params["query"] == "Lift" else NOTHING))
    assert await client.lookup("key", "MCU Lift") is None
    assert [a["query"] for a in asked] == ["MCU Lift"]

    # Leaving words out stops before only a number is left.
    client, asked = _tmdb(lambda r: httpx.Response(200, json=NOTHING))
    assert await client.lookup("key", "Jailer 2", 2026) is None
    assert [a["query"] for a in asked] == ["Jailer 2", "Jailer 2"]


@pytest.mark.asyncio
async def test_lookup_tells_no_match_from_tmdb_being_unavailable() -> None:
    client, _ = _tmdb(lambda r: httpx.Response(200, json=NOTHING))
    assert await client.lookup("key", "Nothing Like This", 2020) is None

    client, _ = _tmdb(lambda r: httpx.Response(429, headers={"Retry-After": "12"}, json={}))
    with pytest.raises(TmdbUnavailableError) as busy:
        await client.lookup("key", "Inception", 2010)
    assert busy.value.retry_after == 12

    def offline(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection reset", request=request)

    client, _ = _tmdb(offline)
    with pytest.raises(TmdbUnavailableError):
        await client.lookup("key", "Inception", 2010)

    client, _ = _tmdb(lambda r: httpx.Response(401, json={"status_message": "Invalid API key"}))
    with pytest.raises(TmdbUnavailableError):
        await client.lookup("key", "Inception", 2010)


# ---------------------------------------------------------------- library


def _service(tmp_path: Path) -> tuple[HubSyncService, HubStore]:
    store = HubStore(tmp_path / "hub.db")
    store.set_config("tmdb_api_key", "tmdb-key")
    settings = Settings(_env_file=None, data_dir=tmp_path)
    sync = HubSyncService(settings, session_manager=None, hub_store=store, metadata_cache=MediaMetadataCache(16))
    return sync, store


def _meta(**fields) -> TmdbMetadata:
    return TmdbMetadata(tmdb_id=1, media_type="movie", poster_url="https://image.tmdb.org/p.jpg", backdrop_url=None,
                        overview=None, rating=7.0, genres=[], **fields)


@pytest.mark.asyncio
async def test_unavailable_tmdb_is_tried_again_later_not_saved_as_no_match(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sync, store = _service(tmp_path)
    _seed(store, 5, "Inception")
    calls = []

    async def busy(api_key, title, release_year=None):
        calls.append(title)
        raise TmdbUnavailableError("HTTP 503")

    monkeypatch.setattr(sync.tmdb_client, "lookup", busy)
    assert await sync.enrich_pending_tmdb() == 0
    assert store.get_media_item(1, 5)["tmdb_checked"] is False
    assert sync._tmdb_paused_until is not None

    # Paused: nothing is asked until the pause is over.
    assert await sync.enrich_pending_tmdb() == 0
    assert calls == ["Inception"]

    async def found(api_key, title, release_year=None):
        return _meta()

    monkeypatch.setattr(sync.tmdb_client, "lookup", found)
    sync.resume_tmdb_lookups()  # as when a new key is saved
    assert await sync.enrich_pending_tmdb() == 1
    row = store.get_media_item(1, 5)
    assert row["tmdb_checked"] is True and row["tmdb_id"] == 1


@pytest.mark.asyncio
async def test_title_found_without_the_tag_keeps_the_shorter_name(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sync, store = _service(tmp_path)
    _seed(store, 5, "MCU Lift")

    async def found(api_key, title, release_year=None):
        return _meta(leading_words_dropped=1)

    monkeypatch.setattr(sync.tmdb_client, "lookup", found)
    assert await sync.enrich_pending_tmdb() == 1
    assert store.get_media_item(1, 5)["clean_title"] == "Lift"

    # Indexing the same file again doesn't bring the tag back.
    _seed(store, 5, "MCU Lift")
    assert store.get_media_item(1, 5)["clean_title"] == "Lift"


def test_titles_from_an_older_teleflix_are_read_again_once(tmp_path: Path) -> None:
    sync, store = _service(tmp_path)
    _seed(store, 5, "Dont Breathe")  # file "Dont Breathe.mkv"; title as an older TeleFlix read it:
    _seed(store, 6, "Inception")
    with store._connect() as conn:
        conn.execute("UPDATE hub_media SET file_name = '@WMR_Dont.Breathe.2016.1080p.mp4', clean_title = '@WMR Dont Breathe', "
                     "release_year = 2016, quality = '1080p', tmdb_checked = 1 WHERE message_id = 5")
        conn.execute("UPDATE hub_media SET file_name = 'Inception.2010.mkv', tmdb_checked = 1, tmdb_id = 27205 WHERE message_id = 6")
    _seed(store, 7, "Jailer 2")  # an earlier "no match" that was really TMDB being busy
    with store._connect() as conn:
        conn.execute("UPDATE hub_media SET file_name = 'Jailer 2 2026 720p.mkv', release_year = 2026, quality = '720p', "
                     "tmdb_checked = 1 WHERE message_id = 7")

    assert sync.refresh_parsed_titles() == 1
    fixed, matched, retried = (store.get_media_item(1, m) for m in (5, 6, 7))
    assert (fixed["clean_title"], fixed["release_year"], fixed["tmdb_checked"]) == ("Dont Breathe", 2016, False)
    assert (matched["clean_title"], matched["tmdb_id"], matched["tmdb_checked"]) == ("Inception", 27205, True)
    assert (retried["clean_title"], retried["tmdb_checked"]) == ("Jailer 2", False)
    assert store.get_config("title_parser_version") == str(PARSER_VERSION)

    # Once per version: a restart doesn't do it again.
    with store._connect() as conn:
        conn.execute("UPDATE hub_media SET tmdb_checked = 1")
    again, _ = _service(tmp_path)
    assert again.refresh_parsed_titles() == 0
    assert store.get_media_item(1, 7)["tmdb_checked"] is True
