from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

from telethon.tl import types

from app.services.media_inspector import inspect_video_message


def _make_doc_message(
    *,
    msg_id: int = 10,
    size: int = 10_000_000,
    mime_type: str = "video/mp4",
    attributes: list | None = None,
    thumbs: list | None = None,
):
    doc = types.Document(
        id=1000 + msg_id,
        access_hash=999,
        file_reference=b"ref",
        date=datetime(2026, 1, 1, tzinfo=timezone.utc),
        mime_type=mime_type,
        size=size,
        dc_id=2,
        attributes=attributes or [],
        thumbs=thumbs or [],
    )
    media = types.MessageMediaDocument(document=doc)
    return SimpleNamespace(
        id=msg_id,
        date=datetime(2026, 1, 1, tzinfo=timezone.utc),
        media=media,
        document=doc,
        message="Sample caption",
    )


def test_inspect_native_video_message() -> None:
    msg = _make_doc_message(
        msg_id=42,
        mime_type="video/mp4",
        attributes=[
            types.DocumentAttributeVideo(duration=125.5, w=1920, h=1080),
            types.DocumentAttributeFilename(file_name="vacation.mp4"),
        ],
        thumbs=[types.PhotoSize(type="m", w=320, h=180, size=4096)],
    )
    inspected = inspect_video_message(msg)
    assert inspected is not None
    assert inspected.file_name == "vacation.mp4"
    assert inspected.resolved_mime_type == "video/mp4"
    assert inspected.duration_seconds == 125.5
    assert inspected.width == 1920
    assert inspected.height == 1080
    assert inspected.has_thumbnail is True
    assert inspected.browser_playable is True
    assert inspected.is_document is False


def test_inspect_video_sent_as_octet_stream_document() -> None:
    msg = _make_doc_message(
        msg_id=55,
        mime_type="application/octet-stream",
        attributes=[types.DocumentAttributeFilename(file_name="movie.release.2026.mkv")],
    )
    inspected = inspect_video_message(msg)
    assert inspected is not None
    assert inspected.file_name == "movie.release.2026.mkv"
    assert inspected.mime_type == "application/octet-stream"
    assert inspected.resolved_mime_type == "video/x-matroska"
    assert inspected.is_document is True
    assert inspected.browser_playable is False
    assert inspected.streaming_note is not None


def test_inspect_unnamed_native_video_synthesizes_filename() -> None:
    msg = _make_doc_message(
        msg_id=77,
        mime_type="video/webm",
        attributes=[types.DocumentAttributeVideo(duration=15, w=1280, h=720)],
    )
    inspected = inspect_video_message(msg)
    assert inspected is not None
    assert inspected.file_name == "telegram_video_77.webm"
    assert inspected.browser_playable is True


def test_ignores_stickers_animated_gifs_and_non_video_documents() -> None:
    gif_msg = _make_doc_message(
        msg_id=1,
        mime_type="video/mp4",
        attributes=[
            types.DocumentAttributeVideo(duration=2, w=320, h=320),
            types.DocumentAttributeAnimated(),
        ],
    )
    sticker_msg = _make_doc_message(
        msg_id=2,
        mime_type="video/webm",
        attributes=[
            types.DocumentAttributeVideo(duration=3, w=512, h=512),
            types.DocumentAttributeSticker(
                alt="🙂",
                stickerset=types.InputStickerSetEmpty(),
            ),
        ],
    )
    pdf_msg = _make_doc_message(
        msg_id=3,
        mime_type="application/pdf",
        attributes=[types.DocumentAttributeFilename(file_name="manual.pdf")],
    )
    image_octet = _make_doc_message(
        msg_id=4,
        mime_type="image/png",
        attributes=[types.DocumentAttributeFilename(file_name="fake.mp4")],
    )

    assert inspect_video_message(gif_msg) is None
    assert inspect_video_message(sticker_msg) is None
    assert inspect_video_message(pdf_msg) is None
    assert inspect_video_message(image_octet) is None
