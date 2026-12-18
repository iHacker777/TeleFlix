from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from app.services.hub_store import HubStore
from app.services.hub_sync import _ratings_due
from app.services.omdb import OmdbClient, OmdbError, OmdbKeyError, OmdbRatings
from app.services.tmdb import TmdbMetadata

from tests.test_hub import _make_hub_app

OMDB_FOUND = {
    "Title": "Inception",
    "imdbID": "tt1375666",
    "imdbRating": "8.8",
    "Ratings": [
        {"Source": "Internet Movie Database", "Value": "8.8/10"},
        {"Source": "Rotten Tomatoes", "Value": "87%"},
        {"Source": "Metacritic", "Value": "74/100"},
    ],
    "tomatoURL": "https://www.rottentomatoes.com/m/inception/",
    "Response": "True",
}


def _omdb(handler) -> OmdbClient:
    return OmdbClient(transport=httpx.MockTransport(handler))


# ---------------------------------------------------------------- OMDb client


@pytest.mark.asyncio
async def test_omdb_lookup_reads_imdb_and_rotten_tomatoes() -> None:
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(request.url.params)
        assert request.url.scheme == "https"
        return httpx.Response(200, json=OMDB_FOUND)

    result = await _omdb(handler).lookup("key123", "tt1375666")
    assert result == OmdbRatings(
        imdb_id="tt1375666",
        imdb_rating=8.8,
        rt_score=87,
        rt_url="https://www.rottentomatoes.com/m/inception/",
    )
    assert seen == {"apikey": "key123", "i": "tt1375666", "tomatoes": "true"}


@pytest.mark.asyncio
async def test_omdb_lookup_handles_missing_ratings_and_rejects_odd_links() -> None:
    body = {
        **OMDB_FOUND,
        "imdbRating": "N/A",
        "Ratings": [{"Source": "Rotten Tomatoes", "Value": "N/A"}],
        "tomatoURL": "https://www.rottentomatoes.com/m/inception/",
    }
    result = await _omdb(lambda r: httpx.Response(200, json=body)).lookup("k", "tt1375666")
    assert result is not None
    assert (result.imdb_rating, result.rt_score, result.rt_url) == (None, None, None)

    for bad_url in ("javascript:alert(1)", "https://evil.example/m/inception", "http://www.rottentomatoes.com/m/x"):
        body = {**OMDB_FOUND, "tomatoURL": bad_url}
        result = await _omdb(lambda r, b=body: httpx.Response(200, json=b)).lookup("k", "tt1375666")
        assert result is not None and result.rt_score == 87 and result.rt_url is None


@pytest.mark.asyncio
async def test_omdb_lookup_not_found_and_bad_ids() -> None:
    not_found = {"Response": "False", "Error": "Incorrect IMDb ID."}
    assert await _omdb(lambda r: httpx.Response(200, json=not_found)).lookup("k", "tt9999999") is None

    def never_called(request: httpx.Request) -> httpx.Response:
        raise AssertionError("no request expected")

    assert await _omdb(never_called).lookup("k", "not-an-id") is None
    assert await _omdb(never_called).lookup("", "tt1375666") is None


