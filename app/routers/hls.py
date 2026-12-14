from __future__ import annotations

import secrets
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query, Request, Response

from app.models import HlsTracksResponse

router = APIRouter(prefix="/api/hls", tags=["hls"])


def _verify_token(request: Request, token: str | None) -> None:
    expected = request.app.state.settings.stream_token
    if not expected:
        return
    provided = token or request.headers.get("X-Stream-Token") or ""
    if not secrets.compare_digest(provided, expected):
        raise HTTPException(status_code=403, detail="Invalid or missing stream token.")


def _loopback_stream_url(request: Request, chat_id: int, message_id: int) -> tuple[str, str]:
    settings = request.app.state.settings
    port = request.url.port or settings.port
    token_suffix = f"?token={quote(settings.stream_token)}" if settings.stream_token else ""
    return (f"http://127.0.0.1:{port}/api/stream/{chat_id}/{message_id}{token_suffix}", token_suffix)


async def _get_probe(request: Request, chat_id: int, message_id: int):
    media_library = request.app.state.media_library
    hls_manager = request.app.state.hls_manager
    record = await media_library.get_media_record(chat_id, message_id)
    stream_url, token_suffix = _loopback_stream_url(request, chat_id, message_id)
    try:
        probe = await hls_manager.probe_media(
            chat_id,
            message_id,
            stream_url,
            fallback_duration=record.video.duration_seconds,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return probe, stream_url, token_suffix, record.video.duration_seconds


@router.get("/{chat_id}/{message_id}/tracks", response_model=HlsTracksResponse)
async def get_hls_tracks(
    chat_id: int,
    message_id: int,
    request: Request,
    token: str | None = Query(default=None),
) -> HlsTracksResponse:
    """Probe available audio and subtitle tracks and return the HLS master URL."""
    _verify_token(request, token)
    probe, _, token_suffix, _ = await _get_probe(request, chat_id, message_id)
    return request.app.state.hls_manager.to_tracks_response(probe, token_suffix=token_suffix)


@router.get("/{chat_id}/{message_id}/master.m3u8")
async def get_hls_master_playlist(
    chat_id: int,
    message_id: int,
    request: Request,
    audio: int = Query(default=0, ge=0),
    token: str | None = Query(default=None),
) -> Response:
    """Serve HLS master playlist referencing the chosen audio stream and WebVTT subtitles."""
    _verify_token(request, token)
    probe, _, token_suffix, _ = await _get_probe(request, chat_id, message_id)
    body = request.app.state.hls_manager.build_master_m3u8(probe, audio, token_suffix=token_suffix)
    return Response(content=body, media_type="application/vnd.apple.mpegurl")


@router.get("/{chat_id}/{message_id}/playlist.m3u8")
async def get_hls_media_playlist(
    chat_id: int,
    message_id: int,
    request: Request,
    audio: int = Query(default=0, ge=0),
    token: str | None = Query(default=None),
) -> Response:
    """Serve deterministic VOD HLS media playlist."""
    _verify_token(request, token)
    probe, _, token_suffix, _ = await _get_probe(request, chat_id, message_id)
    body = request.app.state.hls_manager.build_media_m3u8(probe, audio, token_suffix=token_suffix)
    return Response(content=body, media_type="application/vnd.apple.mpegurl")


@router.get("/{chat_id}/{message_id}/seg_{seg_idx:int}.ts")
async def get_hls_segment(
    chat_id: int,
    message_id: int,
    seg_idx: int,
    request: Request,
    audio: int = Query(default=0, ge=0),
    token: str | None = Query(default=None),
) -> Response:
    """Generate (if needed) and serve an MPEG-TS HLS segment."""
    _verify_token(request, token)
    media_library = request.app.state.media_library
    hls_manager = request.app.state.hls_manager
    record = await media_library.get_media_record(chat_id, message_id)
    stream_url, _ = _loopback_stream_url(request, chat_id, message_id)

    try:
        data = await hls_manager.get_segment(
            chat_id,
            message_id,
            audio,
            seg_idx,
            stream_url,
            fallback_duration=record.video.duration_seconds,
        )
    except IndexError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (RuntimeError, TimeoutError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return Response(
        content=data,
        media_type="video/mp2t",
        headers={"Cache-Control": "private, max-age=300", "Content-Length": str(len(data))},
    )


@router.get("/{chat_id}/{message_id}/subtitles/{sub_idx}/playlist.m3u8")
async def get_hls_subtitle_playlist(
    chat_id: int,
    message_id: int,
    sub_idx: int,
    request: Request,
    audio: int = Query(default=0, ge=0),
    token: str | None = Query(default=None),
) -> Response:
    """Serve deterministic VOD WebVTT subtitle playlist."""
    _verify_token(request, token)
    probe, _, token_suffix, _ = await _get_probe(request, chat_id, message_id)
    body = request.app.state.hls_manager.build_subtitle_m3u8(
        probe, audio, sub_idx, token_suffix=token_suffix
    )
    return Response(content=body, media_type="application/vnd.apple.mpegurl")


@router.get("/{chat_id}/{message_id}/subtitles/{sub_idx}/seg_{seg_idx:int}.vtt")
async def get_hls_subtitle_segment(
    chat_id: int,
    message_id: int,
    sub_idx: int,
    seg_idx: int,
    request: Request,
    audio: int = Query(default=0, ge=0),
    token: str | None = Query(default=None),
) -> Response:
    """Serve a WebVTT subtitle segment aligned with the corresponding HLS video segment."""
    _verify_token(request, token)
    media_library = request.app.state.media_library
    hls_manager = request.app.state.hls_manager
    record = await media_library.get_media_record(chat_id, message_id)
    stream_url, _ = _loopback_stream_url(request, chat_id, message_id)

    try:
        vtt_text = await hls_manager.get_subtitle_segment(
            chat_id,
            message_id,
            audio,
            sub_idx,
            seg_idx,
            stream_url,
            fallback_duration=record.video.duration_seconds,
        )
    except IndexError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (RuntimeError, TimeoutError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return Response(content=vtt_text, media_type="text/vtt; charset=utf-8")


@router.get("/{chat_id}/{message_id}/subtitles/{sub_idx}/cues")
async def get_hls_subtitle_cues(
    chat_id: int,
    message_id: int,
    sub_idx: int,
    request: Request,
    audio: int = Query(default=0, ge=0),
    token: str | None = Query(default=None),
) -> dict[str, object]:
    """Return time-aligned subtitle cues extracted from the active FFmpeg HLS stream."""
    _verify_token(request, token)
    cues = request.app.state.hls_manager.get_live_subtitle_cues(chat_id, message_id, audio, sub_idx)
    return {"sub_idx": sub_idx, "cues": cues}


@router.post("/{chat_id}/{message_id}/stop")
async def stop_hls_session(
    chat_id: int,
    message_id: int,
    request: Request,
    token: str | None = Query(default=None),
) -> dict[str, bool]:
    """Stop active FFmpeg HLS transcode processes and clean temporary segment files."""
    _verify_token(request, token)
    await request.app.state.hls_manager.stop_movie_sessions(chat_id, message_id)
    return {"stopped": True}
