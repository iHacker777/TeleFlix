from __future__ import annotations

import asyncio
import secrets
import shutil
import sys
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse

from app.errors import AppError
from app.services.streamer import RangeNotSatisfiableError, parse_range_header

router = APIRouter(tags=["stream"])

_LOCAL_HOSTS = frozenset({"127.0.0.1", "::1", "localhost", "testclient"})


def _find_vlc_executable_or_app() -> tuple[str, list[str]] | None:
    """Locate VLC on the local host for direct playback launch."""
    if sys.platform == "darwin":
        for candidate in (
            Path("/Applications/VLC.app"),
            Path.home() / "Applications" / "VLC.app",
        ):
            if candidate.exists():
                return ("open", ["-a", str(candidate)])
        return None

    if sys.platform == "win32":
        vlc_bin = shutil.which("vlc")
        if vlc_bin:
            return (vlc_bin, [])
        for candidate in (
            Path("C:/Program Files/VideoLAN/VLC/vlc.exe"),
            Path("C:/Program Files (x86)/VideoLAN/VLC/vlc.exe"),
        ):
            if candidate.exists():
                return (str(candidate), [])
        return None

    vlc_bin = shutil.which("vlc")
    if vlc_bin:
        return (vlc_bin, [])
    return None


def _verify_stream_token(request: Request, token: str | None) -> None:
    expected = request.app.state.settings.stream_token
    if not expected:
        return
    provided = token or request.headers.get("X-Stream-Token") or ""
    if not secrets.compare_digest(provided, expected):
        raise HTTPException(status_code=403, detail="Invalid or missing stream token.")


async def _handle_stream_request(
    request: Request,
    chat_id: int,
    message_id: int,
    token: str | None,
) -> Response:
    _verify_stream_token(request, token)

    media_library = request.app.state.media_library
    streamer = request.app.state.streamer

    record = await media_library.get_media_record(chat_id, message_id)
    video = record.video

    range_header = request.headers.get("range")
    try:
        byte_range = parse_range_header(range_header, video.file_size)
    except RangeNotSatisfiableError as exc:
        return Response(
            status_code=416,
            headers={
                "Content-Range": f"bytes */{exc.total_size}",
                "Accept-Ranges": "bytes",
            },
        )

    headers = streamer.build_headers(
        chat_id=chat_id,
        message_id=message_id,
        file_name=video.file_name,
        mime_type=video.resolved_mime_type,
        byte_range=byte_range,
    )
    status_code = 206 if byte_range.is_partial else 200

    if request.method == "HEAD":
        return Response(status_code=status_code, headers=headers)

    return StreamingResponse(
        streamer.stream_range(
            chat_id=chat_id,
            message_id=message_id,
            byte_range=byte_range,
            initial_message=record.message,
        ),
        status_code=status_code,
        headers=headers,
        media_type=video.resolved_mime_type,
    )


@router.api_route("/api/stream/{chat_id}/{message_id}", methods=["GET", "HEAD"])
async def stream_media_api(
    chat_id: int,
    message_id: int,
    request: Request,
    token: str | None = Query(default=None),
) -> Response:
    """Stream Telegram media via HTTP Range requests (HTML5 / VLC / MX Player compatible)."""
    return await _handle_stream_request(request, chat_id, message_id, token)


@router.api_route("/stream/{chat_id}/{message_id}", methods=["GET", "HEAD"])
@router.api_route("/stream/{chat_id}/{message_id}/{file_name:path}", methods=["GET", "HEAD"])
async def stream_media_named(
    chat_id: int,
    message_id: int,
    request: Request,
    file_name: str | None = None,
    token: str | None = Query(default=None),
) -> Response:
    """Friendly named streaming endpoint for VLC / MX Player with filename in URL path."""
    return await _handle_stream_request(request, chat_id, message_id, token)


@router.post("/api/stream/{chat_id}/{message_id}/open-vlc")
async def open_in_local_vlc(
    chat_id: int,
    message_id: int,
    request: Request,
    token: str | None = Query(default=None),
) -> dict[str, str]:
    """Launch locally installed VLC with the HTTP stream URL (for local desktop browsers).

    macOS VLC does not register a `vlc://` custom URL scheme, so launching via
    `open -a /Applications/VLC.app <http_url>` directly opens the stream in VLC.
    """
    _verify_stream_token(request, token)

    client_host = request.client.host if request.client else ""
    if client_host not in _LOCAL_HOSTS:
        raise AppError(
            "Direct VLC launch is only available when browsing from the host machine. Copy the HTTP Stream URL or download the .m3u playlist instead.",
            status_code=400,
            code="vlc_host_only",
        )

    launcher = _find_vlc_executable_or_app()
    if launcher is None:
        raise AppError(
            "VLC was not found in /Applications/VLC.app or PATH. Copy the HTTP Stream URL into VLC -> Open Network Stream.",
            status_code=404,
            code="vlc_not_found",
        )

    media_library = request.app.state.media_library
    record = await media_library.get_media_record(chat_id, message_id)

    safe_name = quote(record.video.file_name, safe="._-")
    settings = request.app.state.settings
    token_suffix = f"?token={quote(settings.stream_token)}" if settings.stream_token else ""
    base = str(request.base_url).rstrip("/")
    stream_url = f"{base}/stream/{chat_id}/{message_id}/{safe_name}{token_suffix}"

    cmd, args = launcher
    proc = await asyncio.create_subprocess_exec(
        cmd,
        *args,
        stream_url,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )
    # Wait briefly for `open -a` on macOS (it exits immediately after handing off to VLC)
    if cmd == "open":
        rc = await proc.wait()
        if rc != 0:
            raise AppError(f"Failed to launch VLC (exit code {rc}).", status_code=500, code="vlc_launch_failed", params={"code": rc})

    return {"status": "launched", "stream_url": stream_url}
