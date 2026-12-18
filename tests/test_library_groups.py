"""Home's Top Rated row and its rows by picture quality, and their See All views."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from app.models import HubMediaItem
from app.services.library_groups import combined_rating, in_collection, quality_group, top_rated

from tests.test_hub import _make_hub_app
from tests.test_ratings import _fake_metadata


def _item(message_id: int, title: str, **fields) -> HubMediaItem:
    return HubMediaItem(
        chat_id=1,
        message_id=message_id,
        chat_name="Films",
        file_name=f"{title}.mkv",
        clean_title=title,
        file_size=1,
        mime_type="video/x-matroska",
        resolved_mime_type="video/x-matroska",
        upload_date="2026-01-01T00:00:00+00:00",
        stream_url="/stream",
        external_stream_url="/stream",
        **fields,
    )


def test_quality_comes_from_the_file_name() -> None:
    for quality in ("4K", "4k", "2160p", "UHD"):
        assert quality_group(quality) == "4k"
    assert quality_group("1080p") == "1080p"
    for quality in ("720p", "480p", "360p"):
        assert quality_group(quality) == "720p"
    for quality in (None, "", "HDRip"):
        assert quality_group(quality) is None


def test_combined_rating_averages_every_site_out_of_100() -> None:
    assert combined_rating(_item(1, "A", imdb_rating=8.0, rt_score=90, tmdb_rating=7.0)) == pytest.approx(80.0)
    assert combined_rating(_item(2, "B", tmdb_rating=6.5)) == pytest.approx(65.0)
    assert combined_rating(_item(3, "C", rt_score=0)) == 0.0
    assert combined_rating(_item(4, "D")) is None


def test_top_rated_order_ties_and_copies() -> None:
    items = [
        _item(1, "Solo", imdb_rating=9.0),  # 90 from one site
        _item(2, "Pair", imdb_rating=8.0, rt_score=100),  # 90 from two sites: ahead of Solo
        _item(3, "Lower", tmdb_rating=8.0),
        _item(4, "Unrated"),
        # The same title in two files: the 4K copy is listed, once.
        _item(5, "Twin", tmdb_id=7, tmdb_media_type="movie", tmdb_rating=8.5, quality="720p"),
        _item(6, "Twin", tmdb_id=7, tmdb_media_type="movie", tmdb_rating=8.5, quality="2160p"),
        # Same score and sites: by title.
        _item(7, "beta", tmdb_rating=7.0),
        _item(8, "Alpha", tmdb_rating=7.0),
    ]
    ranked = top_rated(items)
    assert [i.message_id for i in ranked] == [2, 1, 6, 3, 8, 7]
    assert all(i.clean_title != "Unrated" for i in ranked)


def test_quality_collections_keep_library_order() -> None:
    items = [_item(1, "A", quality="1080p"), _item(2, "B", quality="4K"), _item(3, "C", quality="480p"), _item(4, "D", quality="1080p")]
    assert [i.message_id for i in in_collection(items, "1080p")] == [1, 4]
    assert [i.message_id for i in in_collection(items, "4k")] == [2]
    assert [i.message_id for i in in_collection(items, "720p")] == [3]


@pytest.mark.asyncio
async def test_library_rows_and_see_all(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    app, _ = _make_hub_app(tmp_path)
    _fake_metadata(monkeypatch, app)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        await client.post("/api/hub/setup", json={"source_ids": [-1000000000200, -300]})
        await client.put("/api/hub/settings", json={"omdb_api_key": "good-omdb-key"})
        await client.put("/api/hub/settings", json={"tmdb_api_key": "tmdb-key"})

        lib = (await client.get("/api/hub/library")).json()
        rows = {row["key"]: [i["clean_title"] for i in row["items"]] for row in lib["rows"]}
        # Inception: IMDb 8.8, RT 87%, TMDB 7.5. Akira: TMDB 7.5 only. Dune: IMDb 6.0, TMDB 7.5.
        assert rows["top_rated"] == ["Inception", "Akira", "Dune"]
        assert rows["quality:4k"] == ["Dune"]
        assert sorted(rows["quality:1080p"]) == ["Akira", "Inception"]
        assert "quality:720p" not in rows  # no such files: no empty row
        assert "hd" not in rows
        keys = list(rows)
        assert keys.index("top_rated") < keys.index("quality:4k") < keys.index("quality:1080p")

        see_all = (await client.get("/api/hub/library", params={"collection": "top_rated"})).json()
        assert [i["clean_title"] for i in see_all["items"]] == ["Inception", "Akira", "Dune"]
        assert see_all["total"] == 3

        four_k = (await client.get("/api/hub/library", params={"collection": "4k"})).json()
        assert [i["clean_title"] for i in four_k["items"]] == ["Dune"]

        # A See All view combines with the other filters.
        both = (await client.get("/api/hub/library", params={"collection": "1080p", "search": "akira"})).json()
        assert [i["clean_title"] for i in both["items"]] == ["Akira"]

        assert (await client.get("/api/hub/library", params={"collection": "8k"})).status_code == 422

    await app.state.hub_sync.stop_ratings_refresh()
