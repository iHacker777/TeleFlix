from __future__ import annotations

import asyncio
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

    def __init__(self, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


@dataclass(frozen=True, slots=True)
class TmdbMetadata:
    tmdb_id: int
    media_type: str
    poster_url: str | None
    backdrop_url: str | None
    overview: str | None
    rating: float | None
    genres: list[str]
    # How many words at the start of the title had to be left out to find it (an uploader's tag
    # like the "MCU" in "MCU_Lift_2024"). 0 when the whole title matched.
    leading_words_dropped: int = 0


# A title that still has a word of two or more letters is worth searching for.
_HAS_WORD_RE = re.compile(r"[^\W\d_]{2,}")
# At most this many words are left out at the start of a title that TMDB doesn't know.
_MAX_LEADING_WORDS_DROPPED = 3


def _retry_after_seconds(resp: httpx.Response) -> float | None:
    try:
        return max(0.0, float(resp.headers.get("Retry-After", "")))
    except ValueError:
        return None


class TmdbClient:
    """Lightweight async TMDB lookup client supporting both v3 API keys and v4 Bearer tokens."""

    def __init__(self, timeout_seconds: float = 8.0, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.timeout_seconds = timeout_seconds
        self._transport = transport
        self._client: httpx.AsyncClient | None = None
        self._client_loop: asyncio.AbstractEventLoop | None = None

    def _http(self) -> httpx.AsyncClient:
        """One client for every lookup: its connections are kept open and reused.

        Opening a new connection for each lookup failed often on some networks (the connection
        was reset while it was being set up), so a failed connect is also tried again twice.
        """
        loop = asyncio.get_running_loop()
        if self._client is None or self._client.is_closed or self._client_loop is not loop:
            self._client = httpx.AsyncClient(
                timeout=self.timeout_seconds,
                transport=self._transport or httpx.AsyncHTTPTransport(retries=2),
                limits=httpx.Limits(max_connections=8, max_keepalive_connections=4, keepalive_expiry=30),
            )
            self._client_loop = loop
        return self._client

    async def aclose(self) -> None:
        client, self._client = self._client, None
        if client is not None and self._client_loop is asyncio.get_running_loop():
            await client.aclose()

    @staticmethod
    def _build_auth(api_key: str) -> tuple[dict[str, str], dict[str, str]]:
        key = api_key.strip()
        # TMDB v4 Read Access Tokens are JWTs (start with eyJ and > 40 chars)
        if len(key) > 40 and "." in key:
            return {"Authorization": f"Bearer {key}"}, {}
        return {}, {"api_key": key}

    async def _search(
        self,
        client: httpx.AsyncClient,
        endpoint: str,
        query: str,
        year: int | None,
        headers: dict[str, str],
        auth_params: dict[str, str],
    ) -> list[dict]:
        params: dict[str, str | int] = {**auth_params, "query": query, "include_adult": "false"}
        if year:
            params["first_air_date_year" if endpoint == "tv" else "year"] = year
        try:
            resp = await client.get(f"{_TMDB_API_BASE}/search/{endpoint}", params=params, headers=headers)
        except httpx.HTTPError as exc:
            raise TmdbUnavailableError(type(exc).__name__) from None
        if resp.status_code != 200:
            raise TmdbUnavailableError(f"HTTP {resp.status_code}", _retry_after_seconds(resp))
        try:
            results = resp.json().get("results") or []
        except (ValueError, AttributeError):
            raise TmdbUnavailableError("unexpected reply") from None
        return [r for r in results if isinstance(r, dict) and r.get("id") is not None]

    async def lookup(
        self,
        api_key: str,
        title: str,
        release_year: int | None = None,
    ) -> TmdbMetadata | None:
        """Search TMDB for a movie or TV series and return poster/backdrop metadata.

        Returns None when TMDB has no match. Raises TmdbUnavailableError when TMDB can't be
        reached, is busy or refuses the key, so the caller can try again later instead of
        recording "no match".
        """
        if not api_key or not title.strip():
            return None

        is_tv = bool(_SERIES_RE.search(title))
        search_title = _SERIES_RE.sub("", title).strip(" •-")
        if not search_title:
            return None

        endpoint = "tv" if is_tv else "movie"
        headers, auth_params = self._build_auth(api_key)
        dropped = 0
        client = self._http()
        results = await self._search(client, endpoint, search_title, release_year, headers, auth_params)
        if not results and release_year:
            # The year in a file name is sometimes a year off the release date.
            results = await self._search(client, endpoint, search_title, None, headers, auth_params)
        if not results and release_year:
            # Uploaders sometimes put their tag in front of the title ("MCU_Lift_2024…").
            # Try without the first few words, only together with the year, so a match
            # stays specific.
            words = search_title.split()
            for count in range(1, _MAX_LEADING_WORDS_DROPPED + 1):
                rest = " ".join(words[count:]).lstrip(" -–—:•|")
                if not _HAS_WORD_RE.search(rest):
                    break
                results = await self._search(client, endpoint, rest, release_year, headers, auth_params)
                if results:
                    dropped = count
                    break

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
            leading_words_dropped=dropped,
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
            resp = await self._http().get(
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
