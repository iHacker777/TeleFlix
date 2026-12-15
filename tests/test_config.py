from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from app.config import Settings, _default_app_root
from app.main import _resolve_static_dir
from app.services.preview_extractor import find_ffmpeg


def test_credentials_persistence_and_env_precedence(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path / "data")
    settings.save_credentials(123456, "abc123hash456", "+15551234567")

    assert settings.credentials_file.exists()
    mode = os.stat(settings.credentials_file).st_mode & 0o777
    assert mode == 0o600

    api_id, api_hash, phone = settings.get_effective_credentials()
    assert api_id == 123456
    assert api_hash == "abc123hash456"
    assert phone == "+15551234567"

    # Env/explicit settings override saved credentials
    override = Settings(
        data_dir=tmp_path / "data",
        TG_API_ID=999999,
        TG_API_HASH="override_hash_value",
    )
    eff_id, eff_hash, eff_phone = override.get_effective_credentials()
    assert eff_id == 999999
    assert eff_hash == "override_hash_value"
    assert eff_phone == "+15551234567"


def test_blank_env_values_parse_as_none(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("TG_API_ID=\nTG_API_HASH=\nTMDB_API_KEY=\n", encoding="utf-8")
    settings = Settings(_env_file=env_file, data_dir=tmp_path / "data")
    assert settings.tg_api_id is None
    assert settings.tg_api_hash is None
    assert settings.tmdb_api_key is None


def test_frozen_paths_resolve_bundled_static_and_ffmpeg(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    meipass = tmp_path / "bundle"
    static_dir = meipass / "app" / "static"
    static_dir.mkdir(parents=True)
    exe_dir = tmp_path / "install"
    bin_dir = exe_dir / "bin"
    bin_dir.mkdir(parents=True)
    ffmpeg_name = "ffmpeg.exe" if sys.platform == "win32" else "ffmpeg"
    bundled_ffmpeg = bin_dir / ffmpeg_name
    bundled_ffmpeg.write_bytes(b"")

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(meipass), raising=False)
    monkeypatch.setattr(sys, "executable", str(exe_dir / "TeleFlix.exe"), raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "LocalAppData"))

    assert _default_app_root() == tmp_path / "LocalAppData" / "TeleFlix"
    assert _resolve_static_dir() == static_dir
    # Under monkeypatched win32, _find_media_binary looks for ffmpeg.exe
    from app.services.preview_extractor import _find_media_binary

    win_ffmpeg = bin_dir / "ffmpeg.exe"
    win_ffmpeg.write_bytes(b"")
    assert _find_media_binary("ffmpeg") == str(win_ffmpeg)
    assert find_ffmpeg() is not None
