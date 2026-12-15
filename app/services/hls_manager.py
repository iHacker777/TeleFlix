from __future__ import annotations

import asyncio
import json
import logging
import math
import re
import shutil
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.config import Settings
from app.models import HlsAudioTrack, HlsSubtitleTrack, HlsTracksResponse
from app.services.preview_extractor import find_ffmpeg, find_ffprobe, windows_subprocess_kwargs

logger = logging.getLogger(__name__)

HLS_SEGMENT_SECONDS = 3
_TEXT_SUBTITLE_CODECS = frozenset({"subrip", "srt", "ass", "ssa", "webvtt", "mov_text", "text"})
_VTT_CUE_RE = re.compile(
    r"(\d{1,2}:)?(\d{2}):(\d{2})[.,](\d{3})\s*-->\s*(\d{1,2}:)?(\d{2}):(\d{2})[.,](\d{3})([^\n]*)\n([\s\S]*?)(?=\n\n|\Z)"
)


def _parse_vtt_ts(hours: str | None, mins: str, secs: str, millis: str) -> float:
    h = int(hours.rstrip(":")) if hours else 0
    return h * 3600 + int(mins) * 60 + int(secs) + int(millis) / 1000.0


def _format_vtt_ts(seconds: float) -> str:
    total_ms = max(0, int(round(seconds * 1000)))
    ms = total_ms % 1000
    total_sec = total_ms // 1000
    s = total_sec % 60
    total_min = total_sec // 60
    m = total_min % 60
    h = total_min // 60
    return f"{h:02d}:{m:02d}:{s:02d}.{ms:03d}"


def extract_all_vtt_cues(
    vtt_paths_with_offsets: list[tuple[Path, float]],
) -> list[dict[str, Any]]:
    """Parse, time-shift, deduplicate, and sort all WebVTT cues across transcode runs."""
    cues: list[dict[str, Any]] = []
    seen: set[tuple[int, int, str]] = set()

    for vtt_path, offset_sec in vtt_paths_with_offsets:
        if not vtt_path.exists():
            continue
        try:
            raw = vtt_path.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
        except OSError:
            continue

        for m in _VTT_CUE_RE.finditer(raw):
            c_start = _parse_vtt_ts(m.group(1), m.group(2), m.group(3), m.group(4)) + offset_sec
            c_end = _parse_vtt_ts(m.group(5), m.group(6), m.group(7), m.group(8)) + offset_sec
            body = (m.group(10) or "").strip()
            if not body or c_end <= c_start:
                continue

            key = (int(round(c_start * 100)), int(round(c_end * 100)), body)
            if key in seen:
                continue
            seen.add(key)
            cues.append({"start": round(c_start, 3), "end": round(c_end, 3), "text": body})

    cues.sort(key=lambda c: (c["start"], c["end"]))
    return cues


def extract_vtt_segment(
    vtt_paths_with_offsets: list[tuple[Path, float]],
    seg_start: float,
    seg_end: float,
) -> str:
    """Slice and time-align WebVTT subtitle cues falling within `[seg_start, seg_end)`."""
    cues_out: list[str] = []
    for cue in extract_all_vtt_cues(vtt_paths_with_offsets):
        if cue["end"] <= seg_start or cue["start"] >= seg_end:
            continue
        t_start = _format_vtt_ts(cue["start"])
        t_end = _format_vtt_ts(cue["end"])
        cues_out.append(f"{t_start} --> {t_end}\n{cue['text']}")

    header = "WEBVTT\nX-TIMESTAMP-MAP=MPEGTS:0,LOCAL:00:00:00.000\n\n"
    if not cues_out:
        return header
    return header + "\n\n".join(cues_out) + "\n"


@dataclass(slots=True)
class MediaProbeResult:
    chat_id: int
    message_id: int
    duration_seconds: float
    video_codec: str | None
    video_pix_fmt: str | None
    audio_tracks: list[HlsAudioTrack]
    subtitle_tracks: list[HlsSubtitleTrack]


