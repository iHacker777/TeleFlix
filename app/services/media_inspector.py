from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from telethon.tl import types

VIDEO_EXTENSION_MIME_MAP: dict[str, str] = {
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".mkv": "video/x-matroska",
    ".webm": "video/webm",
    ".mov": "video/quicktime",
    ".avi": "video/x-msvideo",
    ".ts": "video/mp2t",
    ".m2ts": "video/mp2t",
    ".mts": "video/mp2t",
    ".flv": "video/x-flv",
    ".wmv": "video/x-ms-wmv",
    ".3gp": "video/3gpp",
    ".3g2": "video/3gpp2",
    ".ogv": "video/ogg",
    ".mpg": "video/mpeg",
    ".mpeg": "video/mpeg",
    ".vob": "video/dvd",
}

MIME_EXTENSION_FALLBACK: dict[str, str] = {
    "video/mp4": ".mp4",
    "video/x-matroska": ".mkv",
    "video/webm": ".webm",
    "video/quicktime": ".mov",
    "video/x-msvideo": ".avi",
    "video/mp2t": ".ts",
    "video/x-flv": ".flv",
    "video/x-ms-wmv": ".wmv",
    "video/3gpp": ".3gp",
    "video/ogg": ".ogv",
    "video/mpeg": ".mpeg",
}

HTML5_FRIENDLY_MIMES: frozenset[str] = frozenset(
    {
        "video/mp4",
        "video/webm",
        "video/ogg",
        "video/quicktime",
    }
)

GENERIC_MIMES: frozenset[str] = frozenset(
    {
        "",
        "application/octet-stream",
        "binary/octet-stream",
        "application/binary",
        "application/x-binary",
    }
)


@dataclass(frozen=True, slots=True)
class InspectedVideo:
    """Normalized metadata extracted from a Telegram video/document message."""

    message_id: int
    file_name: str
    file_size: int
    mime_type: str
    resolved_mime_type: str
    duration_seconds: float | None
    width: int | None
    height: int | None
    has_thumbnail: bool
    is_document: bool
    browser_playable: bool
    streaming_note: str | None


def _get_document_from_message(message: Any) -> types.Document | None:
    """Extract a TL Document from a Telethon Message without network I/O."""
    media = getattr(message, "media", None)
    if isinstance(media, types.MessageMediaDocument) and isinstance(media.document, types.Document):
        return media.document
    doc = getattr(message, "document", None)
    if isinstance(doc, types.Document):
        return doc
    return None


def inspect_video_message(message: Any) -> InspectedVideo | None:
    """Inspect a Telegram message and return video metadata if it is a streamable video.

    Supports both native Telegram video messages and video files sent as documents,
    including those labeled `application/octet-stream` with video extensions.
    Skips stickers and animated reaction GIFs.
    """
    document = _get_document_from_message(message)
    if document is None:
        return None

    size = int(getattr(document, "size", 0) or 0)
    if size <= 0:
        return None

    raw_mime = (getattr(document, "mime_type", None) or "").strip().lower()
    attributes = getattr(document, "attributes", None) or []

    file_name: str | None = None
    video_attr: types.DocumentAttributeVideo | None = None
    is_sticker = False
    is_animated = False

    for attr in attributes:
        if isinstance(attr, types.DocumentAttributeSticker):
            is_sticker = True
        elif isinstance(attr, types.DocumentAttributeAnimated):
            is_animated = True
        elif isinstance(attr, types.DocumentAttributeFilename):
            if attr.file_name:
                file_name = attr.file_name.strip()
        elif isinstance(attr, types.DocumentAttributeVideo):
            video_attr = attr

    if is_sticker or is_animated:
        return None

    ext = Path(file_name).suffix.lower() if file_name else ""
    ext_mime = VIDEO_EXTENSION_MIME_MAP.get(ext)

    has_video_mime = raw_mime.startswith("video/")
    has_video_ext = ext_mime is not None

    # Accept if:
    # 1. Explicit video/* MIME type (even if extension is missing)
    # 2. Native video attribute present and MIME isn't non-video image/audio/text
    # 3. Document sent with generic/octet-stream MIME (or any non-image/non-audio) AND a video file extension
    if has_video_mime:
        resolved_mime = raw_mime
    elif has_video_ext and (raw_mime in GENERIC_MIMES or not raw_mime.startswith(("image/", "audio/", "text/"))):
        resolved_mime = ext_mime  # type: ignore[assignment]
    elif video_attr is not None and not raw_mime.startswith(("image/", "audio/", "text/")):
        resolved_mime = ext_mime or "video/mp4"
    else:
        return None

    # Normalize Matroska alias commonly seen in Telegram
    if resolved_mime == "video/mkv":
        resolved_mime = "video/x-matroska"

    if not file_name:
        fallback_ext = MIME_EXTENSION_FALLBACK.get(resolved_mime, ".mp4")
        file_name = f"telegram_video_{message.id}{fallback_ext}"

    thumbs = getattr(document, "thumbs", None) or []
    has_thumbnail = len(thumbs) > 0

    duration_seconds = float(video_attr.duration) if video_attr and video_attr.duration is not None else None
    width = int(video_attr.w) if video_attr and getattr(video_attr, "w", None) else None
    height = int(video_attr.h) if video_attr and getattr(video_attr, "h", None) else None

    # Determine if sent as a document rather than native streamable video message
    is_document = video_attr is None or ext == ".mkv" or not has_video_mime

    browser_playable = resolved_mime in HTML5_FRIENDLY_MIMES
    streaming_note = (
        None
        if browser_playable
        else f"Container ({resolved_mime}) may require VLC or MX Player for playback."
    )

    return InspectedVideo(
        message_id=int(message.id),
        file_name=file_name,
        file_size=size,
        mime_type=raw_mime or resolved_mime,
        resolved_mime_type=resolved_mime,
        duration_seconds=duration_seconds,
        width=width,
        height=height,
        has_thumbnail=has_thumbnail,
        is_document=is_document,
        browser_playable=browser_playable,
        streaming_note=streaming_note,
    )
