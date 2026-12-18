from __future__ import annotations

import logging
import re
from dataclasses import dataclass

import httpx

logger = logging.getLogger(__name__)

_OMDB_API_BASE = "https://www.omdbapi.com/"
# OMDb's own example title (Guardians of the Galaxy Vol. 2), used to check that a key works.
_KEY_CHECK_IMDB_ID = "tt3896198"

IMDB_ID_RE = re.compile(r"^tt\d{7,10}$")
_RT_SCORE_RE = re.compile(r"^(\d{1,3})%$")
_RT_URL_RE = re.compile(r"^https://www\.rottentomatoes\.com/(?:m|tv)/[A-Za-z0-9_\-]+(?:/[A-Za-z0-9_\-]+)*/?$")


class OmdbError(Exception):
    """OMDb couldn't be reached or sent something unexpected. Worth trying again later."""


class OmdbKeyError(OmdbError):
    """OMDb refused the key: it's wrong, not activated yet, or out of requests for today."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.limit_reached = "limit" in message.lower()

    @property
    def reason(self) -> str:
        return "limit_reached" if self.limit_reached else "invalid_key"


@dataclass(frozen=True, slots=True)
class OmdbRatings:
    imdb_id: str
    imdb_rating: float | None
    rt_score: int | None
    rt_url: str | None


def _parse_imdb_rating(value: object) -> float | None:
    try:
        rating = round(float(str(value)), 1)
    except (TypeError, ValueError):
        return None  # "N/A" when IMDb has too few votes
    return rating if 0.0 < rating <= 10.0 else None


def _parse_ratings(data: dict, imdb_id: str) -> OmdbRatings:
    rt_score: int | None = None
    for entry in data.get("Ratings") or []:
        if isinstance(entry, dict) and entry.get("Source") == "Rotten Tomatoes":
            match = _RT_SCORE_RE.match(str(entry.get("Value") or "").strip())
            if match and 0 <= int(match.group(1)) <= 100:
                rt_score = int(match.group(1))
            break

    rt_url = str(data.get("tomatoURL") or "").strip()
    if rt_score is None or not _RT_URL_RE.match(rt_url):
        rt_url = None

    return OmdbRatings(
        imdb_id=imdb_id,
        imdb_rating=_parse_imdb_rating(data.get("imdbRating")),
        rt_score=rt_score,
        rt_url=rt_url,
    )


class OmdbClient:
    """Reads IMDb and Rotten Tomatoes ratings for an IMDb title ID from the OMDb API (omdbapi.com)."""

    def __init__(self, timeout_seconds: float = 8.0, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.timeout_seconds = timeout_seconds
        self._transport = transport

    async def _get(self, api_key: str, imdb_id: str) -> dict:
        # `tomatoes=true` adds `tomatoURL`, the title's own Rotten Tomatoes page.
        params = {"apikey": api_key.strip(), "i": imdb_id, "tomatoes": "true"}
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds, transport=self._transport) as client:
                resp = await client.get(_OMDB_API_BASE, params=params)
        except httpx.HTTPError as exc:
            raise OmdbError(f"OMDb couldn't be reached: {type(exc).__name__}") from None

        try:
            data = resp.json()
        except ValueError:
            data = None
        if not isinstance(data, dict):
            raise OmdbError(f"OMDb sent an unexpected reply (HTTP {resp.status_code})")

        error = str(data.get("Error") or "")
        if resp.status_code == 401 or "api key" in error.lower() or "limit" in error.lower():
            raise OmdbKeyError(error or "OMDb refused the key")
        if resp.status_code != 200:
            raise OmdbError(f"OMDb sent HTTP {resp.status_code}")
        return data

    async def lookup(self, api_key: str, imdb_id: str) -> OmdbRatings | None:
        """Return the title's ratings, or None when OMDb doesn't know the title.

        Raises OmdbKeyError when the key is refused and OmdbError when OMDb can't be reached.
        """
        if not api_key or not IMDB_ID_RE.match(imdb_id or ""):
            return None
        data = await self._get(api_key, imdb_id)
        if str(data.get("Response")).lower() != "true":
            logger.debug("OMDb has no title %s: %s", imdb_id, data.get("Error"))
            return None
        return _parse_ratings(data, imdb_id)

    async def check_key(self, api_key: str) -> None:
        """Raise OmdbKeyError if OMDb refuses the key (OmdbError if OMDb can't be reached)."""
        await self._get(api_key, _KEY_CHECK_IMDB_ID)