@dataclass(slots=True)
class TranscodeRun:
    run_id: int
    start_seg: int
    start_sec: float
    process: asyncio.subprocess.Process
    vtt_files: dict[int, Path] = field(default_factory=dict)  # sub_idx -> raw vtt path
    finished: bool = False
    error_text: str | None = None


@dataclass(slots=True)
class HlsSession:
    chat_id: int
    message_id: int
    audio_idx: int
    work_dir: Path
    probe: MediaProbeResult
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    active_run: TranscodeRun | None = None
    completed_runs: list[TranscodeRun] = field(default_factory=list)
    run_counter: int = 0
    last_accessed: float = field(default_factory=time.monotonic)


_HW_ENCODER_OPTIONS: dict[str, list[str]] = {
    "h264_videotoolbox": ["-allow_sw", "1"],
    "h264_nvenc": ["-preset", "fast"],
    "h264_qsv": ["-preset", "veryfast"],
    "h264_amf": ["-quality", "speed"],
}


def _build_video_encode_args(hw_encoder: str | None) -> list[str]:
    common_tail = [
        "-pix_fmt",
        "yuv420p",
        "-force_key_frames",
        f"expr:gte(t,n_forced*{HLS_SEGMENT_SECONDS})",
    ]
    if hw_encoder and hw_encoder in _HW_ENCODER_OPTIONS:
        return [
            "-c:v",
            hw_encoder,
            *_HW_ENCODER_OPTIONS[hw_encoder],
            "-b:v",
            "6000k",
            "-maxrate",
            "8000k",
            "-bufsize",
            "12000k",
            *common_tail,
        ]
    return [
        "-c:v",
        "libx264",
        "-preset",
        "superfast",
        "-tune",
        "zerolatency",
        "-crf",
        "23",
        *common_tail,
    ]


