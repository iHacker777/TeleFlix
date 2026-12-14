from __future__ import annotations

import os
from pathlib import Path

from app.config import Settings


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
