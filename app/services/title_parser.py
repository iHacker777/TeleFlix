from __future__ import annotations

import re
from dataclasses import dataclass

_YEAR_RE = re.compile(r"(?:^|[\s.\-_(\[])((?:19|20)\d{2})(?:$|[\s.\-_)\]])")
_QUALITY_RE = re.compile(r"\b(2160p|4k|uhd|1080p|720p|480p|360p)\b", re.IGNORECASE)
_TECH_TAG_RE = re.compile(
    r"\b(x264|x265|h\.?264|h\.?265|hevc|av1|hdr10\+?|hdr|dolby|atmos|dts|aac|ac3|eac3|"
    r"bluray|blu-ray|bdrip|web-?dl|webrip|hdrip|remux|10bit|dual[\s._-]?audio|esub|hc)\b",
    re.IGNORECASE,
)
_HASHTAG_RE = re.compile(r"#([A-Za-z0-9_]{2,30})")
_SERIES_EP_RE = re.compile(r"\b(S\d{1,2}E\d{1,2})\b", re.IGNORECASE)
# Uploaders put their own name in front of the title: "@WMR_Dont.Breathe.2016…" or
# "www.Example.com - Movie (2020)…". A handle ends at the first separator.
_LEADING_HANDLE_RE = re.compile(r"^@[A-Za-z0-9]+[\s._-]+")
_LEADING_WEBSITE_RE = re.compile(r"^www\.[A-Za-z0-9-]+(?:\.[A-Za-z]{2,6}){1,2}[\s._\-–—|:]+", re.IGNORECASE)

# Raise this when a change here gives different titles for files already in a library:
# TeleFlix then reads every title again (see HubSyncService.refresh_parsed_titles).
PARSER_VERSION = 2


@dataclass(frozen=True, slots=True)
class ParsedMediaTitle:
    """Clean movie/series metadata parsed from a Telegram filename and caption."""

    clean_title: str
    release_year: int | None
    quality: str | None
    tags: list[str]


def _strip_uploader_prefix(stem: str) -> str:
    """Drop uploader handles and website names in front of the title, but never the whole name."""
    for _ in range(3):
        m = _LEADING_HANDLE_RE.match(stem) or _LEADING_WEBSITE_RE.match(stem)
        rest = stem[m.end():] if m else ""
        if not m or not re.search(r"[^\W\d_]", rest):
            break
        stem = rest
    return stem


def parse_media_title(file_name: str, caption: str | None = None) -> ParsedMediaTitle:
    """Extract a human-friendly title, year, quality badge, and tags from filename & caption."""
    # Strip extension
    stem = file_name.rsplit(".", 1)[0] if "." in file_name else file_name
    stem = _strip_uploader_prefix(stem.strip())
    normalized = re.sub(r"[._]+", " ", stem).strip()

    year: int | None = None
    year_match = _YEAR_RE.search(normalized)
    if year_match:
        year = int(year_match.group(1))

    quality: str | None = None
    qual_match = _QUALITY_RE.search(normalized)
    if qual_match:
        raw_q = qual_match.group(1).upper()
        quality = "4K" if raw_q in {"2160P", "4K", "UHD"} else qual_match.group(1).lower()

    tags: list[str] = []
    seen_tags: set[str] = set()

    ep_match = _SERIES_EP_RE.search(normalized)
    if ep_match:
        ep = ep_match.group(1).upper()
        tags.append(ep)
        seen_tags.add(ep.lower())

    for m in _TECH_TAG_RE.finditer(normalized):
        t = m.group(1)
        key = t.lower()
        if key not in seen_tags:
            seen_tags.add(key)
            tags.append(t)

    if caption:
        for m in _HASHTAG_RE.finditer(caption):
            tag = m.group(1).replace("_", " ").title()
            key = tag.lower()
            if key not in seen_tags:
                seen_tags.add(key)
                tags.append(f"#{tag}")

    # Trim release/encoding junk after the year or quality marker to form a clean title
    cut_index = len(normalized)
    for pattern in (_YEAR_RE, _QUALITY_RE, _TECH_TAG_RE):
        m = pattern.search(normalized)
        if m and m.start() >= 2:
            cut_index = min(cut_index, m.start())

    clean = normalized[:cut_index]
    clean = re.sub(r"[\[\(\{].*?[\]\)\}]", " ", clean)
    clean = re.sub(r"[-–—]+$", "", clean).strip()
    clean = re.sub(r"\s{2,}", " ", clean).strip()

    if ep_match and ep_match.group(1).upper() not in clean.upper():
        clean = f"{clean} • {ep_match.group(1).upper()}".strip(" •")

    if not clean:
        clean = normalized or file_name

    return ParsedMediaTitle(
        clean_title=clean,
        release_year=year,
        quality=quality,
        tags=tags[:8],
    )