class HlsManager:
    """On-demand FFmpeg HLS segmenter with multi-audio & WebVTT subtitle support."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.hls_root = settings.cache_dir / "hls"
        self._probe_cache: dict[tuple[int, int], MediaProbeResult] = {}
        self._probe_inflight: dict[tuple[int, int], asyncio.Task[MediaProbeResult]] = {}
        self._sessions: dict[tuple[int, int, int], HlsSession] = {}
        self._global_lock = asyncio.Lock()
        self._hw_encoder_lock = asyncio.Lock()
        self._hw_encoder_checked = False
        self._detected_hw_encoder: str | None = None

    async def _detect_hw_encoder(self, ffmpeg_bin: str) -> str | None:
        """Detect and verify the fastest hardware H.264 encoder available on this machine."""
        if self._hw_encoder_checked:
            return self._detected_hw_encoder

        async with self._hw_encoder_lock:
            if self._hw_encoder_checked:
                return self._detected_hw_encoder

            selected: str | None = None
            try:
                proc = await asyncio.create_subprocess_exec(
                    ffmpeg_bin,
                    "-hide_banner",
                    "-encoders",
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL,
                    **windows_subprocess_kwargs(),
                )
                stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=5.0)
                encoders_text = stdout.decode("utf-8", errors="ignore")

                if sys.platform == "darwin":
                    if "h264_videotoolbox" in encoders_text:
                        selected = "h264_videotoolbox"
                else:
                    for candidate in ("h264_nvenc", "h264_qsv", "h264_amf"):
                        if candidate not in encoders_text:
                            continue
                        try:
                            probe_proc = await asyncio.create_subprocess_exec(
                                ffmpeg_bin,
                                "-hide_banner",
                                "-loglevel",
                                "error",
                                "-f",
                                "lavfi",
                                "-i",
                                "color=c=black:s=256x256:d=0.1",
                                "-frames:v",
                                "1",
                                "-c:v",
                                candidate,
                                "-f",
                                "null",
                                "-",
                                stdout=asyncio.subprocess.DEVNULL,
                                stderr=asyncio.subprocess.DEVNULL,
                                **windows_subprocess_kwargs(),
                            )
                            await asyncio.wait_for(probe_proc.wait(), timeout=3.0)
                            if probe_proc.returncode == 0:
                                selected = candidate
                                break
                        except (OSError, asyncio.TimeoutError):
                            continue
            except (OSError, asyncio.TimeoutError):
                selected = None

            self._detected_hw_encoder = selected
            self._hw_encoder_checked = True
            logger.info("HLS hardware encoder selected: %s", selected or "libx264 (software)")
            return selected

    @staticmethod
    def _format_track_label(idx: int, lang: str | None, title: str | None, extra: str | None = None) -> str:
        parts = []
        if title:
            parts.append(title)
        if lang and lang.lower() not in {"und", "unknown"}:
            parts.append(lang.upper())
        if extra:
            parts.append(extra)
        if not parts:
            return f"Track {idx + 1}"
        return " • ".join(parts)

    async def probe_media(
        self,
        chat_id: int,
        message_id: int,
        stream_url: str,
        fallback_duration: float | None = None,
    ) -> MediaProbeResult:
        """Inspect streams and duration via ffprobe without downloading the whole file."""
        key = (chat_id, message_id)
        cached = self._probe_cache.get(key)
        if cached is not None:
            return cached

        inflight = self._probe_inflight.get(key)
        if inflight is not None:
            return await asyncio.shield(inflight)

        async def _run_probe() -> MediaProbeResult:
            ffprobe_bin = find_ffprobe()
            if not ffprobe_bin:
                raise RuntimeError("ffprobe is not installed.")

            cmd = [
                ffprobe_bin,
                "-v",
                "quiet",
                "-analyzeduration",
                "2000000",
                "-probesize",
                "3000000",
                "-print_format",
                "json",
                "-show_format",
                "-show_streams",
                stream_url,
            ]
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                **windows_subprocess_kwargs(),
            )
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=25.0)
            if proc.returncode != 0:
                err = stderr.decode(errors="ignore").strip()
                raise RuntimeError(f"ffprobe failed: {err or proc.returncode}")

            data = json.loads(stdout.decode("utf-8", errors="replace"))
            fmt = data.get("format") or {}
            raw_dur = fmt.get("duration")
            duration = float(raw_dur) if raw_dur else float(fallback_duration or 0.0)

            video_codec: str | None = None
            video_pix_fmt: str | None = None
            audio_tracks: list[HlsAudioTrack] = []
            subtitle_tracks: list[HlsSubtitleTrack] = []

            a_idx = 0
            s_idx = 0
            for st in data.get("streams") or []:
                stype = st.get("codec_type")
                codec = (st.get("codec_name") or "").lower()
                tags = st.get("tags") or {}
                lang = tags.get("language") or tags.get("LANGUAGE")
                title = tags.get("title") or tags.get("TITLE")
                stream_index = int(st.get("index", 0))

                if stype == "video" and video_codec is None:
                    # Skip attached cover-art MJPEG/PNG streams
                    disp = st.get("disposition") or {}
                    if disp.get("attached_pic"):
                        continue
                    video_codec = codec or None
                    video_pix_fmt = st.get("pix_fmt")
                    if duration <= 0 and tags.get("DURATION"):
                        # Parse HH:MM:SS.micros if container duration was missing
                        parts = str(tags["DURATION"]).split(":")
                        if len(parts) == 3:
                            try:
                                duration = int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
                            except ValueError:
                                pass
                elif stype == "audio":
                    channels = st.get("channels")
                    ch_label = f"{channels}ch" if channels else None
                    audio_tracks.append(
                        HlsAudioTrack(
                            index=a_idx,
                            stream_index=stream_index,
                            codec=codec or "unknown",
                            language=lang,
                            title=title,
                            channels=int(channels) if channels else None,
                            label=self._format_track_label(
                                a_idx, lang, title, f"{codec.upper()} {ch_label or ''}".strip()
                            ),
                        )
                    )
                    a_idx += 1
                elif stype == "subtitle":
                    is_text = codec in _TEXT_SUBTITLE_CODECS
                    subtitle_tracks.append(
                        HlsSubtitleTrack(
                            index=s_idx,
                            stream_index=stream_index,
                            codec=codec or "unknown",
                            language=lang,
                            title=title,
                            is_text=is_text,
                            label=self._format_track_label(
                                s_idx,
                                lang,
                                title,
                                None if is_text else f"{codec.upper()} (VLC only)",
                            ),
                        )
                    )
                    s_idx += 1

            if duration <= 0:
                duration = float(fallback_duration or 3600.0)

            res = MediaProbeResult(
                chat_id=chat_id,
                message_id=message_id,
                duration_seconds=duration,
                video_codec=video_codec,
                video_pix_fmt=video_pix_fmt,
                audio_tracks=audio_tracks,
                subtitle_tracks=subtitle_tracks,
            )
            self._probe_cache[key] = res
            return res

        task = asyncio.create_task(_run_probe())
        self._probe_inflight[key] = task
        try:
            return await asyncio.shield(task)
        finally:
            if self._probe_inflight.get(key) is task and task.done():
                self._probe_inflight.pop(key, None)

    def to_tracks_response(self, probe: MediaProbeResult, token_suffix: str = "") -> HlsTracksResponse:
        return HlsTracksResponse(
            chat_id=probe.chat_id,
            message_id=probe.message_id,
            duration_seconds=probe.duration_seconds,
            video_codec=probe.video_codec,
            ffmpeg_available=find_ffmpeg() is not None,
            hls_master_url=f"/api/hls/{probe.chat_id}/{probe.message_id}/master.m3u8?audio=0{token_suffix.replace('?', '&')}",
            audio_tracks=probe.audio_tracks,
            subtitle_tracks=probe.subtitle_tracks,
        )

    @staticmethod
    def segment_count(duration_seconds: float) -> int:
        return max(1, int(math.ceil(duration_seconds / HLS_SEGMENT_SECONDS)))

    def build_master_m3u8(self, probe: MediaProbeResult, audio_idx: int, token_suffix: str = "") -> str:
        """Build an HLS master playlist referencing the selected audio stream."""
        q_amp = token_suffix.replace("?", "&") if token_suffix else ""
        lines = [
            "#EXTM3U",
            "#EXT-X-VERSION:4",
            "#EXT-X-STREAM-INF:BANDWIDTH=6000000",
            f"/api/hls/{probe.chat_id}/{probe.message_id}/playlist.m3u8?audio={audio_idx}{q_amp}",
        ]
        return "\n".join(lines) + "\n"

    def build_media_m3u8(self, probe: MediaProbeResult, audio_idx: int, token_suffix: str = "") -> str:
        """Build a deterministic VOD MPEG-TS playlist so the player shows full duration & arbitrary seeking."""
        q_amp = token_suffix.replace("?", "&") if token_suffix else ""
        total_segs = self.segment_count(probe.duration_seconds)
        lines = [
            "#EXTM3U",
            "#EXT-X-VERSION:3",
            f"#EXT-X-TARGETDURATION:{HLS_SEGMENT_SECONDS}",
            "#EXT-X-MEDIA-SEQUENCE:0",
            "#EXT-X-PLAYLIST-TYPE:VOD",
        ]
        for idx in range(total_segs):
            if idx < total_segs - 1:
                dur = float(HLS_SEGMENT_SECONDS)
            else:
                rem = probe.duration_seconds - idx * HLS_SEGMENT_SECONDS
                dur = max(0.5, rem if rem > 0 else float(HLS_SEGMENT_SECONDS))
            lines.append(f"#EXTINF:{dur:.6f},")
            lines.append(f"/api/hls/{probe.chat_id}/{probe.message_id}/seg_{idx:05d}.ts?audio={audio_idx}{q_amp}")
        lines.append("#EXT-X-ENDLIST")
        return "\n".join(lines) + "\n"

    def build_subtitle_m3u8(self, probe: MediaProbeResult, audio_idx: int, sub_idx: int, token_suffix: str = "") -> str:
        """Build a deterministic VOD WebVTT subtitle playlist aligned 1:1 with video segments."""
        q_amp = token_suffix.replace("?", "&") if token_suffix else ""
        total_segs = self.segment_count(probe.duration_seconds)
        lines = [
            "#EXTM3U",
            "#EXT-X-VERSION:3",
            f"#EXT-X-TARGETDURATION:{HLS_SEGMENT_SECONDS}",
            "#EXT-X-MEDIA-SEQUENCE:0",
            "#EXT-X-PLAYLIST-TYPE:VOD",
        ]
        for idx in range(total_segs):
            if idx < total_segs - 1:
                dur = float(HLS_SEGMENT_SECONDS)
            else:
                rem = probe.duration_seconds - idx * HLS_SEGMENT_SECONDS
                dur = max(0.5, rem if rem > 0 else float(HLS_SEGMENT_SECONDS))
            lines.append(f"#EXTINF:{dur:.6f},")
            lines.append(
                f"/api/hls/{probe.chat_id}/{probe.message_id}/subtitles/{sub_idx}/seg_{idx:05d}.vtt?audio={audio_idx}{q_amp}"
            )
        lines.append("#EXT-X-ENDLIST")
        return "\n".join(lines) + "\n"

    async def _get_or_create_session(
        self,
        chat_id: int,
        message_id: int,
        audio_idx: int,
        probe: MediaProbeResult,
    ) -> HlsSession:
        async with self._global_lock:
            key = (chat_id, message_id, audio_idx)
            # Stop other audio sessions for the same movie so we don't keep idle transcodes alive
            for existing_key, existing_session in list(self._sessions.items()):
                if existing_key[0] == chat_id and existing_key[1] == message_id and existing_key[2] != audio_idx:
                    await self._terminate_session(existing_session)
                    self._sessions.pop(existing_key, None)

            sess = self._sessions.get(key)
            if sess is None:
                work_dir = self.hls_root / f"{chat_id}_{message_id}_a{audio_idx}"
                work_dir.mkdir(parents=True, exist_ok=True)
                sess = HlsSession(
                    chat_id=chat_id,
                    message_id=message_id,
                    audio_idx=audio_idx,
                    work_dir=work_dir,
                    probe=probe,
                )
                self._sessions[key] = sess
            sess.last_accessed = time.monotonic()
            return sess

    @staticmethod
    def _segment_path(work_dir: Path, seg_idx: int) -> Path:
        return work_dir / f"seg_{seg_idx:05d}.ts"

    @classmethod
    def _is_segment_finalized(cls, session: HlsSession, seg_idx: int) -> bool:
        seg_path = cls._segment_path(session.work_dir, seg_idx)
        if not seg_path.exists() or seg_path.stat().st_size == 0:
            return False
        next_path = cls._segment_path(session.work_dir, seg_idx + 1)
        if next_path.exists():
            return True
        if session.active_run and session.active_run.finished:
            return True
        total_segs = cls.segment_count(session.probe.duration_seconds)
        if seg_idx >= total_segs - 1 and session.active_run and session.active_run.process.returncode == 0:
            return True
        return False

    @staticmethod
    async def _stop_run(run: TranscodeRun | None) -> None:
        if run is None:
            return
        if run.process.returncode is None:
            try:
                run.process.terminate()
                await asyncio.wait_for(run.process.wait(), timeout=2.0)
            except (asyncio.TimeoutError, ProcessLookupError):
                try:
                    run.process.kill()
                    await run.process.wait()
                except ProcessLookupError:
                    pass
        run.finished = True

    async def _terminate_session(self, session: HlsSession) -> None:
        async with session.lock:
            await self._stop_run(session.active_run)
            session.active_run = None
            shutil.rmtree(session.work_dir, ignore_errors=True)

    async def stop_movie_sessions(self, chat_id: int, message_id: int) -> None:
        async with self._global_lock:
            for key in [k for k in self._sessions if k[0] == chat_id and k[1] == message_id]:
                sess = self._sessions.pop(key)
                await self._terminate_session(sess)

    async def cleanup_all(self) -> None:
        async with self._global_lock:
            for sess in list(self._sessions.values()):
                await self._terminate_session(sess)
            self._sessions.clear()
        shutil.rmtree(self.hls_root, ignore_errors=True)

    async def _start_transcode_run(
        self,
        session: HlsSession,
        start_seg: int,
        stream_url: str,
        *,
        use_software_x264: bool = False,
    ) -> TranscodeRun:
        ffmpeg_bin = find_ffmpeg()
        if not ffmpeg_bin:
            raise RuntimeError("ffmpeg is not installed.")

        await self._stop_run(session.active_run)
        if session.active_run:
            session.completed_runs.append(session.active_run)

        session.run_counter += 1
        run_id = session.run_counter
        start_sec = float(start_seg * HLS_SEGMENT_SECONDS)

        # Clean stale higher segments from prior seeks if overwriting
        can_copy_h264 = (
            session.probe.video_codec == "h264"
            and (session.probe.video_pix_fmt or "yuv420p") in {"yuv420p", "yuvj420p"}
        )

        cmd: list[str] = [
            ffmpeg_bin,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-analyzeduration",
            "2000000",
            "-probesize",
            "3000000",
        ]
        if start_sec > 0:
            cmd.extend(["-ss", f"{start_sec:.3f}"])
        cmd.extend(["-i", stream_url])

        # Output 0: Video + selected Audio -> MPEG-TS HLS segments
        cmd.extend(["-map", "0:v:0"])
        if session.probe.audio_tracks:
            clamped_audio = min(max(0, session.audio_idx), len(session.probe.audio_tracks) - 1)
            cmd.extend(["-map", f"0:a:{clamped_audio}"])

        hw_encoder: str | None = None
        if not can_copy_h264 and not use_software_x264:
            hw_encoder = await self._detect_hw_encoder(ffmpeg_bin)

        if can_copy_h264 and not use_software_x264:
            cmd.extend(["-c:v", "copy"])
        else:
            cmd.extend(_build_video_encode_args(hw_encoder))

        if session.probe.audio_tracks:
            cmd.extend(["-c:a", "aac", "-ac", "2", "-b:a", "192k"])

        seg_pattern = str(session.work_dir / "seg_%05d.ts")
        run_m3u8 = str(session.work_dir / f"run_{run_id}.m3u8")
        cmd.extend(
            [
                "-muxdelay",
                "0",
                "-output_ts_offset",
                f"{start_sec:.3f}",
                "-f",
                "hls",
                "-hls_time",
                str(HLS_SEGMENT_SECONDS),
                "-hls_segment_type",
                "mpegts",
                "-hls_flags",
                "independent_segments",
                "-hls_list_size",
                "0",
                "-start_number",
                str(start_seg),
                "-hls_segment_filename",
                seg_pattern,
                run_m3u8,
            ]
        )

        # Simultaneous WebVTT outputs for every text subtitle stream (zero extra Telegram reads)
        vtt_files: dict[int, Path] = {}
        for sub in session.probe.subtitle_tracks:
            if not sub.is_text:
                continue
            vtt_path = session.work_dir / f"sub_{sub.index}_run_{run_id}.vtt"
            vtt_files[sub.index] = vtt_path
            cmd.extend(
                [
                    "-map",
                    f"0:s:{sub.index}",
                    "-c:s",
                    "webvtt",
                    "-flush_packets",
                    "1",
                    "-f",
                    "webvtt",
                    str(vtt_path),
                ]
            )

        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
            **windows_subprocess_kwargs(),
        )
        run = TranscodeRun(
            run_id=run_id,
            start_seg=start_seg,
            start_sec=start_sec,
            process=proc,
            vtt_files=vtt_files,
        )
        session.active_run = run

        async def _watch() -> None:
            _, stderr_bytes = await proc.communicate()
            run.finished = True
            if proc.returncode not in (0, None, -15, -9):
                run.error_text = stderr_bytes.decode(errors="ignore").strip()

        asyncio.create_task(_watch())
        return run

    async def get_segment(
        self,
        chat_id: int,
        message_id: int,
        audio_idx: int,
        seg_idx: int,
        stream_url: str,
        fallback_duration: float | None = None,
    ) -> bytes:
        """Ensure segment `seg_idx` is generated and return its MPEG-TS bytes."""
        probe = await self.probe_media(chat_id, message_id, stream_url, fallback_duration)
        total_segs = self.segment_count(probe.duration_seconds)
        if seg_idx < 0 or seg_idx >= total_segs:
            raise IndexError(f"Segment {seg_idx} out of range (0..{total_segs - 1})")

        session = await self._get_or_create_session(chat_id, message_id, audio_idx, probe)

        async with session.lock:
            if not self._is_segment_finalized(session, seg_idx):
                run = session.active_run
                needs_restart = False
                if run is None:
                    needs_restart = True
                elif seg_idx < run.start_seg:
                    needs_restart = True
                elif run.finished and not self._segment_path(session.work_dir, seg_idx).exists():
                    needs_restart = True
                else:
                    # If the user jumped >4 segments ahead of what's currently produced, seek ffmpeg directly
                    latest_ready = run.start_seg
                    while self._segment_path(session.work_dir, latest_ready).exists():
                        latest_ready += 1
                    if seg_idx > latest_ready + 4:
                        needs_restart = True

                if needs_restart:
                    await self._start_transcode_run(session, seg_idx, stream_url, use_software_x264=False)

        # Wait up to 25 seconds for ffmpeg to finish writing this segment
        deadline = time.monotonic() + 25.0
        retried_sw = False
        while time.monotonic() < deadline:
            if self._is_segment_finalized(session, seg_idx):
                return self._segment_path(session.work_dir, seg_idx).read_bytes()

            run = session.active_run
            if run and run.finished and run.process.returncode not in (0, None):
                if not retried_sw:
                    retried_sw = True
                    async with session.lock:
                        await self._start_transcode_run(session, seg_idx, stream_url, use_software_x264=True)
                else:
                    raise RuntimeError(f"FFmpeg HLS error: {run.error_text or 'transcode failed'}")

            await asyncio.sleep(0.1)

        raise TimeoutError(f"Timed out waiting for HLS segment {seg_idx}")

    async def get_subtitle_segment(
        self,
        chat_id: int,
        message_id: int,
        audio_idx: int,
        sub_idx: int,
        seg_idx: int,
        stream_url: str,
        fallback_duration: float | None = None,
    ) -> str:
        """Wait for the matching video segment (so cues are flushed) and return WebVTT text."""
        await self.get_segment(chat_id, message_id, audio_idx, seg_idx, stream_url, fallback_duration)
        probe = await self.probe_media(chat_id, message_id, stream_url, fallback_duration)
        session = await self._get_or_create_session(chat_id, message_id, audio_idx, probe)

        sources: list[tuple[Path, float]] = []
        for run in session.completed_runs:
            if sub_idx in run.vtt_files:
                sources.append((run.vtt_files[sub_idx], run.start_sec))
        if session.active_run and sub_idx in session.active_run.vtt_files:
            sources.append((session.active_run.vtt_files[sub_idx], session.active_run.start_sec))

        seg_start = float(seg_idx * HLS_SEGMENT_SECONDS)
        seg_end = float((seg_idx + 1) * HLS_SEGMENT_SECONDS)
        return extract_vtt_segment(sources, seg_start, seg_end)

    def get_live_subtitle_cues(
        self,
        chat_id: int,
        message_id: int,
        audio_idx: int,
        sub_idx: int,
    ) -> list[dict[str, Any]]:
        """Return all time-aligned WebVTT cues produced so far for an active HLS session."""
        sess = self._sessions.get((chat_id, message_id, audio_idx))
        if sess is None:
            return []
        sources: list[tuple[Path, float]] = []
        for run in sess.completed_runs:
            if sub_idx in run.vtt_files:
                sources.append((run.vtt_files[sub_idx], run.start_sec))
        if sess.active_run and sub_idx in sess.active_run.vtt_files:
            sources.append((sess.active_run.vtt_files[sub_idx], sess.active_run.start_sec))
        return extract_all_vtt_cues(sources)
