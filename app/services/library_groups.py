"""Home rows that group the library: by picture quality, and by rating."""

from __future__ import annotations

from typing import Literal

from app.models import HubMediaItem

Collection = Literal["top_rated", "4k", "1080p", "720p"]
# The order they appear in on Home.
COLLECTIONS: tuple[Collection, ...] = ("top_rated", "4k", "1080p", "720p")

# From the quality written in the file name. Telegram's own width and height aren't used: the
# uploader's app often reports the size of the thumbnail instead of the video's.
_QUALITY_GROUPS: dict[str, Collection] = {
    "4k": "4k",
    "uhd": "4k",
    "2160p": "4k",
    "1080p": "1080p",
    "720p": "720p",
    "480p": "720p",
    "360p": "720p",
}
_QUALITY_RANK = {"4k": 3, "1080p": 2, "720p": 1}


def quality_group(quality: str | None) -> Collection | None:
    """"4k", "1080p" or "720p" (720p and below), or None when the file name doesn't say."""
    return _QUALITY_GROUPS.get((quality or "").strip().lower())


def _scores(item: HubMediaItem) -> list[float]:
    """Every rating TeleFlix has for a title, each out of 100."""
    scores: list[float] = []
    if item.imdb_rating is not None:
        scores.append(float(item.imdb_rating) * 10)
    if item.rt_score is not None:
        scores.append(float(item.rt_score))
    if item.tmdb_rating is not None:
        scores.append(float(item.tmdb_rating) * 10)
    return scores


def combined_rating(item: HubMediaItem) -> float | None:
    """The average of IMDb (x10), Rotten Tomatoes (%) and TMDB (x10), out of 100. None if unrated."""
    scores = _scores(item)
    return sum(scores) / len(scores) if scores else None


def _title_key(item: HubMediaItem) -> tuple:
    if item.tmdb_id is not None:
        return ("tmdb", item.tmdb_media_type or "movie", int(item.tmdb_id))
    return ("title", item.clean_title.casefold(), item.release_year)


def top_rated(items: list[HubMediaItem]) -> list[HubMediaItem]:
    """Rated titles, highest combined rating first.

    Same score: the one rated by more sites first, then by title. A title in several files is
    listed once: the copy in the best quality, then the newest (items come newest first).
    """
    rated = [(combined_rating(item), item) for item in items]
    ranked = sorted(
        ((score, item) for score, item in rated if score is not None),
        key=lambda pair: (
            -round(pair[0], 6),
            -len(_scores(pair[1])),
            pair[1].clean_title.casefold(),
            -_QUALITY_RANK.get(quality_group(pair[1].quality) or "", 0),
        ),
    )
    seen: set[tuple] = set()
    result: list[HubMediaItem] = []
    for _, item in ranked:
        key = _title_key(item)
        if key not in seen:
            seen.add(key)
            result.append(item)
    return result


def in_collection(items: list[HubMediaItem], collection: Collection) -> list[HubMediaItem]:
    """The items of one collection, in the order that collection is shown in."""
    if collection == "top_rated":
        return top_rated(items)
    return [item for item in items if quality_group(item.quality) == collection]
