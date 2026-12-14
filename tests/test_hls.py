from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from telethon.tl import types

from app.config import Settings
from app.main import create_app
from app.models import AuthState, AuthStatusResponse, HlsAudioTrack, HlsSubtitleTrack, UserSummary
from app.services.hls_manager import (
    HlsManager,
    MediaProbeResult,
    _build_video_encode_args,
    extract_vtt_segment,
)
from app.services.preview_extractor import find_ffmpeg, find_ffprobe


def test_extract_vtt_segment_shifts_offsets_and_filters_cues(tmp_path: Path) -> None:
    vtt = tmp_path / "sub.vtt"
    vtt.write_text(
        "WEBVTT\n\n"
        "00:01.000 --> 00:03.000\nFirst cue\n\n"
        "00:08.000 --> 00:10.500\nSecond cue\n",
        encoding="utf-8",
    )
    seg1 = extract_vtt_segment([(vtt, 30.0)], seg_start=30.0, seg_end=36.0)
    assert "X-TIMESTAMP-MAP=MPEGTS:0,LOCAL:00:00:00.000" in seg1
    assert "00:00:31.000 --> 00:00:33.000" in seg1
    assert "First cue" in seg1
    assert "Second cue" not in seg1

    seg2 = extract_vtt_segment([(vtt, 30.0)], seg_start=36.0, seg_end=42.0)
    assert "00:00:38.000 --> 00:00:40.500" in seg2
    assert "Second cue" in seg2