@pytest.mark.asyncio
async def test_omdb_key_and_network_errors() -> None:
    bad = {"Response": "False", "Error": "Invalid API key!"}
    with pytest.raises(OmdbKeyError) as invalid:
        await _omdb(lambda r: httpx.Response(401, json=bad)).lookup("k", "tt1375666")
    assert invalid.value.reason == "invalid_key"

    limit = {"Response": "False", "Error": "Request limit reached!"}
    with pytest.raises(OmdbKeyError) as limited:
        await _omdb(lambda r: httpx.Response(401, json=limit)).check_key("k")
    assert limited.value.reason == "limit_reached"

    def offline(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("offline")

    with pytest.raises(OmdbError) as down:
        await _omdb(offline).lookup("k", "tt1375666")
    assert not isinstance(down.value, OmdbKeyError)

    with pytest.raises(OmdbError):
        await _omdb(lambda r: httpx.Response(503, text="busy")).lookup("k", "tt1375666")


# ---------------------------------------------------------------- storage and timing


def _seed(store: HubStore, message_id: int, title: str = "Inception") -> None:
    store.upsert_media_items(
        [
            {
                "chat_id": 1,
                "message_id": message_id,
                "chat_name": "Films",
                "file_name": f"{title}.mkv",
                "clean_title": title,
                "release_year": 2010,
                "quality": None,
                "tags_json": "[]",
                "file_size": 1,
                "mime_type": "video/x-matroska",
                "resolved_mime_type": "video/x-matroska",
                "upload_date": "2026-01-01T00:00:00+00:00",
                "duration_seconds": None,
                "width": None,
                "height": None,
                "caption": None,
                "has_thumbnail": 0,
                "is_document": 1,
                "browser_playable": 0,
                "streaming_note": None,
            }
        ]
    )


def _match(store: HubStore, message_id: int, tmdb_id: int, media_type: str = "movie") -> None:
    store.update_tmdb_metadata(
        1,
        message_id,
        tmdb_id=tmdb_id,
        tmdb_media_type=media_type,
        tmdb_poster_url=None,
        tmdb_backdrop_url=None,
        tmdb_overview=None,
        tmdb_rating=7.0,
        tmdb_genres=[],
    )


def test_ratings_are_forgotten_when_the_tmdb_match_changes(tmp_path: Path) -> None:
    store = HubStore(tmp_path / "hub.db")
    _seed(store, 5)
    _match(store, 5, 27205)
    store.update_ratings([(1, 5)], imdb_id="tt1375666", imdb_rating=8.8, rt_score=87, rt_url=None)

    _match(store, 5, 27205)  # same title again: ratings stay
    row = store.get_media_item(1, 5)
    assert (row["imdb_id"], row["imdb_rating"], row["rt_score"]) == ("tt1375666", 8.8, 87)
    assert row["ratings_checked_at"]

    _match(store, 5, 99999)  # a different title: its ratings must be looked up afresh
    row = store.get_media_item(1, 5)
    assert row["tmdb_id"] == 99999
    assert (row["imdb_id"], row["imdb_rating"], row["rt_score"], row["ratings_checked_at"]) == (None, None, None, None)

    _match(store, 5, 99999, media_type="tv")  # same number, but a series: different title
    assert store.get_media_item(1, 5)["ratings_checked_at"] is None


def test_existing_databases_gain_the_ratings_columns(tmp_path: Path) -> None:
    import sqlite3

    db = tmp_path / "hub.db"
    with sqlite3.connect(db) as conn:
        conn.execute(
            "CREATE TABLE hub_media (chat_id INTEGER, message_id INTEGER, upload_date TEXT, "
            "last_watched_at TEXT, tmdb_rating REAL, PRIMARY KEY (chat_id, message_id))"
        )
    HubStore(db)
    with sqlite3.connect(db) as conn:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(hub_media)")}
    assert {"imdb_id", "imdb_rating", "rt_score", "rt_url", "ratings_checked_at"} <= cols


def test_ratings_refresh_timing() -> None:
    now = datetime(2026, 12, 18, tzinfo=timezone.utc)

    def checked(days: float) -> str:
        return (now - timedelta(days=days)).isoformat()

    assert _ratings_due({}, now)
    recent = {"release_year": 2026, "imdb_rating": 7.0}
    assert not _ratings_due({**recent, "ratings_checked_at": checked(2)}, now)
    assert _ratings_due({**recent, "ratings_checked_at": checked(3)}, now)
    older = {"release_year": 1999, "imdb_rating": 7.0}
    assert not _ratings_due({**older, "ratings_checked_at": checked(29)}, now)
    assert _ratings_due({**older, "ratings_checked_at": checked(30)}, now)
    unknown_year = {"release_year": None, "rt_score": 50}
    assert not _ratings_due({**unknown_year, "ratings_checked_at": checked(13)}, now)
    assert _ratings_due({**unknown_year, "ratings_checked_at": checked(14)}, now)
    not_found = {"release_year": 1999}
    assert not _ratings_due({**not_found, "ratings_checked_at": checked(6)}, now)
    assert _ratings_due({**not_found, "ratings_checked_at": checked(7)}, now)


# ---------------------------------------------------------------- through the app


def _fake_metadata(monkeypatch: pytest.MonkeyPatch, app) -> dict[str, int]:
    calls = {"external_ids": 0, "omdb": 0}
    tmdb_ids = {"Inception": 27205, "Dune": 438631, "Akira": 149}
    imdb_ids = {27205: "tt1375666", 438631: "tt1160419"}  # Akira: TMDB has no IMDb link

    async def fake_lookup(api_key: str, title: str, release_year=None):
        return TmdbMetadata(
            tmdb_id=tmdb_ids[title],
            media_type="movie",
            poster_url=None,
            backdrop_url=None,
            overview=None,
            rating=7.5,
            genres=[],
        )

    async def fake_imdb_id(api_key: str, tmdb_id: int, media_type: str):
        calls["external_ids"] += 1
        return imdb_ids.get(tmdb_id)

    async def fake_omdb_lookup(api_key: str, imdb_id: str):
        calls["omdb"] += 1
        if imdb_id == "tt1375666":
            return OmdbRatings(imdb_id, 8.8, 87, "https://www.rottentomatoes.com/m/inception")
        return OmdbRatings(imdb_id, 6.0, None, None)  # Dune: IMDb only

    async def fake_check_key(api_key: str) -> None:
        if api_key != "good-omdb-key":
            raise OmdbKeyError("Invalid API key!")

    sync = app.state.hub_sync
    monkeypatch.setattr(sync.tmdb_client, "lookup", fake_lookup)
    monkeypatch.setattr(sync.tmdb_client, "imdb_id", fake_imdb_id)
    monkeypatch.setattr(sync.omdb_client, "lookup", fake_omdb_lookup)
    monkeypatch.setattr(sync.omdb_client, "check_key", fake_check_key)
    return calls


@pytest.mark.asyncio
async def test_ratings_flow_through_settings_and_library(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    app, _ = _make_hub_app(tmp_path)
    calls = _fake_metadata(monkeypatch, app)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        await client.post("/api/hub/setup", json={"source_ids": [-1000000000200, -300]})

        # An OMDb key alone can't identify titles yet.
        state = (await client.put("/api/hub/settings", json={"omdb_api_key": "good-omdb-key"})).json()
        assert state["omdb_configured"] is True and state["ratings_status"] == "needs_tmdb"

        # A wrong key is refused with a plain message and isn't saved.
        bad = await client.put("/api/hub/settings", json={"omdb_api_key": "typo"})
        assert bad.status_code == 400
        assert "OMDb didn't accept that key" in bad.json()["detail"]

        # Adding the TMDB key leaves the OMDb key alone and fills in the ratings.
        state = (await client.put("/api/hub/settings", json={"tmdb_api_key": "tmdb-key"})).json()
        assert state["tmdb_configured"] is True and state["omdb_configured"] is True
        assert state["ratings_status"] == "ok"
        assert calls == {"external_ids": 3, "omdb": 2}

        items = {i["clean_title"]: i for i in (await client.get("/api/hub/library")).json()["items"]}
        inception, dune, akira = items["Inception"], items["Dune"], items["Akira"]
        assert (inception["imdb_rating"], inception["rt_score"]) == (8.8, 87)
        assert inception["imdb_url"] == "https://www.imdb.com/title/tt1375666/"
        assert inception["rt_url"] == "https://www.rottentomatoes.com/m/inception"
        assert inception["tmdb_url"] == "https://www.themoviedb.org/movie/27205"
        assert (dune["imdb_rating"], dune["rt_score"], dune["rt_url"]) == (6.0, None, None)
        assert akira["imdb_id"] is None and akira["imdb_url"] is None and akira["tmdb_rating"] == 7.5

        # Nothing is looked up again until it's due.
        await app.state.hub_sync.enrich_pending_ratings()
        assert calls == {"external_ids": 3, "omdb": 2}

        # Removing the OMDb key leaves the TMDB key in place.
        state = (await client.put("/api/hub/settings", json={"omdb_api_key": None})).json()
        assert state["omdb_configured"] is False and state["tmdb_configured"] is True
        assert state["ratings_status"] is None

    await app.state.hub_sync.stop_ratings_refresh()


@pytest.mark.asyncio
async def test_same_title_in_two_files_is_looked_up_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    app, _ = _make_hub_app(tmp_path)
    calls = _fake_metadata(monkeypatch, app)
    store = app.state.hub_store
    for message_id in (5, 6):
        _seed(store, message_id)
        _match(store, message_id, 27205)
    store.set_config("tmdb_api_key", "tmdb-key")
    store.set_config("omdb_api_key", "good-omdb-key")

    assert await app.state.hub_sync.enrich_pending_ratings() == 1
    assert calls == {"external_ids": 1, "omdb": 1}
    assert store.get_media_item(1, 5)["rt_score"] == store.get_media_item(1, 6)["rt_score"] == 87


@pytest.mark.asyncio
async def test_refused_key_pauses_lookups_and_reports_why(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    app, _ = _make_hub_app(tmp_path)
    calls = _fake_metadata(monkeypatch, app)
    store = app.state.hub_store
    sync = app.state.hub_sync
    _seed(store, 5)
    _match(store, 5, 27205)
    store.set_config("tmdb_api_key", "tmdb-key")
    store.set_config("omdb_api_key", "good-omdb-key")

    async def limit_reached(api_key: str, imdb_id: str):
        calls["omdb"] += 1
        raise OmdbKeyError("Request limit reached!")

    monkeypatch.setattr(sync.omdb_client, "lookup", limit_reached)
    assert await sync.enrich_pending_ratings() == 0
    assert (await sync.get_state()).ratings_status == "limit_reached"
    assert store.get_media_item(1, 5)["ratings_checked_at"] is None  # will be tried again

    assert await sync.enrich_pending_ratings() == 0  # paused: OMDb isn't asked again straight away
    assert calls["omdb"] == 1

    sync.reset_ratings_status()  # e.g. a new key was applied
    async def offline(api_key: str, imdb_id: str):
        raise OmdbError("offline")

    monkeypatch.setattr(sync.omdb_client, "lookup", offline)
    assert await sync.enrich_pending_ratings() == 0
    assert store.get_media_item(1, 5)["ratings_checked_at"] is None
