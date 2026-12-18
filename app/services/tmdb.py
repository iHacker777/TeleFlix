from __future__ import annotations

import logging
import re
from dataclasses import dataclass

import httpx

logger = logging.getLogger(__name__)

_TMDB_API_BASE = "https://api.themoviedb.org/3"
_TMDB_IMG_POSTER = "https://image.tmdb.org/t/p/w500"
_TMDB_IMG_BACKDROP = "https://image.tmdb.org/t/p/w1280"
_SERIES_RE = re.compile(r"\bS\d{1,2}E\d{1,2}\b", re.IGNORECASE)
_IMDB_ID_RE = re.compile(r"^tt\d{7,10}$")

TMDB_GENRE_MAP: dict[int, str] = {
    28: "Action",
    12: "Adventure",
    16: "Animation",
    35: "Comedy",
    80: "Crime",
    99: "Documentary",
    18: "Drama",
    10751: "Family",
    14: "Fantasy",
    36: "History",
    27: "Horror",
    10402: "Music",
    9648: "Mystery",
    10749: "Romance",
    878: "Sci-Fi",
    10770: "TV Movie",
    53: "Thriller",
    10752: "War",
    37: "Western",
    10759: "Action & Adventure",
    10762: "Kids",
    10763: "News",
    10764: "Reality",
    10765: "Sci-Fi & Fantasy",
    10766: "Soap",
    10767: "Talk",
    10768: "War & Politics",
}


class TmdbUnavailableError(Exception):
    """TMDB couldn't be reached or is busy. Worth trying again later."""


@dataclass(frozen=True, slots=True)
class TmdbMetadata:
    tmdb_id: int
    media_type: str
    poster_url: str | None
    backdrop_url: str | None
    overview: str | None
    rating: float | None
    genres: list[str]


class TmdbClient:
    """Lightweight async TMDB lookup client supporting both v3 API keys and v4 Bearer tokens."""

    def __init__(self, timeout_seconds: float = 8.0) -> None:
        self.timeout_seconds = timeout_seconds

    @staticmethod
    def _build_auth(api_key: str) -> tuple[dict[str, str], dict[str, str]]:
        key = api_key.strip()
        # TMDB v4 Read Access Tokens are JWTs (start with eyJ and > 40 chars)
        if len(key) > 40 and "." in key:
            return {"Authorization": f"Bearer {key}"}, {}
        return {}, {"api_key": key}

    async def lookup(
        self,
        api_key: str,
        title: str,
        release_year: int | None = None,
    ) -> TmdbMetadata | None:
        """Search TMDB for a movie or TV series and return poster/backdrop metadata."""
        if not api_key or not title.strip():
            return None

        is_tv = bool(_SERIES_RE.search(title))
        search_title = _SERIES_RE.sub("", title).strip(" •-")
        if not search_title:
            return None

        endpoint = "tv" if is_tv else "movie"
        headers, auth_params = self._build_auth(api_key)
        params: dict[str, str | int] = {
            **auth_params,
            "query": search_title,
            "include_adult": "false",
        }
        if release_year:
            params["first_air_date_year" if is_tv else "year"] = release_year

        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                resp = await client.get(
                    f"{_TMDB_API_BASE}/search/{endpoint}",
                    params=params,
                    headers=headers,
                )
                if resp.status_code != 200:
                    logger.debug("TMDB search status=%s for %r", resp.status_code, search_title)
                    return None
                results = resp.json().get("results") or []
                if not results and release_year:
                    # Retry once without year constraint if filename year differed from release year
                    params.pop("year", None)
                    params.pop("first_air_date_year", None)
                    resp = await client.get(
                        f"{_TMDB_API_BASE}/search/{endpoint}",
                        params=params,
                        headers=headers,
                    )
                    if resp.status_code == 200:
                        results = resp.json().get("results") or []
        except Exception as exc:
            logger.debug("TMDB lookup failed for %r: %s", search_title, exc)
            return None

        if not results:
            return None

        best = results[0]
        poster_path = best.get("poster_path")
        backdrop_path = best.get("backdrop_path")
        genre_ids = best.get("genre_ids") or []
        genres = [TMDB_GENRE_MAP[gid] for gid in genre_ids if gid in TMDB_GENRE_MAP]
        vote = best.get("vote_average")

        return TmdbMetadata(
            tmdb_id=int(best["id"]),
            media_type=endpoint,
            poster_url=f"{_TMDB_IMG_POSTER}{poster_path}" if poster_path else None,
            backdrop_url=f"{_TMDB_IMG_BACKDROP}{backdrop_path}" if backdrop_path else None,
            overview=(best.get("overview") or "").strip() or None,
            rating=round(float(vote), 1) if vote else None,
            genres=genres,
        )

    async def imdb_id(self, api_key: str, tmdb_id: int, media_type: str) -> str | None:
        """Return the IMDb title ID (like tt1375666) TMDB links to this movie or series, if any.

        Raises TmdbUnavailableError when TMDB can't be reached, so the caller can try again later.
        """
        if not api_key:
            return None
        endpoint = "tv" if media_type == "tv" else "movie"
        headers, auth_params = self._build_auth(api_key)
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                resp = await client.get(
                    f"{_TMDB_API_BASE}/{endpoint}/{int(tmdb_id)}/external_ids",
                    params=auth_params,
                    headers=headers,
                )
        except httpx.HTTPError as exc:
            raise TmdbUnavailableError(type(exc).__name__) from None
        if resp.status_code == 404:
            return None
        if resp.status_code != 200:
            raise TmdbUnavailableError(f"HTTP {resp.status_code}")
        try:
            value = resp.json().get("imdb_id")
        except (ValueError, AttributeError):
            raise TmdbUnavailableError("unexpected reply") from None
        value = str(value or "").strip()
        return value if _IMDB_ID_RE.match(value) else None
