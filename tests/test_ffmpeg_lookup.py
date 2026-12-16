from __future__ import annotations

import sys
from pathlib import Path

import pytest

from app.services import preview_extractor

EXE = "ffmpeg.exe" if sys.platform == "win32" else "ffmpeg"


def test_ffmpeg_in_teleflix_tools_folder_is_used_when_not_on_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / EXE).write_bytes(b"")
    monkeypatch.setattr(preview_extractor, "BUNDLED_FFMPEG_DIR", tmp_path)
    monkeypatch.setattr(preview_extractor.shutil, "which", lambda name: None)

    assert preview_extractor.find_ffmpeg() == str(tmp_path / EXE)


def test_ffmpeg_on_path_comes_first(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / EXE).write_bytes(b"")
    monkeypatch.setattr(preview_extractor, "BUNDLED_FFMPEG_DIR", tmp_path)
    monkeypatch.setattr(preview_extractor.shutil, "which", lambda name: f"/opt/bin/{name}")

    assert preview_extractor.find_ffmpeg() == "/opt/bin/ffmpeg"


def test_bundled_folder_is_inside_the_project() -> None:
    project = Path(preview_extractor.__file__).resolve().parents[2]
    assert preview_extractor.BUNDLED_FFMPEG_DIR == project / "tools" / "ffmpeg" / "bin"