@pytest.mark.asyncio
async def test_hls_tracks_and_playlists_endpoints(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings(data_dir=tmp_path / "data")
    app = create_app(settings)

    doc = types.Document(
        id=9001,
        access_hash=1,
        file_reference=b"r",
        date=datetime(2026, 1, 1, tzinfo=timezone.utc),
        mime_type="application/octet-stream",
        size=1024 * 1024,
        dc_id=2,
        attributes=[
            types.DocumentAttributeFilename(file_name="movie.mkv"),
            types.DocumentAttributeVideo(duration=15.0, w=1920, h=1080),
        ],
        thumbs=[],
    )
    msg = SimpleNamespace(id=42, date=doc.date, media=types.MessageMediaDocument(document=doc), document=doc, message="")
    channel = types.Channel(id=200, title="Hub", photo=types.ChatPhotoEmpty(), date=doc.date, access_hash=1)

    class StubClient:
        async def get_entity(self, chat_id: int):
            return channel

        async def get_messages(self, entity, ids: int):
            return msg

    async def _auth_client():
        return StubClient()

    app.state.session_manager._state = AuthState.AUTHORIZED
    app.state.session_manager.get_authorized_client = _auth_client  # type: ignore[method-assign]

    fake_probe = MediaProbeResult(
        chat_id=-1000000000200,
        message_id=42,
        duration_seconds=15.0,
        video_codec="hevc",
        video_pix_fmt="yuv420p10le",
        audio_tracks=[
            HlsAudioTrack(index=0, stream_index=1, codec="eac3", language="tam", title="Tamil", channels=6, label="Tamil • TAM • EAC3 6ch"),
            HlsAudioTrack(index=1, stream_index=2, codec="aac", language="eng", title="English", channels=2, label="English • ENG • AAC 2ch"),
        ],
        subtitle_tracks=[
            HlsSubtitleTrack(index=0, stream_index=3, codec="subrip", language="eng", title="English", is_text=True, label="English • ENG"),
            HlsSubtitleTrack(index=1, stream_index=4, codec="hdmv_pgs_subtitle", language="tam", title="Tamil PGS", is_text=False, label="Tamil PGS • TAM • HDMV_PGS_SUBTITLE (VLC only)"),
        ],
    )

    async def _fake_probe(*args, **kwargs):
        return fake_probe

    monkeypatch.setattr(app.state.hls_manager, "probe_media", _fake_probe)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        tracks = await client.get("/api/hls/-1000000000200/42/tracks")
        assert tracks.status_code == 200
        tj = tracks.json()
        assert len(tj["audio_tracks"]) == 2
        assert len(tj["subtitle_tracks"]) == 2

        master = await client.get("/api/hls/-1000000000200/42/master.m3u8?audio=1")
        assert master.status_code == 200
        assert 'playlist.m3u8?audio=1' in master.text

        cues = await client.get("/api/hls/-1000000000200/42/subtitles/0/cues?audio=1")
        assert cues.status_code == 200
        assert cues.json() == {"sub_idx": 0, "cues": []}

        media_m3u8 = await client.get("/api/hls/-1000000000200/42/playlist.m3u8?audio=1")
        assert media_m3u8.status_code == 200
        assert "seg_00000.ts?audio=1" in media_m3u8.text
        assert "seg_00002.ts?audio=1" in media_m3u8.text
        assert "#EXT-X-ENDLIST" in media_m3u8.text

        sub_m3u8 = await client.get("/api/hls/-1000000000200/42/subtitles/0/playlist.m3u8?audio=1")
        assert sub_m3u8.status_code == 200
        assert "seg_00000.vtt?audio=1" in sub_m3u8.text

        stop = await client.post("/api/hls/-1000000000200/42/stop")
        assert stop.status_code == 200
        assert stop.json()["stopped"] is True


@pytest.mark.asyncio
async def test_hls_real_ffmpeg_probe_segment_and_subtitles(tmp_path: Path) -> None:
    ffmpeg_bin = find_ffmpeg()
    ffprobe_bin = find_ffprobe()
    if not ffmpeg_bin or not ffprobe_bin:
        pytest.skip("ffmpeg/ffprobe not installed")

    srt_path = tmp_path / "sample.srt"
    srt_path.write_text(
        "1\n00:00:00,500 --> 00:00:02,500\nHello from HLS\n",
        encoding="utf-8",
    )
    mkv_path = tmp_path / "sample.mkv"

    proc = await asyncio.create_subprocess_exec(
        ffmpeg_bin,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-f",
        "lavfi",
        "-i",
        "testsrc=duration=6:size=320x240:rate=24",
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=440:duration=6",
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=660:duration=6",
        "-f",
        "srt",
        "-i",
        str(srt_path),
        "-map",
        "0:v",
        "-map",
        "1:a",
        "-map",
        "2:a",
        "-map",
        "3:s",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-c:a",
        "aac",
        "-c:s",
        "srt",
        "-metadata:s:a:0",
        "language=tam",
        "-metadata:s:a:1",
        "language=eng",
        "-metadata:s:s:0",
        "language=eng",
        str(mkv_path),
    )
    rc = await proc.wait()
    assert rc == 0

    manager = HlsManager(Settings(data_dir=tmp_path / "data"))
    probe = await manager.probe_media(1, 100, str(mkv_path))
    assert len(probe.audio_tracks) == 2
    assert probe.audio_tracks[0].language == "tam"
    assert probe.audio_tracks[1].language == "eng"
    assert len(probe.subtitle_tracks) == 1
    assert probe.subtitle_tracks[0].is_text is True

    seg0 = await manager.get_segment(1, 100, audio_idx=1, seg_idx=0, stream_url=str(mkv_path))
    assert len(seg0) > 0
    assert seg0[0] == 0x47  # MPEG-TS sync byte

    vtt0 = await manager.get_subtitle_segment(1, 100, audio_idx=1, sub_idx=0, seg_idx=0, stream_url=str(mkv_path))
    assert "Hello from HLS" in vtt0

    cues = manager.get_live_subtitle_cues(1, 100, audio_idx=1, sub_idx=0)
    assert len(cues) == 1
    assert cues[0]["text"] == "Hello from HLS"

    await manager.cleanup_all()
    assert not (tmp_path / "data/cache/hls").exists()


def test_build_video_encode_args_covers_hw_and_sw_variants() -> None:
    nvenc = _build_video_encode_args("h264_nvenc")
    assert "h264_nvenc" in nvenc
    qsv = _build_video_encode_args("h264_qsv")
    assert "h264_qsv" in qsv
    amf = _build_video_encode_args("h264_amf")
    assert "h264_amf" in amf
    vt = _build_video_encode_args("h264_videotoolbox")
    assert "h264_videotoolbox" in vt
    sw = _build_video_encode_args(None)
    assert "libx264" in sw
    assert "superfast" in sw
    assert "zerolatency" in sw
